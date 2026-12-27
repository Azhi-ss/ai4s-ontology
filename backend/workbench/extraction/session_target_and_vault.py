"""Multi-turn conversational ontology-building session service (2-stage paper selection, direct bypass, FreeHand continuation, private draft & gated submission)."""

from __future__ import annotations

from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable, Literal
import uuid


from workbench.actor import ActorContext
from workbench.extraction.builder_commands import (
    normalize_candidate_item,
    sync_candidates_to_workspace,
)
from workbench.extraction.job_manager import STAGE_LABELS, ExtractionMode
from workbench.extraction.literature_service import validate_domain_slug
from workbench.extraction.session_upload_helper import stage_session_uploaded_file
from workbench.extraction.module_boundary import format_module_session_title
from workbench.meta_schema.atlas_v1 import normalize_module_ids, require_valid_module_ids
from workbench.extraction.session_store import (
    create_extraction_session_record,
    delete_extraction_session_record,
    get_extraction_session_dirs,
    get_extraction_session_record,
    update_extraction_session_record,
)
from workbench.governance.store import (
    list_domains,
    list_release_versions,
    read_domain_meta,
    read_release_bundle,
    utc_now_iso,
)
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle, OntologyPatch


TurnAction = Literal["auto", "search_only", "start_extraction", "refine"]
EventCallback = Callable[[str, dict[str, Any]], None]

SESSION_STAGE_LABELS: dict[str, str] = {
    **STAGE_LABELS,
    "idle": "待输入建模议题",
    "planning_search": "分析建模目标与检索策略中",
    "awaiting_selection": "候选文献已就绪（待确认选文）",
    "validating_draft": "确定性结构与逐字引句门禁校验中（G01–G10）",
    "refining_freehand": "FreeHand 续接上下文执行中",
    "draft_ready": "会话私有草稿已就绪（可探讨、精修或提交待审）",
    "submitted": "已提交至「变更与发版」待审队列",
    "stopped": "已停止生成",
}

_CN_EN_TOPIC_HINTS: tuple[tuple[str, str, str], ...] = (
    ("钛合金", "titanium alloy microstructure phase transformation heat treatment", "titanium_alloy"),
    ("镁合金", "magnesium alloy extrusion aging microstructure mechanical properties", "magnesium_alloy"),
    ("铝合金", "aluminum alloy extrusion heat treatment microstructure", "alu_ext"),
    ("高温合金", "nickel superalloy precipitation strengthening heat treatment", "superalloy"),
    ("不锈钢", "stainless steel heat treatment corrosion microstructure", "stainless_steel"),
    ("钢铁", "steel rolling quenching cooling microstructure mechanical properties", "steel_ext"),
    ("特钢", "alloy steel heat treatment austenitizing tempering microstructure", "special_steel"),
    ("磷酸铁锂", "LiFePO4 cathode spray drying sintering carbon coating", "lfp_ext"),
    ("钠离子", "sodium-ion battery layered oxide cathode synthesis calcination", "sodium_battery"),
    ("固态电解质", "solid-state electrolyte ionic conductivity sintering interface", "solid_electrolyte"),
    ("固态电池", "solid-state battery electrolyte cathode interface sintering", "solid_state_battery"),
    ("钙钛矿", "perovskite solar cell crystallization passivation film", "perovskite"),
    ("碳化硅", "silicon carbide SiC sintering ceramic semiconductor", "silicon_carbide"),
    ("硅基负极", "silicon anode lithium battery binder SEI", "silicon_anode"),
    ("锂硫", "lithium-sulfur battery cathode separator polysulfide catalysis", "li_sulfur"),
    ("催化剂", "heterogeneous catalyst calcination active site characterization", "catalyst"),
    ("陶瓷", "structural ceramic sintering grain boundary fracture toughness", "ceramics"),
    ("高分子", "polymer crosslinking curing rheology thermal stability", "polymer"),
    ("复合材料", "composite material interface curing mechanical testing", "composites"),
    ("热调质", "thermal conditioning controlled atmosphere precursor microstructure", "thermal_conditioning"),
    ("喷雾干燥", "spray drying precursor particle morphology moisture", "spray_drying"),
    ("烧结", "sintering calcination atmosphere grain growth density", "sintering"),
    ("淬火", "quenching cooling medium martensite bainite phase transformation", "quenching"),
    ("固溶", "solution treatment aging precipitation alloy microstructure", "solution_aging"),
)


class ExtractionTargetLockedError(ValueError):
    """Raised when attempting to mutate target mode/domain/baseline of a locked ontology-building session (HTTP 409)."""


class ExtractionSessionStateError(ValueError):
    """Raised when an operation is invalid for the current session state (HTTP 409 or 422)."""


def compute_ontology_tree_summary(
    merged_bundle: OntologyBundle,
    patch: OntologyPatch | None = None,
) -> dict[str, Any]:
    """Compute entity hierarchy summary (root trees, per-depth distribution, average depth) for Canvas preview."""
    active_entities = [
        e for e in merged_bundle.entity_types if e.lifecycle_status != "deprecated"
    ]
    by_code = {e.code: e for e in active_entities}

    memo_depth: dict[str, int] = {}

    def _depth_of(code: str, visiting: set[str]) -> int:
        if code in memo_depth:
            return memo_depth[code]
        ent = by_code.get(code)
        if ent is None or not ent.parent or ent.parent not in by_code or ent.parent in visiting:
            memo_depth[code] = 1
            return 1
        visiting.add(code)
        d = 1 + _depth_of(ent.parent, visiting)
        visiting.remove(code)
        memo_depth[code] = d
        return d

    for code in by_code:
        _depth_of(code, {code})

    roots = [
        {"code": e.code, "name": e.name}
        for e in active_entities
        if not e.parent or e.parent not in by_code
    ]
    depth_counts = Counter(memo_depth.values())
    sorted_depths = [
        {"depth": d, "count": depth_counts[d]} for d in sorted(depth_counts.keys())
    ]
    total_ents = len(active_entities)
    max_depth = max(depth_counts.keys()) if depth_counts else 0
    avg_depth = (
        round(sum(memo_depth.values()) / total_ents, 2) if total_ents > 0 else 0.0
    )

    added_count = sum(1 for e in (patch.entries if patch else []) if e.op == "add")
    modified_count = sum(1 for e in (patch.entries if patch else []) if e.op == "modify")

    return {
        "root_count": len(roots),
        "roots": roots[:12],
        "depth_distribution": sorted_depths,
        "max_depth": max_depth,
        "avg_depth": avg_depth,
        "entity_count": total_ents,
        "relation_count": sum(
            1 for r in merged_bundle.relation_types if r.lifecycle_status != "deprecated"
        ),
        "property_count": sum(
            1 for p in merged_bundle.properties if p.lifecycle_status != "deprecated"
        ),
        "parameter_count": sum(
            1 for pm in merged_bundle.parameter_catalog if pm.lifecycle_status != "deprecated"
        ),
        "added_count": added_count,
        "modified_count": modified_count,
    }


def _resolve_incremental_target(
    data_dir: Path,
    domain_id: str | None,
    baseline_version: str | None,
) -> tuple[str, str, str, OntologyBundle]:
    published = list_domains(data_dir)
    chosen_did = (domain_id or "").strip()
    if not chosen_did:
        if not published:
            raise ValueError("当前数据仓暂无已发布领域，请改用「从零建新领域」模式。")
        chosen_did = str(published[0]["id"])
    did = validate_domain_slug(chosen_did)
    meta = read_domain_meta(data_dir, did)
    resolved_bver = (baseline_version or "").strip() or str(meta.get("head_version") or "")
    if meta.get("is_cold_start_draft") is True or resolved_bver == "0.0.0":
        raise ValueError(
            f"领域 {did!r} 尚处于未批准发版的冷启动草稿态（0.0.0），请改用「从零建新领域」模式或先批准发版。"
        )
    bundle = read_release_bundle(data_dir, did, resolved_bver)
    dname = str(meta.get("display_name") or bundle.domain_name or did)
    return did, dname, resolved_bver, bundle


def _ensure_unique_cold_start_slug(data_dir: Path, preferred_slug: str) -> str:
    existing_published = {
        str(d["id"]) for d in list_domains(data_dir)
    }
    for did_dir in (data_dir / "domains").iterdir() if (data_dir / "domains").is_dir() else []:
        if did_dir.is_dir() and list_release_versions(data_dir, did_dir.name):
            existing_published.add(did_dir.name)

    base = re.sub(r"[^a-zA-Z0-9_-]+", "_", preferred_slug.strip().lower()).strip("_-")
    if not base or not re.match(r"^[a-z0-9]", base):
        base = f"domain_{uuid.uuid4().hex[:6]}"
    base = base[:42]
    if base not in existing_published:
        return validate_domain_slug(base)
    for idx in range(2, 50):
        cand = f"{base}_{idx}"
        if cand not in existing_published:
            return validate_domain_slug(cand)
    return validate_domain_slug(f"{base}_{uuid.uuid4().hex[:4]}")


def _infer_cold_start_domain_heuristic(data_dir: Path, text: str, current_name: str = "") -> tuple[str, str]:
    clean_name = current_name.strip()
    raw = (text or "").strip()

    matched_slug = ""
    for cn_kw, _en_q, slug_hint in _CN_EN_TOPIC_HINTS:
        if cn_kw in clean_name or cn_kw in raw:
            if not clean_name:
                clean_name = cn_kw
            matched_slug = slug_hint
            break

    if not clean_name:
        m = re.search(
            r"(?:构建|建立|新建|搭建|设计|关于|针对|围绕)\s*([A-Za-z0-9\u4e00-\u9fa5\-/+]{2,18}?)\s*(?:领域|行业|通用)?本体",
            raw,
        )
        if m:
            clean_name = m.group(1).strip("的与及 ")
        else:
            m2 = re.search(r"([A-Za-z0-9\u4e00-\u9fa5]{2,16})本体", raw)
            if m2:
                clean_name = m2.group(1).strip("的与及 ")
    if not clean_name:
        clean_name = (raw[:16].strip() or "新材料领域").splitlines()[0]

    if not matched_slug:
        ascii_words = re.findall(r"[A-Za-z][A-Za-z0-9]{1,15}", f"{clean_name} {raw}")
        if ascii_words:
            matched_slug = "_".join(w.lower() for w in ascii_words[:3])
        else:
            digest = hashlib.sha256(clean_name.encode("utf-8")).hexdigest()[:6]
            matched_slug = f"new_domain_{digest}"

    unique_slug = _ensure_unique_cold_start_slug(data_dir, matched_slug)
    return unique_slug, clean_name


def _validate_explicit_cold_start_slug(data_dir: Path, domain_id: str) -> str:
    cleaned = (domain_id or "").strip()
    if not re.fullmatch(r"^[a-z0-9][a-z0-9_-]{0,63}$", cleaned):
        raise ValueError(
            f"非法领域标识 {domain_id!r}：新建领域标识仅允许小写字母、数字、下划线或连字符（[a-z0-9_-]），且须以字母或数字开头。"
        )
    did = validate_domain_slug(cleaned)
    existing_versions = [v for v in list_release_versions(data_dir, did) if v != "0.0.0"]
    if existing_versions:
        raise ValueError(
            f"领域 {did!r} 已存在正式发布版本 {existing_versions[-1]!r}，请切换为「已有领域增量」模式。"
        )
    return did


def _resolve_cold_start_identity(
    data_dir: Path,
    raw_domain_id: str,
    raw_domain_name: str,
) -> tuple[str, str]:
    clean_did = raw_domain_id.strip()
    clean_name = raw_domain_name.strip()
    if clean_did:
        did = _validate_explicit_cold_start_slug(data_dir, clean_did)
        return did, clean_name or did
    if clean_name:
        inferred_did, inferred_name = _infer_cold_start_domain_heuristic(
            data_dir, "", clean_name
        )
        return inferred_did, inferred_name
    return "", ""


def create_ontology_build_session(
    data_dir: Path,
    *,
    actor: ActorContext,
    mode: ExtractionMode = "incremental",
    domain_id: str | None = None,
    domain_name: str | None = None,
    baseline_version: str | None = None,
    target_module_id: str | None = None,
    target_module_ids: list[str] | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Create a new multi-turn ontology-building session (`incremental` unified fusion or `cold_start`)."""
    clean_module_ids = require_valid_module_ids(target_module_ids, target_module_id)
    clean_module_id = clean_module_ids[0]
    if mode == "incremental":
        did, dname, bver, _bundle = _resolve_incremental_target(
            data_dir, domain_id, baseline_version
        )
    elif mode == "cold_start":
        did, dname = _resolve_cold_start_identity(
            data_dir, domain_id or "", domain_name or ""
        )
        bver = "0.0.0"
    else:
        raise ValueError(f"不支持的建模模式：{mode!r}")

    return create_extraction_session_record(
        data_dir,
        mode=mode,
        domain_id=did,
        domain_name=dname,
        baseline_version=bver,
        title=title,
        created_by=actor.owner_key,
        target_locked=False,
        target_module_id=clean_module_id,
        target_module_ids=clean_module_ids,
    )


def patch_ontology_build_session(
    data_dir: Path,
    session_id: str,
    *,
    mode: ExtractionMode | None = None,
    domain_id: str | None = None,
    domain_name: str | None = None,
    baseline_version: str | None = None,
    target_module_id: str | None = None,
    target_module_ids: list[str] | None = None,
    title: str | None = None,
    pinned: bool | None = None,
    selected_candidate_ids: list[str] | None = None,
    excluded_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Update session target (only before first message locks target), title, selected papers, or excluded term codes."""
    existing = get_extraction_session_record(data_dir, session_id)
    locked = bool(existing["target_locked"]) or int(existing.get("message_count") or 0) > 0
    existing_mods = normalize_module_ids(
        existing.get("target_module_ids"), existing.get("target_module_id")
    )
    wants_mod_update = target_module_ids is not None or target_module_id is not None
    next_mods = (
        require_valid_module_ids(target_module_ids, target_module_id)
        if wants_mod_update
        else existing_mods
    )
    next_mod = next_mods[0] if next_mods else ""

    wants_target_change = False
    if mode is not None and mode != existing["mode"]:
        wants_target_change = True
    if domain_id is not None and domain_id.strip() != existing["domain_id"]:
        wants_target_change = True
    if domain_name is not None and domain_name.strip() != existing["domain_name"]:
        wants_target_change = True
    if baseline_version is not None and baseline_version.strip() != existing["baseline_version"]:
        wants_target_change = True
    if wants_mod_update and next_mods != existing_mods:
        wants_target_change = True

    if locked and wants_target_change:
        raise ExtractionTargetLockedError(
            "该建本体会话已在发送首条消息后锁定建模目标与基线版本，不可中途更改；请新建会话切换目标领域或模块。"
        )

    updates: dict[str, Any] = {}
    if wants_target_change:
        next_mode: ExtractionMode = mode or existing["mode"]  # type: ignore[assignment]
        if next_mode == "incremental":
            next_did_arg = (
                domain_id
                if domain_id is not None
                else (existing["domain_id"] if existing["mode"] == "incremental" else None)
            )
            next_bver_arg = baseline_version if baseline_version is not None else None
            did, dname, bver, _ = _resolve_incremental_target(
                data_dir, next_did_arg, next_bver_arg
            )
            updates.update(
                {
                    "mode": "incremental",
                    "domain_id": did,
                    "domain_name": dname,
                    "baseline_version": bver,
                    "target_module_id": next_mod,
                    "target_module_ids": next_mods,
                }
            )
            if existing["is_default_title"] and title is None:
                updates["title"] = format_module_session_title(
                    dname, "incremental", next_mod, target_module_ids=next_mods
                )
        elif next_mode == "cold_start":
            raw_did = (
                domain_id.strip()
                if domain_id is not None
                else (existing["domain_id"] if existing["mode"] == "cold_start" else "")
            )
            raw_dname = (
                domain_name.strip()
                if domain_name is not None
                else (existing["domain_name"] if existing["mode"] == "cold_start" else "")
            )
            did, dname = _resolve_cold_start_identity(data_dir, raw_did, raw_dname)
            updates.update(
                {
                    "mode": "cold_start",
                    "domain_id": did,
                    "domain_name": dname,
                    "baseline_version": "0.0.0",
                    "target_module_id": next_mod,
                    "target_module_ids": next_mods,
                }
            )
            if existing["is_default_title"] and title is None:
                updates["title"] = format_module_session_title(
                    dname, "cold_start", next_mod, target_module_ids=next_mods
                )
        else:
            raise ValueError(f"不支持的建模模式：{next_mode!r}")

    if title is not None:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("会话标题不能为空。")
        updates["title"] = clean_title
        updates["is_default_title"] = False

    if pinned is not None:
        updates["pinned"] = bool(pinned)

    if selected_candidate_ids is not None:
        sel_set = {c.strip() for c in selected_candidate_ids if isinstance(c, str) and c.strip()}
        cands = [
            normalize_candidate_item({**c, "selected": str(c.get("candidate_id") or "") in sel_set})
            for c in copy.deepcopy(existing.get("candidate_papers") or [])
            if isinstance(c, dict)
        ]
        updates["candidate_papers"] = cands
        dirs = get_extraction_session_dirs(data_dir, session_id)
        sync_candidates_to_workspace(dirs["session_dir"], cands)

    if excluded_codes is not None:
        clean_excl = sorted({c.strip() for c in excluded_codes if isinstance(c, str) and c.strip()})
        updates["excluded_codes"] = clean_excl

    if not updates:
        return existing
    return update_extraction_session_record(data_dir, session_id, updates)


def _load_or_init_vault_manifest(
    host_vault_dir: Path, domain_id: str, baseline_version: str
) -> LiteratureAlignmentManifest:
    mpath = host_vault_dir / "literature-manifest.json"
    if mpath.is_file():
        try:
            return LiteratureAlignmentManifest.model_validate_json(
                mpath.read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001
            pass
    return LiteratureAlignmentManifest(
        domain_id=domain_id or "pending",
        baseline_version=baseline_version or "0.0.0",
        generated_at=utc_now_iso(),
        summary={
            "included": 0,
            "excluded_pending_review": 0,
            "unaligned": 0,
            "unreadable_scan": 0,
        },
        entries=[],
    )


def _save_vault_and_session_manifest(
    host_vault_dir: Path,
    session_dir: Path,
    manifest: LiteratureAlignmentManifest,
) -> None:
    manifest.summary = {
        "included": sum(1 for e in manifest.entries if e.inclusion_status == "included"),
        "excluded_pending_review": sum(
            1 for e in manifest.entries if e.inclusion_status == "excluded_pending_review"
        ),
        "unaligned": len(manifest.unaligned_sources),
        "unreadable_scan": sum(1 for e in manifest.entries if not e.readable),
    }
    raw = json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    (host_vault_dir / "literature-manifest.json").write_text(raw, encoding="utf-8")
    (session_dir / "literature-manifest.json").write_text(raw, encoding="utf-8")


def upload_session_literature(
    *,
    data_dir: Path,
    corpus_dir: Path,
    session_id: str,
    filename: str,
    content: bytes,
    doi: str | None = None,
    title: str | None = None,
    code_number: str | None = None,
) -> dict[str, Any]:
    """Validate and stage an uploaded PDF/JATS XML paper inside the session's private vault and material box."""
    _ = corpus_dir  # Shared corpus archival is deferred until explicit `submit_session_draft`!
    sess = get_extraction_session_record(data_dir, session_id)
    did = str(sess["domain_id"] or "").strip()
    dirs = get_extraction_session_dirs(data_dir, session_id)

    up_res = stage_session_uploaded_file(
        data_dir=data_dir,
        domain_id=did,
        baseline_version=str(sess["baseline_version"] or "0.0.0"),
        session_dir=dirs["session_dir"],
        host_vault_dir=dirs["host_vault_dir"],
        filename=filename,
        content=content,
        doi=doi,
        title=title,
        code_number=code_number,
    )
    entry_api = up_res["entry"]
    sid = str(entry_api["source_id"])

    materials: list[dict[str, Any]] = [
        m for m in (sess.get("materials") or []) if isinstance(m, dict) and m.get("source_id") != sid
    ]
    mat_item = {
        "source_id": sid,
        "title": entry_api.get("title") or filename,
        "doi": entry_api.get("doi"),
        "pmcid": None,
        "format": str(entry_api.get("source_format") or "OTHER").lower(),
        "block_count": int(up_res.get("block_count") or 0),
        "byte_size": int(up_res.get("byte_size") or len(content)),
        "preview_snippet": str(up_res.get("preview_snippet") or ""),
        "has_pdf": bool(entry_api.get("has_pdf")),
        "readable": bool(up_res.get("readable")),
        "origin": "uploaded",
        "status_label": "本地上传已解析就绪" if up_res.get("readable") else "不可读扫描件（仅支持 PDF 预览）",
    }
    materials.insert(0, mat_item)

    cand_id = f"up_{sid}"
    cands: list[dict[str, Any]] = [
        c
        for c in (sess.get("candidate_papers") or [])
        if isinstance(c, dict) and c.get("candidate_id") != cand_id and c.get("source_id") != sid
    ]
    cands.insert(
        0,
        normalize_candidate_item(
            {
                "candidate_id": cand_id,
                "source_kind": "uploaded",
                "source": "uploaded",
                "source_id": sid,
                "title": entry_api.get("title") or filename,
                "authors": [],
                "year": None,
                "venue": "本地上传文献",
                "journal": "本地上传文献",
                "doi": entry_api.get("doi"),
                "pmcid": None,
                "arxiv_id": None,
                "oa_url": None,
                "oa_pdf_url": None,
                "sources_hit": ["local_upload"],
                "is_oa": True,
                "has_jats_xml": entry_api.get("source_format") == "XML",
                "is_oa_fulltext": bool(up_res.get("readable")),
                "fetchable_via_whitelist": bool(up_res.get("readable")),
                "oa_status_label": (
                    f"本地已上传全文（{entry_api.get('source_format')} · {up_res.get('block_count', 0)} 段）"
                    if up_res.get("readable")
                    else "不可读扫描件（无法逐字取证）"
                ),
                "relevance_reason": (
                    "用户上传的本地文献，已通过文件头核验与分段解析并挂载至本会话私有材料箱。"
                    if up_res.get("readable")
                    else (up_res.get("warning") or "扫描件无文本层，无法用于正式词项逐字取证。")
                ),
                "selected": bool(up_res.get("readable")),
            }
        ),
    )
    sync_candidates_to_workspace(dirs["session_dir"], cands)
    updated_session = update_extraction_session_record(
        data_dir,
        session_id,
        {
            "materials": materials,
            "candidate_papers": cands,
        },
    )
    return {
        **up_res,
        "material": mat_item,
        "session": updated_session,
    }


def delete_ontology_build_session(data_dir: Path, session_id: str) -> None:
    """Delete a non-running ontology-building session."""
    sess = get_extraction_session_record(data_dir, session_id, include_messages=False)
    if sess.get("status") in ("searching", "extracting"):
        raise ExtractionSessionStateError("该建本体会话当前正在执行中，无法删除。")
    delete_extraction_session_record(data_dir, session_id)
