"""Workspace staging, private draft compilation, and deterministic stub refinement helpers."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any

from workbench.actor import ActorContext
from workbench.extraction.job_manager import SANDBOX_CLI_SRC
from workbench.extraction.module_boundary import write_builder_target_file
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    read_parsed_paper_markdown_bytes,
    resolve_contained_no_symlink,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
    validate_safe_source_id,
    write_parsed_paper_markdown,
)
from workbench.extraction.skills_registry import mount_readonly_skills_into_workspace
from workbench.governance.release_service import collect_historical_codes
from workbench.governance.store import domain_dir, load_domain_corpus, utc_now_iso
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.diff_engine import compute_patch, sync_gate_mutations_to_draft
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.meta_schema.verbatim_matcher import ParsedDocument, parse_structured_markdown
from workbench.plugin_host.bundle_importer import build_draft_from_studio_directory
from workbench.extraction.session_target_and_vault import (
    _load_or_init_vault_manifest,
    _save_vault_and_session_manifest,
    compute_ontology_tree_summary,
)


def _apply_stub_refinement_to_draft(
    *,
    draft_doc: dict[str, Any],
    user_instruction: str,
    baseline_bundle: OntologyBundle,
    source_id: str,
    quotes: list[str],
    turn_seq: int,
) -> tuple[dict[str, Any], str]:
    """Deterministically mutate `draft.json` in `stub_mode` according to an authorized refinement instruction."""
    mutated = copy.deepcopy(draft_doc)
    additions = mutated.setdefault("additions", {})
    entities: list[dict[str, Any]] = additions.setdefault("entity_types", [])
    relations: list[dict[str, Any]] = additions.setdefault("relation_types", [])
    properties: list[dict[str, Any]] = additions.setdefault("properties", [])
    parameters: list[dict[str, Any]] = additions.setdefault("parameter_catalog", [])
    evidence: list[dict[str, Any]] = mutated.setdefault("evidence", [])

    all_entity_codes = {
        e.code for e in baseline_bundle.entity_types if e.lifecycle_status != "deprecated"
    } | {str(e.get("code")) for e in entities if isinstance(e, dict) and e.get("code")}

    text = (user_instruction or "").strip()
    mentioned_codes = re.findall(r"[A-Za-z][A-Za-z0-9_]{2,79}", text)

    # 1. Reparenting / re-owning instruction
    if any(k in text for k in ("挪到", "移到", "挂到", "改挂", "归属到", "parent")) and len(mentioned_codes) >= 2:
        src_code, dst_code = mentioned_codes[0], mentioned_codes[1]
        if dst_code in all_entity_codes and src_code != dst_code:
            for ent in entities:
                if ent.get("code") == src_code:
                    ent["parent"] = dst_code
                    return mutated, f"已将实体类 `{src_code}`（{ent.get('name')}）的父类调整为 `{dst_code}`。"
            for prop in properties:
                if prop.get("code") == src_code:
                    prop["owners"] = [dst_code]
                    return mutated, f"已将数据属性 `{src_code}`（{prop.get('name')}）的归属实体调整为 `{dst_code}`。"

    # 2. Deletion instruction
    if any(k in text for k in ("删掉", "删除", "去掉", "移除", "剔除", "收拢")):
        target_del: str | None = None
        draft_codes = {
            str(item.get("code"))
            for grp in (entities, relations, properties, parameters)
            for item in grp
            if isinstance(item, dict) and item.get("code")
        }
        for mc in mentioned_codes:
            if mc in draft_codes:
                target_del = mc
                break
        if target_del is None:
            referenced: set[str] = set()
            for e in entities:
                if e.get("parent"):
                    referenced.add(str(e["parent"]))
            for r in relations:
                referenced.update(str(x) for x in (r.get("source") or []))
                referenced.update(str(x) for x in (r.get("target") or []))
            for p in properties:
                referenced.update(str(x) for x in (p.get("owners") or []))
            leaf_ents = [
                str(e["code"])
                for e in entities
                if e.get("code") and str(e["code"]) not in referenced
            ]
            if leaf_ents:
                target_del = leaf_ents[-1]

        if target_del and len(entities) > 1:
            additions["entity_types"] = [e for e in entities if e.get("code") != target_del]
            additions["relation_types"] = [
                r
                for r in relations
                if r.get("code") != target_del
                and target_del not in (r.get("source") or [])
                and target_del not in (r.get("target") or [])
            ]
            additions["properties"] = [
                p
                for p in properties
                if p.get("code") != target_del and target_del not in (p.get("owners") or [])
            ]
            additions["parameter_catalog"] = [
                pm for pm in parameters if pm.get("code") != target_del
            ]
            mutated["evidence"] = [ev for ev in evidence if ev.get("code") != target_del]
            return mutated, f"已按要求从草稿中删除词项 `{target_del}` 并同步清理关联证据。"

    # 3. Additive refinement
    anchor_entity = (
        str(entities[0]["code"])
        if entities
        else next(iter(all_entity_codes), "ManufacturingActivityRoot")
    )
    existing_prop_codes = {str(p.get("code")) for p in properties if isinstance(p, dict)}
    seq = turn_seq
    prop_code = f"atmosphereControlRegimeR{seq}"
    while prop_code in existing_prop_codes:
        seq += 1
        prop_code = f"atmosphereControlRegimeR{seq}"

    properties.append(
        {
            "code": prop_code,
            "name": f"气氛控制制度R{seq}",
            "definition": f"表征受控热处理或调质过程中的保护气氛控制模式（响应精修要求：{text[:36]}）。",
            "owners": [anchor_entity],
            "datatype": "xsd:string",
            "module": "工艺属性",
        }
    )
    evidence.append(
        {
            "code": prop_code,
            "source_id": source_id,
            "quote": quotes[0],
            "modeling_reason": f"按多轮口头精修意见补充 `{anchor_entity}` 的受控气氛属性定义",
        }
    )
    return mutated, f"已按精修指令在 `{anchor_entity}` 下新增数据属性 `{prop_code}`（气氛控制制度R{seq}）并完成原文引句核验。"


def _load_combined_session_corpus(
    data_dir: Path,
    domain_id: str,
    host_vault_dir: Path,
    baseline_version: str,
) -> tuple[LiteratureAlignmentManifest, dict[str, ParsedDocument]]:
    """Combine `host_vault_dir` papers with `domains/<domain_id>` corpus so private draft gate validates all session papers."""
    dom_manifest, dom_docs = (
        load_domain_corpus(data_dir, domain_id) if domain_id else (None, None)
    )
    vault_manifest = _load_or_init_vault_manifest(host_vault_dir, domain_id, baseline_version)

    entries_by_sid: dict[str, LiteratureManifestEntry] = {}
    docs_by_sid: dict[str, ParsedDocument] = dict(dom_docs or {})

    if dom_manifest is not None:
        for e in dom_manifest.entries:
            entries_by_sid[e.source_id] = e

    for ve in vault_manifest.entries:
        try:
            safe_vsid = validate_safe_source_id(ve.source_id)
        except UnsafeWorkspacePathError:
            continue
        entries_by_sid[safe_vsid] = ve
        if ve.inclusion_status == "included":
            md_bytes = read_parsed_paper_markdown_bytes(
                host_vault_dir, safe_vsid, ve.parsed_rel_path
            )
            if md_bytes is not None:
                docs_by_sid[safe_vsid] = parse_structured_markdown(
                    md_bytes.decode("utf-8"),
                    source_id=safe_vsid,
                )

    merged_entries = list(entries_by_sid.values())
    combined_manifest = LiteratureAlignmentManifest(
        domain_id=domain_id or "pending",
        baseline_version=baseline_version or "0.0.0",
        generated_at=utc_now_iso(),
        summary={
            "included": sum(1 for e in merged_entries if e.inclusion_status == "included"),
            "excluded_pending_review": sum(
                1 for e in merged_entries if e.inclusion_status == "excluded_pending_review"
            ),
            "unaligned": len(dom_manifest.unaligned_sources) if dom_manifest else 0,
            "unreadable_scan": sum(1 for e in merged_entries if not e.readable),
        },
        entries=merged_entries,
        unaligned_sources=list(dom_manifest.unaligned_sources) if dom_manifest else [],
    )
    return combined_manifest, docs_by_sid


def _compile_private_draft_snapshot(
    *,
    data_dir: Path,
    session_id: str,
    domain_id: str,
    domain_name: str,
    mode: str,
    baseline_bundle: OntologyBundle,
    topic_title: str,
    host_vault_dir: Path,
    actor: ActorContext,
    auto_review: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compile private session draft from `host_vault_dir/approved_studio_bundle` without writing to public `drafts/`."""
    studio_dir = host_vault_dir / "approved_studio_bundle"
    combined_manifest, combined_docs = _load_combined_session_corpus(
        data_dir, domain_id, host_vault_dir, baseline_bundle.version
    )
    draft_label = "V0.1" if mode == "cold_start" else "V0.2"
    draft, raw_kg_payload = build_draft_from_studio_directory(
        studio_dir,
        domain_id=domain_id,
        baseline=baseline_bundle,
        actor=actor,
        import_mode="subgraph_upsert",
        draft_id=f"priv-{session_id}",
        title=topic_title[:90] or f"{domain_name} 建模草稿",
        draft_label=draft_label,
        manifest=combined_manifest,
        parsed_docs=combined_docs,
        generation_mode="online_extraction",
        auto_review=auto_review,
        source_session_id=session_id,
    )
    patch, merged = compute_patch(baseline_bundle, draft)
    historical_codes = (
        collect_historical_codes(data_dir, domain_id)
        if mode == "incremental"
        else {}
    )
    gate_report = evaluate_structural_gate(
        baseline_bundle,
        patch,
        merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=True,
        raw_kg_payload=raw_kg_payload,
        package_codes=draft.declared_upserted_codes(),
        modeling_notes=draft.modeling_notes,
        literature_manifest=combined_manifest,
        parsed_docs=combined_docs,
    )
    touched_codes = {e.code for e in patch.entries if e.op in ("add", "modify")}
    synced_draft = sync_gate_mutations_to_draft(draft, merged, touched_codes)
    if synced_draft is not draft:
        draft = synced_draft
        patch, merged = compute_patch(baseline_bundle, draft)

    tree_summary = compute_ontology_tree_summary(merged, patch)
    added_count = sum(1 for e in patch.entries if e.op == "add")

    return {
        "draft": draft.model_dump(mode="json"),
        "patch": patch.model_dump(mode="json"),
        "gate_report": gate_report.model_dump(mode="json"),
        "merged_bundle": merged.model_dump(mode="json"),
        "auto_review": auto_review,
        "tree_summary": tree_summary,
        "added_count": added_count,
        "updated_at": utc_now_iso(),
    }


def _stage_workspace_environment(
    *,
    data_dir: Path,
    session_dir: Path,
    host_vault_dir: Path,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    candidate_papers: list[dict[str, Any]],
    existing_materials: list[dict[str, Any]],
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
    mode: str = "incremental",
) -> list[dict[str, Any]]:
    """Stage `baseline/ontology.json`, `TARGET.md`, `domain-rules.txt`, `extraction_cli.py`, `skills/`, and mounted local/domain papers."""
    baseline_bytes = (
        json.dumps(export_kg_ontology_1(baseline_bundle), ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    if not resolve_contained_no_symlink(session_dir, "baseline/ontology.json", must_exist=False).is_file():
        safe_write_bytes_no_symlink(session_dir, "baseline/ontology.json", baseline_bytes)
    if not resolve_contained_no_symlink(session_dir, "baseline_ontology.json", must_exist=False).is_file():
        safe_write_bytes_no_symlink(session_dir, "baseline_ontology.json", baseline_bytes)
    if not resolve_contained_no_symlink(session_dir, "domain-rules.txt", must_exist=False).is_file():
        safe_write_bytes_no_symlink(
            session_dir,
            "domain-rules.txt",
            ((baseline_bundle.domain_rules or "") + "\n").encode("utf-8"),
        )
    if target_module_ids or target_module_id:
        write_builder_target_file(
            session_dir,
            mode=mode,
            domain_id=baseline_bundle.domain_id,
            domain_name=baseline_bundle.domain_name,
            baseline_version=baseline_bundle.version,
            target_module_id=target_module_id,
            target_module_ids=target_module_ids,
        )
    safe_write_bytes_no_symlink(session_dir, "extraction_cli.py", SANDBOX_CLI_SRC.read_bytes())
    mount_readonly_skills_into_workspace(session_dir)

    v_manifest = _load_or_init_vault_manifest(
        host_vault_dir, baseline_bundle.domain_id, baseline_bundle.version
    )
    v_manifest.domain_id = baseline_bundle.domain_id
    v_manifest.baseline_version = baseline_bundle.version
    v_by_sid = {e.source_id: e for e in v_manifest.entries}
    materials_by_sid = {
        str(m["source_id"]): dict(m)
        for m in existing_materials
        if isinstance(m, dict) and m.get("source_id")
    }

    # Ensure any legacy `sources/<sid>.md` in host_vault_dir or session_dir is also mirrored to `papers/<sid>.md`
    for ve in v_manifest.entries:
        try:
            safe_sid = validate_safe_source_id(ve.source_id)
        except UnsafeWorkspacePathError:
            continue
        md_bytes = read_parsed_paper_markdown_bytes(
            host_vault_dir, safe_sid, ve.parsed_rel_path
        )
        if md_bytes is not None:
            write_parsed_paper_markdown((host_vault_dir, session_dir), safe_sid, md_bytes)

    # Mount any selected domain-manifest papers (which live in data_dir outside Seatbelt)
    selected_cards = [c for c in candidate_papers if isinstance(c, dict) and c.get("selected")]
    if domain_manifest is not None:
        dom_by_sid = domain_manifest.entry_by_source_id_map()
        ddir = domain_dir(data_dir, baseline_bundle.domain_id)
        for card in selected_cards:
            raw_sid = str(card.get("source_id") or "").strip()
            if not raw_sid:
                continue
            try:
                sid = validate_safe_source_id(raw_sid)
            except UnsafeWorkspacePathError:
                continue
            if sid in v_by_sid:
                continue
            ent = dom_by_sid.get(sid)
            if ent is None or ent.inclusion_status != "included" or not ent.parsed_rel_path:
                continue
            md_bytes_dom: bytes | None = None
            for root_cand in (data_dir, ddir):
                try:
                    md_bytes_dom = safe_read_bytes_no_symlink(root_cand, ent.parsed_rel_path)
                    break
                except (UnsafeWorkspacePathError, FileNotFoundError):
                    continue
            if md_bytes_dom is not None:
                rel_papers = write_parsed_paper_markdown(
                    (host_vault_dir, session_dir), sid, md_bytes_dom
                )
                doc = parse_structured_markdown(md_bytes_dom.decode("utf-8"), source_id=sid)
                staged_ent = ent.model_copy(update={"parsed_rel_path": rel_papers})
                v_manifest.entries.append(staged_ent)
                v_by_sid[sid] = staged_ent
                materials_by_sid.setdefault(
                    sid,
                    {
                        "source_id": sid,
                        "title": ent.title,
                        "doi": ent.doi,
                        "pmcid": None,
                        "format": (
                            "pdf"
                            if (ent.pdf_rel_path or ent.corpus_rel_path or "").lower().endswith(".pdf")
                            else "xml"
                        ),
                        "block_count": len(doc.blocks),
                        "has_pdf": bool(
                            (ent.pdf_rel_path and ent.pdf_rel_path.lower().endswith(".pdf"))
                            or (ent.corpus_rel_path and ent.corpus_rel_path.lower().endswith(".pdf"))
                        ),
                        "readable": True,
                        "origin": "domain",
                        "status_label": "领域库已收录全文",
                    },
                )

    _save_vault_and_session_manifest(host_vault_dir, session_dir, v_manifest)
    return list(materials_by_sid.values())


_STOPPED_NOTICE_TEXT = "本轮建本体已停止生成。已保留当前对话与已执行步骤，可继续输入调整或重新发送。"


def _persist_stopped_session_state(
    data_dir: Path,
    sid: str,
    *,
    has_private_draft: bool,
    prefer_awaiting_selection: bool,
    progress_logs: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Shared idempotent persistence for stopped builder turns (updates logs if richer trace arrives)."""
    from workbench.extraction.session_store import (
        append_extraction_session_message,
        get_extraction_session_record,
        update_extraction_session_message_logs,
        update_extraction_session_record,
    )
    from workbench.extraction.session_target_and_vault import SESSION_STAGE_LABELS
    from workbench.governance.store import utc_now_iso

    restored_status = (
        "draft_ready"
        if has_private_draft
        else ("awaiting_selection" if prefer_awaiting_selection else "idle")
    )
    stopped_label = SESSION_STAGE_LABELS.get("stopped", "已停止生成")
    latest = get_extraction_session_record(data_dir, sid)
    msgs = latest.get("messages") or []
    stop_logs = [*(progress_logs or []), f"[{utc_now_iso()}] 用户已停止本轮生成。"]

    update_extraction_session_record(
        data_dir,
        sid,
        {
            "status": restored_status,
            "stage": "stopped",
            "stage_label": stopped_label,
            "last_error": None,
        },
    )

    last_msg = msgs[-1] if msgs else None
    already_stopped_notice = bool(
        last_msg
        and last_msg.get("role") == "assistant"
        and last_msg.get("turn_kind") == "system_notice"
        and "已停止生成" in str(last_msg.get("content") or "")
    )
    if already_stopped_notice and last_msg is not None:
        existing_logs = list(last_msg.get("progress_logs") or [])
        if len(stop_logs) > len(existing_logs):
            updated_msg = update_extraction_session_message_logs(
                data_dir, sid, str(last_msg["message_id"]), stop_logs
            )
            notice_msg = updated_msg or last_msg
        else:
            notice_msg = last_msg
    else:
        notice_msg = append_extraction_session_message(
            data_dir,
            sid,
            role="assistant",
            turn_kind="system_notice",
            content=_STOPPED_NOTICE_TEXT,
            progress_logs=stop_logs,
        )
    return notice_msg, get_extraction_session_record(data_dir, sid)


def finalize_cancelled_session_turn(
    *,
    data_dir: Path,
    sid: str,
    session: dict[str, Any],
    user_msg: dict[str, Any],
    prev_stable_status: str,
    prev_stable_stage: str,
    prev_stable_stage_label: str,
    progress_logs: list[str],
) -> dict[str, Any]:
    """Restore stable session state and persist stopped notice + real progress logs when a turn is cancelled."""
    _ = (prev_stable_stage, prev_stable_stage_label)
    notice_msg, updated_sess = _persist_stopped_session_state(
        data_dir,
        sid,
        has_private_draft=bool(session.get("has_private_draft")),
        prefer_awaiting_selection=(prev_stable_status == "awaiting_selection"),
        progress_logs=progress_logs,
    )
    return {
        "user_message": user_msg,
        "turn_kind": "system_notice",
        "assistant_message": notice_msg,
        "session": updated_sess,
    }


def force_stop_stale_session_record(data_dir: Path, sid: str) -> dict[str, Any]:
    """Ensure a stopped session with no active worker never remains stuck in `searching`/`extracting` status."""
    from workbench.extraction.session_store import get_extraction_session_record

    latest = get_extraction_session_record(data_dir, sid)
    if latest.get("status") not in ("searching", "extracting"):
        return latest

    _notice, updated_sess = _persist_stopped_session_state(
        data_dir,
        sid,
        has_private_draft=bool(latest.get("has_private_draft")),
        prefer_awaiting_selection=bool(latest.get("candidate_papers") or []),
        progress_logs=[],
    )
    return updated_sess
