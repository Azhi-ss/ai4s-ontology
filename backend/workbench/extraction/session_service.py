"""Multi-turn conversational ontology-building session service (single FreeHand loop, file-hash state sync, fast/slow gate split)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.extraction.job_manager import _truthy_env, resolve_extraction_llm
from workbench.extraction.literature_service import archive_cited_workspace_papers, validate_domain_slug
from workbench.extraction.module_boundary import (
    check_g12_module_boundary,
    inject_target_module_into_ontology_json,
)
from workbench.extraction.tbox_fusion_guard import check_g13_tbox_fusion_stability
from workbench.extraction.review_bridge import run_g11_review_for_pruned_draft
from workbench.extraction.session_extraction_turn import _run_single_freehand_session_turn
from workbench.extraction.session_refinement_helpers import _load_combined_session_corpus
from workbench.extraction.session_store import (
    append_extraction_session_message,
    get_extraction_session_dirs,
    get_extraction_session_record,
    update_extraction_session_record,
    validate_extraction_session_id,
)
from workbench.extraction.session_target_and_vault import (
    SESSION_STAGE_LABELS,
    EventCallback,
    ExtractionSessionStateError,
    ExtractionTargetLockedError,
    TurnAction,
    _resolve_incremental_target,
    compute_ontology_tree_summary,
    create_ontology_build_session,
    delete_ontology_build_session,
    patch_ontology_build_session,
    upload_session_literature,
)
from workbench.governance.release_service import (
    GateBlockedError,
    _prune_excluded_codes_from_draft,
    collect_historical_codes,
    submit_or_update_draft,
)
from workbench.governance.store import utc_now_iso
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.models import GateReport
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import (
    build_draft_from_studio_directory,
    build_empty_baseline_bundle,
    ensure_cold_start_domain_baseline,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig

__all__ = [
    "EventCallback",
    "ExtractionSessionStateError",
    "ExtractionTargetLockedError",
    "TurnAction",
    "compute_ontology_tree_summary",
    "create_ontology_build_session",
    "delete_ontology_build_session",
    "patch_ontology_build_session",
    "process_session_message",
    "submit_session_draft",
    "upload_session_literature",
]


def process_session_message(
    *,
    data_dir: Path,
    corpus_dir: Path,
    repo_root: Path,
    actor: ActorContext,
    session_id: str,
    content: str,
    action: TurnAction = "auto",
    selected_candidate_ids: list[str] | None = None,
    model_id: str | None = None,
    direct_bypass: bool = False,
    stub_mode: bool = False,
    stub_delay_ms: int | None = None,
    on_event: EventCallback | None = None,
    provider_override: Any | None = None,
    turn_id: str | None = None,
    deadline_monotonic: float | None = None,
) -> dict[str, Any]:
    """Process one conversational turn on the session's persistent FreeHand Agent."""
    sid = validate_extraction_session_id(session_id)
    clean_text = (content or "").strip()
    if not clean_text and action == "start_extraction":
        clean_text = "确认选文并开始建本体"
    if not clean_text:
        raise ValueError("发送的消息内容不能为空。")

    session = get_extraction_session_record(data_dir, sid)
    if session.get("status") in ("searching", "extracting"):
        raise ExtractionSessionStateError("当前会话正在处理上一轮请求，请等待本轮完成后再发送。")

    use_stub = bool(stub_mode or _truthy_env("ONTOLOGY_LLM_OFFLINE"))
    effective_delay_ms = int(stub_delay_ms) if stub_delay_ms is not None else 0

    def _emit(ev: str, payload: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(ev, payload)

    out = _run_single_freehand_session_turn(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=repo_root,
        actor=actor,
        session=session,
        user_text=clean_text,
        action=action,
        selected_candidate_ids=selected_candidate_ids,
        model_id=model_id,
        direct_bypass=direct_bypass,
        use_stub=use_stub,
        stub_delay_ms=effective_delay_ms,
        emit=_emit,
        provider_override=provider_override,
        turn_id=turn_id,
        deadline_monotonic=deadline_monotonic,
    )
    _emit("done", out)
    return out


def submit_session_draft(
    *,
    data_dir: Path,
    corpus_dir: Path,
    actor: ActorContext,
    session_id: str,
    excluded_codes: list[str] | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    stub_mode: bool = False,
) -> dict[str, Any]:
    """Validate G01–G10, run deferred G11 `ontology-auto-review-v1`, archive cited papers, and publish `draft_for_audit`."""
    sid = validate_extraction_session_id(session_id)
    session = get_extraction_session_record(data_dir, sid)
    private_draft = session.get("private_draft")
    if not isinstance(private_draft, dict) or not private_draft.get("draft"):
        raise ExtractionSessionStateError("当前会话尚未生成可提交的本体草稿，请先完成建本体抽取。")

    dirs = get_extraction_session_dirs(data_dir, sid)
    host_vault_dir = dirs["host_vault_dir"]
    studio_dir = host_vault_dir / "approved_studio_bundle"
    if not (studio_dir / "ontology.json").is_file():
        raise ExtractionSessionStateError("未找到会话私有 Studio 草稿包文件，请重新执行一轮校验生成。")

    mode = str(session["mode"])
    did = validate_domain_slug(str(session["domain_id"]))
    dname = str(session["domain_name"] or did)
    bver = str(session["baseline_version"] or ("0.0.0" if mode == "cold_start" else ""))
    target_module_id = str(session.get("target_module_id") or "").strip()
    target_module_ids: list[str] = list(
        session.get("target_module_ids") or ([] if not target_module_id else [target_module_id])
    )
    if target_module_ids or target_module_id:
        inject_target_module_into_ontology_json(
            studio_dir / "ontology.json",
            target_module_id,
            target_module_ids=target_module_ids,
        )

    if mode == "incremental":
        did, dname, bver, baseline_bundle = _resolve_incremental_target(data_dir, did, bver)
        historical_codes = collect_historical_codes(data_dir, did)
    else:
        bver = "0.0.0"
        baseline_bundle = build_empty_baseline_bundle(did, dname, "0.0.0")
        historical_codes = {}

    excl_list = sorted(
        {
            c.strip()
            for c in (
                excluded_codes
                if excluded_codes is not None
                else (session.get("excluded_codes") or [])
            )
            if isinstance(c, str) and c.strip()
        }
    )
    excl_set = set(excl_list)

    combined_manifest, combined_docs = _load_combined_session_corpus(
        data_dir, did, host_vault_dir, bver
    )
    effective_title = (
        (title or "").strip()
        or str(session.get("topic_summary") or "").strip()[:90]
        or str(session.get("title") or "").strip()[:90]
        or f"{dname} 建本体草稿"
    )
    effective_label = (draft_label or "").strip() or ("V0.1" if mode == "cold_start" else "V0.2")
    draft_id = str(session.get("submitted_draft_id") or f"draft-{sid}")

    candidate_draft, raw_kg_payload = build_draft_from_studio_directory(
        studio_dir,
        domain_id=did,
        baseline=baseline_bundle,
        actor=actor,
        import_mode="subgraph_upsert",
        draft_id=draft_id,
        title=effective_title,
        draft_label=effective_label,
        manifest=combined_manifest,
        parsed_docs=combined_docs,
        generation_mode="online_extraction",
        auto_review=private_draft.get("auto_review"),
        source_session_id=sid,
    )

    pruned_draft = (
        _prune_excluded_codes_from_draft(candidate_draft, baseline_bundle, excl_list)
        if excl_set
        else candidate_draft
    )
    g12_errors: list[str] = []
    if target_module_ids or target_module_id:
        g12_errors, _g12_warnings = check_g12_module_boundary(
            pruned_draft.upserts, target_module_id, target_module_ids=target_module_ids
        )
    g13_errors: list[str] = []
    if mode == "incremental":
        g13_errors, _g13_warnings = check_g13_tbox_fusion_stability(
            baseline_bundle=baseline_bundle,
            additions=pruned_draft.upserts,
            deprecate_codes=list(pruned_draft.deprecate or []),
            explicit_deletes=list(pruned_draft.explicit_deletes or []),
            target_module_ids=target_module_ids,
            target_module_id=target_module_id,
        )
    fusion_gate_errors = [*g13_errors, *g12_errors]
    if fusion_gate_errors:
        pre_patch_err, pre_merged_err = compute_patch(baseline_bundle, pruned_draft)
        pre_gate_err = evaluate_structural_gate(
            baseline_bundle,
            pre_patch_err,
            pre_merged_err,
            historical_codes=historical_codes,
            allow_auto_downgrade=False,
            package_codes=pruned_draft.declared_upserted_codes(),
            literature_manifest=combined_manifest,
            parsed_docs=combined_docs,
        )
        raise GateBlockedError(
            pre_gate_err,
            f"提交前模块融合与边界校验未通过：{'；'.join(fusion_gate_errors[:2])}",
            excluded_codes=sorted(excl_set),
            affected_codes=[],
            dependencies=[],
        )

    # 1. Pre-submit G01–G10 structural gate check (blocks dangling `excluded_codes` with HTTP 422 before G11/write!)
    pre_patch, pre_merged = compute_patch(baseline_bundle, pruned_draft)
    pre_gate: GateReport = evaluate_structural_gate(
        baseline_bundle,
        pre_patch,
        pre_merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=False,
        raw_kg_payload=None if excl_set else raw_kg_payload,
        package_codes=pruned_draft.declared_upserted_codes(),
        modeling_notes=pruned_draft.modeling_notes,
        literature_manifest=combined_manifest,
        parsed_docs=combined_docs,
    )
    if not pre_gate.passed:
        dependencies: list[dict[str, Any]] = []
        affected_codes_set: set[str] = set()
        for err in pre_gate.errors:
            if err.code:
                affected_codes_set.add(err.code)
            missing_ref = err.details.get("missing_ref")
            if err.code and (missing_ref in excl_set or err.rule_id in ("G04", "G06")):
                dependencies.append(
                    {
                        "code": err.code,
                        "rule_id": err.rule_id,
                        "field": err.details.get("field"),
                        "depends_on": missing_ref,
                        "message": err.message,
                    }
                )
        affected_sorted = sorted(affected_codes_set)
        if excl_set and affected_sorted:
            msg = (
                f"取消勾选词项 [{', '.join(sorted(excl_set))}] 会导致仍被勾选的关联词项 "
                f"[{', '.join(affected_sorted)}] 出现悬空依赖或门禁违规，已拦截提交。"
                "请一并取消勾选受影响的子级/关联词项，或恢复勾选被依赖的父级/端点词项。"
            )
        else:
            first_err = pre_gate.errors[0].message if pre_gate.errors else "结构门禁校验未通过"
            msg = f"提交前结构门禁校验未通过：{first_err}"
        raise GateBlockedError(
            pre_gate,
            msg,
            excluded_codes=sorted(excl_set),
            affected_codes=affected_sorted,
            dependencies=dependencies,
        )

    # 2. Run deferred G11 `ontology-auto-review-v1` semantic review for the kept terms
    use_stub = bool(stub_mode or _truthy_env("ONTOLOGY_LLM_OFFLINE"))
    if use_stub:
        runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="stub")
        request_extra: dict[str, Any] = {}
    else:
        runtime_llm, request_extra = resolve_extraction_llm(data_dir)

    g11_review = run_g11_review_for_pruned_draft(
        pruned_draft=pruned_draft,
        baseline_bundle=baseline_bundle,
        topic_prompt=effective_title,
        combined_manifest=combined_manifest,
        combined_docs=combined_docs,
        runtime_llm=runtime_llm,
        request_extra=request_extra,
    )
    updated_notes = copy.deepcopy(pruned_draft.modeling_notes) if isinstance(pruned_draft.modeling_notes, dict) else {}
    if updated_notes:
        updated_notes["auto_review"] = g11_review
        if g11_review.get("issues"):
            existing_oq = list(updated_notes.get("open_questions") or [])
            for iss in g11_review["issues"]:
                note_line = f"G11 独立复核建议：{iss}"
                if note_line not in existing_oq:
                    existing_oq.append(note_line)
            updated_notes["open_questions"] = existing_oq
    pruned_draft = pruned_draft.model_copy(
        update={
            "auto_review": g11_review,
            "modeling_notes": updated_notes or pruned_draft.modeling_notes,
        }
    )

    # 3. Stage cold-start 0.0.0 baseline if cold_start
    if mode == "cold_start":
        ensure_cold_start_domain_baseline(
            data_dir=data_dir,
            domain_id=did,
            domain_name=dname,
            actor=actor,
            baseline_version="0.0.0",
        )

    # 4. Archive ONLY cited papers of kept terms into shared corpus & domain manifest
    cited_sids: set[str] = set()
    for items in pruned_draft.upserts.values():
        if isinstance(items, list):
            for raw_item in items:
                if isinstance(raw_item, dict):
                    for ev in raw_item.get("evidence") or []:
                        if isinstance(ev, dict):
                            s_val = str(ev.get("source_id") or "").strip()
                            if s_val and s_val != "S0":
                                cited_sids.add(s_val)
    if isinstance(pruned_draft.modeling_notes, dict):
        for t_entry in (pruned_draft.modeling_notes.get("terms") or {}).values():
            if isinstance(t_entry, dict):
                for ev in t_entry.get("evidence") or []:
                    if isinstance(ev, dict):
                        s_val = str(ev.get("source_id") or "").strip()
                        if s_val and s_val != "S0":
                            cited_sids.add(s_val)

    archived_entries = archive_cited_workspace_papers(
        workspace_dir=host_vault_dir,
        cited_source_ids=cited_sids,
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        domain_id=did,
        baseline_version=bver,
    )

    # 5. Persist formal `draft_for_audit` into `domains/<did>/drafts/<draft_id>/`
    saved_draft, saved_patch, saved_gate, _merged = submit_or_update_draft(
        data_dir,
        did,
        pruned_draft,
        actor,
        raw_kg_payload=None if excl_set else raw_kg_payload,
    )

    now_sub = utc_now_iso()
    kept_added = sum(1 for e in saved_patch.entries if e.op == "add")
    g11_badge = "通过" if g11_review.get("approved") else f"附 {len(g11_review.get('issues') or [])} 条建议"
    append_extraction_session_message(
        data_dir,
        sid,
        role="assistant",
        turn_kind="system_notice",
        content=(
            f"已完成 G11 独立语义复核（`{g11_badge}`）并正式提交为待审草稿 **`{saved_draft.draft_id}`**（标签 `{saved_draft.draft_label}`，"
            f"共纳入 **{kept_added} 项**新增词项"
            f"{f'，剔除 {len(excl_set)} 项未勾选词项' if excl_set else ''}），"
            "现已进入「变更与发版」待审队列供领域负责人审定。"
        ),
    )
    updated_private_draft = {**private_draft, "auto_review": g11_review}
    updated_session = update_extraction_session_record(
        data_dir,
        sid,
        {
            "status": "submitted",
            "stage": "submitted",
            "stage_label": SESSION_STAGE_LABELS["submitted"],
            "private_draft": updated_private_draft,
            "excluded_codes": excl_list,
            "submitted_draft_id": saved_draft.draft_id,
            "submitted_at": now_sub,
            "last_error": None,
        },
    )
    return {
        "session": updated_session,
        "draft": saved_draft.model_dump(mode="json"),
        "patch": saved_patch.model_dump(mode="json"),
        "gate_report": saved_gate.model_dump(mode="json"),
        "auto_review": g11_review,
        "archived_papers_count": len(archived_entries),
    }
