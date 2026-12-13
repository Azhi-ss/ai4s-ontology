"""Multi-turn conversational ontology-building session service (2-stage paper selection, direct bypass, FreeHand continuation, private draft & gated submission)."""

from __future__ import annotations

from collections import Counter
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any, Callable, Literal
import uuid

import httpx

from workbench.actor import ActorContext
from workbench.extraction.academic_search import (
    fetch_academic_fulltext,
    parallel_academic_search,
)
from workbench.extraction.job_manager import (
    SANDBOX_CLI_SRC,
    STAGE_LABELS,
    ExtractionLockConflictError,
    ExtractionMode,
    _build_stub_draft_payload,
    _extract_clean_verbatim_quotes_from_workspace,
    _prepare_freehand_extraction_agent,
    _truthy_env,
    build_cold_start_first_message,
    build_incremental_first_message,
    extraction_job_manager,
    resolve_extraction_llm,
)
from workbench.extraction.literature_service import (
    LiteratureUploadValidationError,
    archive_cited_workspace_papers,
    stage_session_uploaded_literature,
    validate_domain_slug,
)
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
    validate_safe_source_id,
)
from workbench.extraction.review_bridge import (
    ExtractionLoopbackBridge,
    _extract_json_object,
    evaluate_and_review_draft,
)
from workbench.extraction.session_store import (
    DEFAULT_METRICS,
    append_extraction_session_message,
    create_extraction_session_record,
    delete_extraction_session_record,
    get_extraction_session_dirs,
    get_extraction_session_record,
    list_extraction_session_records,
    update_extraction_session_record,
    validate_extraction_session_id,
)
from workbench.governance.release_service import (
    GateBlockedError,
    _prune_excluded_codes_from_draft,
    collect_historical_codes,
    submit_or_update_draft,
)
from workbench.governance.store import (
    domain_dir,
    list_domains,
    list_release_versions,
    load_domain_corpus,
    read_domain_meta,
    read_literature_manifest,
    read_release_bundle,
    utc_now_iso,
)
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.diff_engine import compute_patch, sync_gate_mutations_to_draft
from workbench.meta_schema.models import (
    GateReport,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    OntologyPatch,
    TopicDraftBundle,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.meta_schema.verbatim_matcher import ParsedDocument, parse_structured_markdown
from workbench.plugin_host.bundle_importer import (
    build_draft_from_studio_directory,
    build_empty_baseline_bundle,
    ensure_cold_start_domain_baseline,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig

TurnAction = Literal["auto", "search_only", "start_extraction", "refine"]
EventCallback = Callable[[str, dict[str, Any]], None]

SESSION_STAGE_LABELS: dict[str, str] = {
    **STAGE_LABELS,
    "idle": "待输入建模议题",
    "planning_search": "分析建模目标与检索策略中",
    "awaiting_selection": "候选文献已就绪（待确认选文）",
    "refining_freehand": "FreeHand 续接上下文原位精修中",
    "draft_ready": "会话私有草稿已就绪（可继续口头精修或提交待审）",
    "submitted": "已提交至「变更与发版」待审队列",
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
    ("钙钛矿", "perovskite solar cell crystallization passivation film", "perovskite"),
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
    did = validate_domain_slug(domain_id)
    existing_versions = [v for v in list_release_versions(data_dir, did) if v != "0.0.0"]
    if existing_versions:
        raise ValueError(
            f"领域 {did!r} 已存在正式发布版本 {existing_versions[-1]!r}，请切换为「已有领域增量」模式。"
        )
    return did


def create_ontology_build_session(
    data_dir: Path,
    *,
    actor: ActorContext,
    mode: ExtractionMode = "incremental",
    domain_id: str | None = None,
    domain_name: str | None = None,
    baseline_version: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Create a new multi-turn ontology-building session (`incremental` or `cold_start`)."""
    if mode == "incremental":
        did, dname, bver, _bundle = _resolve_incremental_target(
            data_dir, domain_id, baseline_version
        )
    elif mode == "cold_start":
        raw_did = (domain_id or "").strip()
        did = _validate_explicit_cold_start_slug(data_dir, raw_did) if raw_did else ""
        dname = (domain_name or "").strip()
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
        created_by=actor.name,
        target_locked=False,
    )


def patch_ontology_build_session(
    data_dir: Path,
    session_id: str,
    *,
    mode: ExtractionMode | None = None,
    domain_id: str | None = None,
    domain_name: str | None = None,
    baseline_version: str | None = None,
    title: str | None = None,
    selected_candidate_ids: list[str] | None = None,
    excluded_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Update session target (only before first message locks target), title, selected papers, or excluded term codes."""
    existing = get_extraction_session_record(data_dir, session_id)
    locked = bool(existing["target_locked"]) or int(existing.get("message_count") or 0) > 0

    wants_target_change = False
    if mode is not None and mode != existing["mode"]:
        wants_target_change = True
    if domain_id is not None and domain_id.strip() != existing["domain_id"]:
        wants_target_change = True
    if domain_name is not None and domain_name.strip() != existing["domain_name"]:
        wants_target_change = True
    if baseline_version is not None and baseline_version.strip() != existing["baseline_version"]:
        wants_target_change = True

    if locked and wants_target_change:
        raise ExtractionTargetLockedError(
            "该建本体会话已在发送首条消息后锁定建模目标与基线版本，不可中途更改；请新建会话切换目标领域。"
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
                }
            )
            if existing["is_default_title"] and title is None:
                updates["title"] = f"{dname} 增量建模"
        elif next_mode == "cold_start":
            raw_did = (
                domain_id.strip()
                if domain_id is not None
                else (existing["domain_id"] if existing["mode"] == "cold_start" else "")
            )
            did = _validate_explicit_cold_start_slug(data_dir, raw_did) if raw_did else ""
            dname = (
                domain_name.strip()
                if domain_name is not None
                else (existing["domain_name"] if existing["mode"] == "cold_start" else "")
            )
            updates.update(
                {
                    "mode": "cold_start",
                    "domain_id": did,
                    "domain_name": dname,
                    "baseline_version": "0.0.0",
                }
            )
            if existing["is_default_title"] and title is None:
                updates["title"] = f"{dname or '新领域'} 冷启动建模"
        else:
            raise ValueError(f"不支持的建模模式：{next_mode!r}")

    if title is not None and title.strip():
        updates["title"] = title.strip()
        updates["is_default_title"] = False

    if selected_candidate_ids is not None:
        sel_set = {c.strip() for c in selected_candidate_ids if isinstance(c, str) and c.strip()}
        cands = copy.deepcopy(existing.get("candidate_papers") or [])
        for c in cands:
            if isinstance(c, dict):
                c["selected"] = str(c.get("candidate_id") or "") in sel_set
        updates["candidate_papers"] = cands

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

    up_res = stage_session_uploaded_literature(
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
        {
            "candidate_id": cand_id,
            "source_kind": "uploaded",
            "source_id": sid,
            "title": entry_api.get("title") or filename,
            "authors": [],
            "year": None,
            "journal": "本地上传文献",
            "doi": entry_api.get("doi"),
            "pmcid": None,
            "arxiv_id": None,
            "oa_pdf_url": None,
            "sources_hit": ["local_upload"],
            "is_oa": True,
            "has_jats_xml": entry_api.get("source_format") == "XML",
            "fetchable_via_whitelist": bool(up_res.get("readable")),
            "oa_status_label": (
                f"本地已上传全文（{entry_api.get('source_format')} · {up_res.get('block_count', 0)} 段）"
                if up_res.get("readable")
                else "不可读扫描件（无法逐字取证）"
            ),
            "recommendation_reason": (
                "用户上传的本地文献，已通过文件头核验与分段解析并挂载至本会话私有材料箱。"
                if up_res.get("readable")
                else (up_res.get("warning") or "扫描件无文本层，无法用于正式词项逐字取证。")
            ),
            "selected": bool(up_res.get("readable")),
        },
    )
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


def _is_direct_bypass_utterance(text: str, *, has_uploaded_materials: bool) -> bool:
    """Detect whether the user's first message explicitly requests skipping selection wait (`直通旁路`)."""
    t = (text or "").strip().lower()
    if not t:
        return False
    direct_phrases = (
        "直接抽",
        "全自动",
        "自己挑论文",
        "你自己挑",
        "一步跑完",
        "不用等我确认",
        "无需确认",
        "跳过选文",
        "直接跑完初稿",
        "直接出初稿",
        "直接建本体",
        "直接生成草稿",
    )
    if any(p in t for p in direct_phrases):
        return True
    if has_uploaded_materials:
        upload_direct_phrases = (
            "按上传",
            "基于上传",
            "根据上传",
            "抽这篇",
            "从这篇",
            "根据这篇",
            "用这篇",
            "抽完给我看",
            "开始建本体",
            "开始抽取",
        )
        if any(p in t for p in upload_direct_phrases):
            return True
    return False


def _is_selection_confirmation_utterance(text: str) -> bool:
    """Detect whether an `awaiting_selection` reply confirms starting ontology extraction vs continuing paper search/discussion."""
    t = (text or "").strip().lower()
    if not t:
        return False
    discussion_only_markers = (
        "再搜",
        "补搜",
        "重搜",
        "换一批",
        "换个关键词",
        "有没有关于",
        "先别抽",
        "暂不抽",
        "不要开始",
    )
    confirm_markers = (
        "确认选文",
        "确认并开始",
        "开始建本体",
        "开始抽取",
        "开抽",
        "直接抽",
        "跑吧",
        "抽吧",
        "生成草稿",
        "出初稿",
        "就用这",
        "就按这",
        "可以开始",
        "没问题，开始",
    )
    if any(cm in t for cm in confirm_markers):
        return True
    if any(dm in t for dm in discussion_only_markers):
        return False
    short_confirms = {"确认", "可以", "好的", "没问题", "行", "ok", "yes", "go", "开始"}
    cleaned = re.sub(r"[，。！？!.,\s]+", "", t)
    return cleaned in short_confirms


def classify_session_turn_intent(
    session: dict[str, Any],
    *,
    user_text: str,
    action: TurnAction = "auto",
    direct_bypass: bool = False,
) -> Literal["paper_selection", "start_extraction", "refine"]:
    """Route a user message turn into fast paper selection, initial extraction, or multi-turn FreeHand refinement."""
    if action == "search_only":
        return "paper_selection"
    if session.get("has_private_draft"):
        return "refine"
    if action == "refine":
        return "refine" if session.get("has_private_draft") else "start_extraction"
    if action == "start_extraction" or direct_bypass:
        return "start_extraction"

    has_uploads = any(
        isinstance(m, dict) and m.get("readable") for m in (session.get("materials") or [])
    )
    if session.get("status") == "idle":
        if _is_direct_bypass_utterance(user_text, has_uploaded_materials=has_uploads):
            return "start_extraction"
        return "paper_selection"

    if _is_selection_confirmation_utterance(user_text):
        return "start_extraction"
    return "paper_selection"


def _plan_academic_search_queries(
    *,
    user_text: str,
    domain_name: str,
    mode: str,
    existing_topic: str,
    runtime_llm: RuntimeLlmConfig | None,
    request_extra: dict[str, Any] | None,
    use_stub: bool,
) -> dict[str, Any]:
    """Generate English 4-source search queries and modeling scope boundary summary (fast 1-shot LLM or deterministic fallback)."""
    combined = f"{domain_name} {existing_topic} {user_text}".strip()

    # Fast online planning call when LLM is available (~1.5s, strictly bounded timeout)
    if (
        not use_stub
        and runtime_llm is not None
        and runtime_llm.online
        and runtime_llm.api_key
        and runtime_llm.base_url
    ):
        sys_msg = (
            "你是材料与科学行业本体（TBox）文献检索规划助手。根据用户的中文或英文建模议题，输出紧凑 JSON："
            '{"queries":["1到2条高召回英文学术检索式（3-7个英文核心专业词，不要布尔括号堆砌）"],'
            '"inferred_domain_name":"简洁中文领域名（如钛合金、固态电解质）",'
            '"topic_summary":"一句话建模议题摘要（不超过50字）",'
            '"scope_boundary":"拟建TBox概念范围与排除边界（明确只建通用对象/工艺/表征/指标类，排除具体样品编号、炉批号与单次实测值，不超过120字）"}。'
            "只返回合法 JSON。"
        )
        usr_msg = (
            f"模式：{mode}\n当前领域名：{domain_name or '待归纳'}\n"
            f"已有议题：{existing_topic or '无'}\n用户本轮输入：{user_text}"
        )
        try:
            with httpx.Client(timeout=14.0) as client:
                resp = client.post(
                    runtime_llm.base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {runtime_llm.api_key}"},
                    json={
                        "model": runtime_llm.model,
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": usr_msg},
                        ],
                        "temperature": 0.1,
                        "max_tokens": 512,
                        **(request_extra or {}),
                    },
                )
                if resp.status_code == 200:
                    content = (
                        ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content")
                        or ""
                    )
                    parsed = _extract_json_object(content)
                    raw_qs = [
                        str(q).strip()
                        for q in (parsed.get("queries") or [])
                        if isinstance(q, str) and str(q).strip()
                    ]
                    if raw_qs:
                        return {
                            "queries": raw_qs[:2],
                            "inferred_domain_name": str(
                                parsed.get("inferred_domain_name") or domain_name or ""
                            ).strip(),
                            "topic_summary": str(
                                parsed.get("topic_summary") or existing_topic or user_text[:60]
                            ).strip(),
                            "scope_boundary": str(
                                parsed.get("scope_boundary")
                                or "聚焦可复用工艺工序、结构特征、表征活动与物理单位指标类（TBox），排除具体试样批次与单次实验数值。"
                            ).strip(),
                        }
        except Exception:  # noqa: BLE001
            pass

    # Deterministic keyword planner fallback
    queries: list[str] = []
    for cn_kw, en_q, _slug in _CN_EN_TOPIC_HINTS:
        if cn_kw in combined:
            queries.append(en_q)
            if len(queries) >= 2:
                break

    ascii_phrases = re.findall(r"[A-Za-z][A-Za-z0-9\-/+]{2,}(?:\s+[A-Za-z][A-Za-z0-9\-/+]{2,})*", user_text)
    if ascii_phrases:
        en_joined = " ".join(ascii_phrases[:4]).strip()
        if en_joined and en_joined not in queries:
            queries.insert(0, en_joined)

    if not queries:
        queries.append(f"{domain_name or 'materials'} processing microstructure characterization")

    return {
        "queries": queries[:2],
        "inferred_domain_name": domain_name,
        "topic_summary": (existing_topic or user_text.strip())[:72],
        "scope_boundary": (
            f"围绕「{(existing_topic or user_text.strip())[:48]}」构建通用工艺/结构/表征概念与带单位指标目录（TBox），"
            "排除具体样品编号、商用设备型号及单次实验测量值。"
        ),
    }


def _describe_oa_status(cand: dict[str, Any]) -> str:
    if cand.get("source_kind") == "uploaded":
        return str(cand.get("oa_status_label") or "本地已上传全文")
    if cand.get("has_jats_xml") and cand.get("pmcid"):
        return f"PMC JATS XML 全文直取 ({cand['pmcid']})"
    if cand.get("fetchable_via_whitelist") and cand.get("oa_pdf_url"):
        return "白名单 OA PDF 全文可拉取"
    if cand.get("fetchable_via_whitelist") and cand.get("arxiv_id"):
        return f"arXiv OA PDF 可拉取 ({cand['arxiv_id']})"
    if cand.get("already_in_manifest") and cand.get("manifest_inclusion_status") == "included":
        return f"领域库内已收录全文 ({cand.get('manifest_source_id')})"
    if cand.get("is_oa"):
        return "开放获取（非白名单直链，建议上传 PDF/XML）"
    return "仅元数据（闭源或无直链，需上传本地全文）"


def _build_recommendation_reason(cand: dict[str, Any], topic_summary: str) -> str:
    sources_str = " / ".join(cand.get("sources_hit") or []) or "学术源"
    if cand.get("has_jats_xml") and cand.get("pmcid"):
        return f"由 {sources_str} 召回，具备 Europe PMC 标准结构化 JATS XML 全文，可直接按章节段落提取逐字原句支撑「{topic_summary[:26]}」。"
    if cand.get("fetchable_via_whitelist"):
        return f"由 {sources_str} 召回，开放获取全文可通过平台学术白名单直接拉取并核验文件头，适合作为实证概念与单位依据。"
    if cand.get("already_in_manifest") and cand.get("manifest_inclusion_status") == "included":
        return f"已收录于当前领域正式文献库（{cand.get('manifest_source_id')}），具备现成分段解析全文。"
    return f"由 {sources_str} 召回的相关文献元数据；因无白名单开放全文直链，默认不勾选自动拉取（如有本地 PDF 可回形针上传）。"


def _apply_natural_language_selection_adjustments(
    user_text: str,
    candidates: list[dict[str, Any]],
) -> bool:
    """Apply natural-language paper selection tweaks like '去掉第2篇' / '只留第1篇' / '选上第3篇'."""
    t = (user_text or "").strip()
    changed = False

    only_m = re.findall(r"只(?:留|选|保留|用)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    if only_m:
        nums = {int(n) for seg in only_m for n in re.findall(r"\d+", seg)}
        if nums:
            for idx, c in enumerate(candidates, start=1):
                c["selected"] = idx in nums
            return True

    drop_m = re.findall(r"(?:去掉|取消|不要|删掉|剔除)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    for seg in drop_m:
        for n_str in re.findall(r"\d+", seg):
            idx = int(n_str) - 1
            if 0 <= idx < len(candidates):
                candidates[idx]["selected"] = False
                changed = True

    add_m = re.findall(r"(?:加上|选上|勾选|保留|纳入)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    for seg in add_m:
        for n_str in re.findall(r"\d+", seg):
            idx = int(n_str) - 1
            if 0 <= idx < len(candidates):
                candidates[idx]["selected"] = True
                changed = True

    return changed


def _run_paper_selection_turn(
    *,
    data_dir: Path,
    session: dict[str, Any],
    user_text: str,
    selected_candidate_ids: list[str] | None,
    use_stub: bool,
    emit: EventCallback,
) -> dict[str, Any]:
    """Execute a fast paper search & candidate selection turn (`awaiting_selection`, no long FreeHand run)."""
    sid = str(session["session_id"])
    t0 = time.monotonic()
    emit("stage", {"stage": "planning_search", "stage_label": SESSION_STAGE_LABELS["planning_search"]})

    runtime_llm: RuntimeLlmConfig | None = None
    request_extra: dict[str, Any] = {}
    if not use_stub:
        runtime_llm, request_extra = resolve_extraction_llm(data_dir)

    mode = str(session["mode"])
    did = str(session["domain_id"] or "").strip()
    dname = str(session["domain_name"] or "").strip()
    bver = str(session["baseline_version"] or ("0.0.0" if mode == "cold_start" else ""))

    plan = _plan_academic_search_queries(
        user_text=user_text,
        domain_name=dname,
        mode=mode,
        existing_topic=str(session.get("topic_summary") or ""),
        runtime_llm=runtime_llm,
        request_extra=request_extra,
        use_stub=use_stub,
    )

    if mode == "cold_start":
        if not dname and plan.get("inferred_domain_name"):
            dname = str(plan["inferred_domain_name"]).strip()
        if not did or not dname:
            inferred_did, inferred_dname = _infer_cold_start_domain_heuristic(
                data_dir, user_text, dname
            )
            did = did or inferred_did
            dname = dname or inferred_dname
        bver = "0.0.0"

    existing_cands = [
        copy.deepcopy(c) for c in (session.get("candidate_papers") or []) if isinstance(c, dict)
    ]
    if selected_candidate_ids is not None:
        sel_set = {c.strip() for c in selected_candidate_ids if c and c.strip()}
        for c in existing_cands:
            c["selected"] = str(c.get("candidate_id") or "") in sel_set

    # Check if the user is purely toggling numbered items on an already-populated candidate list without asking to search
    is_pure_toggle = (
        session.get("status") == "awaiting_selection"
        and len(existing_cands) > 0
        and not any(k in user_text for k in ("搜", "查", "检索", "search", "换一批", "补充"))
        and _apply_natural_language_selection_adjustments(user_text, existing_cands)
    )

    manifest = read_literature_manifest(data_dir, did) if did else None
    searched_queries_info: list[str] = []

    if is_pure_toggle:
        merged_cands = existing_cands
    else:
        emit(
            "stage",
            {
                "stage": "searching_papers",
                "stage_label": f"四源并行学术检索中（{'；'.join(plan['queries'])}）",
            },
        )
        uploaded_cands = [c for c in existing_cands if c.get("source_kind") == "uploaded"]
        prev_search_cands = [c for c in existing_cands if c.get("source_kind") != "uploaded"]
        seen_keys: set[str] = set()
        for uc in uploaded_cands:
            key = str(uc.get("doi") or uc.get("source_id") or uc.get("title") or "").lower()
            if key:
                seen_keys.add(key)

        fresh_search_cands: list[dict[str, Any]] = []
        for q in plan["queries"]:
            s_res = parallel_academic_search(
                q,
                limit=6,
                manifest=manifest,
                stub_mode=use_stub,
            )
            searched_queries_info.append(f"`{q}`（召回 {s_res.get('deduplicated_count', 0)} 篇）")
            for raw_item in s_res.get("results") or []:
                if not isinstance(raw_item, dict):
                    continue
                if raw_item.get("manifest_inclusion_status") == "excluded_pending_review":
                    continue
                dedup_key = str(
                    raw_item.get("doi")
                    or raw_item.get("pmcid")
                    or raw_item.get("arxiv_id")
                    or raw_item.get("title")
                    or ""
                ).strip().lower()
                if not dedup_key or dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                cid_hash = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:8]
                can_fetch = bool(
                    raw_item.get("fetchable_via_whitelist")
                    or (
                        raw_item.get("already_in_manifest")
                        and raw_item.get("manifest_inclusion_status") == "included"
                    )
                )
                card = {
                    "candidate_id": f"cand_{cid_hash}",
                    "source_kind": (
                        "domain"
                        if raw_item.get("already_in_manifest")
                        and raw_item.get("manifest_inclusion_status") == "included"
                        else "search"
                    ),
                    "source_id": raw_item.get("manifest_source_id"),
                    "title": raw_item.get("title") or "Untitled Article",
                    "authors": list(raw_item.get("authors") or [])[:4],
                    "year": raw_item.get("year"),
                    "journal": raw_item.get("journal") or "",
                    "doi": raw_item.get("doi"),
                    "pmcid": raw_item.get("pmcid"),
                    "arxiv_id": raw_item.get("arxiv_id"),
                    "oa_pdf_url": raw_item.get("oa_pdf_url"),
                    "sources_hit": list(raw_item.get("sources_hit") or []),
                    "is_oa": bool(raw_item.get("is_oa")),
                    "has_jats_xml": bool(raw_item.get("has_jats_xml")),
                    "fetchable_via_whitelist": can_fetch,
                    "oa_status_label": _describe_oa_status(raw_item),
                    "recommendation_reason": _build_recommendation_reason(
                        raw_item, str(plan["topic_summary"])
                    ),
                    "selected": False,
                }
                fresh_search_cands.append(card)

        # Keep previously selected search candidates if this was a supplementary search ("补搜/再搜")
        is_supplementary = session.get("status") == "awaiting_selection" and any(
            k in user_text for k in ("补搜", "再搜", "另外", "加上", "补充")
        )
        kept_prev: list[dict[str, Any]] = []
        if is_supplementary:
            for pc in prev_search_cands:
                if pc.get("selected"):
                    pkey = str(
                        pc.get("doi") or pc.get("pmcid") or pc.get("arxiv_id") or pc.get("title") or ""
                    ).strip().lower()
                    if pkey not in {
                        str(
                            fc.get("doi") or fc.get("pmcid") or fc.get("arxiv_id") or fc.get("title") or ""
                        ).strip().lower()
                        for fc in fresh_search_cands
                    }:
                        kept_prev.append(pc)

        # Auto-select top 2~3 fetchable OA candidates (preferring JATS XML fulltext first)
        fresh_search_cands.sort(
            key=lambda c: (
                1 if c.get("has_jats_xml") else 0,
                1 if c.get("fetchable_via_whitelist") else 0,
                int(c.get("year") or 0),
            ),
            reverse=True,
        )
        target_auto_pick = 3 if mode == "cold_start" else 2
        auto_picked = sum(1 for uc in uploaded_cands if uc.get("selected")) + len(kept_prev)
        for fc in fresh_search_cands:
            if fc.get("fetchable_via_whitelist") and auto_picked < target_auto_pick:
                fc["selected"] = True
                auto_picked += 1

        merged_cands = uploaded_cands + kept_prev + fresh_search_cands[:8]
        _apply_natural_language_selection_adjustments(user_text, merged_cands)

    selected_count = sum(1 for c in merged_cands if c.get("selected"))
    fetchable_count = sum(1 for c in merged_cands if c.get("fetchable_via_whitelist"))
    elapsed_s = round(time.monotonic() - t0, 2)

    topic_summary = str(plan.get("topic_summary") or session.get("topic_summary") or user_text[:60])
    scope_boundary = str(plan.get("scope_boundary") or session.get("scope_boundary") or "")
    next_title = str(session["title"])
    next_is_default = bool(session["is_default_title"])
    if next_is_default:
        prefix = dname or did or "新领域"
        next_title = f"{prefix}：{topic_summary[:24]}"
        next_is_default = False

    query_line = (
        f"- **四源学术检索**：{'；'.join(searched_queries_info)}，共整理 **{len(merged_cands)} 篇**候选文献（其中 **{fetchable_count} 篇**可直接白名单拉取或已入库，当前默认勾选 **{selected_count} 篇**）。\n"
        if searched_queries_info
        else f"- **候选文献调整**：已按指令更新勾选状态（当前已勾选 **{selected_count} / {len(merged_cands)} 篇**）。\n"
    )
    target_desc = (
        f"从零建新领域「**{dname}**」（冷启动基线 `0.0.0` → `V0.1`）"
        if mode == "cold_start"
        else f"已有领域增量「**{dname}**」（锁定基线 `{bver}`）"
    )
    reply_md = (
        f"已完成目标分析与候选文献检索（耗时 {elapsed_s:.1f}s）：\n\n"
        f"- **锁定建模目标**：{target_desc}\n"
        f"- **拟建概念范围与边界**：{scope_boundary}\n"
        f"{query_line}\n"
        "请在下方候选文献卡片中核对勾选（也可继续拖拽上传本地 PDF/XML，或直接输入自然语言增删改关键词补搜）；确认无误后点击 **「确认选文并开始建本体」**（或直接回复“确认开抽”）。"
    )

    assistant_msg = append_extraction_session_message(
        data_dir,
        sid,
        role="assistant",
        turn_kind="paper_selection",
        content=reply_md,
        candidate_papers=merged_cands,
        progress_logs=[f"[{utc_now_iso()}] 候选文献检索完成，等待确认选文（已勾选 {selected_count} 篇）。"],
    )
    updated_sess = update_extraction_session_record(
        data_dir,
        sid,
        {
            "title": next_title,
            "is_default_title": next_is_default,
            "target_locked": True,
            "domain_id": did,
            "domain_name": dname,
            "baseline_version": bver,
            "status": "awaiting_selection",
            "stage": "awaiting_selection",
            "stage_label": SESSION_STAGE_LABELS["awaiting_selection"],
            "topic_summary": topic_summary,
            "scope_boundary": scope_boundary,
            "candidate_papers": merged_cands,
            "last_error": None,
        },
    )
    emit("stage", {"stage": "awaiting_selection", "stage_label": SESSION_STAGE_LABELS["awaiting_selection"]})
    return {
        "turn_kind": "paper_selection",
        "assistant_message": assistant_msg,
        "session": updated_sess,
    }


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
    direct_bypass: bool = False,
    stub_mode: bool = False,
    stub_delay_ms: int | None = None,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Process one user message turn in a multi-turn ontology-building session."""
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

    intent = classify_session_turn_intent(
        session,
        user_text=clean_text,
        action=action,
        direct_bypass=direct_bypass,
    )

    if intent == "paper_selection":
        user_msg = append_extraction_session_message(
            data_dir,
            sid,
            role="user",
            turn_kind="user",
            content=clean_text,
        )
        _emit("user_message", {"message": user_msg})
        refreshed_session = get_extraction_session_record(data_dir, sid)
        res = _run_paper_selection_turn(
            data_dir=data_dir,
            session=refreshed_session,
            user_text=clean_text,
            selected_candidate_ids=selected_candidate_ids,
            use_stub=use_stub,
            emit=_emit,
        )
        out = {
            "user_message": user_msg,
            **res,
        }
    else:
        out = _run_extraction_or_refinement_turn(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            repo_root=repo_root,
            actor=actor,
            session=session,
            user_text=clean_text,
            is_refinement=(intent == "refine"),
            selected_candidate_ids=selected_candidate_ids,
            use_stub=use_stub,
            stub_delay_ms=effective_delay_ms,
            emit=_emit,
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
) -> dict[str, Any]:
    """Validate G01–G10 (blocking dangling `excluded_codes` with 422 `GateBlockedError`), archive cited papers, and publish `draft_for_audit`."""
    sid = validate_extraction_session_id(session_id)
    session = get_extraction_session_record(data_dir, sid)
    private_draft = session.get("private_draft")
    if not isinstance(private_draft, dict) or not private_draft.get("draft"):
        raise ExtractionSessionStateError("当前会话尚未生成可提交的本体草稿，请先完成建本体抽取。")

    dirs = get_extraction_session_dirs(data_dir, sid)
    host_vault_dir = dirs["host_vault_dir"]
    studio_dir = host_vault_dir / "approved_studio_bundle"
    if not (studio_dir / "ontology.json").is_file():
        raise ExtractionSessionStateError("未找到会话私有 Studio 草稿包文件，请重新执行一轮精修生成。")

    mode = str(session["mode"])
    did = validate_domain_slug(str(session["domain_id"]))
    dname = str(session["domain_name"] or did)
    bver = str(session["baseline_version"] or ("0.0.0" if mode == "cold_start" else ""))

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
    auto_review = private_draft.get("auto_review")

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
        auto_review=auto_review,
        source_session_id=sid,
    )

    pruned_draft = (
        _prune_excluded_codes_from_draft(candidate_draft, baseline_bundle, excl_list)
        if excl_set
        else candidate_draft
    )

    # Pre-submit G01–G10 structural gate check (strictly blocks dangling dependencies with 422 BEFORE writing public draft!)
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

    # Now that pre-submit G01–G10 passed cleanly:
    # 1. Stage cold-start 0.0.0 baseline if cold_start
    if mode == "cold_start":
        ensure_cold_start_domain_baseline(
            data_dir=data_dir,
            domain_id=did,
            domain_name=dname,
            actor=actor,
            baseline_version="0.0.0",
        )

    # 2. Archive ONLY the cited papers of kept (non-excluded) terms into shared corpus & domain manifest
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

    # 3. Persist formal `draft_for_audit` into `domains/<did>/drafts/<draft_id>/`
    saved_draft, saved_patch, saved_gate, _merged = submit_or_update_draft(
        data_dir,
        did,
        pruned_draft,
        actor,
        raw_kg_payload=None if excl_set else raw_kg_payload,
    )

    now_sub = utc_now_iso()
    kept_added = sum(1 for e in saved_patch.entries if e.op == "add")
    append_extraction_session_message(
        data_dir,
        sid,
        role="assistant",
        turn_kind="system_notice",
        content=(
            f"已正式提交为待审草稿 **`{saved_draft.draft_id}`**（标签 `{saved_draft.draft_label}`，"
            f"共纳入 **{kept_added} 项**新增词项"
            f"{f'，剔除 {len(excl_set)} 项未勾选词项' if excl_set else ''}），"
            "现已进入「变更与发版」待审队列供领域负责人审定。"
        ),
    )
    updated_session = update_extraction_session_record(
        data_dir,
        sid,
        {
            "status": "submitted",
            "stage": "submitted",
            "stage_label": SESSION_STAGE_LABELS["submitted"],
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
        "archived_papers_count": len(archived_entries),
    }


def delete_ontology_build_session(data_dir: Path, session_id: str) -> None:
    """Delete a non-running ontology-building session."""
    sess = get_extraction_session_record(data_dir, session_id, include_messages=False)
    if sess.get("status") in ("searching", "extracting"):
        raise ExtractionSessionStateError("该建本体会话当前正在执行中，无法删除。")
    delete_extraction_session_record(data_dir, session_id)
