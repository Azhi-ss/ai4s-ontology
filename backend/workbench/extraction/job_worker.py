"""Single-instance mutex lock and asynchronous FreeHand online ontology extraction job manager (EXTRACTION-SPEC §6, §8)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import time
from typing import Any


from workbench.actor import ActorContext
from workbench.extraction.academic_search import fetch_academic_fulltext
from workbench.extraction.literature_service import archive_cited_workspace_papers
from workbench.extraction.review_bridge import (
    ExtractionLoopbackBridge,
    evaluate_and_review_draft,
)
from workbench.governance.store import domain_dir, utc_now_iso
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
)
from workbench.plugin_host.bundle_importer import ensure_cold_start_domain_baseline, import_draft_from_path
from workbench.plugin_host.contract import DraftImportOptions
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.extraction.job_prompts_and_stub import (
    SANDBOX_CLI_SRC,
    STAGE_LABELS,
    ExtractionMode,
    _build_stub_draft_payload,
    _extract_clean_verbatim_quotes_from_workspace,
    _prepare_freehand_extraction_agent,
    build_cold_start_first_message,
    build_incremental_first_message,
    resolve_extraction_llm,
)


def run_extraction_job_worker(
    self,
    *,
    job_id: str,
    data_dir: Path,
    corpus_dir: Path,
    repo_root: Path,
    actor: ActorContext,
    mode: ExtractionMode,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    selected_source_ids: list[str],
    selected_search_candidates: list[dict[str, Any]],
    allow_auto_search: bool,
    use_stub: bool,
    stub_delay_ms: int,
) -> None:
    t0 = time.monotonic()
    jdir = self._job_dir(data_dir, job_id)
    session_dir = jdir / "session"
    host_vault_dir = jdir / "host_vault"
    audit_dir = jdir / "bridge_audit"
    trace_dir = jdir / "calltrace"
    session_dir.mkdir(parents=True, exist_ok=True)
    host_vault_dir.mkdir(parents=True, exist_ok=True)
    sources_dir = session_dir / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    vault_sources_dir = host_vault_dir / "sources"
    vault_sources_dir.mkdir(parents=True, exist_ok=True)

    def _set_stage(stage_key: str, log_msg: str | None = None) -> None:
        def _apply(d: dict[str, Any]) -> None:
            d["stage"] = stage_key
            d["stage_label"] = STAGE_LABELS.get(stage_key, stage_key)
            d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
            if log_msg:
                d["progress_logs"].append(f"[{utc_now_iso()}] {log_msg}")

        self._mutate_active_job(data_dir, job_id, _apply)

    try:
        # 1. Stage baseline ontology, domain rules, and sandbox CLI into isolated session workspace
        (session_dir / "baseline_ontology.json").write_text(
            json.dumps(export_kg_ontology_1(baseline_bundle), ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        (session_dir / "domain-rules.txt").write_text(
            (baseline_bundle.domain_rules or "") + "\n", encoding="utf-8"
        )
        shutil.copyfile(SANDBOX_CLI_SRC, session_dir / "extraction_cli.py")

        mounted_entries: list[LiteratureManifestEntry] = []
        if selected_source_ids and domain_manifest is not None:
            by_sid = domain_manifest.entry_by_source_id_map()
            ddir = domain_dir(data_dir, baseline_bundle.domain_id)
            for sid in selected_source_ids:
                ent = by_sid.get(sid)
                if ent is None or ent.inclusion_status != "included" or not ent.parsed_rel_path:
                    continue
                src_md = data_dir / ent.parsed_rel_path
                if not src_md.is_file():
                    src_md = ddir / ent.parsed_rel_path
                if src_md.is_file():
                    shutil.copyfile(src_md, vault_sources_dir / f"{ent.source_id}.md")
                    shutil.copyfile(src_md, sources_dir / f"{ent.source_id}.md")
                    mounted_entries.append(
                        ent.model_copy(
                            update={"parsed_rel_path": f"sources/{ent.source_id}.md"}
                        )
                    )

        ws_manifest = LiteratureAlignmentManifest(
            domain_id=baseline_bundle.domain_id,
            baseline_version=baseline_bundle.version,
            generated_at=utc_now_iso(),
            summary={
                "included": len(mounted_entries),
                "excluded_pending_review": 0,
                "unaligned": 0,
                "unreadable_scan": 0,
            },
            entries=mounted_entries,
        )
        ws_manifest_json = (
            json.dumps(ws_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
            + "\n"
        )
        (host_vault_dir / "literature-manifest.json").write_text(
            ws_manifest_json, encoding="utf-8"
        )
        (session_dir / "literature-manifest.json").write_text(
            ws_manifest_json, encoding="utf-8"
        )

        if self._is_cancelled(job_id):
            raise InterruptedError("Cancelled before fetching papers")

        # 2. Fetch any user-selected online search candidate papers via whitelisted fetcher
        if selected_search_candidates and not use_stub:
            _set_stage(
                "fetching_papers",
                f"正在从学术白名单拉取网页端勾选的 {len(selected_search_candidates)} 篇候选文献全文…",
            )
            for cand in selected_search_candidates:
                if self._is_cancelled(job_id):
                    raise InterruptedError("Cancelled while fetching papers")
                f_res = fetch_academic_fulltext(
                    workspace_dir=session_dir,
                    vault_dir=host_vault_dir,
                    domain_manifest=domain_manifest,
                    domain_id=baseline_bundle.domain_id,
                    baseline_version=baseline_bundle.version,
                    pmcid=cand.get("pmcid"),
                    doi=cand.get("doi"),
                    arxiv_id=cand.get("arxiv_id"),
                    pdf_url=cand.get("oa_pdf_url"),
                )

                def _log_cand(d: dict[str, Any], r: dict[str, Any] = f_res, c: dict[str, Any] = cand) -> None:
                    if r.get("ok"):
                        d["fetched_papers"].append(
                            {
                                "source_id": r["source_id"],
                                "title": r.get("title"),
                                "doi": r.get("doi"),
                                "pmcid": r.get("pmcid"),
                                "format": r.get("format"),
                                "block_count": r.get("block_count"),
                                "archived_to_domain": False,
                            }
                        )
                        d["progress_logs"].append(
                            f"[{utc_now_iso()}] 已核验并解析文献 {r['source_id']}（{r.get('title', '')[:50]}，{r.get('block_count')} 段）。"
                        )
                    else:
                        d["progress_logs"].append(
                            f"[{utc_now_iso()}] 候选文献 {c.get('doi') or c.get('title', '')[:40]} 全文未取得：{r.get('error')}"
                        )

                self._mutate_active_job(data_dir, job_id, _log_cand)

        snap = self.get_job(data_dir, job_id)
        topic_str = str(snap["topic"])
        boundary_str = str(snap.get("scope_boundary") or "")
        full_topic_prompt = (
            f"{topic_str}\n范围与排除边界：{boundary_str}" if boundary_str else topic_str
        )

        # 3. Execute either deterministic E2E stub flow or full Seatbelt FreeHand + Loopback Bridge flow
        final_auto_review: dict[str, Any] | None = None

        if use_stub:
            _set_stage(
                "running_freehand",
                "正在执行测试桩建本体抽取与原句对齐…",
            )
            remaining_ms = max(0, stub_delay_ms)
            while remaining_ms > 0:
                if self._is_cancelled(job_id):
                    raise InterruptedError("Cancelled during stub run")
                step_ms = min(50, remaining_ms)
                time.sleep(step_ms / 1000.0)
                remaining_ms -= step_ms

            sid_used, quotes_used = _extract_clean_verbatim_quotes_from_workspace(
                host_vault_dir, count=3
            )
            stub_draft = _build_stub_draft_payload(
                baseline_bundle=baseline_bundle,
                topic=topic_str,
                source_id=sid_used,
                quotes=quotes_used,
                suffix=job_id[-4:],
            )
            (session_dir / "draft.json").write_text(
                json.dumps(stub_draft, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            if mode == "cold_start" and stub_draft.get("extraction_rules_addition"):
                (session_dir / "domain-rules.txt").write_text(
                    str(stub_draft["extraction_rules_addition"]) + "\n",
                    encoding="utf-8",
                )

            _set_stage(
                "structural_gate_and_review",
                "正在执行 StructuralGate（G01–G10 + G09 逐字校验）与 Studio 6 件套编译…",
            )
            offline_llm = RuntimeLlmConfig(online=False, mode="offline", source="stub")
            eval_res = evaluate_and_review_draft(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                domain_manifest=domain_manifest,
                draft_rel_path="draft.json",
                baseline_bundle=baseline_bundle,
                topic_prompt=full_topic_prompt,
                runtime_llm=offline_llm,
                run_llm_review=False,
                llm_review_round_index=1,
            )
            if not eval_res.get("overall_approved"):
                raise RuntimeError(
                    f"测试桩草稿未通过确定性结构门禁：{eval_res.get('deterministic_gate') or eval_res.get('error')}"
                )
            final_auto_review = eval_res.get("auto_review")

            def _record_stub_metrics(d: dict[str, Any]) -> None:
                d["review_rounds"].append(
                    {
                        "round": 1,
                        "stage": eval_res.get("stage"),
                        "added_count": eval_res.get("added_count", 0),
                        "deterministic_passed": True,
                        "auto_review_approved": True,
                        "issues_count": 0,
                        "reason": (final_auto_review or {}).get("reason", ""),
                    }
                )
                d["metrics"].update(
                    {
                        "turns": 2,
                        "bash_calls": 2,
                        "input_tokens": 1200,
                        "cached_tokens": 800,
                        "cache_hit_rate_pct": 66.67,
                        "output_tokens": 350,
                        "elapsed_sec": round(time.monotonic() - t0, 2),
                        "cost_usd": 0.0,
                        "model": "stub-deterministic",
                    }
                )

            self._mutate_active_job(data_dir, job_id, _record_stub_metrics)
        else:
            runtime_llm, request_extra = resolve_extraction_llm(data_dir)
            if not runtime_llm.online or not runtime_llm.api_key or not runtime_llm.base_url:
                raise RuntimeError(
                    "当前未配置可用的在线大模型 API 通道（请检查 WORKBENCH_LLM_* 或 ~/.pi/agent/models.json）。"
                )

            max_llm_rounds = 3 if mode == "cold_start" else 2

            def _on_bridge_event(ev_kind: str, payload: dict[str, Any]) -> None:
                def _apply_ev(d: dict[str, Any]) -> None:
                    d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                    if ev_kind == "lit_search":
                        d["stage"] = "searching_papers"
                        d["stage_label"] = STAGE_LABELS["searching_papers"]
                        d["searched_queries"].append(payload)
                        d["progress_logs"].append(
                            f"[{utc_now_iso()}] 四源学术检索「{payload.get('query', '')[:50]}」：去重召回 {payload.get('deduplicated_count', 0)} 篇（{payload.get('elapsed_ms', 0)}ms）。"
                        )
                    elif ev_kind == "lit_fetch":
                        d["stage"] = "fetching_papers"
                        d["stage_label"] = STAGE_LABELS["fetching_papers"]
                        res_f = payload.get("result") or {}
                        if res_f.get("ok"):
                            d["fetched_papers"].append(
                                {
                                    "source_id": res_f.get("source_id"),
                                    "title": res_f.get("title"),
                                    "doi": res_f.get("doi"),
                                    "pmcid": res_f.get("pmcid"),
                                    "format": res_f.get("format"),
                                    "block_count": res_f.get("block_count"),
                                    "archived_to_domain": False,
                                }
                            )
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 拉取并解析开放全文 {res_f.get('source_id')}（{res_f.get('format', '').upper()}，{res_f.get('block_count', 0)} 段）。"
                            )
                        else:
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 全文拉取遇阻即停：{res_f.get('error', '')[:120]}"
                            )
                    elif ev_kind == "review_draft":
                        d["stage"] = "structural_gate_and_review"
                        d["stage_label"] = STAGE_LABELS["structural_gate_and_review"]
                        ar = payload.get("auto_review") or {}
                        det_ok = bool((payload.get("deterministic_gate") or {}).get("passed"))
                        d["review_rounds"].append(
                            {
                                "round": payload.get("round"),
                                "stage": payload.get("stage"),
                                "convergence_mode": payload.get("convergence_mode"),
                                "added_count": payload.get("added_count", 0),
                                "deterministic_passed": det_ok,
                                "auto_review_approved": bool(payload.get("overall_approved")),
                                "issues_count": len(ar.get("issues") or []),
                                "reason": str(ar.get("reason") or "")[:240],
                            }
                        )
                        d["progress_logs"].append(
                            f"[{utc_now_iso()}] 第 {payload.get('round')} 轮草稿门禁与复核（{payload.get('added_count', 0)} 项）："
                            f"确定性门禁={'通过' if det_ok else '拦截'}，总评={'通过' if payload.get('overall_approved') else '待返修'}。"
                        )

                self._mutate_active_job(data_dir, job_id, _apply_ev)

            bridge = ExtractionLoopbackBridge(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                audit_dir=audit_dir,
                baseline_bundle=baseline_bundle,
                topic_prompt=full_topic_prompt,
                runtime_llm=runtime_llm,
                request_extra=request_extra,
                domain_manifest=domain_manifest,
                allow_auto_search=allow_auto_search,
                max_llm_review_rounds=max_llm_rounds,
                on_event=_on_bridge_event,
            )
            port = bridge.start()
            with self._mutex:
                self._active_bridge = bridge

            try:
                max_turns = 56 if mode == "cold_start" else 34
                agent = _prepare_freehand_extraction_agent(
                    repo_root=repo_root,
                    session_dir=session_dir,
                    trace_dir=trace_dir,
                    data_dir=data_dir,
                    baseline_bundle=baseline_bundle,
                    allowed_scopes=[
                        {
                            "domain_id": baseline_bundle.domain_id,
                            "version": baseline_bundle.version,
                        }
                    ],
                    corpus_dir=corpus_dir,
                    bridge_port=port,
                    bridge_token=bridge.token,
                    bridge_socket_path=bridge.socket_path,
                    runtime_llm=runtime_llm,
                    request_extra=request_extra,
                    max_turns=max_turns,
                    extra_deny_paths=[host_vault_dir, audit_dir],
                )
                with self._mutex:
                    self._active_agent = agent

                def _sync_agent_metrics(ev_kind: str, _data: dict[str, Any]) -> None:
                    if ev_kind not in ("model_call", "tool_end"):
                        return

                    def _upd_m(d: dict[str, Any]) -> None:
                        in_tok = int(agent.meta.get("input_tokens") or 0)
                        cached_tok = int(agent.meta.get("cached_tokens") or 0)
                        out_tok = int(agent.meta.get("output_tokens") or 0)
                        hit_pct = round((cached_tok / in_tok) * 100.0, 2) if in_tok > 0 else 0.0
                        if d["stage"] not in (
                            "searching_papers",
                            "fetching_papers",
                            "structural_gate_and_review",
                        ) or ev_kind == "model_call":
                            d["stage"] = "running_freehand"
                            d["stage_label"] = STAGE_LABELS["running_freehand"]
                        d["metrics"].update(
                            {
                                "turns": int(agent.meta.get("turn") or 0),
                                "bash_calls": int(agent.meta.get("bash_calls") or 0),
                                "input_tokens": in_tok,
                                "cached_tokens": cached_tok,
                                "cache_hit_rate_pct": hit_pct,
                                "output_tokens": out_tok,
                                "elapsed_sec": round(time.monotonic() - t0, 2),
                                "cost_usd": round(float(agent.meta.get("cost_usd") or 0.0), 6),
                                "model": f"{runtime_llm.provider_id or 'custom'}:{runtime_llm.model}",
                            }
                        )

                    self._mutate_active_job(data_dir, job_id, _upd_m)

                agent.observer = _sync_agent_metrics
                current_ws_manifest = LiteratureAlignmentManifest.model_validate_json(
                    (host_vault_dir / "literature-manifest.json").read_text(encoding="utf-8")
                )
                has_papers = len(current_ws_manifest.entries) > 0

                if mode == "cold_start":
                    first_msg = build_cold_start_first_message(
                        domain_name=baseline_bundle.domain_name,
                        baseline_version=baseline_bundle.version,
                        topic=topic_str,
                        scope_boundary=boundary_str,
                        has_mounted_papers=has_papers,
                        allow_auto_search=allow_auto_search,
                    )
                else:
                    first_msg = build_incremental_first_message(
                        domain_name=baseline_bundle.domain_name,
                        baseline_version=baseline_bundle.version,
                        topic=topic_str,
                        scope_boundary=boundary_str,
                        has_mounted_papers=has_papers,
                        allow_auto_search=allow_auto_search,
                    )

                _set_stage(
                    "running_freehand",
                    f"已启动 FreeHand 沙箱建本体代理（模型：{runtime_llm.model}，公网已阻断，仅开放本地受控桥 127.0.0.1:{port}）。",
                )
                fh_status, _final_reply = agent.submit(first_msg)
                _sync_agent_metrics("tool_end", {})

                if self._is_cancelled(job_id) or fh_status == "cancelled":
                    raise InterruptedError("Cancelled during FreeHand execution")

                approved_rounds = [
                    r for r in bridge.review_calls if r.get("overall_approved")
                ]
                if (
                    not approved_rounds
                    and not (session_dir / "draft.json").is_symlink()
                    and (session_dir / "draft.json").is_file()
                ):
                    # Run one final review-draft attempt if Agent wrote draft.json on its final turn
                    fallback_res = evaluate_and_review_draft(
                        workspace_dir=session_dir,
                        vault_dir=host_vault_dir,
                        domain_manifest=domain_manifest,
                        draft_rel_path="draft.json",
                        baseline_bundle=baseline_bundle,
                        topic_prompt=full_topic_prompt,
                        runtime_llm=runtime_llm,
                        request_extra=request_extra,
                        llm_review_round_index=max_llm_rounds,
                        max_llm_review_rounds=max_llm_rounds,
                    )
                    if fallback_res.get("overall_approved"):
                        approved_rounds.append(fallback_res)

                approved_studio_dir = host_vault_dir / "approved_studio_bundle"
                if not approved_rounds or not (approved_studio_dir / "ontology.json").is_file():
                    last_err_hint = ""
                    if bridge.review_calls:
                        last_r = bridge.review_calls[-1]
                        last_err_hint = json.dumps(
                            last_r.get("deterministic_gate") or last_r.get("error") or {},
                            ensure_ascii=False,
                        )[:400]
                    raise RuntimeError(
                        f"FreeHand 结束时未产出通过门禁的 studio_bundle（状态：{fh_status}）。{last_err_hint}"
                    )
                final_auto_review = approved_rounds[-1].get("auto_review")
            finally:
                bridge.stop()

        if self._is_cancelled(job_id):
            raise InterruptedError("Cancelled prior to import")

        # 4. Archive newly fetched & actually cited OA papers from host_vault_dir, then import approved studio bundle
        _set_stage(
            "packaging_and_importing",
            "正在归档实际引用开放全文并导入生成待审草稿包（draft_for_audit）…",
        )
        studio_dir = host_vault_dir / "approved_studio_bundle"
        notes_path = studio_dir / "modeling-notes.json"
        cited_sids: set[str] = set()
        if notes_path.is_file():
            notes_doc = json.loads(notes_path.read_text(encoding="utf-8"))
            for t_entry in (notes_doc.get("terms") or {}).values():
                if isinstance(t_entry, dict):
                    for ev in t_entry.get("evidence") or []:
                        if isinstance(ev, dict):
                            sid_val = str(ev.get("source_id") or "").strip()
                            if sid_val and sid_val != "S0":
                                cited_sids.add(sid_val)

        if self._is_cancelled(job_id):
            raise InterruptedError("Cancelled prior to cold-start baseline setup")
        if mode == "cold_start":
            ensure_cold_start_domain_baseline(
                data_dir=data_dir,
                domain_id=baseline_bundle.domain_id,
                domain_name=baseline_bundle.domain_name,
                actor=actor,
                baseline_version="0.0.0",
            )

        if self._is_cancelled(job_id):
            raise InterruptedError("Cancelled prior to paper archival")
        archived_entries = archive_cited_workspace_papers(
            workspace_dir=host_vault_dir,
            cited_source_ids=cited_sids,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            domain_id=baseline_bundle.domain_id,
            baseline_version=baseline_bundle.version,
        )
        archived_sids = {e["source_id"] for e in archived_entries}

        if self._is_cancelled(job_id):
            raise InterruptedError("Cancelled prior to draft import")
        latest_snap = self.get_job(data_dir, job_id)
        draft_id = f"draft-{job_id}"
        import_res = import_draft_from_path(
            data_dir=data_dir,
            domain_id=baseline_bundle.domain_id,
            source_path=studio_dir,
            actor=actor,
            options=DraftImportOptions(
                import_mode="subgraph_upsert",
                draft_id=draft_id,
                title=topic_str[:90],
                draft_label=str(latest_snap.get("draft_label") or ("V0.1" if mode == "cold_start" else "V0.2")),
                baseline_version=baseline_bundle.version,
                domain_name=baseline_bundle.domain_name,
                generation_mode="online_extraction",
                auto_review=final_auto_review,
            ),
        )
        added_count = sum(1 for e in import_res.patch.entries if e.op == "add")

        def _mark_succeeded(d: dict[str, Any]) -> None:
            now_done = utc_now_iso()
            d["status"] = "succeeded"
            d["stage"] = "completed"
            d["stage_label"] = STAGE_LABELS["completed"]
            d["draft_id"] = import_res.draft.draft_id
            d["draft_label"] = import_res.draft.draft_label
            d["added_terms_count"] = added_count
            d["finished_at"] = now_done
            d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
            for fp in d["fetched_papers"]:
                if fp.get("source_id") in archived_sids:
                    fp["archived_to_domain"] = True
            d["progress_logs"].append(
                f"[{now_done}] 已生成待审草稿 `{import_res.draft.draft_id}`（新增 {added_count} 项，归档新引文献 {len(archived_sids)} 篇，状态：draft_for_audit）。"
            )

        self._mutate_active_job(data_dir, job_id, _mark_succeeded)
    except InterruptedError:
        def _mark_cancelled(d: dict[str, Any]) -> None:
            now_c = utc_now_iso()
            d["status"] = "cancelled"
            d["stage"] = "cancelled"
            d["stage_label"] = STAGE_LABELS["cancelled"]
            d["finished_at"] = now_c
            d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
            d["progress_logs"].append(f"[{now_c}] 抽取任务已取消并释放互斥锁。")

        self._mutate_active_job(data_dir, job_id, _mark_cancelled)
    except Exception as exc:  # noqa: BLE001
        err_msg = f"{type(exc).__name__}: {exc}"

        def _mark_failed(d: dict[str, Any]) -> None:
            now_f = utc_now_iso()
            d["status"] = "failed"
            d["stage"] = "failed"
            d["stage_label"] = STAGE_LABELS["failed"]
            d["error"] = err_msg
            d["finished_at"] = now_f
            d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
            d["progress_logs"].append(f"[{now_f}] 抽取任务异常终止：{err_msg}")

        self._mutate_active_job(data_dir, job_id, _mark_failed)
    finally:
        self._release_global_lock(job_id)
