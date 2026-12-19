"""Read-only domain literature and pure business terminology catalog generator for QA sessions."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import (
    module_label,
    normalize_module_id,
)
from workbench.meta_schema.models import LiteratureManifestEntry, OntologyBundle
from workbench.qa_engine.graph_explorer import (
    _resolve_evidence_list,
    clean_source_note,
    is_placeholder_source,
)
from workbench.qa_engine.graph_loader import (
    classify_domain_bundle_readonly,
    load_optional_bundle,
    read_domain_display_name,
    safe_domain_dir,
)
from workbench.qa_engine.literature_reader import read_domain_literature_manifest
from workbench.qa_engine.module_guard import render_panorama_overview_catalog_layer

_META_MODULES = frozenset(
    {
        "来源与知识",
        "规范来源",
        "量值与测量",
        "参数计量",
        "属性",
        "对象",
        "活动",
        "条件",
    }
)

_META_CODES = frozenset(
    {
        "EvidenceFragment",
        "Document",
        "QuantityRecord",
        "Unit",
        "StatisticalSummary",
        "UncertaintyRecord",
        "ParameterDefinition",
        "QuantityKindConcept",
        "DimensionSignature",
        "ParameterRequirement",
        "StandardEdition",
        "StandardClause",
        "ScientificClaim",
        "StandardReferenceRecord",
        "SoftwareVersion",
        "ModelArtifact",
        "LotMembershipRecord",
        "RequirementChoiceGroup",
        "NumericComparisonRule",
        "Organization",
        "OrderAgreement",
    }
)

_META_NAME_KEYWORDS = (
    "证据片段",
    "来源文档",
    "量及结果记录",
    "量值表示",
    "参数定义",
    "量纲签名",
    "标准转引",
    "研究结论陈述",
)

_CAMEL_OR_META_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:TBox|ABox|EvidenceFragment|QuantityRecord|ParameterDefinition|[A-Z][a-z]+(?:[A-Z][A-Za-z0-9]+)+|E[0-9a-f]{9,12})(?![A-Za-z0-9_])"
)
_YEAR_HINT_RE = re.compile(r"(?:19[7-9]\d|20[0-2]\d)")


def _resolve_parsed_file_path(
    data_dir: Path, domain_id: str, entry: LiteratureManifestEntry
) -> Path | None:
    if entry.inclusion_status != "included" or not entry.parsed_rel_path:
        return None
    raw_rel = Path(entry.parsed_rel_path)
    if raw_rel.is_absolute():
        return None
    data_real = data_dir.resolve()
    ddir = safe_domain_dir(data_real, domain_id).resolve()
    parsed_root = (ddir / "parsed").resolve()
    cand = (data_real / raw_rel).resolve()
    if not cand.is_file():
        cand = (ddir / raw_rel).resolve()
    if not cand.is_relative_to(parsed_root) or not cand.is_file():
        return None
    return cand


def _clean_business_definition(raw_def: str, max_chars: int = 92) -> str:
    txt = re.sub(r"\s+", " ", (raw_def or "").strip())
    if not txt:
        return ""
    txt = _CAMEL_OR_META_RE.sub("", txt)
    txt = re.sub(r"\(\s*\)|（\s*）", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ；;，,")
    if len(txt) > max_chars:
        return txt[: max_chars - 1].rstrip() + "…"
    return txt


def _escape_md_cell(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "").replace("|", "/")).strip()


def _is_meta_or_skeleton_term(
    term: Any,
    placeholder_ids: set[str],
    doi_by_src: dict[str, str],
) -> bool:
    code = str(getattr(term, "code", "") or "").strip()
    name = str(getattr(term, "name", "") or "").strip()
    mod = str(getattr(term, "module", "") or "").strip()
    if code in _META_CODES or mod in _META_MODULES:
        return True
    if any(kw in name for kw in _META_NAME_KEYWORDS):
        return True
    evs = [
        ev
        for ev in _resolve_evidence_list(term, doi_by_src)
        if ev.get("source_id") not in placeholder_ids
    ]
    note = clean_source_note(getattr(term, "source_note", "") or "", placeholder_ids)
    # Exclude pure S0 placeholder upper-ontology classes with zero domain literature backing
    if not evs and not note and not getattr(term, "units", None):
        return True
    return False


def _format_term_source_clues(
    term: Any,
    placeholder_ids: set[str],
    doi_by_src: dict[str, str],
    readable_ids: set[str],
) -> str:
    evs = [
        ev
        for ev in _resolve_evidence_list(term, doi_by_src)
        if ev.get("source_id") not in placeholder_ids
    ]
    clues: list[str] = []
    seen: set[tuple[str, str]] = set()
    for ev in evs:
        sid = str(ev.get("source_id") or "").strip()
        loc = str(ev.get("location") or "").strip()
        if not sid:
            continue
        key = (sid, loc)
        if key in seen:
            continue
        seen.add(key)
        tag = f"{sid}"
        if loc:
            tag += f" ({loc})"
        if sid not in readable_ids:
            tag += " [仅题录/标准号]"
        clues.append(tag)
        if len(clues) >= 3:
            break
    if clues:
        return "；".join(clues)
    note = clean_source_note(getattr(term, "source_note", "") or "", placeholder_ids)
    return _clean_business_definition(note, 48)


def _render_domain_section(
    data_dir: Path,
    domain_id: str,
    version: str,
    display_name: str,
    module_id: str = "",
) -> str:
    manifest = read_domain_literature_manifest(data_dir, domain_id)
    bundle: OntologyBundle | None = load_optional_bundle(data_dir, domain_id, version)
    norm_mid = normalize_module_id(module_id) or ""
    allowed_codes: set[str] | None = None
    allowed_source_ids: set[str] | None = None
    if norm_mid and bundle is not None:
        assignments, _primary, _counts = classify_domain_bundle_readonly(
            data_dir, domain_id, bundle
        )
        allowed_codes = {c for c, mids in assignments.items() if norm_mid in mids}
        ph_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
        cited: set[str] = set()
        for grp in (bundle.entity_types, bundle.relation_types, bundle.properties, bundle.parameter_catalog):
            for term in grp:
                if term.lifecycle_status == "deprecated" or term.code not in allowed_codes:
                    continue
                for ev in term.evidence:
                    if ev.source_id and ev.source_id not in ph_ids:
                        cited.add(ev.source_id)
        allowed_source_ids = cited
        heading = f"## 二、当前锁定范围：{display_name} · {norm_mid} {module_label(norm_mid)}（domain_id: `{domain_id}`）"
    else:
        heading = f"## 领域：{display_name}（domain_id: `{domain_id}`）"

    lines: list[str] = [heading, ""]

    readable_ids: set[str] = set()
    included_entries: list[LiteratureManifestEntry] = []
    if manifest is not None:
        all_included = [
            e for e in manifest.entries if e.inclusion_status == "included"
        ]
        if allowed_source_ids is not None:
            filtered = [
                e
                for e in all_included
                if e.source_id in allowed_source_ids
                or any(al in allowed_source_ids for al in e.alias_source_ids)
            ]
            included_entries = filtered
        else:
            included_entries = all_included

    lines.append(f"### 1. 馆藏文献索引（共 {len(included_entries)} 篇相关入库文献）")
    lines.append("")
    year_by_src: dict[str, str] = {}
    if bundle is not None:
        for s in bundle.sources:
            ym = _YEAR_HINT_RE.search(f"{s.name} {s.doi or ''} {s.local_file or ''}")
            if ym:
                year_by_src[s.id] = ym.group(0)

    if included_entries:
        ddir_parsed = (safe_domain_dir(data_dir.resolve(), domain_id) / "parsed").resolve()
        lines.append(f"- 解析全文目录（只读）：`{ddir_parsed}`")
        lines.append("")
        lines.append("| source_id | 编号/别名 | 文献标题 | 年份 / DOI | 规模/可读状态 | 解析全文路径 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for entry in included_entries:
            pfile = _resolve_parsed_file_path(data_dir, domain_id, entry)
            aliases: list[str] = []
            if entry.code_number and entry.code_number != entry.source_id:
                aliases.append(entry.code_number)
            for al in entry.alias_source_ids:
                if al and al != entry.source_id and al not in aliases:
                    aliases.append(al)
            alias_col = ", ".join(aliases[:3]) if aliases else "-"
            yr = year_by_src.get(entry.source_id) or ""
            if not yr:
                ym = _YEAR_HINT_RE.search(f"{entry.title} {entry.doi or ''}")
                yr = ym.group(0) if ym else ""
            if yr and entry.doi:
                doi_col = f"{yr} · {entry.doi}"
            elif entry.doi:
                doi_col = entry.doi
            elif yr:
                doi_col = yr
            else:
                doi_col = "-"
            if pfile is not None and entry.readable:
                readable_ids.add(entry.source_id)
                for al in entry.alias_source_ids:
                    readable_ids.add(al)
                try:
                    line_cnt = pfile.read_text(encoding="utf-8", errors="replace").count("\n") + 1
                    scale_col = f"{line_cnt} 行"
                except OSError:
                    scale_col = "可读"
                path_col = f"`{pfile}`"
            else:
                scale_col = "扫描件/无解析文本"
                path_col = "-"
            lines.append(
                f"| `{_escape_md_cell(entry.source_id)}` "
                f"| {_escape_md_cell(alias_col)} "
                f"| {_escape_md_cell(entry.title)} "
                f"| {_escape_md_cell(doi_col)} "
                f"| {scale_col} "
                f"| {path_col} |"
            )
        lines.append("")
    else:
        lines.append("当前领域暂无已入库解析全文文献。")
        lines.append("")

    if bundle is None:
        return "\n".join(lines)

    placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
    doi_by_src = {s.id: s.doi for s in bundle.sources if s.doi}
    entity_name_by_code = {
        e.code: e.name
        for e in bundle.entity_types
        if e.lifecycle_status != "deprecated"
        and e.code not in _META_CODES
        and (e.module or "") not in _META_MODULES
    }

    # Group business concepts by domain module
    grouped_entities: dict[str, list[str]] = {}
    for ent in bundle.entity_types:
        if ent.lifecycle_status == "deprecated":
            continue
        if allowed_codes is not None and ent.code not in allowed_codes:
            continue
        if _is_meta_or_skeleton_term(ent, placeholder_ids, doi_by_src):
            continue
        mod_label = _clean_business_definition(ent.module or "核心概念", 40) or "核心概念"
        parent_cn = (
            _clean_business_definition(entity_name_by_code.get(ent.parent or "", ""), 40)
            if ent.parent
            else ""
        )
        clean_ent_name = _clean_business_definition(ent.name, 48) or ent.name
        head = f"**{_escape_md_cell(clean_ent_name)}**"
        if parent_cn and parent_cn != clean_ent_name:
            head += f"（属：{_escape_md_cell(parent_cn)}）"
        defn = _clean_business_definition(ent.definition)
        clues = _format_term_source_clues(ent, placeholder_ids, doi_by_src, readable_ids)
        parts = [head]
        if defn:
            parts.append(defn)
        if clues:
            parts.append(f"文献线索：{clues}")
        grouped_entities.setdefault(mod_label, []).append("- " + " — ".join(parts))

    param_rows: list[str] = []
    for param in bundle.parameter_catalog:
        if param.lifecycle_status == "deprecated":
            continue
        if allowed_codes is not None and param.code not in allowed_codes:
            continue
        if _is_meta_or_skeleton_term(param, placeholder_ids, doi_by_src):
            continue
        units_txt = "/".join(u for u in (param.units or []) if u)
        clean_param_name = _clean_business_definition(param.name, 48) or param.name
        head = f"**{_escape_md_cell(clean_param_name)}**"
        if units_txt:
            head += f"（单位：{_escape_md_cell(units_txt)}）"
        defn = _clean_business_definition(param.definition, 76)
        clues = _format_term_source_clues(param, placeholder_ids, doi_by_src, readable_ids)
        parts = [head]
        if defn:
            parts.append(defn)
        if clues:
            parts.append(f"文献线索：{clues}")
        param_rows.append("- " + " — ".join(parts))

    lines.append("### 2. 领域业务术语与文献线索速查")
    lines.append("")
    for mod_label, items in grouped_entities.items():
        lines.append(f"#### {mod_label}")
        lines.extend(items)
        lines.append("")
    if param_rows:
        lines.append("#### 关键工艺参数与性能指标")
        lines.extend(param_rows)
        lines.append("")

    return "\n".join(lines)


def build_session_catalog_markdown(
    data_dir: Path,
    scopes: list[dict[str, str]],
) -> str:
    """Generate two-layer pure domain-knowledge `CATALOG.md` text for 1..N locked scopes."""
    header = [
        "# 领域知识库馆藏导航目录（只读 CATALOG.md）",
        "",
        "使用说明：",
        "1. 第一层为全平台全景八模块职责边界与已建/未建覆盖总览，用于判定跨模块问题是否归属当前会话范围；",
        "2. 第二层为当前锁定范围内的馆藏文献与业务术语线索，先定位 `source_id` 与 `parsed/*.md` 路径，再用 `rg -n` / `sed -n` 精读原文段落与具体技术数值；",
        "3. 标记 `[仅题录/标准号]` 的来源未随包附带解析全文，优先在具备 `parsed/*.md` 路径的馆藏手册/论文中核查原文；",
        "4. 下方术语表仅作行业概念与文献页码导航，作答时直接阐述行业知识本身，切勿提及知识库结构或内部字段。",
        "",
    ]
    overview_layer = render_panorama_overview_catalog_layer(data_dir, scopes)
    sections: list[str] = []
    for sc in scopes:
        did = str(sc.get("domain_id") or "").strip()
        if not did:
            continue
        ver = str(sc.get("version") or "").strip()
        mid = str(sc.get("module_id") or "").strip()
        dname = str(
            sc.get("display_name")
            or sc.get("domain_name")
            or read_domain_display_name(data_dir, did, did)
        ).strip()
        sections.append(_render_domain_section(data_dir, did, ver, dname, module_id=mid))
    return "\n".join(header + overview_layer + sections).rstrip() + "\n"


def write_session_catalog(
    data_dir: Path,
    session_dir: Path,
    scopes: list[dict[str, str]],
) -> Path:
    """Write `CATALOG.md` into `session_dir` (refusing symlink replacement)."""
    session_dir.mkdir(parents=True, exist_ok=True)
    target = session_dir / "CATALOG.md"
    if target.is_symlink():
        target.unlink()
    content = build_session_catalog_markdown(data_dir, scopes)
    target.write_text(content, encoding="utf-8")
    return target
