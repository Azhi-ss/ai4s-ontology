"""Multi-turn conversational ontology-building session service (2-stage paper selection, direct bypass, FreeHand continuation, private draft & gated submission)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import shutil
from typing import Any


from workbench.actor import ActorContext
from workbench.extraction.academic_search import fetch_academic_fulltext
from workbench.extraction.job_manager import SANDBOX_CLI_SRC
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
    validate_safe_source_id,
)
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
    SESSION_STAGE_LABELS,
    EventCallback,
    _load_or_init_vault_manifest,
    _save_vault_and_session_manifest,
    compute_ontology_tree_summary,
)


def build_refinement_turn_message(
    *,
    user_instruction: str,
    domain_name: str,
    mode: str,
    newly_mounted_notes: str = "",
) -> str:
    """Build follow-up user prompt sent to the same FreeHand `Agent(root=session_dir)` for oral refinement."""
    extra_lit = f"\n补充挂载文献提示：{newly_mounted_notes}\n" if newly_mounted_notes else ""
    rules_hint = (
        "（冷启动模式下若新增/调整了抽取边界，请同步更新 `domain-rules.txt`）"
        if mode == "cold_start"
        else ""
    )
    return f"""<refinement_instruction>
用户对当前「{domain_name}」会话私有本体草稿（`draft.json`）提出了新的口头精修指令：
{user_instruction.strip()}
{extra_lit}
请在当前工作区既有 `draft.json` 与 `sources/*.md` 基础上**原位增量修改**（严禁推倒重来丢失用户未要求删除的既有合格词项）：
1. 先读取当前 `draft.json` 核对现有词项编码、继承父类、关系端点与 `evidence`；如用户指令要求补查新方向文献，可调用 `python extraction_cli.py lit search --query "..."` 与 `lit fetch` 拉取开放全文并阅读 `sources/*.md` 对应 `[¶n]` 段落。
2. 严格按用户指令修改 `draft.json`{rules_hint}：
   - 若移动父类或修改关系/属性归属，确保目标 `code` 在 `baseline_ontology.json` 或修改后的 `draft.json` `entity_types` 中真实存在且无环；
   - 若删除过细/牌号/越界词项，必须一并清理 `evidence` 中该 `code` 的记录，并检查是否有子类或关系悬空引用该 `code`；
   - 若新增或改写词项，所有实证词项的 `quote` 必须从 `sources/*.md` 连续逐字复制（100% 命中，不含 `[¶n]` 标签），指标 `units` 必须有原文依据。
3. 运行 `python extraction_cli.py review-draft --draft draft.json` 重跑 G01–G10 结构门禁（含 G09 逐字引文定位与 `build_bundle.py` 6 件套重编译）及 G11 独立复核（`ontology-auto-review-v1`）。若返回未通过，请阅读 `last_review_result.json` 修正直至 `"overall_approved": true`。
4. 用 2～4 句清晰的中文总结本轮具体修改了哪些词项（列出 `code` 与中文名）以及门禁复核结果。
</refinement_instruction>
"""


def _apply_stub_refinement_to_draft(
    *,
    draft_doc: dict[str, Any],
    user_instruction: str,
    baseline_bundle: OntologyBundle,
    source_id: str,
    quotes: list[str],
    turn_seq: int,
) -> tuple[dict[str, Any], str]:
    """Deterministically mutate `draft.json` in `stub_mode` according to the user's oral refinement instruction."""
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

    # 1. Reparenting / re-owning instruction ("把 X 挪到 Y 下面" / "移到" / "挂到")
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

    # 2. Deletion instruction ("删掉" / "删除" / "去掉" / "移除")
    if any(k in text for k in ("删掉", "删除", "去掉", "移除", "剔除")):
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
            # Prefer deleting a leaf entity (not referenced as parent or relation endpoint)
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

    # 3. Default / additive oral refinement: add a new property or parameter anchored to an existing entity
    anchor_entity = (
        str(entities[0]["code"])
        if entities
        else next(iter(all_entity_codes), "ManufacturingActivityRoot")
    )
    prop_code = f"atmosphereControlRegimeR{turn_seq}"
    properties.append(
        {
            "code": prop_code,
            "name": f"气氛控制制度R{turn_seq}",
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
    return mutated, f"已按精修指令在 `{anchor_entity}` 下新增数据属性 `{prop_code}`（气氛控制制度R{turn_seq}）并完成原文引句核验。"


def _append_stub_transcript_turn(
    session_dir: Path,
    *,
    user_msg: str,
    assistant_msg: str,
) -> dict[str, Any]:
    """Maintain real `transcript.json` and `.state/meta.json` continuity across deterministic `stub_mode` turns."""
    state_dir = session_dir / ".state"
    state_dir.mkdir(parents=True, exist_ok=True)
    tpath = session_dir / "transcript.json"
    mpath = state_dir / "meta.json"

    items: list[dict[str, Any]] = []
    if tpath.is_file():
        try:
            loaded = json.loads(tpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("items"), list):
                items = list(loaded["items"])
            elif isinstance(loaded, list):
                items = list(loaded)
        except Exception:  # noqa: BLE001
            items = []

    meta: dict[str, Any] = {}
    if mpath.is_file():
        try:
            meta = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            meta = {}

    prev_turn = int(meta.get("turn") or 0)
    prev_bash = int(meta.get("bash_calls") or 0)
    prev_in = int(meta.get("input_tokens") or 0)
    prev_cached = int(meta.get("cached_tokens") or 0)
    prev_out = int(meta.get("output_tokens") or 0)

    items.append({"role": "user", "content": user_msg})
    items.append(
        {
            "role": "assistant",
            "content": assistant_msg,
            "stub_turn": prev_turn + 2,
        }
    )
    tpath.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    next_in = prev_in + 1400
    next_cached = prev_cached + (1050 if prev_turn > 0 else 850)
    next_out = prev_out + 380
    meta.update(
        {
            "turn": prev_turn + 2,
            "bash_calls": prev_bash + 2,
            "input_tokens": next_in,
            "cached_tokens": next_cached,
            "output_tokens": next_out,
            "cost_usd": 0.0,
            "status": "idle",
        }
    )
    mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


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
        if ve.inclusion_status == "included" and ve.parsed_rel_path:
            try:
                md_bytes = safe_read_bytes_no_symlink(host_vault_dir, ve.parsed_rel_path)
            except (UnsafeWorkspacePathError, FileNotFoundError):
                continue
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


def _stage_workspace_baseline_and_selected_papers(
    *,
    data_dir: Path,
    session_dir: Path,
    host_vault_dir: Path,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    candidate_papers: list[dict[str, Any]],
    existing_materials: list[dict[str, Any]],
    is_refinement: bool,
    use_stub: bool,
    emit: EventCallback,
    progress_logs: list[str],
) -> list[dict[str, Any]]:
    """Stage baseline files, mount domain/uploaded papers, and fetch any newly checked OA candidate papers."""
    if not is_refinement or not (session_dir / "baseline_ontology.json").is_file():
        (session_dir / "baseline_ontology.json").write_text(
            json.dumps(export_kg_ontology_1(baseline_bundle), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if not is_refinement and not (session_dir / "domain-rules.txt").is_file():
        (session_dir / "domain-rules.txt").write_text(
            (baseline_bundle.domain_rules or "") + "\n",
            encoding="utf-8",
        )
    shutil.copyfile(SANDBOX_CLI_SRC, session_dir / "extraction_cli.py")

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

    selected_cards = [c for c in candidate_papers if isinstance(c, dict) and c.get("selected")]

    # 1. Mount any selected domain-manifest papers not yet in host_vault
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
            md_bytes: bytes | None = None
            for root_cand in (data_dir, ddir):
                try:
                    md_bytes = safe_read_bytes_no_symlink(root_cand, ent.parsed_rel_path)
                    break
                except (UnsafeWorkspacePathError, FileNotFoundError):
                    continue
            if md_bytes is not None:
                rel_dst = f"sources/{sid}.md"
                safe_write_bytes_no_symlink(host_vault_dir, rel_dst, md_bytes)
                safe_write_bytes_no_symlink(session_dir, rel_dst, md_bytes)
                doc = parse_structured_markdown(
                    md_bytes.decode("utf-8"), source_id=sid
                )
                staged_ent = ent.model_copy(update={"parsed_rel_path": rel_dst})
                v_manifest.entries.append(staged_ent)
                v_by_sid[sid] = staged_ent
                materials_by_sid.setdefault(
                    sid,
                    {
                        "source_id": sid,
                        "title": ent.title,
                        "doi": ent.doi,
                        "pmcid": None,
                        "format": "pdf" if (ent.pdf_rel_path or ent.corpus_rel_path or "").lower().endswith(".pdf") else "xml",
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

    # 2. Fetch any selected online search candidates not yet fetched
    online_to_fetch = [
        c
        for c in selected_cards
        if c.get("source_kind") == "search"
        and not (c.get("source_id") and str(c["source_id"]) in v_by_sid)
    ]
    if online_to_fetch and not use_stub:
        msg = f"正在从学术白名单拉取并核验已勾选的 {len(online_to_fetch)} 篇候选论文全文…"
        progress_logs.append(f"[{utc_now_iso()}] {msg}")
        emit(
            "stage",
            {
                "stage": "fetching_papers",
                "stage_label": SESSION_STAGE_LABELS["fetching_papers"],
                "log": msg,
            },
        )
        for card in online_to_fetch:
            f_res = fetch_academic_fulltext(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                domain_manifest=domain_manifest,
                domain_id=baseline_bundle.domain_id,
                baseline_version=baseline_bundle.version,
                pmcid=card.get("pmcid"),
                doi=card.get("doi"),
                arxiv_id=card.get("arxiv_id"),
                pdf_url=card.get("oa_pdf_url"),
            )
            if f_res.get("ok"):
                fsid = str(f_res["source_id"])
                card["source_id"] = fsid
                fmt = str(f_res.get("format") or "xml").lower()
                materials_by_sid[fsid] = {
                    "source_id": fsid,
                    "title": f_res.get("title") or card.get("title") or fsid,
                    "doi": f_res.get("doi") or card.get("doi"),
                    "pmcid": f_res.get("pmcid") or card.get("pmcid"),
                    "format": fmt,
                    "block_count": int(f_res.get("block_count") or 0),
                    "has_pdf": fmt == "pdf",
                    "readable": True,
                    "origin": "fetched",
                    "status_label": f"白名单已拉取全文（{fmt.upper()} · {f_res.get('block_count', 0)} 段）",
                }
                log_ok = (
                    f"已拉取并解析全文 `{fsid}`（{str(f_res.get('title') or '')[:48]}，{f_res.get('block_count', 0)} 段）。"
                )
                progress_logs.append(f"[{utc_now_iso()}] {log_ok}")
                emit("log", {"log": log_ok, "paper": materials_by_sid[fsid]})
            else:
                log_warn = (
                    f"候选文献《{str(card.get('title') or '')[:38]}》全文未直取：{f_res.get('error')}"
                )
                progress_logs.append(f"[{utc_now_iso()}] {log_warn}")
                emit("log", {"log": log_warn})

    return list(materials_by_sid.values())
