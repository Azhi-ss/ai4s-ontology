"""Lossless converters between raw ontology sources, OntologyBundle, kg-ontology-1, and Atlas HTML payloads."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from workbench.meta_schema.evidence_mappers import map_modeling_notes_evidence
from workbench.meta_schema.models import (
    EntityType,
    EvidenceAnchor,
    KgOntology1,
    KgOntology1Entity,
    KgOntology1Parameter,
    KgOntology1Property,
    KgOntology1Relation,
    LiteratureAlignmentManifest,
    OntologyBundle,
    ParameterDef,
    PropertyDef,
    QuoteKind,
    RelationType,
    SourceRecord,
    default_project_iri,
)
from workbench.meta_schema.verbatim_matcher import ParsedDocument

_ONTOLOGY_DATA_SCRIPT_RE = re.compile(
    r"<script\b[^>]*\bid\s*=\s*(['\"])ontology-data\1[^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)


def extract_html_ontology_data(html_text: str) -> dict[str, Any]:
    """Parse the embedded `<script id="ontology-data" type="application/json">` payload from HTML."""
    match = _ONTOLOGY_DATA_SCRIPT_RE.search(html_text)
    if not match:
        raise ValueError("Could not find <script id='ontology-data'> in HTML document.")
    raw_json = match.group(2).strip()
    if not raw_json:
        raise ValueError("Embedded <script id='ontology-data'> payload is empty.")
    data = json.loads(raw_json)
    if not isinstance(data, dict):
        raise ValueError("Embedded ontology-data JSON payload must be an object.")
    return data


def compute_canonical_sha256(data: Any) -> str:
    """Compute deterministic SHA-256 over canonical JSON serialization."""
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_evidence_list(raw_evidence: Any, default_reason: str = "") -> list[EvidenceAnchor]:
    anchors: list[EvidenceAnchor] = []
    if not isinstance(raw_evidence, list):
        return anchors
    for entry in raw_evidence:
        if isinstance(entry, EvidenceAnchor):
            if not entry.modeling_reason and default_reason:
                anchors.append(entry.model_copy(update={"modeling_reason": default_reason}))
            else:
                anchors.append(entry)
        elif isinstance(entry, dict) and entry.get("source_id"):
            sid = str(entry["source_id"])
            raw_kind = entry.get("quote_kind")
            if raw_kind in ("verbatim_quote", "source_summary"):
                q_kind: QuoteKind = raw_kind
            elif sid == "S0":
                q_kind = "source_summary"
            else:
                q_kind = "verbatim_quote"
            reason = str(
                entry.get("modeling_reason") or entry.get("role") or default_reason or ""
            )
            anchors.append(
                EvidenceAnchor(
                    source_id=sid,
                    location=str(entry.get("location") or ""),
                    quote=str(entry.get("quote") or ""),
                    modeling_reason=reason,
                    quote_kind=q_kind,
                    doi=entry.get("doi"),
                )
            )
    return anchors


def _dedupe_evidence(anchors: list[EvidenceAnchor]) -> list[EvidenceAnchor]:
    seen: set[tuple[str, str, str]] = set()
    result: list[EvidenceAnchor] = []
    for anchor in anchors:
        key = (anchor.source_id, anchor.location, anchor.quote)
        if key not in seen:
            seen.add(key)
            result.append(anchor)
    return result


def _extract_design_sources(
    design_ontology: dict[str, Any],
) -> tuple[dict[str, SourceRecord], dict[str, dict[str, Any]]]:
    """Extract SourceRecord objects and raw metadata dicts from design_ontology evidence sections."""
    records: dict[str, SourceRecord] = {}
    raw_by_id: dict[str, dict[str, Any]] = {}
    for dict_key in ("evidence", "source_evidence_v03", "source_evidence_v04"):
        section = design_ontology.get(dict_key)
        if not isinstance(section, dict):
            continue
        for ref_key, val in section.items():
            if not isinstance(val, dict):
                continue
            src_id = str(ref_key)
            raw_by_id[src_id] = val
            name = (
                val.get("source_title")
                or val.get("title")
                or val.get("document_id")
                or val.get("source_id")
                or src_id
            )
            kind = val.get("kind") or ("standard" if "edition" in val else "research_article")
            local_file = (
                val.get("source_file") or val.get("original_file") or val.get("extracted_file")
            )
            reading_status = (
                val.get("reading_summary")
                or val.get("design_need")
                or val.get("design_reason")
                or val.get("semantic_review")
                or val.get("reading_scope")
                or ""
            )
            records[src_id] = SourceRecord(
                id=src_id,
                name=str(name),
                kind=str(kind),
                doi=val.get("doi"),
                url=val.get("url"),
                local_file=str(local_file) if local_file else None,
                reading_status=str(reading_status),
            )
    return records, raw_by_id


def _build_design_evidence_anchor(
    ref_id: str, raw_source: dict[str, Any] | None, default_reason: str = ""
) -> EvidenceAnchor:
    if not raw_source:
        return EvidenceAnchor(
            source_id=ref_id,
            modeling_reason=default_reason,
            quote_kind="source_summary",
        )
    locators = raw_source.get("locators")
    if isinstance(locators, list):
        locators_str = "; ".join(str(x) for x in locators if x)
    else:
        locators_str = str(locators or "")
    location = (
        raw_source.get("clause_or_section")
        or raw_source.get("locator")
        or locators_str
        or raw_source.get("locator_type")
        or ""
    )
    quote = (
        raw_source.get("reading_summary")
        or raw_source.get("design_need")
        or raw_source.get("design_reason")
        or raw_source.get("semantic_review")
        or ""
    )
    return EvidenceAnchor(
        source_id=ref_id,
        location=str(location),
        quote=str(quote),
        modeling_reason=default_reason,
        quote_kind="source_summary",
        doi=raw_source.get("doi"),
    )


def _format_design_constraints(design_ontology: dict[str, Any]) -> str:
    lines: list[str] = []
    for key in ("constraints", "constraints_v03", "constraints_v04"):
        items = design_ontology.get(key)
        if not isinstance(items, list):
            continue
        for entry in items:
            if isinstance(entry, dict):
                cid = entry.get("id") or ""
                title = entry.get("title") or ""
                rule = entry.get("rule") or ""
                prefix = f"[{cid}] " if cid else ""
                if title and rule:
                    lines.append(f"{prefix}{title}: {rule}")
                elif rule or title:
                    lines.append(f"{prefix}{rule or title}")
            elif isinstance(entry, str) and entry.strip():
                lines.append(entry.strip())
    return "\n".join(lines)


def _index_export_items(export_ontology: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    by_code: dict[str, dict[str, Any]] = {}
    if not export_ontology:
        return by_code
    for section in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        for item in export_ontology.get(section) or []:
            if isinstance(item, dict) and item.get("code"):
                by_code[str(item["code"])] = item
    return by_code


def _index_design_items(design_ontology: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    by_code: dict[str, dict[str, Any]] = {}
    if not design_ontology:
        return by_code
    for section in (
        "classes",
        "object_properties",
        "data_properties",
        "parameter_definitions_v03",
        "parameter_definitions_v04",
    ):
        for item in design_ontology.get(section) or []:
            if isinstance(item, dict) and item.get("code"):
                by_code[str(item["code"])] = item
    return by_code


def synthesize_bundle_from_sources(
    domain_id: str,
    release_ontology: dict[str, Any],
    html_data: dict[str, Any] | None = None,
    export_ontology: dict[str, Any] | None = None,
    design_ontology: dict[str, Any] | None = None,
    domain_rules: str = "",
    modeling_notes: dict[str, Any] | None = None,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
) -> OntologyBundle:
    """Synthesize an evidence-rich OntologyBundle from ontology.json + modeling-notes.json / exhibit HTML / design JSON."""
    version = str(release_ontology.get("version") or "0.1.0")
    sha256 = str(release_ontology.get("sha256") or compute_canonical_sha256(release_ontology))
    domain_name = str(
        release_ontology.get("domain")
        or (html_data or {}).get("domain")
        or (export_ontology or {}).get("domain")
        or domain_id
    )

    if not domain_rules and isinstance(release_ontology.get("extraction_rules"), str):
        domain_rules = release_ontology["extraction_rules"]

    html_rows: dict[str, dict[str, Any]] = {}
    for row in (html_data or {}).get("rows") or []:
        if isinstance(row, dict) and row.get("code"):
            html_rows[str(row["code"])] = row

    export_by_code = _index_export_items(export_ontology)
    design_by_code = _index_design_items(design_ontology)

    sources_by_id: dict[str, SourceRecord] = {}
    notes_anchors_by_code: dict[str, list[EvidenceAnchor]] = {}
    notes_meta_by_code: dict[str, dict[str, str]] = {}

    if modeling_notes is not None:
        n_sources, notes_anchors_by_code, notes_meta_by_code = map_modeling_notes_evidence(
            modeling_notes, manifest=manifest, parsed_docs=parsed_docs
        )
        for n_src in n_sources:
            sources_by_id[n_src.id] = n_src

    for raw_src in (html_data or {}).get("sources") or []:
        if isinstance(raw_src, dict) and raw_src.get("id"):
            src = SourceRecord(
                id=str(raw_src["id"]),
                name=str(raw_src.get("name") or raw_src["id"]),
                kind=str(raw_src.get("kind") or "research_article"),
                doi=raw_src.get("doi"),
                url=raw_src.get("url"),
                local_file=raw_src.get("local_file"),
                reading_status=str(raw_src.get("reading_status") or ""),
            )
            sources_by_id.setdefault(src.id, src)

    design_raw_sources: dict[str, dict[str, Any]] = {}
    if design_ontology:
        d_sources, design_raw_sources = _extract_design_sources(design_ontology)
        for src_id, src_rec in d_sources.items():
            sources_by_id.setdefault(src_id, src_rec)
        if not domain_rules:
            domain_rules = _format_design_constraints(design_ontology)

    def _merge_term_fields(item: dict[str, Any], is_parameter: bool = False) -> dict[str, Any]:
        code = str(item["code"])
        row = html_rows.get(code, {})
        exp = export_by_code.get(code, {})
        des = design_by_code.get(code, {})
        n_meta = notes_meta_by_code.get(code, {})

        module = row.get("module")
        if module is None:
            module = item.get("module")
        if module is None:
            module = exp.get("module")
        if module is None:
            module = des.get("module")
        if is_parameter and module is None:
            module = "参数目录"

        why_needed = (
            n_meta.get("reason")
            or row.get("why_needed")
            or item.get("why_needed")
            or des.get("why_needed")
            or des.get("why_not_literal_field")
            or ""
        )

        evidence: list[EvidenceAnchor] = []
        if code in notes_anchors_by_code:
            evidence.extend(notes_anchors_by_code[code])
        if item.get("evidence"):
            evidence.extend(_parse_evidence_list(item.get("evidence"), default_reason=str(why_needed)))
        if row.get("evidence"):
            evidence.extend(_parse_evidence_list(row.get("evidence"), default_reason=str(why_needed)))
        if des.get("evidence_refs"):
            design_anchors = [
                _build_design_evidence_anchor(
                    str(ref_id),
                    design_raw_sources.get(str(ref_id)),
                    default_reason=str(why_needed),
                )
                for ref_id in des.get("evidence_refs", [])
            ]
            evidence.extend(design_anchors)
        evidence = _dedupe_evidence(evidence)

        emmo_refs = [str(x) for x in (row.get("emmo_refs") or item.get("emmo_refs") or [])]
        extensions = row.get("extensions") if "extensions" in row else item.get("extensions", [])
        if extensions is None:
            extensions = []

        display_id = row.get("id") or des.get("id") or item.get("display_id")
        audit_status = (
            n_meta.get("status")
            or row.get("status")
            or item.get("audit_status")
            or exp.get("adoption_status")
            or item.get("adoption_status")
            or des.get("status")
            or ""
        )

        raw_iri = str(item.get("iri") or "").strip()
        effective_iri = raw_iri if raw_iri else default_project_iri(domain_name, code)

        return {
            "code": code,
            "name": str(item.get("name") or code),
            "definition": str(item.get("definition") or ""),
            "iri": effective_iri,
            "source_note": str(item.get("source_note") or ""),
            "adoption_status": str(item.get("adoption_status") or ""),
            "audit_status": str(audit_status),
            "upstream_refs": [str(x) for x in (item.get("upstream_refs") or [])],
            "module": module,
            "why_needed": str(why_needed),
            "evidence": evidence,
            "emmo_refs": emmo_refs,
            "extensions": extensions,
            "display_id": str(display_id) if display_id is not None else None,
            "lifecycle_status": item.get("lifecycle_status") or "active",
            "replaced_by": item.get("replaced_by"),
        }

    entity_types = [
        EntityType(
            **_merge_term_fields(item),
            parent=item.get("parent"),
        )
        for item in release_ontology.get("entity_types") or []
    ]

    relation_types = [
        RelationType(
            **_merge_term_fields(item),
            source=[str(x) for x in (item.get("source") or [])],
            target=[str(x) for x in (item.get("target") or [])],
        )
        for item in release_ontology.get("relation_types") or []
    ]

    properties = [
        PropertyDef(
            **_merge_term_fields(item),
            owners=[str(x) for x in (item.get("owners") or [])],
            datatype=str(item.get("datatype") or "xsd:string"),
        )
        for item in release_ontology.get("properties") or []
    ]

    parameter_catalog = []
    for item in release_ontology.get("parameter_catalog") or []:
        code = str(item["code"])
        row = html_rows.get(code, {})
        exp = export_by_code.get(code, {})
        owners = item.get("owners") or row.get("owner_classes") or exp.get("owners") or []
        parameter_catalog.append(
            ParameterDef(
                **_merge_term_fields(item, is_parameter=True),
                units=[str(x) for x in (item.get("units") or [])],
                owners=[str(x) for x in owners],
            )
        )

    root_code = (html_data or {}).get("root")
    if root_code is None and entity_types:
        roots = [e for e in entity_types if not e.parent]
        if roots:
            root_code = max(
                roots, key=lambda r: sum(1 for x in entity_types if x.parent == r.code)
            ).code
        else:
            root_code = entity_types[0].code

    return OntologyBundle(
        domain_id=domain_id,
        domain_name=domain_name,
        version=version,
        sha256=sha256,
        root_code=root_code,
        entity_types=entity_types,
        relation_types=relation_types,
        properties=properties,
        parameter_catalog=parameter_catalog,
        sources=list(sources_by_id.values()),
        emmo=dict((html_data or {}).get("emmo") or {}),
        domain_rules=domain_rules,
    )


def export_kg_ontology_1(bundle: OntologyBundle, include_deprecated: bool = False) -> dict[str, Any]:
    """Project an OntologyBundle into contract-aligned kg-ontology-1 JSON dict (D4, D7)."""

    def _keep(term: Any) -> bool:
        return include_deprecated or term.lifecycle_status != "deprecated"

    def _clean_term_dict(d: dict[str, Any]) -> dict[str, Any]:
        if d.get("module") is None:
            d.pop("module", None)
        return d

    projection = KgOntology1(
        version=bundle.version,
        sha256=bundle.sha256,
        domain=bundle.domain_name,
        extraction_rules=bundle.domain_rules if bundle.domain_rules else None,
        entity_types=[
            KgOntology1Entity(
                code=e.code,
                name=e.name,
                definition=e.definition,
                parent=e.parent,
                iri=e.iri or default_project_iri(bundle.domain_name, e.code),
                source_note=e.source_note,
                adoption_status=e.adoption_status,
                upstream_refs=list(e.upstream_refs),
                module=e.module,
            )
            for e in bundle.entity_types
            if _keep(e)
        ],
        relation_types=[
            KgOntology1Relation(
                code=r.code,
                name=r.name,
                definition=r.definition,
                source=list(r.source),
                target=list(r.target),
                iri=r.iri or default_project_iri(bundle.domain_name, r.code),
                source_note=r.source_note,
                adoption_status=r.adoption_status,
                upstream_refs=list(r.upstream_refs),
                module=r.module,
            )
            for r in bundle.relation_types
            if _keep(r)
        ],
        properties=[
            KgOntology1Property(
                code=p.code,
                name=p.name,
                definition=p.definition,
                owners=list(p.owners),
                datatype=p.datatype,
                iri=p.iri or default_project_iri(bundle.domain_name, p.code),
                source_note=p.source_note,
                adoption_status=p.adoption_status,
                upstream_refs=list(p.upstream_refs),
                module=p.module,
            )
            for p in bundle.properties
            if _keep(p)
        ],
        parameter_catalog=[
            KgOntology1Parameter(
                code=param.code,
                name=param.name,
                definition=param.definition,
                units=list(param.units),
                iri=param.iri or default_project_iri(bundle.domain_name, param.code),
                source_note=param.source_note,
                adoption_status=param.adoption_status,
                upstream_refs=list(param.upstream_refs),
                module=param.module,
            )
            for param in bundle.parameter_catalog
            if _keep(param)
        ],
    )
    out = projection.model_dump()
    if out.get("extraction_rules") is None:
        out.pop("extraction_rules", None)
    for group in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        out[group] = [_clean_term_dict(item) for item in out[group]]
    return out


def bundle_to_atlas_html_payload(bundle: OntologyBundle) -> dict[str, Any]:
    """Convert an OntologyBundle into the `#ontology-data` JSON payload for Atlas HTML exhibits."""
    rows: list[dict[str, Any]] = []

    def _base_row(term: Any, kind: str, fallback_id: str) -> dict[str, Any]:
        return {
            "id": term.display_id or fallback_id,
            "code": term.code,
            "label": term.name,
            "iri": term.iri,
            "kind": kind,
            "module": term.module,
            "project_definition": term.definition,
            "why_needed": term.why_needed,
            "local_parent": None,
            "allowed_source_classes": [],
            "allowed_target_classes": [],
            "owner_classes": [],
            "datatype_or_vocabulary": None,
            "units": [],
            "source_note": term.source_note,
            "status": term.audit_status or term.adoption_status,
            "adoption_status": term.adoption_status,
            "upstream_refs": list(term.upstream_refs),
            "evidence": [ev.model_dump() for ev in term.evidence],
            "emmo_refs": list(term.emmo_refs),
            "extensions": term.extensions,
            "lifecycle_status": term.lifecycle_status,
            "replaced_by": term.replaced_by,
        }

    for idx, ent in enumerate(bundle.entity_types, start=1):
        row = _base_row(ent, "entity", f"C{idx:03d}")
        row["local_parent"] = ent.parent
        rows.append(row)

    for idx, rel in enumerate(bundle.relation_types, start=1):
        row = _base_row(rel, "relation", f"R{idx:03d}")
        row["allowed_source_classes"] = list(rel.source)
        row["allowed_target_classes"] = list(rel.target)
        rows.append(row)

    for idx, prop in enumerate(bundle.properties, start=1):
        row = _base_row(prop, "attribute", f"D{idx:03d}")
        row["owner_classes"] = list(prop.owners)
        row["datatype_or_vocabulary"] = prop.datatype
        rows.append(row)

    for idx, param in enumerate(bundle.parameter_catalog, start=1):
        row = _base_row(param, "parameter", f"P{idx:03d}")
        row["owner_classes"] = list(param.owners)
        row["units"] = list(param.units)
        rows.append(row)

    counts = {
        "entity": sum(1 for e in bundle.entity_types if e.lifecycle_status != "deprecated"),
        "relation": sum(1 for r in bundle.relation_types if r.lifecycle_status != "deprecated"),
        "attribute": sum(1 for p in bundle.properties if p.lifecycle_status != "deprecated"),
        "parameter": sum(1 for p in bundle.parameter_catalog if p.lifecycle_status != "deprecated"),
    }

    return {
        "version": bundle.version,
        "domain": bundle.domain_name,
        "sha256": bundle.sha256,
        "root": bundle.root_code,
        "counts": counts,
        "emmo": bundle.emmo,
        "sources": [src.model_dump() for src in bundle.sources],
        "domain_rules": bundle.domain_rules,
        "rows": rows,
    }
