"""Unified single-loop FreeHand session turn runner with SHA-256 file-hash state synchronization."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from typing import Any
import uuid

from workbench.actor import ActorContext
from workbench.extraction.builder_commands import (
    BuilderSlashCommand,
    build_builder_workspace_context,
    build_legacy_session_upgrade_note,
    compute_draft_state_sha256,
    expand_builder_command,
    file_sha256_no_symlink,
    load_workspace_candidates,
    normalize_candidate_item,
    parse_builder_slash_command,
    sync_candidates_to_workspace,
)
from workbench.extraction.job_manager import (
    ExtractionMode,
    _prepare_freehand_extraction_agent,
    extraction_job_manager,
    resolve_extraction_llm,
)
from workbench.extraction.offline_builder_provider import ScriptedOfflineBuilderProvider
from workbench.extraction.path_safety import (
    read_parsed_paper_markdown_bytes,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.extraction.review_bridge import (
    ExtractionLoopbackBridge,
    evaluate_and_review_draft,
)
from workbench.extraction.session_refinement_helpers import (
    _compile_private_draft_snapshot,
    _stage_workspace_environment,
    finalize_cancelled_session_turn,
)
from workbench.extraction.session_store import (
    DEFAULT_METRICS,
    append_extraction_session_message,
    get_extraction_session_dirs,
    get_extraction_session_record,
    update_extraction_session_record,
)
from workbench.extraction.session_target_and_vault import (
    SESSION_STAGE_LABELS,
    EventCallback,
    TurnAction,
    _infer_cold_start_domain_heuristic,
    _load_or_init_vault_manifest,
    _resolve_incremental_target,
    _validate_explicit_cold_start_slug,
)
from workbench.extraction.literature_service import validate_domain_slug
from workbench.governance.store import read_literature_manifest, utc_now_iso
from workbench.meta_schema.verbatim_matcher import parse_structured_markdown
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.llm_config import RuntimeLlmConfig


def _sync_materials_from_vault_manifest(
    host_vault_dir: Path,
    domain_id: str,
    baseline_version: str,
    materials_by_sid: dict[str, dict[str, Any]],
) -> None:
    """Ensure any paper registered in `host_vault_dir/literature-manifest.json` appears in `materials_by_sid`."""
    v_manifest = _load_or_init_vault_manifest(host_vault_dir, domain_id, baseline_version)
    for ent in v_manifest.entries:
        if ent.inclusion_status != "included" or ent.source_id in materials_by_sid:
            continue
        fmt = "pdf" if (ent.pdf_rel_path or ent.corpus_rel_path or "").lower().endswith(".pdf") else "xml"
        blk_count = 0
        md_raw = read_parsed_paper_markdown_bytes(
            host_vault_dir, ent.source_id, ent.parsed_rel_path
        )
        if md_raw is not None:
            try:
                doc = parse_structured_markdown(
                    md_raw.decode("utf-8"),
                    source_id=ent.source_id,
                )
                blk_count = len(doc.blocks)
            except Exception:  # noqa: BLE001
                pass
        materials_by_sid[ent.source_id] = {
            "source_id": ent.source_id,
            "title": ent.title or ent.source_id,
            "doi": ent.doi,
            "pmcid": None,
            "format": fmt,
            "block_count": blk_count,
            "has_pdf": fmt == "pdf",
            "readable": ent.readable,
            "origin": "uploaded" if ent.source_id.startswith("UP_") else "fetched",
            "status_label": ent.reading_status or f"已挂载全文（{fmt.upper()} · {blk_count} 段）",
        }


def _run_single_freehand_session_turn(
    *,
    data_dir: Path,
    corpus_dir: Path,
    repo_root: Path,
    actor: ActorContext,
    session: dict[str, Any],
    user_text: str,
    action: TurnAction,
    selected_candidate_ids: list[str] | None,
    direct_bypass: bool,
    use_stub: bool,
    stub_delay_ms: int,
    emit: EventCallback,
    provider_override: Any | None = None,
) -> dict[str, Any]:
    """Run every conversational turn on the SAME persistent FreeHand Agent and sync state strictly by file SHA-256."""
    sid = str(session["session_id"])
    mode: ExtractionMode = str(session["mode"])  # type: ignore[assignment]
    did = str(session["domain_id"] or "").strip()
    dname = str(session["domain_name"] or "").strip()
    bver = str(session["baseline_version"] or "").strip()

    slash_cmd, slash_arg = parse_builder_slash_command(user_text)
    effective_cmd: BuilderSlashCommand | None = slash_cmd
    effective_arg = slash_arg
    if effective_cmd is None:
        if action == "search_only":
            effective_cmd, effective_arg = "search", user_text
        elif action == "start_extraction" or direct_bypass or selected_candidate_ids is not None:
            effective_cmd, effective_arg = "build", user_text
        elif action == "refine":
            effective_cmd, effective_arg = "refine", user_text

    infer_seed_text = slash_arg if slash_cmd else user_text
    if mode == "incremental":
        did, dname, bver, baseline_bundle = _resolve_incremental_target(data_dir, did, bver)
    else:
        if not did or not dname:
            inferred_did, inferred_dname = _infer_cold_start_domain_heuristic(
                data_dir, infer_seed_text or user_text, dname
            )
            did = did or inferred_did
            dname = dname or inferred_dname
        elif session.get("target_locked"):
            did = validate_domain_slug(did)
        else:
            did = _validate_explicit_cold_start_slug(data_dir, did)
        bver = "0.0.0"
        baseline_bundle = build_empty_baseline_bundle(did, dname, "0.0.0")

    topic_summary = str(session.get("topic_summary") or (infer_seed_text or user_text).strip()[:80])
    was_awaiting_selection = session.get("status") == "awaiting_selection"
    prev_stable_status = str(session.get("status") or "idle")
    prev_stable_stage = str(session.get("stage") or "idle")
    prev_stable_stage_label = str(
        session.get("stage_label") or SESSION_STAGE_LABELS.get(prev_stable_stage, prev_stable_stage)
    )

    # Reject 0-paper confirmation when explicitly triggering `/build` from `awaiting_selection`
    if effective_cmd == "build" and was_awaiting_selection:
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
        "stage": "running_freehand",
        "stage_label": SESSION_STAGE_LABELS["running_freehand"],
        "created_at": now_iso,
        "started_at": now_iso,
    }
    extraction_job_manager.acquire_external_turn_lock(data_dir, lock_meta)

    t0 = time.monotonic()
    progress_logs: list[str] = [
        f"[{now_iso}] 已获取会话级建本体锁（{lock_id}），进入 FreeHand 会话循环。"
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
            normalize_candidate_item(copy.deepcopy(c))
            for c in (session.get("candidate_papers") or [])
            if isinstance(c, dict)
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
                "stage": "running_freehand",
                "stage_label": SESSION_STAGE_LABELS["running_freehand"],
                "topic_summary": topic_summary,
                "candidate_papers": candidates,
                "last_error": None,
            },
        )
        emit(
            "stage",
            {"stage": "running_freehand", "stage_label": SESSION_STAGE_LABELS["running_freehand"]},
        )

        domain_manifest = read_literature_manifest(data_dir, did)
        materials = _stage_workspace_environment(
            data_dir=data_dir,
            session_dir=session_dir,
            host_vault_dir=host_vault_dir,
            baseline_bundle=baseline_bundle,
            domain_manifest=domain_manifest,
            candidate_papers=candidates,
            existing_materials=list(session.get("materials") or []),
        )
        materials_by_sid = {str(m["source_id"]): m for m in materials if m.get("source_id")}
        sync_candidates_to_workspace(session_dir, candidates)

        # Record pre-turn SHA-256 hashes & last-synced draft state AFTER syncing user's UI checkbox state
        pre_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
        pre_draft_state_sha = compute_draft_state_sha256(session_dir)
        pre_candidates_sha = file_sha256_no_symlink(session_dir, "candidates.json")
        synced_sha_rel = ".state/synced_draft.sha256"
        try:
            synced_draft_sha: str | None = (
                safe_read_bytes_no_symlink(session_dir, synced_sha_rel).decode("utf-8").strip() or None
            )
        except FileNotFoundError:
            synced_draft_sha = (
                pre_draft_state_sha if session.get("has_private_draft") else None
            )
            if synced_draft_sha is not None:
                safe_write_bytes_no_symlink(
                    session_dir, synced_sha_rel, f"{synced_draft_sha}\n".encode("utf-8")
                )

        def _set_stage(stage_key: str, log_text: str | None = None) -> None:
            label = SESSION_STAGE_LABELS.get(stage_key, stage_key)
            extraction_job_manager.update_external_turn_lock(
                data_dir, lock_id, stage=stage_key, stage_label=label
            )
            if log_text:
                progress_logs.append(f"[{utc_now_iso()}] {log_text}")
            emit("stage", {"stage": stage_key, "stage_label": label, "log": log_text})

        if stub_delay_ms > 0 and use_stub:
            time.sleep(stub_delay_ms / 1000.0)

        if use_stub and provider_override is None:
            runtime_llm = RuntimeLlmConfig(
                online=False,
                mode="offline",
                source="stub",
                provider_id="stub",
                model="stub-deterministic",
            )
            request_extra: dict[str, Any] = {}
            has_uploaded = any(
                m.get("origin") == "uploaded" and m.get("readable")
                for m in materials_by_sid.values()
            )
            effective_provider: Any | None = ScriptedOfflineBuilderProvider(
                session_dir=session_dir,
                host_vault_dir=host_vault_dir,
                session_id=sid,
                mode=mode,
                domain_name=dname,
                baseline_bundle=baseline_bundle,
                user_text=user_text,
                slash_cmd=effective_cmd,
                has_uploaded_materials=has_uploaded,
                was_awaiting_selection=was_awaiting_selection,
            )
            model_tag = "stub-deterministic"
        elif provider_override is not None:
            runtime_llm = RuntimeLlmConfig(
                online=False,
                mode="custom",
                source="test",
                provider_id="test",
                model="scripted-test",
            )
            request_extra = {}
            effective_provider = provider_override
            model_tag = "test:scripted-test"
        else:
            runtime_llm, request_extra = resolve_extraction_llm(data_dir)
            if not runtime_llm.online or not runtime_llm.api_key or not runtime_llm.base_url:
                raise RuntimeError(
                    "当前未配置可用的在线大模型 API 通道（请检查 WORKBENCH_LLM_* 或 ~/.pi/agent/models.json）。"
                )
            effective_provider = None
            model_tag = f"{runtime_llm.provider_id or 'custom'}:{runtime_llm.model}"

        def _on_bridge_event(ev_kind: str, payload: dict[str, Any]) -> None:
            if ev_kind == "lit_search":
                _set_stage(
                    "searching_papers",
                    f"四源学术检索「{str(payload.get('query') or '')[:48]}」：去重召回 {payload.get('deduplicated_count', 0)} 篇。",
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
            elif ev_kind == "validate_draft":
                det_ok = bool((payload.get("deterministic_gate") or {}).get("passed"))
                _set_stage(
                    "validating_draft",
                    f"快速确定性门禁校验（新增 {payload.get('added_count', 0)} 项）：{'通过' if det_ok else '待修正'}。",
                )

        bridge = ExtractionLoopbackBridge(
            workspace_dir=session_dir,
            vault_dir=host_vault_dir,
            audit_dir=audit_dir,
            baseline_bundle=baseline_bundle,
            topic_prompt=topic_summary,
            runtime_llm=runtime_llm,
            request_extra=request_extra,
            domain_manifest=domain_manifest,
            allow_auto_search=True,
            stub_mode=use_stub,
            on_event=_on_bridge_event,
        )
        port = bridge.start()
        try:
            agent = _prepare_freehand_extraction_agent(
                repo_root=repo_root,
                session_dir=session_dir,
                trace_dir=trace_dir,
                data_dir=data_dir,
                baseline_bundle=baseline_bundle,
                allowed_scopes=[{"domain_id": did, "version": bver}],
                corpus_dir=corpus_dir,
                bridge_port=port,
                bridge_token=bridge.token,
                runtime_llm=runtime_llm,
                request_extra=request_extra,
                max_turns=60,
                extra_deny_paths=[host_vault_dir, audit_dir],
                provider_override=effective_provider,
            )
            extraction_job_manager.register_session_turn_handles(
                data_dir, sid, lock_id, agent=agent, bridge=bridge
            )
            pre_turn = int(agent.meta.get("turn") or 0)
            pre_bash = int(agent.meta.get("bash_calls") or 0)
            pre_in = int(agent.meta.get("input_tokens") or 0)
            pre_cached = int(agent.meta.get("cached_tokens") or 0)
            pre_out = int(agent.meta.get("output_tokens") or 0)
            pre_cost = float(agent.meta.get("cost_usd") or 0.0)
            agent.cfg["max_cost_usd"] = None
            prev_metrics = {**DEFAULT_METRICS, **(session.get("metrics") or {})}
            base_elapsed = float(prev_metrics.get("elapsed_sec") or 0.0)

            def _emit_live_metrics() -> None:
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
                        "elapsed_sec": round(base_elapsed + (time.monotonic() - t0), 2),
                        "cost_usd": round(float(agent.meta.get("cost_usd") or 0.0), 6),
                        "model": model_tag,
                    },
                )

            def _on_agent_obs(ev_kind: str, data: dict[str, Any]) -> None:
                if ev_kind == "tool_start":
                    tool_name = str(data.get("name") or "bash")
                    args = data.get("args") if isinstance(data.get("args"), dict) else {}
                    desc = str(args.get("description") or "").strip()
                    cmd_lines = str(args.get("command") or "").strip().splitlines()
                    cmd_str = cmd_lines[0][:110] if cmd_lines else ""
                    step_msg = f"{tool_name}: {desc or cmd_str or '执行查询'}"
                    progress_logs.append(f"[{utc_now_iso()}] {step_msg}")
                    emit("log", {"log": step_msg, "command": cmd_str, "description": desc})
                elif ev_kind in ("model_call", "tool_end"):
                    _emit_live_metrics()

            agent.observer = _on_agent_obs

            turn_body = (
                expand_builder_command(effective_cmd, effective_arg)
                if effective_cmd is not None
                else user_text
            )
            harness_marker_rel = ".state/harness_v2"
            has_harness_marker = file_sha256_no_symlink(session_dir, harness_marker_rel) is not None
            if len(agent.items) == 0:
                ctx_block = build_builder_workspace_context(
                    mode=mode,
                    domain_id=did,
                    domain_name=dname,
                    baseline_version=bver,
                )
                prompt_to_send = f"{ctx_block}\n\n{turn_body}"
                safe_write_bytes_no_symlink(session_dir, harness_marker_rel, b"v2\n")
            elif not has_harness_marker:
                upgrade_note = build_legacy_session_upgrade_note()
                prompt_to_send = f"{upgrade_note}\n\n{turn_body}"
                safe_write_bytes_no_symlink(session_dir, harness_marker_rel, b"v2\n")
            else:
                prompt_to_send = turn_body

            try:
                fh_status, final_reply = agent.submit(prompt_to_send)
            except fh_agent.Cancelled:
                fh_status, final_reply = "cancelled", ""
            if fh_status == "cancelled":
                return finalize_cancelled_session_turn(
                    data_dir=data_dir,
                    sid=sid,
                    session=session,
                    user_msg=user_msg,
                    prev_stable_status=prev_stable_status,
                    prev_stable_stage=prev_stable_stage,
                    prev_stable_stage_label=prev_stable_stage_label,
                    progress_logs=progress_logs,
                )
            if fh_status in ("error", "context_full", "stopped_usage_limit"):
                raise RuntimeError(f"FreeHand 执行中断（{fh_status}）：{final_reply}")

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

        assistant_reply_body = (
            (final_reply or "").strip() if fh_status in ("replied", "done") else ""
        )
        _sync_materials_from_vault_manifest(host_vault_dir, did, bver, materials_by_sid)

        # Pure SHA-256 file-hash state synchronization (tracking last-synced draft state for failed-gate recovery)
        post_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
        post_draft_state_sha = compute_draft_state_sha256(session_dir)
        post_candidates_sha = file_sha256_no_symlink(session_dir, "candidates.json")
        draft_changed = (
            post_draft_sha is not None
            and post_draft_state_sha is not None
            and post_draft_state_sha != synced_draft_sha
        )
        candidates_changed = (
            post_candidates_sha is not None and post_candidates_sha != pre_candidates_sha
        )
        if fh_status not in ("replied", "done") and not draft_changed and not candidates_changed:
            raise RuntimeError(
                f"FreeHand 轮次预算已达上限且未产生有效落盘产物（{fh_status}: {final_reply}）。"
            )
        latest_candidates = load_workspace_candidates(session_dir, candidates)

        # Branch 1: `draft.json` SHA-256 changed -> fast deterministic G01–G10 + compute_patch (skip slow G11!)
        if draft_changed:
            _set_stage(
                "validating_draft",
                "检测到 draft.json 更新，正在执行毫秒级确定性门禁与图谱快照同步（跳过慢速 G11）…",
            )
            offline_gate_llm = RuntimeLlmConfig(online=False, mode="offline", source="fast_gate")
            eval_res = evaluate_and_review_draft(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                domain_manifest=domain_manifest,
                draft_rel_path="draft.json",
                baseline_bundle=baseline_bundle,
                topic_prompt=topic_summary,
                runtime_llm=offline_gate_llm,
                run_llm_review=False,
                allow_auto_downgrade=True,
                include_offline_auto_review=False,
            )
            if not eval_res.get("overall_approved"):
                err_hint = json.dumps(
                    eval_res.get("deterministic_gate") or eval_res.get("error") or {},
                    ensure_ascii=False,
                )[:400]
                raise RuntimeError(f"草稿未通过确定性结构门禁：{err_hint}")

            synced_now = compute_draft_state_sha256(session_dir)
            if synced_now is not None:
                safe_write_bytes_no_symlink(
                    session_dir, synced_sha_rel, f"{synced_now}\n".encode("utf-8")
                )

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
                auto_review=None,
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
            turn_kind = (
                "draft_build"
                if (synced_draft_sha is None and not session.get("has_private_draft"))
                else "draft_refine"
            )

            summary_card = {
                "added_count": private_draft["added_count"],
                "entity_count": tree_sum["entity_count"],
                "relation_count": tree_sum["relation_count"],
                "property_count": tree_sum["property_count"],
                "parameter_count": tree_sum["parameter_count"],
                "root_count": tree_sum["root_count"],
                "avg_depth": tree_sum["avg_depth"],
                "gate_passed": gate_passed,
                "auto_review_approved": None,
            }
            header_line = (
                f"已完成会话私有草稿{'构建' if turn_kind == 'draft_build' else '原位精修'}并同步至右侧画布（**尚未写入公开「变更与发版」列表**）："
            )
            bullet_lines = (
                f"- **新增词项**：共 **{private_draft['added_count']} 项**（当前图谱共 {tree_sum['entity_count']} 实体类 / {tree_sum['relation_count']} 关系 / {tree_sum['property_count']} 属性 / {tree_sum['parameter_count']} 指标；根树 {tree_sum['root_count']} 棵，均深 {tree_sum['avg_depth']}）\n"
                f"- **快速确定性门禁**：G01–G10 结构与逐字引句核验 **{'通过' if gate_passed else '待处理'}**（慢速 G11 独立语义复核将在点击「提交为待审草稿」时执行）"
            )
            final_md = (
                f"{assistant_reply_body}\n\n---\n{header_line}\n{bullet_lines}"
                if assistant_reply_body
                else f"{header_line}\n{bullet_lines}"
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
                    "candidate_papers": latest_candidates,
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

        # Branch 2: `candidates.json` SHA-256 changed -> render paper selection card (preserve existing private_draft if any!)
        if candidates_changed:
            has_existing_draft = bool(session.get("has_private_draft"))
            next_status = "draft_ready" if has_existing_draft else "awaiting_selection"
            next_stage = "draft_ready" if has_existing_draft else "awaiting_selection"
            selected_cnt = sum(1 for c in latest_candidates if c.get("selected"))
            reply_md = (
                assistant_reply_body
                or f"已更新候选文献列表（共 {len(latest_candidates)} 篇，当前勾选 {selected_cnt} 篇），请核对勾选后确认建本体。"
            )
            assistant_msg = append_extraction_session_message(
                data_dir,
                sid,
                role="assistant",
                turn_kind="paper_selection",
                content=reply_md,
                candidate_papers=latest_candidates,
                progress_logs=progress_logs,
                metrics=turn_metrics,
            )
            updated_sess = update_extraction_session_record(
                data_dir,
                sid,
                {
                    "status": next_status,
                    "stage": next_stage,
                    "stage_label": SESSION_STAGE_LABELS[next_stage],
                    "candidate_papers": latest_candidates,
                    "materials": list(materials_by_sid.values()),
                    "metrics": cumulative_metrics,
                    "last_error": None,
                },
            )
            emit("stage", {"stage": next_stage, "stage_label": SESSION_STAGE_LABELS[next_stage]})
            return {
                "user_message": user_msg,
                "turn_kind": "paper_selection",
                "assistant_message": assistant_msg,
                "session": updated_sess,
            }

        # Branch 3: Neither `draft.json` nor `candidates.json` changed (read-only Q&A or proposed edit awaiting confirmation)
        restored_status = (
            prev_stable_status
            if prev_stable_status not in ("searching", "extracting")
            else ("draft_ready" if session.get("has_private_draft") else "idle")
        )
        restored_stage = (
            prev_stable_stage
            if prev_stable_stage not in ("running_freehand", "refining_freehand", "initializing")
            else restored_status
        )
        restored_label = SESSION_STAGE_LABELS.get(restored_stage, prev_stable_stage_label)
        assistant_msg = append_extraction_session_message(
            data_dir,
            sid,
            role="assistant",
            turn_kind="discussion",
            content=assistant_reply_body or "已完成核查与回复（未修改当前草稿）。",
            progress_logs=progress_logs,
            metrics=turn_metrics,
        )
        updated_sess = update_extraction_session_record(
            data_dir,
            sid,
            {
                "status": restored_status,
                "stage": restored_stage,
                "stage_label": restored_label,
                "materials": list(materials_by_sid.values()),
                "metrics": cumulative_metrics,
                "last_error": None,
            },
        )
        emit("stage", {"stage": restored_stage, "stage_label": restored_label})
        return {
            "user_message": user_msg,
            "turn_kind": "discussion",
            "assistant_message": assistant_msg,
            "session": updated_sess,
        }
    except Exception as exc:
        err_str = f"{type(exc).__name__}: {exc}"
        fallback_status = (
            "draft_ready"
            if session.get("has_private_draft")
            else (
                "awaiting_selection"
                if prev_stable_status == "awaiting_selection"
                else "failed"
            )
        )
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
