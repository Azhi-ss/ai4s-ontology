"""Deterministic structural validation gate G01–G10 + G11 hook for OntologyPatch and OntologyBundle (EXTRACTION-SPEC §7)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Iterable

from pydantic import ValidationError

from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.models import (
    BaseOntologyTerm,
    GateIssue,
    GateReport,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    MAX_BUNDLE_BYTES,
    MAX_DEFINITION_LEN,
    MAX_DOMAIN_LEN,
    MAX_EXTRACTION_RULES_LEN,
    MAX_GROUP_ITEMS,
    MAX_NAME_LEN,
    MAX_SOURCE_NOTE_LEN,
    MAX_UPSTREAM_REFS_JSON_LEN,
    MAX_VERSION_LEN,
    ModelingNotes,
    OntologyBundle,
    OntologyPatch,
    SemanticReviewer,
    TermKind,
    classify_term_adoption,
    default_project_iri,
    is_valid_code,
    is_valid_datatype,
    is_valid_iri,
    is_valid_units,
)
from workbench.meta_schema.verbatim_matcher import (
    ParsedDocument,
    VerbatimAmbiguityError,
    is_coarse_or_empty_location,
    locate_quote_in_document,
    resolve_source_id_deterministic,
)


def iter_bundle_terms(bundle: OntologyBundle) -> Iterable[tuple[TermKind, BaseOntologyTerm]]:
    """Yield `(kind, term)` across all four term collections in an OntologyBundle."""
    for entity in bundle.entity_types:
        yield "entity", entity
    for relation in bundle.relation_types:
        yield "relation", relation
    for prop in bundle.properties:
        yield "attribute", prop
    for param in bundle.parameter_catalog:
        yield "parameter", param


def _downgrade_term_to_candidate(term: BaseOntologyTerm, rule_id: str, reason: str) -> None:
    """Downgrade an unverified formal term to candidate ('待专家审定') in-place (§5.2)."""
    term.adoption_status = "设计候选，待专家审定"
    term.audit_status = f"待专家审定（{rule_id}自动降级：{reason}）"


def evaluate_structural_gate(
    baseline: OntologyBundle | None,
    patch: OntologyPatch,
    merged: OntologyBundle,
    historical_codes: dict[str, tuple[str, str]] | None = None,
    *,
    allow_auto_downgrade: bool = True,
    raw_kg_payload: dict[str, Any] | None = None,
    package_codes: set[str] | None = None,
    modeling_notes: dict[str, Any] | None = None,
    literature_manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    semantic_reviewer: SemanticReviewer | None = None,
) -> GateReport:
    """Run G01–G10 deterministic structural gate checks (plus optional G11 hook) and return GateReport."""
    issues: list[GateIssue] = []
    downgraded_codes: list[str] = []

    def add_error(
        rule_id: str, message: str, code: str | None = None, **details: object
    ) -> None:
        issues.append(
            GateIssue(
                rule_id=rule_id,
                severity="error",
                code=code,
                message=message,
                details=dict(details),
            )
        )

    def add_warning(
        rule_id: str, message: str, code: str | None = None, **details: object
    ) -> None:
        issues.append(
            GateIssue(
                rule_id=rule_id,
                severity="warning",
                code=code,
                message=message,
                details=dict(details),
            )
        )

    touched_upserts = {entry.code for entry in patch.entries if entry.op in ("add", "modify")}
    is_fresh_import = baseline is None and not patch.entries

    # ------------------------------------------------------------------
    # G01: 包头与容量上限 (format, domain/version <=100, group <=1500, entity >=1, JSON <=2MB)
    # ------------------------------------------------------------------
    if raw_kg_payload is not None:
        raw_fmt = raw_kg_payload.get("format")
        if raw_fmt != "kg-ontology-1":
            add_error(
                "G01",
                f"format 必须为 'kg-ontology-1'，实际为 {raw_fmt!r}。",
                actual_format=raw_fmt,
            )
        raw_domain = raw_kg_payload.get("domain")
        if (
            not isinstance(raw_domain, str)
            or not raw_domain.strip()
            or len(raw_domain.strip()) > MAX_DOMAIN_LEN
        ):
            add_error(
                "G01",
                f"导入包 ontology.json 的 domain 必须为非空字符串且不超过 {MAX_DOMAIN_LEN} 字。",
                field="domain",
            )
        raw_version = raw_kg_payload.get("version")
        if (
            not isinstance(raw_version, str)
            or not raw_version.strip()
            or len(raw_version.strip()) > MAX_VERSION_LEN
        ):
            add_error(
                "G01",
                f"导入包 ontology.json 的 version 必须为非空字符串且不超过 {MAX_VERSION_LEN} 字。",
                field="version",
            )
        raw_entities = raw_kg_payload.get("entity_types")
        if not isinstance(raw_entities, list) or len(raw_entities) < 1:
            add_error(
                "G01",
                "导入包 ontology.json 的 entity_types 至少需要包含 1 个实体类型。",
                group="entity_types",
            )
        for group_name in ("entity_types", "relation_types", "properties", "parameter_catalog"):
            if group_name in raw_kg_payload:
                raw_group = raw_kg_payload.get(group_name)
                if not isinstance(raw_group, list):
                    add_error(
                        "G01",
                        f"导入包 ontology.json 的 {group_name} 必须为数组。",
                        group=group_name,
                    )
                elif len(raw_group) > MAX_GROUP_ITEMS:
                    add_error(
                        "G01",
                        f"导入包 {group_name} 项数不能超过 {MAX_GROUP_ITEMS}（当前 {len(raw_group)} 项）。",
                        group=group_name,
                        count=len(raw_group),
                    )

    domain_str = (merged.domain_name or "").strip()
    if not domain_str or len(domain_str) > MAX_DOMAIN_LEN:
        add_error(
            "G01",
            f"domain 必须为非空字符串且不超过 {MAX_DOMAIN_LEN} 字（当前长度 {len(domain_str)}）。",
        )

    version_str = (merged.version or "").strip()
    if not version_str or len(version_str) > MAX_VERSION_LEN:
        add_error(
            "G01",
            f"version 必须为非空字符串且不超过 {MAX_VERSION_LEN} 字（当前长度 {len(version_str)}）。",
        )

    active_entities = [e for e in merged.entity_types if e.lifecycle_status != "deprecated"]
    if len(active_entities) < 1:
        add_error("G01", "entity_types 至少需要包含 1 个活跃实体类型。")

    for group_name, items in (
        ("entity_types", merged.entity_types),
        ("relation_types", merged.relation_types),
        ("properties", merged.properties),
        ("parameter_catalog", merged.parameter_catalog),
    ):
        active_items = [t for t in items if t.lifecycle_status != "deprecated"]
        if len(active_items) > MAX_GROUP_ITEMS:
            add_error(
                "G01",
                f"{group_name} 项数不能超过 {MAX_GROUP_ITEMS}（当前 {len(active_items)} 项）。",
                group=group_name,
                count=len(active_items),
            )

    projected_kg = export_kg_ontology_1(merged, include_deprecated=False)
    compact_bytes = len(
        json.dumps(projected_kg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    if raw_kg_payload is not None:
        raw_bytes = len(
            json.dumps(raw_kg_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        compact_bytes = max(compact_bytes, raw_bytes)
    if compact_bytes > MAX_BUNDLE_BYTES:
        add_error(
            "G01",
            f"紧凑 UTF-8 JSON 体积超过 2 MB 上限（{compact_bytes} > {MAX_BUNDLE_BYTES} 字节）。",
            byte_length=compact_bytes,
        )

    # ------------------------------------------------------------------
    # G02: 编码语法与字段长度
    # ------------------------------------------------------------------
    rules_text = merged.domain_rules or ""
    if len(rules_text) > MAX_EXTRACTION_RULES_LEN:
        add_error(
            "G02",
            f"extraction_rules / domain_rules 长度不得超过 {MAX_EXTRACTION_RULES_LEN} 字（当前 {len(rules_text)} 字）。",
            length=len(rules_text),
        )

    for _kind, term in iter_bundle_terms(merged):
        if term.lifecycle_status == "deprecated" and term.code not in touched_upserts:
            continue
        if not is_valid_code(term.code):
            add_error(
                "G02",
                f"编码 '{term.code}' 不符合 2..80 位字母开头标识符语法 ^[A-Za-z][A-Za-z0-9_]{{1,79}}$。",
                code=term.code,
            )
        name_val = (term.name or "").strip()
        if not name_val or len(name_val) > MAX_NAME_LEN:
            add_error(
                "G02",
                f"词项 '{term.code}' 的 name 必须非空且不超过 {MAX_NAME_LEN} 字。",
                code=term.code,
                field="name",
            )
        def_val = (term.definition or "").strip()
        if not def_val or len(def_val) > MAX_DEFINITION_LEN:
            add_error(
                "G02",
                f"词项 '{term.code}' 的 definition 必须非空且不超过 {MAX_DEFINITION_LEN} 字。",
                code=term.code,
                field="definition",
            )
        note_val = term.source_note or ""
        if len(note_val) > MAX_SOURCE_NOTE_LEN:
            add_error(
                "G02",
                f"词项 '{term.code}' 的 source_note 不得超过 {MAX_SOURCE_NOTE_LEN} 字。",
                code=term.code,
                field="source_note",
            )
        refs_json = json.dumps(term.upstream_refs, ensure_ascii=False, separators=(",", ":"))
        if len(refs_json) > MAX_UPSTREAM_REFS_JSON_LEN:
            add_error(
                "G02",
                f"词项 '{term.code}' 的 upstream_refs 紧凑 JSON 不得超过 {MAX_UPSTREAM_REFS_JSON_LEN} 字。",
                code=term.code,
                field="upstream_refs",
            )

    # ------------------------------------------------------------------
    # G03: 编码与 IRI 唯一及历史锁定 (缺省补项目 URN, URI 正则 <=1000, 全局唯一, 历史锁定)
    # ------------------------------------------------------------------
    seen_codes: dict[str, TermKind] = {}
    seen_iris: dict[str, str] = {}
    for kind, term in iter_bundle_terms(merged):
        if not (term.iri or "").strip():
            term.iri = default_project_iri(domain_str or merged.domain_id, term.code)

        if term.code in seen_codes:
            add_error(
                "G03",
                f"Duplicate code '{term.code}' across collections ({seen_codes[term.code]} and {kind}).",
                code=term.code,
                existing_kind=seen_codes[term.code],
                duplicate_kind=kind,
            )
        else:
            seen_codes[term.code] = kind

        norm_iri = (term.iri or "").strip()
        if not is_valid_iri(norm_iri):
            add_error(
                "G03",
                f"词项 '{term.code}' 的 IRI '{norm_iri[:120]}' 格式非法或超过 1000 字。",
                code=term.code,
                invalid_iri=norm_iri[:200],
            )
        else:
            if norm_iri in seen_iris and seen_iris[norm_iri] != term.code:
                add_error(
                    "G03",
                    f"Duplicate IRI '{norm_iri}' shared by '{seen_iris[norm_iri]}' and '{term.code}'.",
                    code=term.code,
                    duplicate_iri=norm_iri,
                    existing_code=seen_iris[norm_iri],
                )
            else:
                seen_iris[norm_iri] = term.code

    baseline_code_set: set[str] = set()
    immutable_registry: dict[str, tuple[str, str]] = {}
    if baseline is not None:
        for b_kind, b_term in iter_bundle_terms(baseline):
            baseline_code_set.add(b_term.code)
            immutable_registry[b_term.code] = (b_kind, b_term.iri)
    if historical_codes:
        immutable_registry.update(historical_codes)

    historical_iris: dict[str, str] = {}
    for h_code, (_h_kind, h_iri) in immutable_registry.items():
        if (h_iri or "").strip():
            historical_iris.setdefault(h_iri.strip(), h_code)

    for kind, term in iter_bundle_terms(merged):
        norm_iri = (term.iri or "").strip()
        if norm_iri and norm_iri in historical_iris and historical_iris[norm_iri] != term.code:
            add_error(
                "G03",
                f"IRI '{norm_iri}' already belongs to historical code '{historical_iris[norm_iri]}' and cannot be reused by '{term.code}'.",
                code=term.code,
                historical_code=historical_iris[norm_iri],
                reused_iri=norm_iri,
            )

        if term.code in immutable_registry:
            hist_kind, hist_iri = immutable_registry[term.code]
            if baseline is not None and term.code not in baseline_code_set:
                add_error(
                    "G03",
                    f"Code '{term.code}' was previously deleted from an earlier release and cannot be reused.",
                    code=term.code,
                )
            if hist_kind != kind:
                add_error(
                    "G03",
                    f"Code '{term.code}' cannot change semantic kind from '{hist_kind}' to '{kind}'.",
                    code=term.code,
                    historical_kind=hist_kind,
                    new_kind=kind,
                )
            if hist_iri and term.iri != hist_iri:
                add_error(
                    "G03",
                    f"Published IRI for code '{term.code}' is immutable ('{hist_iri}' != '{term.iri}').",
                    code=term.code,
                    historical_iri=hist_iri,
                    new_iri=term.iri,
                )

    # ------------------------------------------------------------------
    # G04: 内部与文献引用闭合 (parent/source/target/owners/replaced_by/sources/modeling-notes)
    # ------------------------------------------------------------------
    all_entity_codes = {e.code for e in merged.entity_types}
    all_term_codes = set(seen_codes.keys())
    active_by_kind: dict[TermKind, set[str]] = {
        "entity": {e.code for e in merged.entity_types if e.lifecycle_status != "deprecated"},
        "relation": {r.code for r in merged.relation_types if r.lifecycle_status != "deprecated"},
        "attribute": {p.code for p in merged.properties if p.lifecycle_status != "deprecated"},
        "parameter": {
            p.code for p in merged.parameter_catalog if p.lifecycle_status != "deprecated"
        },
    }

    manifest_entry_by_sid: dict[str, LiteratureManifestEntry] = (
        literature_manifest.entry_by_source_id_map()
        if literature_manifest is not None
        else {}
    )
    excluded_source_ids: set[str] = {
        s.id for s in merged.sources if s.inclusion_status == "excluded_pending_review"
    }
    if literature_manifest is not None:
        for m_entry in literature_manifest.entries:
            if m_entry.inclusion_status == "excluded_pending_review":
                excluded_source_ids.add(m_entry.source_id)
                excluded_source_ids.update(m_entry.alias_source_ids)
        # Also catch local source IDs (e.g., `S1`) in merged.sources or modeling_notes.sources whose DOI/file/code matches an excluded entry (§3.1)
        for s_rec in merged.sources:
            if literature_manifest.find_excluded_entry(
                source_id=s_rec.id,
                doi=s_rec.doi,
                local_file=s_rec.local_file,
                code_number=s_rec.code_number,
            ):
                excluded_source_ids.add(s_rec.id)
        if isinstance(modeling_notes, dict) and isinstance(modeling_notes.get("sources"), list):
            for n_src in modeling_notes["sources"]:
                if isinstance(n_src, dict) and n_src.get("id"):
                    if literature_manifest.find_excluded_entry(
                        source_id=str(n_src["id"]),
                        doi=n_src.get("doi"),
                        local_file=n_src.get("local_file"),
                        code_number=str(n_src.get("code_number") or ""),
                    ):
                        excluded_source_ids.add(str(n_src["id"]).strip())

    known_source_ids = {s.id for s in merged.sources} | set(manifest_entry_by_sid.keys())

    for entity in merged.entity_types:
        if entity.parent and entity.parent not in all_entity_codes:
            add_error(
                "G04",
                f"Entity '{entity.code}' references missing parent '{entity.parent}'.",
                code=entity.code,
                missing_ref=entity.parent,
                field="parent",
            )

    for relation in merged.relation_types:
        for src in relation.source:
            if src not in all_entity_codes:
                add_error(
                    "G04",
                    f"Relation '{relation.code}' source '{src}' does not exist in entity_types.",
                    code=relation.code,
                    missing_ref=src,
                    field="source",
                )
        for tgt in relation.target:
            if tgt not in all_entity_codes:
                add_error(
                    "G04",
                    f"Relation '{relation.code}' target '{tgt}' does not exist in entity_types.",
                    code=relation.code,
                    missing_ref=tgt,
                    field="target",
                )

    for prop in merged.properties:
        for owner in prop.owners:
            if owner not in all_entity_codes:
                add_error(
                    "G04",
                    f"Property '{prop.code}' owner '{owner}' does not exist in entity_types.",
                    code=prop.code,
                    missing_ref=owner,
                    field="owners",
                )

    for param in merged.parameter_catalog:
        for owner in param.owners:
            if owner not in all_entity_codes:
                add_error(
                    "G04",
                    f"Parameter '{param.code}' owner '{owner}' does not exist in entity_types.",
                    code=param.code,
                    missing_ref=owner,
                    field="owners",
                )

    for kind, term in iter_bundle_terms(merged):
        if term.replaced_by and term.replaced_by not in active_by_kind[kind]:
            add_error(
                "G04",
                f"Term '{term.code}' replaced_by '{term.replaced_by}' must reference an active {kind}.",
                code=term.code,
                missing_ref=term.replaced_by,
                field="replaced_by",
            )

        if term.code in touched_upserts or is_fresh_import:
            for anchor in term.evidence:
                # Attempt §4.3 deterministic source_id backfill when missing
                if not anchor.source_id.strip() and literature_manifest is not None:
                    resolved = resolve_source_id_deterministic(
                        manifest=literature_manifest,
                        parsed_docs=parsed_docs,
                        doi=anchor.doi,
                        quote=anchor.quote,
                    )
                    if resolved:
                        anchor.source_id = resolved
                        known_source_ids.add(resolved)

                matched_excluded = (
                    literature_manifest.find_excluded_entry(
                        source_id=anchor.source_id,
                        doi=anchor.doi,
                    )
                    if literature_manifest is not None
                    else None
                )
                if anchor.source_id in excluded_source_ids or matched_excluded is not None:
                    excl_label = (
                        matched_excluded.source_id
                        if matched_excluded is not None
                        else anchor.source_id
                    )
                    add_error(
                        "G04",
                        f"词项 '{term.code}' 的证据引用了候选排除待复核文献 '{excl_label}'，禁止入库发版。",
                        code=term.code,
                        excluded_source_id=excl_label,
                        field="evidence",
                    )
                elif (
                    anchor.source_id.strip()
                    and (merged.sources or literature_manifest is not None)
                    and anchor.source_id != "S0"
                    and anchor.source_id not in known_source_ids
                ):
                    add_error(
                        "G04",
                        f"Term '{term.code}' evidence references unknown source_id '{anchor.source_id}'.",
                        code=term.code,
                        missing_ref=anchor.source_id,
                        field="evidence",
                    )

    if modeling_notes is not None:
        if not isinstance(modeling_notes, dict):
            add_error("G04", "modeling-notes.json 顶层必须为 JSON 对象（§2.2）。")
        else:
            try:
                ModelingNotes.model_validate(modeling_notes)
            except ValidationError as exc:
                add_error(
                    "G04",
                    f"modeling-notes.json 结构不符合 §2.2 契约：{exc.errors()[0].get('msg', 'invalid')}",
                )

            scope_val = modeling_notes.get("scope")
            if not isinstance(scope_val, str) or not scope_val.strip():
                add_error("G04", "modeling-notes.scope 为必填非空字符串（§2.2）。", field="scope")

            cqs_val = modeling_notes.get("competency_questions")
            if not isinstance(cqs_val, list) or not all(
                isinstance(q, str) and bool(q.strip()) for q in cqs_val
            ):
                add_error(
                    "G04",
                    "modeling-notes.competency_questions 为必填非空字符串数组（§2.2）。",
                    field="competency_questions",
                )

            if "sources" not in modeling_notes or not isinstance(modeling_notes.get("sources"), list):
                add_error(
                    "G04",
                    "modeling-notes.sources 为必填来源文献数组（§2.2）。",
                    field="sources",
                )

            if "terms" not in modeling_notes or not isinstance(modeling_notes.get("terms"), dict):
                add_error(
                    "G04",
                    "modeling-notes.terms 为必填词项字典（§2.2）。",
                    field="terms",
                )

            package_term_codes: set[str] = set(package_codes or ())
            if raw_kg_payload is not None:
                for g_key in ("entity_types", "relation_types", "properties", "parameter_catalog"):
                    raw_g = raw_kg_payload.get(g_key)
                    if isinstance(raw_g, list):
                        for raw_item in raw_g:
                            if isinstance(raw_item, dict):
                                c_str = str(raw_item.get("code") or "").strip()
                                if c_str:
                                    package_term_codes.add(c_str)
            if not package_term_codes:
                if touched_upserts:
                    package_term_codes = set(touched_upserts)
                else:
                    package_term_codes = set(all_term_codes)

            notes_sources = modeling_notes.get("sources")
            notes_sids: set[str] = set()
            if isinstance(notes_sources, list):
                for idx, nsrc in enumerate(notes_sources):
                    if not isinstance(nsrc, dict) or not str(nsrc.get("id") or "").strip():
                        add_error("G04", f"modeling-notes.sources[{idx}] 缺少非空 id。")
                    else:
                        sid_val = str(nsrc["id"]).strip()
                        if sid_val in notes_sids:
                            add_error("G04", f"modeling-notes.sources 中存在重复 id '{sid_val}'。")
                        notes_sids.add(sid_val)
                        for req_src_field in ("name", "kind", "reading_status"):
                            if not str(nsrc.get(req_src_field) or "").strip():
                                add_error(
                                    "G04",
                                    f"modeling-notes.sources['{sid_val}'] 缺少必填非空字段 {req_src_field}（§2.2）。",
                                    field=req_src_field,
                                )

            valid_note_sids = notes_sids | known_source_ids | {"S0"}
            notes_terms = modeling_notes.get("terms")
            if isinstance(notes_terms, dict):
                for t_code, t_entry in notes_terms.items():
                    if str(t_code) not in package_term_codes:
                        add_error(
                            "G04",
                            f"modeling-notes.terms 键 '{t_code}' 必须是本包实际存在的编码（§2.2）。",
                            code=str(t_code),
                        )
                    if not isinstance(t_entry, dict):
                        add_error(
                            "G04",
                            f"modeling-notes.terms['{t_code}'] 必须为对象（§2.2）。",
                            code=str(t_code),
                        )
                        continue
                    for req_term_field in ("reason", "status", "source_kind"):
                        if not str(t_entry.get(req_term_field) or "").strip():
                            add_error(
                                "G04",
                                f"modeling-notes.terms['{t_code}'] 缺少必填非空字段 {req_term_field}（§2.2）。",
                                code=str(t_code),
                                field=req_term_field,
                            )
                    if not isinstance(t_entry.get("evidence"), list):
                        add_error(
                            "G04",
                            f"modeling-notes.terms['{t_code}'] 缺少必填数组字段 evidence（§2.2）。",
                            code=str(t_code),
                            field="evidence",
                        )
                    else:
                        for ev in t_entry["evidence"]:
                            if not isinstance(ev, dict):
                                continue
                            ev_sid = str(ev.get("source_id") or "").strip()
                            if not ev_sid or ev_sid not in valid_note_sids:
                                add_error(
                                    "G04",
                                    f"modeling-notes.terms['{t_code}'] 引用了未知 source_id '{ev_sid}'。",
                                    code=str(t_code),
                                    missing_ref=ev_sid,
                                )
                            if not str(ev.get("location") or "").strip():
                                add_error(
                                    "G04",
                                    f"modeling-notes.terms['{t_code}'] 的证据定位 location 不能为空（§2.2）。",
                                    code=str(t_code),
                                )
                            if not str(ev.get("quote") or "").strip():
                                add_error(
                                    "G04",
                                    f"modeling-notes.terms['{t_code}'] 的证据引文 quote 不能为空（§2.2）。",
                                    code=str(t_code),
                                )

            dim_map = modeling_notes.get("dimension_mapping")
            if isinstance(dim_map, list):
                for idx, dm in enumerate(dim_map):
                    if not isinstance(dm, dict):
                        continue
                    dm_sid = str(dm.get("source_id") or "").strip()
                    dm_code = str(dm.get("target_code") or "").strip()
                    if dm_sid and dm_sid not in valid_note_sids:
                        add_error(
                            "G04",
                            f"modeling-notes.dimension_mapping[{idx}] 引用了未知 source_id '{dm_sid}'。",
                            missing_ref=dm_sid,
                        )
                    if dm_code and dm_code not in all_term_codes:
                        add_error(
                            "G04",
                            f"modeling-notes.dimension_mapping[{idx}] 引用了不存在的 target_code '{dm_code}'。",
                            code=dm_code,
                            missing_ref=dm_code,
                        )

    # ------------------------------------------------------------------
    # G05: 继承有向无环
    # ------------------------------------------------------------------
    parent_map: dict[str, str | None] = {}
    for entity in merged.entity_types:
        parent_map.setdefault(entity.code, entity.parent)

    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    reported_cycles: set[tuple[str, ...]] = set()

    for start_code in parent_map:
        if state.get(start_code, 0) != 0:
            continue
        path: list[str] = []
        path_index: dict[str, int] = {}
        curr: str | None = start_code
        while curr is not None and curr in parent_map:
            curr_state = state.get(curr, 0)
            if curr_state == 2:
                break
            if curr_state == 1:
                idx = path_index[curr]
                cycle_nodes = path[idx:] + [curr]
                canonical_key = tuple(sorted(set(cycle_nodes[:-1])))
                if canonical_key not in reported_cycles:
                    reported_cycles.add(canonical_key)
                    add_error(
                        "G05",
                        f"Inheritance cycle detected: {' -> '.join(cycle_nodes)}.",
                        code=curr,
                        cycle=cycle_nodes,
                    )
                break
            state[curr] = 1
            path_index[curr] = len(path)
            path.append(curr)
            curr = parent_map.get(curr)
        for node in path:
            state[node] = 2

    # ------------------------------------------------------------------
    # G06: 关系端点非空与禁通配 (100% error, >80% warning)
    # ------------------------------------------------------------------
    active_entity_codes = active_by_kind["entity"]
    total_active_entities = len(active_entity_codes)

    for relation in merged.relation_types:
        if relation.lifecycle_status == "deprecated":
            continue
        if not relation.source or not relation.target:
            add_error(
                "G06",
                f"Relation '{relation.code}' must declare non-empty source and target endpoints.",
                code=relation.code,
            )
            continue
        if total_active_entities >= 2:
            for side, endpoints in (("source", relation.source), ("target", relation.target)):
                ratio = len(set(endpoints) & active_entity_codes) / total_active_entities
                if ratio >= 1.0:
                    add_error(
                        "G06",
                        f"Relation '{relation.code}' {side} covers 100% of active entities (wildcard forbidden).",
                        code=relation.code,
                        side=side,
                        coverage=ratio,
                    )
                elif total_active_entities >= 5 and ratio > 0.8:
                    add_warning(
                        "G06",
                        f"Relation '{relation.code}' {side} covers {ratio:.0%} of active entities (>80%).",
                        code=relation.code,
                        side=side,
                        coverage=ratio,
                    )

    # ------------------------------------------------------------------
    # G07: 属性类型与指标单位受控 (owners non-empty, datatype whitelist/enum, units 1..20 <=50)
    # ------------------------------------------------------------------
    for prop in merged.properties:
        if prop.lifecycle_status == "deprecated":
            continue
        if not prop.owners:
            add_error(
                "G07",
                f"Property '{prop.code}' must specify at least one owner entity.",
                code=prop.code,
                field="owners",
            )
        dt = (prop.datatype or "").strip()
        if not is_valid_datatype(dt):
            add_error(
                "G07",
                f"Property '{prop.code}' datatype '{prop.datatype}' 不在 10 种受控类型或双值以上 enum:A|B 白名单内（<=500字）。",
                code=prop.code,
                field="datatype",
                datatype=prop.datatype,
            )

    for param in merged.parameter_catalog:
        if param.lifecycle_status == "deprecated":
            continue
        if not is_valid_units(param.units):
            add_error(
                "G07",
                f"Parameter '{param.code}' units 必须为 1..20 个非空字符串且每项 <=50 字（无量纲填 '1'，严禁混入 enum: 前缀）。",
                code=param.code,
                field="units",
                units=param.units,
            )

    # ------------------------------------------------------------------
    # G08: 正式词项证据完整性 (§4.1 五字段齐全且新草稿 quote_kind=="verbatim_quote"；缺则自动降为 candidate + warning，拒降级则 error)
    # ------------------------------------------------------------------
    has_verbatim_corpus = literature_manifest is not None or parsed_docs is not None

    for _kind, term in iter_bundle_terms(merged):
        if term.lifecycle_status == "deprecated":
            continue
        for anchor in term.evidence:
            if not anchor.modeling_reason.strip() and (term.why_needed or "").strip():
                anchor.modeling_reason = term.why_needed.strip()

        category = classify_term_adoption(term)
        is_touched = term.code in touched_upserts or is_fresh_import

        if category == "formal":
            if is_touched:
                # Note: when verbatim corpus is available and location was omitted (e.g. Format ①),
                # G09 will backfill `location` from the matched paragraph; without corpus, `location` must already be non-empty.
                valid_anchors = [
                    ev
                    for ev in term.evidence
                    if ev.source_id.strip()
                    and ev.source_id != "S0"
                    and ev.quote.strip()
                    and ev.modeling_reason.strip()
                    and ev.quote_kind == "verbatim_quote"
                    and (bool(ev.location.strip()) or has_verbatim_corpus)
                ]
                has_illegal_summary_kind = any(
                    ev.source_id != "S0" and ev.quote_kind != "verbatim_quote"
                    for ev in term.evidence
                )
                if not valid_anchors or has_illegal_summary_kind:
                    if has_illegal_summary_kind:
                        reason = "新草稿正式词项的 quote_kind 仅允许 'verbatim_quote'，不得使用 'source_summary'（§4.1）"
                    else:
                        reason = "缺少至少 1 条四要素齐全（source_id / location / quote / modeling_reason）的原文引句证据锚点（§4.1）"
                    if allow_auto_downgrade:
                        _downgrade_term_to_candidate(term, "G08", reason)
                        downgraded_codes.append(term.code)
                        add_warning(
                            "G08",
                            f"正式词项 '{term.code}' {reason}，已自动降级为候选（待专家审定）。",
                            code=term.code,
                            downgraded=True,
                            new_category="candidate",
                        )
                    else:
                        add_error(
                            "G08",
                            f"Formal term '{term.code}' failed §4.1 evidence completeness: {reason}",
                            code=term.code,
                        )
            else:
                has_any_basis = bool(term.evidence) or bool((term.source_note or "").strip())
                if not has_any_basis:
                    add_warning(
                        "G08",
                        f"Existing formal term '{term.code}' lacks evidence anchors and source_note.",
                        code=term.code,
                    )
        elif category == "candidate":
            has_any_basis = bool(term.evidence) or bool((term.source_note or "").strip())
            if not has_any_basis:
                add_warning(
                    "G08",
                    f"Candidate term '{term.code}' lacks evidence anchors and source_note.",
                    code=term.code,
                )
            elif is_touched and any(not ev.source_id.strip() for ev in term.evidence):
                add_warning(
                    "G08",
                    f"Candidate term '{term.code}' has an evidence anchor with unresolved empty source_id.",
                    code=term.code,
                )

    # ------------------------------------------------------------------
    # G09: 正式词项引句逐字校验 (§5.1–§5.2; 命中反查补 location; 未命中自动降为 candidate + warning)
    # ------------------------------------------------------------------
    if has_verbatim_corpus:
        docs_map = parsed_docs or {}
        merged_source_by_id = {s.id: s for s in merged.sources}
        for _kind, term in iter_bundle_terms(merged):
            if term.lifecycle_status == "deprecated":
                continue
            is_touched = term.code in touched_upserts or is_fresh_import
            if not is_touched:
                # 已发布存量词项不重做 (§5.2)
                continue
            if classify_term_adoption(term) != "formal":
                continue

            fail_reasons: list[str] = []
            for anchor in term.evidence:
                if anchor.source_id == "S0":
                    continue
                sid = anchor.source_id.strip()
                m_entry = manifest_entry_by_sid.get(sid)
                if m_entry is None and literature_manifest is not None:
                    src_rec = merged_source_by_id.get(sid)
                    if src_rec is not None:
                        m_entry = literature_manifest.find_entry(
                            source_id=sid,
                            doi=src_rec.doi,
                            local_file=src_rec.local_file,
                            code_number=src_rec.code_number,
                        )
                if literature_manifest is not None:
                    if m_entry is None:
                        fail_reasons.append(f"来源 '{sid}' 未在文献对齐清单中对齐到正式计入原件")
                        continue
                    if m_entry.inclusion_status != "included":
                        fail_reasons.append(f"来源 '{sid}' 状态为 {m_entry.inclusion_status}（非正式计入）")
                        continue
                    if not m_entry.readable:
                        fail_reasons.append(
                            f"来源 '{sid}' 原件为不可读扫描件（{m_entry.unreadable_reason or '文本过少'}）"
                        )
                        continue

                doc = docs_map.get(sid)
                if doc is None and m_entry is not None:
                    doc = docs_map.get(m_entry.source_id)
                if doc is None:
                    fail_reasons.append(f"来源 '{sid}' 缺少可读取的解析文本")
                    continue

                try:
                    hit = locate_quote_in_document(doc, anchor.quote)
                except VerbatimAmbiguityError as exc:
                    fail_reasons.append(f"来源 '{sid}' 引句匹配歧义：{exc}")
                    continue

                if hit is None:
                    snippet = anchor.quote.strip()[:80]
                    fail_reasons.append(f"引句未在来源 '{sid}' 解析原文中连续逐字命中（'{snippet}'）")
                    continue

                # Verbatim hit: normalize exact quote slice & backfill location if empty/coarse (§4.3)
                anchor.quote = hit.matched_quote
                anchor.quote_kind = "verbatim_quote"
                if is_coarse_or_empty_location(anchor.location):
                    anchor.location = hit.location

            if fail_reasons:
                combined_reason = "；".join(fail_reasons)
                if allow_auto_downgrade:
                    _downgrade_term_to_candidate(term, "G09", combined_reason)
                    if term.code not in downgraded_codes:
                        downgraded_codes.append(term.code)
                    add_warning(
                        "G09",
                        f"正式词项 '{term.code}' 逐字校验未通过，已自动降级为候选（待专家审定）：{combined_reason}",
                        code=term.code,
                        downgraded=True,
                        new_category="candidate",
                        reasons=fail_reasons,
                    )
                else:
                    add_error(
                        "G09",
                        f"正式词项 '{term.code}' 逐字校验未通过：{combined_reason}",
                        code=term.code,
                        reasons=fail_reasons,
                    )

    # ------------------------------------------------------------------
    # G10: 软废弃隔离与整包对账确认
    # ------------------------------------------------------------------
    if patch.pending_deprecations:
        sample = ", ".join(patch.pending_deprecations[:5])
        suffix = "..." if len(patch.pending_deprecations) > 5 else ""
        add_error(
            "G10",
            (
                f"Full snapshot reconciliation has {len(patch.pending_deprecations)} unconfirmed "
                f"deprecation candidate(s) ({sample}{suffix}); owner must approve or retain each item before release (pending_deprecations)."
            ),
            code=patch.pending_deprecations[0],
            pending_count=len(patch.pending_deprecations),
        )
    if baseline is not None:
        baseline_codes = {term.code for _k, term in iter_bundle_terms(baseline)}
        for entry in patch.entries:
            if entry.op == "delete" and entry.code in baseline_codes:
                add_error(
                    "G10",
                    f"Published code '{entry.code}' cannot be physically deleted; mark lifecycle_status='deprecated'.",
                    code=entry.code,
                )

    deprecated_codes = {
        term.code
        for _k, term in iter_bundle_terms(merged)
        if term.lifecycle_status == "deprecated"
    }
    if deprecated_codes:
        for entity in merged.entity_types:
            if entity.lifecycle_status != "deprecated" and entity.parent in deprecated_codes:
                add_error(
                    "G10",
                    f"Active entity '{entity.code}' cannot inherit from deprecated parent '{entity.parent}'.",
                    code=entity.code,
                    deprecated_ref=entity.parent,
                )
        for relation in merged.relation_types:
            if relation.lifecycle_status != "deprecated":
                for ref in (*relation.source, *relation.target):
                    if ref in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active relation '{relation.code}' cannot reference deprecated entity '{ref}'.",
                            code=relation.code,
                            deprecated_ref=ref,
                        )
        for prop in merged.properties:
            if prop.lifecycle_status != "deprecated":
                for owner in prop.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active property '{prop.code}' cannot reference deprecated owner '{owner}'.",
                            code=prop.code,
                            deprecated_ref=owner,
                        )
        for param in merged.parameter_catalog:
            if param.lifecycle_status != "deprecated":
                for owner in param.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active parameter '{param.code}' cannot reference deprecated owner '{owner}'.",
                            code=param.code,
                            deprecated_ref=owner,
                        )

    # ------------------------------------------------------------------
    # G11: 独立大模型语义复核（第三阶段接入，本阶段预留接口，建议性 warning 不阻断入库）
    # ------------------------------------------------------------------
    if semantic_reviewer is not None:
        for finding in semantic_reviewer.review(baseline, patch, merged):
            add_warning(
                "G11",
                finding.message,
                code=finding.code,
                review_status=finding.review_status,
                **finding.details,
            )

    errors = [issue for issue in issues if issue.severity == "error"]
    warnings = [issue for issue in issues if issue.severity == "warning"]

    return GateReport(
        passed=len(errors) == 0,
        checked_at=datetime.now(timezone.utc).isoformat(),
        baseline_version=patch.baseline_version or (baseline.version if baseline else ""),
        error_count=len(errors),
        warning_count=len(warnings),
        errors=errors,
        warnings=warnings,
        downgraded_codes=downgraded_codes,
    )
