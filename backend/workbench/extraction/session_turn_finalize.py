"""Post-turn SHA-256 synchronization and cancellation-guarded SQLite persistence for Builder sessions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from workbench.actor import ActorContext
from workbench.extraction.builder_commands import (
    compute_draft_state_sha256,
    file_sha256_no_symlink,
    load_workspace_candidates,
)
from workbench.extraction.path_safety import (
    read_parsed_paper_markdown_bytes,
    safe_write_bytes_no_symlink,
)
from workbench.extraction.review_bridge import evaluate_and_review_draft
from workbench.extraction.session_refinement_helpers import (
    _compile_private_draft_snapshot,
    finalize_cancelled_session_turn,
)
from workbench.extraction.session_store import (
    append_extraction_session_message,
    update_extraction_session_record,
)
from workbench.extraction.session_target_and_vault import (
    SESSION_STAGE_LABELS,
    EventCallback,
    _load_or_init_vault_manifest,
)
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
from workbench.meta_schema.verbatim_matcher import parse_structured_markdown
from workbench.qa_engine.llm_config import RuntimeLlmConfig


def sync_materials_from_vault_manifest(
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
        fmt = (
            "pdf"
            if (ent.pdf_rel_path or ent.corpus_rel_path or "").lower().endswith(".pdf")
            else "xml"
        )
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


def finalize_completed_session_turn(
    *,
    data_dir: Path,
    sid: str,
    did: str,
    dname: str,
    bver: str,
    mode: str,
    t_mod: str,
    t_mods: list[str] | None = None,
    topic_summary: str,
    actor: ActorContext,
    session: dict[str, Any],
    session_dir: Path,
    host_vault_dir: Path,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    candidates: list[dict[str, Any]],
    materials_by_sid: dict[str, dict[str, Any]],
    user_msg: dict[str, Any],
    fh_status: str,
    final_reply: str,
    synced_draft_sha: str | None,
    synced_sha_rel: str,
    pre_candidates_sha: str | None,
    prev_stable_status: str,
    prev_stable_stage: str,
    prev_stable_stage_label: str,
    progress_logs: list[str],
    turn_metrics: dict[str, Any],
    cumulative_metrics: dict[str, Any],
    set_stage: Callable[[str, str | None], None],
    emit: EventCallback,
    is_cancelled: Callable[[], bool],
) -> dict[str, Any]:
    """Commit post-turn workspace changes to SQLite, aborting cleanly whenever cancellation arrives."""

    def _cancelled_result() -> dict[str, Any]:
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

    if is_cancelled():
        return _cancelled_result()

    assistant_reply_body = (
        (final_reply or "").strip() if fh_status in ("replied", "done") else ""
    )
    sync_materials_from_vault_manifest(host_vault_dir, did, bver, materials_by_sid)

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
        if is_cancelled():
            return _cancelled_result()
        set_stage(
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
            target_module_id=t_mod,
            target_module_ids=t_mods,
        )
        if is_cancelled():
            return _cancelled_result()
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
        if is_cancelled():
            return _cancelled_result()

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
        if is_cancelled():
            return _cancelled_result()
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

    # Branch 2: `candidates.json` SHA-256 changed -> render paper selection card
    if candidates_changed:
        if is_cancelled():
            return _cancelled_result()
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

    # Branch 3: Read-only discussion (neither `draft.json` nor `candidates.json` changed)
    if is_cancelled():
        return _cancelled_result()
    restored_status = (
        prev_stable_status
        if prev_stable_status not in ("searching", "extracting")
        else ("draft_ready" if session.get("has_private_draft") else "idle")
    )
    restored_stage = (
        prev_stable_stage
        if prev_stable_stage not in ("running_freehand", "refining_freehand", "initializing", "stopped")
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
