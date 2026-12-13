"""Multi-turn conversational ontology-building session service (2-stage paper selection, direct bypass, FreeHand continuation, private draft & gated submission)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from typing import Any
import uuid


from workbench.actor import ActorContext
from workbench.extraction.job_manager import (
    ExtractionMode,
    _build_stub_draft_payload,
    _extract_clean_verbatim_quotes_from_workspace,
    _prepare_freehand_extraction_agent,
    build_cold_start_first_message,
    build_incremental_first_message,
    extraction_job_manager,
    resolve_extraction_llm,
)
from workbench.extraction.review_bridge import ExtractionLoopbackBridge, evaluate_and_review_draft
from workbench.extraction.session_store import (
    DEFAULT_METRICS,
    append_extraction_session_message,
    get_extraction_session_dirs,
    get_extraction_session_record,
    update_extraction_session_record,
)
from workbench.governance.store import read_literature_manifest, utc_now_iso
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.extraction.session_refinement_helpers import (
    _append_stub_transcript_turn,
    _apply_stub_refinement_to_draft,
    _compile_private_draft_snapshot,
    _stage_workspace_baseline_and_selected_papers,
    build_refinement_turn_message,
)
from workbench.extraction.session_target_and_vault import (
    SESSION_STAGE_LABELS,
    EventCallback,
    _infer_cold_start_domain_heuristic,
    _load_or_init_vault_manifest,
    _resolve_incremental_target,
    _validate_explicit_cold_start_slug,
)


def _run_extraction_or_refinement_turn(
    *,
    data_dir: Path,
    corpus_dir: Path,
    repo_root: Path,
    actor: ActorContext,
    session: dict[str, Any],
    user_text: str,
    is_refinement: bool,
    selected_candidate_ids: list[str] | None,
    use_stub: bool,
    stub_delay_ms: int,
    emit: EventCallback,
) -> dict[str, Any]:
    """Execute initial FreeHand extraction OR in-place multi-turn refinement under the global single-instance lock."""
    sid = str(session["session_id"])
    mode: ExtractionMode = str(session["mode"])  # type: ignore[assignment]
    did = str(session["domain_id"] or "").strip()
    dname = str(session["domain_name"] or "").strip()
    bver = str(session["baseline_version"] or "").strip()

    if mode == "incremental":
        did, dname, bver, baseline_bundle = _resolve_incremental_target(data_dir, did, bver)
    else:
        if not did or not dname:
            inferred_did, inferred_dname = _infer_cold_start_domain_heuristic(
                data_dir, user_text, dname
            )
            did = did or inferred_did
            dname = dname or inferred_dname
        else:
            did = _validate_explicit_cold_start_slug(data_dir, did)
        bver = "0.0.0"
        baseline_bundle = build_empty_baseline_bundle(did, dname, "0.0.0")

    topic_summary = str(session.get("topic_summary") or user_text.strip()[:80])
    scope_boundary = str(session.get("scope_boundary") or "")
    was_awaiting_selection = session.get("status") == "awaiting_selection"

    # Reject 0-paper confirmation from `awaiting_selection` before acquiring the global lock
    if not is_refinement and was_awaiting_selection:
        preview_cands = [
            copy.deepcopy(c) for c in (session.get("candidate_papers") or []) if isinstance(c, dict)
        ]
        if selected_candidate_ids is not None:
            sel_set = {c.strip() for c in selected_candidate_ids if c and c.strip()}
            for c in preview_cands:
                c["selected"] = str(c.get("candidate_id") or "") in sel_set
        has_selected_cand = any(c.get("selected") for c in preview_cands)
        has_readable_mat = any(
            isinstance(m, dict) and m.get("readable") for m in (session.get("materials") or [])
        )
        if not has_selected_cand and not has_readable_mat:
            raise ValueError("请至少勾选 1 篇候选文献或上传可读本地 PDF/XML 全文后再开始建本体。")

    lock_id = f"{sid}-turn-{uuid.uuid4().hex[:6]}"
    now_iso = utc_now_iso()

    lock_meta = {
        "job_id": lock_id,
        "session_id": sid,
        "domain_id": did,
        "domain_name": dname,
        "mode": mode,
        "topic": topic_summary,
        "stage": "refining_freehand" if is_refinement else "initializing",
        "stage_label": SESSION_STAGE_LABELS["refining_freehand" if is_refinement else "initializing"],
        "created_at": now_iso,
        "started_at": now_iso,
    }
    # Enforce global single-instance mutex lock (raises ExtractionLockConflictError -> 409)
    extraction_job_manager.acquire_external_turn_lock(data_dir, lock_meta)

    t0 = time.monotonic()
    progress_logs: list[str] = [
        f"[{now_iso}] 已获取全局单实例建本体互斥锁（{lock_id}），准备{'续接原会话精修' if is_refinement else '启动建本体抽取'}。"
    ]
    dirs = get_extraction_session_dirs(data_dir, sid)
    session_dir = dirs["session_dir"]
    host_vault_dir = dirs["host_vault_dir"]
    audit_dir = dirs["audit_dir"]
    trace_dir = dirs["trace_dir"]

    try:
        user_msg = append_extraction_session_message(
            data_dir,
            sid,
            role="user",
            turn_kind="user",
            content=user_text,
        )
        emit("user_message", {"message": user_msg})
        session = get_extraction_session_record(data_dir, sid)

        candidates = [
            copy.deepcopy(c) for c in (session.get("candidate_papers") or []) if isinstance(c, dict)
        ]
        if selected_candidate_ids is not None:
            sel_set = {c.strip() for c in selected_candidate_ids if c and c.strip()}
            for c in candidates:
                c["selected"] = str(c.get("candidate_id") or "") in sel_set

        next_title = str(session["title"])
        next_is_default = bool(session["is_default_title"])
        if next_is_default:
            next_title = f"{dname}：{topic_summary[:24]}"
            next_is_default = False

        init_stage = "refining_freehand" if is_refinement else "initializing"
        update_extraction_session_record(
            data_dir,
            sid,
            {
                "title": next_title,
                "is_default_title": next_is_default,
                "target_locked": True,
                "domain_id": did,
                "domain_name": dname,
                "baseline_version": bver,
                "status": "extracting",
                "stage": init_stage,
                "stage_label": SESSION_STAGE_LABELS[init_stage],
                "topic_summary": topic_summary,
                "candidate_papers": candidates,
                "last_error": None,
            },
        )
        emit("stage", {"stage": init_stage, "stage_label": SESSION_STAGE_LABELS[init_stage]})

        domain_manifest = read_literature_manifest(data_dir, did)
        materials = _stage_workspace_baseline_and_selected_papers(
            data_dir=data_dir,
            session_dir=session_dir,
            host_vault_dir=host_vault_dir,
            baseline_bundle=baseline_bundle,
            domain_manifest=domain_manifest,
            candidate_papers=candidates,
            existing_materials=list(session.get("materials") or []),
            is_refinement=is_refinement,
            use_stub=use_stub,
            emit=emit,
            progress_logs=progress_logs,
        )
        materials_by_sid = {str(m["source_id"]): m for m in materials if m.get("source_id")}

        def _set_stage(stage_key: str, log_text: str | None = None) -> None:
            label = SESSION_STAGE_LABELS.get(stage_key, stage_key)
            extraction_job_manager.update_external_turn_lock(
                data_dir, lock_id, stage=stage_key, stage_label=label
            )
            if log_text:
                progress_logs.append(f"[{utc_now_iso()}] {log_text}")
            emit("stage", {"stage": stage_key, "stage_label": label, "log": log_text})

        full_topic_prompt = (
            f"{topic_summary}\n范围与排除边界：{scope_boundary}"
            if scope_boundary
            else topic_summary
        )
        if is_refinement:
            full_topic_prompt = f"{full_topic_prompt}\n最新精修要求：{user_text.strip()}"

        final_auto_review: dict[str, Any] | None = None
        assistant_reply_body = ""
        prev_metrics = {**DEFAULT_METRICS, **(session.get("metrics") or {})}
        cumulative_metrics = dict(prev_metrics)
        turn_metrics = dict(DEFAULT_METRICS)

        if use_stub:
            _set_stage(
                "refining_freehand" if is_refinement else "running_freehand",
                "正在执行受控测试桩建本体与逐字原句对齐…",
            )
            if stub_delay_ms > 0:
                time.sleep(stub_delay_ms / 1000.0)

            sid_used, quotes_used = _extract_clean_verbatim_quotes_from_workspace(
                host_vault_dir, count=3
            )
            if sid_used not in materials_by_sid:
                v_m = _load_or_init_vault_manifest(host_vault_dir, did, bver)
                v_ent = v_m.entry_by_source_id_map().get(sid_used)
                materials_by_sid[sid_used] = {
                    "source_id": sid_used,
                    "title": v_ent.title if v_ent else sid_used,
                    "doi": v_ent.doi if v_ent else None,
                    "pmcid": None,
                    "format": "xml",
                    "block_count": 2,
                    "has_pdf": False,
                    "readable": True,
                    "origin": "fetched",
                    "status_label": "测试桩白名单开放全文（XML · 2 段）",
                }

            draft_path = session_dir / "draft.json"
            if is_refinement and draft_path.is_file():
                existing_draft_doc = json.loads(draft_path.read_text(encoding="utf-8"))
                turn_no = int(session.get("message_count") or 2)
                stub_draft, refine_note = _apply_stub_refinement_to_draft(
                    draft_doc=existing_draft_doc,
                    user_instruction=user_text,
                    baseline_bundle=baseline_bundle,
                    source_id=sid_used,
                    quotes=quotes_used,
                    turn_seq=turn_no,
                )
            else:
                stub_draft = _build_stub_draft_payload(
                    baseline_bundle=baseline_bundle,
                    topic=topic_summary,
                    source_id=sid_used,
                    quotes=quotes_used,
                    suffix=sid[-4:],
                )
                refine_note = "已完成初稿概念树、有向关系与原文逐字引句构建。"

            draft_path.write_text(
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
                    f"草稿未通过确定性结构门禁：{eval_res.get('deterministic_gate') or eval_res.get('error')}"
                )
            final_auto_review = eval_res.get("auto_review")
            stub_meta = _append_stub_transcript_turn(
                session_dir,
                user_msg=user_text,
                assistant_msg=refine_note,
            )
            elapsed_s = round(time.monotonic() - t0, 2)
            in_tok = int(stub_meta["input_tokens"])
            cached_tok = int(stub_meta["cached_tokens"])
            hit_pct = round((cached_tok / in_tok) * 100.0, 2) if in_tok > 0 else 0.0
            cumulative_metrics = {
                "turns": int(stub_meta["turn"]),
                "bash_calls": int(stub_meta["bash_calls"]),
                "input_tokens": in_tok,
                "cached_tokens": cached_tok,
                "cache_hit_rate_pct": hit_pct,
                "output_tokens": int(stub_meta["output_tokens"]),
                "elapsed_sec": round(float(prev_metrics.get("elapsed_sec") or 0.0) + elapsed_s, 2),
                "cost_usd": 0.0,
                "model": "stub-deterministic",
            }
            turn_metrics = {
                "turns": 2,
                "bash_calls": 2,
                "input_tokens": 1400,
                "cached_tokens": 1050 if is_refinement else 850,
                "cache_hit_rate_pct": 75.0 if is_refinement else 60.71,
                "output_tokens": 380,
                "elapsed_sec": elapsed_s,
                "cost_usd": 0.0,
                "model": "stub-deterministic",
            }
            assistant_reply_body = refine_note
        else:
            runtime_llm, request_extra = resolve_extraction_llm(data_dir)
            if not runtime_llm.online or not runtime_llm.api_key or not runtime_llm.base_url:
                raise RuntimeError(
                    "当前未配置可用的在线大模型 API 通道（请检查 WORKBENCH_LLM_* 或 ~/.pi/agent/models.json）。"
                )
            max_llm_rounds = 3 if mode == "cold_start" else 2

            def _on_bridge_event(ev_kind: str, payload: dict[str, Any]) -> None:
                if ev_kind == "lit_search":
                    _set_stage(
                        "searching_papers",
                        f"沙箱检索「{str(payload.get('query') or '')[:48]}」：去重召回 {payload.get('deduplicated_count', 0)} 篇。",
                    )
                elif ev_kind == "lit_fetch":
                    res_f = payload.get("result") or {}
                    if res_f.get("ok"):
                        fsid = str(res_f.get("source_id") or "")
                        fmt = str(res_f.get("format") or "xml").lower()
                        if fsid:
                            materials_by_sid[fsid] = {
                                "source_id": fsid,
                                "title": res_f.get("title") or fsid,
                                "doi": res_f.get("doi"),
                                "pmcid": res_f.get("pmcid"),
                                "format": fmt,
                                "block_count": int(res_f.get("block_count") or 0),
                                "has_pdf": fmt == "pdf",
                                "readable": True,
                                "origin": "fetched",
                                "status_label": f"白名单已拉取全文（{fmt.upper()} · {res_f.get('block_count', 0)} 段）",
                            }
                        _set_stage(
                            "fetching_papers",
                            f"已拉取开放全文 `{fsid}`（{fmt.upper()}，{res_f.get('block_count', 0)} 段）。",
                        )
                    else:
                        _set_stage(
                            "fetching_papers",
                            f"全文拉取未命中：{str(res_f.get('error') or '')[:100]}",
                        )
                elif ev_kind == "review_draft":
                    det_ok = bool((payload.get("deterministic_gate") or {}).get("passed"))
                    _set_stage(
                        "structural_gate_and_review",
                        f"第 {payload.get('round')} 轮门禁与 G11 独立复核（新增 {payload.get('added_count', 0)} 项）："
                        f"确定性门禁={'通过' if det_ok else '待修正'}，总评={'通过' if payload.get('overall_approved') else '返修中'}。",
                    )

            ws_manifest_check = _load_or_init_vault_manifest(host_vault_dir, did, bver)
            has_mounted_now = any(
                e.inclusion_status == "included" and e.readable
                for e in ws_manifest_check.entries
            )
            wants_web_search = any(
                kw in user_text.lower()
                for kw in ("搜", "查", "检索", "挑论文", "补充文献", "补充论文", "search", "paper")
            )
            if is_refinement:
                effective_allow_auto_search = wants_web_search
            elif was_awaiting_selection:
                # User explicitly confirmed a curated paper set -> lock out unconfirmed web search unless all fetches failed
                effective_allow_auto_search = not has_mounted_now
            elif has_mounted_now and not wants_web_search:
                # Upload-only direct bypass ("仅上传本地论文并要求直接抽") -> lock to uploaded papers
                effective_allow_auto_search = False
            else:
                effective_allow_auto_search = True

            bridge = ExtractionLoopbackBridge(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                audit_dir=audit_dir,
                baseline_bundle=baseline_bundle,
                topic_prompt=full_topic_prompt,
                runtime_llm=runtime_llm,
                request_extra=request_extra,
                domain_manifest=domain_manifest,
                allow_auto_search=effective_allow_auto_search,
                max_llm_review_rounds=max_llm_rounds,
                on_event=_on_bridge_event,
            )
            port = bridge.start()
            try:
                max_turns = 26 if is_refinement else (56 if mode == "cold_start" else 34)
                agent = _prepare_freehand_extraction_agent(
                    repo_root=repo_root,
                    session_dir=session_dir,
                    trace_dir=trace_dir,
                    data_dir=data_dir,
                    corpus_dir=corpus_dir,
                    bridge_port=port,
                    bridge_token=bridge.token,
                    runtime_llm=runtime_llm,
                    request_extra=request_extra,
                    max_turns=max_turns,
                    extra_deny_paths=[host_vault_dir, audit_dir],
                )
                pre_turn = int(agent.meta.get("turn") or 0)
                pre_bash = int(agent.meta.get("bash_calls") or 0)
                pre_in = int(agent.meta.get("input_tokens") or 0)
                pre_cached = int(agent.meta.get("cached_tokens") or 0)
                pre_out = int(agent.meta.get("output_tokens") or 0)
                pre_cost = float(agent.meta.get("cost_usd") or 0.0)
                model_tag = f"{runtime_llm.provider_id or 'custom'}:{runtime_llm.model}"

                def _on_agent_obs(ev_kind: str, _data: dict[str, Any]) -> None:
                    if ev_kind not in ("model_call", "tool_end"):
                        return
                    in_tok = int(agent.meta.get("input_tokens") or 0)
                    cached_tok = int(agent.meta.get("cached_tokens") or 0)
                    hit_pct = round((cached_tok / in_tok) * 100.0, 2) if in_tok > 0 else 0.0
                    emit(
                        "metrics",
                        {
                            "turns": int(agent.meta.get("turn") or 0),
                            "bash_calls": int(agent.meta.get("bash_calls") or 0),
                            "input_tokens": in_tok,
                            "cached_tokens": cached_tok,
                            "cache_hit_rate_pct": hit_pct,
                            "output_tokens": int(agent.meta.get("output_tokens") or 0),
                            "elapsed_sec": round(time.monotonic() - t0, 2),
                            "cost_usd": round(float(agent.meta.get("cost_usd") or 0.0), 6),
                            "model": model_tag,
                        },
                    )

                agent.observer = _on_agent_obs
                ws_manifest = _load_or_init_vault_manifest(host_vault_dir, did, bver)
                has_papers = len(ws_manifest.entries) > 0

                if is_refinement:
                    prompt_to_send = build_refinement_turn_message(
                        user_instruction=user_text,
                        domain_name=dname,
                        mode=mode,
                    )
                elif mode == "cold_start":
                    prompt_to_send = build_cold_start_first_message(
                        domain_name=dname,
                        baseline_version=bver,
                        topic=topic_summary,
                        scope_boundary=scope_boundary,
                        has_mounted_papers=has_papers,
                        allow_auto_search=effective_allow_auto_search,
                    )
                else:
                    prompt_to_send = build_incremental_first_message(
                        domain_name=dname,
                        baseline_version=bver,
                        topic=topic_summary,
                        scope_boundary=scope_boundary,
                        has_mounted_papers=has_papers,
                        allow_auto_search=effective_allow_auto_search,
                    )

                _set_stage(
                    "refining_freehand" if is_refinement else "running_freehand",
                    f"已{'续接' if is_refinement else '启动'} Seatbelt 沙箱 FreeHand 代理（模型：{model_tag}，本地桥 127.0.0.1:{port}）。",
                )
                fh_status, final_reply = agent.submit(prompt_to_send)

                approved_rounds = [r for r in bridge.review_calls if r.get("overall_approved")]
                if (
                    not approved_rounds
                    and not (session_dir / "draft.json").is_symlink()
                    and (session_dir / "draft.json").is_file()
                ):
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
                        )[:360]
                    raise RuntimeError(
                        f"FreeHand 轮次结束时未产出通过门禁的本体草稿包（状态：{fh_status}）。{last_err_hint}"
                    )

                final_auto_review = approved_rounds[-1].get("auto_review")
                assistant_reply_body = (final_reply or "").strip()

                elapsed_s = round(time.monotonic() - t0, 2)
                tot_in = int(agent.meta.get("input_tokens") or 0)
                tot_cached = int(agent.meta.get("cached_tokens") or 0)
                tot_out = int(agent.meta.get("output_tokens") or 0)
                tot_cost = float(agent.meta.get("cost_usd") or 0.0)
                tot_hit = round((tot_cached / tot_in) * 100.0, 2) if tot_in > 0 else 0.0

                delta_in = max(0, tot_in - pre_in)
                delta_cached = max(0, tot_cached - pre_cached)
                delta_hit = round((delta_cached / delta_in) * 100.0, 2) if delta_in > 0 else 0.0

                cumulative_metrics = {
                    "turns": int(agent.meta.get("turn") or 0),
                    "bash_calls": int(agent.meta.get("bash_calls") or 0),
                    "input_tokens": tot_in,
                    "cached_tokens": tot_cached,
                    "cache_hit_rate_pct": tot_hit,
                    "output_tokens": tot_out,
                    "elapsed_sec": round(float(prev_metrics.get("elapsed_sec") or 0.0) + elapsed_s, 2),
                    "cost_usd": round(tot_cost, 6),
                    "model": model_tag,
                }
                turn_metrics = {
                    "turns": max(0, int(agent.meta.get("turn") or 0) - pre_turn),
                    "bash_calls": max(0, int(agent.meta.get("bash_calls") or 0) - pre_bash),
                    "input_tokens": delta_in,
                    "cached_tokens": delta_cached,
                    "cache_hit_rate_pct": delta_hit,
                    "output_tokens": max(0, tot_out - pre_out),
                    "elapsed_sec": elapsed_s,
                    "cost_usd": round(max(0.0, tot_cost - pre_cost), 6),
                    "model": model_tag,
                }
            finally:
                bridge.stop()

        private_draft = _compile_private_draft_snapshot(
            data_dir=data_dir,
            session_id=sid,
            domain_id=did,
            domain_name=dname,
            mode=mode,
            baseline_bundle=baseline_bundle,
            topic_title=topic_summary,
            host_vault_dir=host_vault_dir,
            actor=actor,
            auto_review=final_auto_review,
        )
        valid_added_codes = {
            str(e["code"])
            for e in (private_draft["patch"].get("entries") or [])
            if isinstance(e, dict) and e.get("op") == "add" and e.get("code")
        }
        reconciled_excluded = sorted(
            c for c in (session.get("excluded_codes") or []) if c in valid_added_codes
        )

        tree_sum = private_draft["tree_summary"]
        gate_passed = bool(private_draft["gate_report"].get("passed"))
        ar_approved = bool((final_auto_review or {}).get("approved"))

        summary_card = {
            "added_count": private_draft["added_count"],
            "entity_count": tree_sum["entity_count"],
            "relation_count": tree_sum["relation_count"],
            "property_count": tree_sum["property_count"],
            "parameter_count": tree_sum["parameter_count"],
            "root_count": tree_sum["root_count"],
            "avg_depth": tree_sum["avg_depth"],
            "gate_passed": gate_passed,
            "auto_review_approved": ar_approved,
        }

        header_line = (
            f"已完成会话私有草稿{'原位精修' if is_refinement else '构建'}并同步至右侧画布（**尚未写入公开「变更与发版」列表**）："
        )
        bullet_lines = (
            f"- **新增词项**：共 **{private_draft['added_count']} 项**（当前图谱共 {tree_sum['entity_count']} 实体类 / {tree_sum['relation_count']} 关系 / {tree_sum['property_count']} 属性 / {tree_sum['parameter_count']} 指标；根树 {tree_sum['root_count']} 棵，均深 {tree_sum['avg_depth']}）\n"
            f"- **校验与独立复核**：G01–G10 结构与逐字引句门禁 **{'通过' if gate_passed else '待处理'}** · G11 独立复核 **{'通过' if ar_approved else '附有建议'}**"
        )
        final_md = (
            f"{assistant_reply_body}\n\n---\n{header_line}\n{bullet_lines}\n\n"
            "你可以继续在对话框口头提出增删改意见（将续接同一工作区原位调整），或核对右侧词项勾选后点击 **「提交为待审草稿」** 送交领域负责人审定。"
            if assistant_reply_body
            else f"{header_line}\n{bullet_lines}\n\n你可以继续在对话框口头提出增删改意见，或点击右侧 **「提交为待审草稿」** 送交审定。"
        )

        turn_kind = "draft_refine" if is_refinement else "draft_build"
        progress_logs.append(
            f"[{utc_now_iso()}] 私有草稿已刷新（新增 {private_draft['added_count']} 项，累计 {cumulative_metrics['turns']} 轮 / {cumulative_metrics['bash_calls']} 次 bash）。"
        )
        assistant_msg = append_extraction_session_message(
            data_dir,
            sid,
            role="assistant",
            turn_kind=turn_kind,
            content=final_md,
            progress_logs=progress_logs,
            metrics=turn_metrics,
            draft_summary=summary_card,
        )
        updated_sess = update_extraction_session_record(
            data_dir,
            sid,
            {
                "status": "draft_ready",
                "stage": "draft_ready",
                "stage_label": SESSION_STAGE_LABELS["draft_ready"],
                "candidate_papers": candidates,
                "materials": list(materials_by_sid.values()),
                "private_draft": private_draft,
                "excluded_codes": reconciled_excluded,
                "metrics": cumulative_metrics,
                "last_error": None,
            },
        )
        emit("stage", {"stage": "draft_ready", "stage_label": SESSION_STAGE_LABELS["draft_ready"]})
        return {
            "user_message": user_msg,
            "turn_kind": turn_kind,
            "assistant_message": assistant_msg,
            "session": updated_sess,
        }
    except Exception as exc:
        err_str = f"{type(exc).__name__}: {exc}"
        fallback_status = "draft_ready" if session.get("has_private_draft") else "failed"
        update_extraction_session_record(
            data_dir,
            sid,
            {
                "status": fallback_status,
                "stage": "failed",
                "stage_label": SESSION_STAGE_LABELS["failed"],
                "last_error": err_str,
            },
        )
        append_extraction_session_message(
            data_dir,
            sid,
            role="assistant",
            turn_kind="system_notice",
            content=f"本轮建本体执行未完成：{exc}\n\n你可以调整说明后继续发送消息重试。",
            progress_logs=[*progress_logs, f"[{utc_now_iso()}] 失败：{err_str}"],
        )
        raise
    finally:
        extraction_job_manager.release_external_turn_lock(lock_id)
