"""Draft bundle importer supporting standard Studio packages (ontology.json + modeling-notes.json + domain-rules.txt), legacy HTML exhibits, TopicDraftBundle JSON, and ZIP archives (D8)."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any, Literal
import uuid
import zipfile

from workbench.actor import ActorContext
from workbench.governance.release_service import submit_or_update_draft
from workbench.governance.store import (
    domain_dir,
    load_domain_corpus,
    read_domain_meta,
    read_release_bundle,
    release_dir,
    sync_registry_for_domain,
    utc_now_iso,
    write_domain_meta,
    write_release_snapshot,
)
from workbench.meta_schema.converter import (
    compute_canonical_sha256,
    export_kg_ontology_1,
    extract_html_ontology_data,
    synthesize_bundle_from_sources,
)
from workbench.meta_schema.models import (
    BaseOntologyTerm,
    LiteratureAlignmentManifest,
    OntologyBundle,
    SourceRecord,
    TopicDraftBundle,
    default_project_iri,
)
from workbench.meta_schema.verbatim_matcher import ParsedDocument
from workbench.plugin_host.contract import DraftImportOptions, PluginImportResult

_GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")


def build_empty_baseline_bundle(
    domain_id: str,
    domain_name: str,
    version: str = "0.0.0",
) -> OntologyBundle:
    """Create a 0-term cold-start empty baseline OntologyBundle (`0.0.0`)."""
    empty = OntologyBundle(
        domain_id=domain_id,
        domain_name=domain_name or domain_id,
        version=version,
        sha256="",
        root_code=None,
        entity_types=[],
        relation_types=[],
        properties=[],
        parameter_catalog=[],
        sources=[],
        domain_rules="",
    )
    kg_proj = export_kg_ontology_1(empty)
    empty.sha256 = compute_canonical_sha256(kg_proj)
    return empty


def ensure_cold_start_domain_baseline(
    data_dir: Path,
    domain_id: str,
    domain_name: str,
    actor: ActorContext,
    baseline_version: str = "0.0.0",
) -> OntologyBundle:
    """Stage a cold-start domain with an empty `0.0.0` baseline outside `releases/` and `registry.json` (draft-only until approved)."""
    ddir = domain_dir(data_dir, domain_id)
    cold_bpath = ddir / ".cold-start-baseline.json"
    if cold_bpath.is_file():
        return OntologyBundle.model_validate_json(cold_bpath.read_text(encoding="utf-8"))

    empty_bundle = build_empty_baseline_bundle(
        domain_id=domain_id,
        domain_name=domain_name or domain_id,
        version=baseline_version,
    )
    ddir.mkdir(parents=True, exist_ok=True)
    cold_bpath.write_text(
        json.dumps(empty_bundle.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    now = utc_now_iso()
    try:
        meta = read_domain_meta(data_dir, domain_id)
    except FileNotFoundError:
        meta = {}
    meta.update(
        {
            "id": domain_id,
            "display_name": empty_bundle.domain_name,
            "owner": meta.get("owner") or actor.name,
            "head_version": baseline_version,
            "is_cold_start_draft": True,
            "created_at": meta.get("created_at") or now,
            "updated_at": now,
        }
    )
    write_domain_meta(data_dir, domain_id, meta)
    return empty_bundle


def _bundle_to_upserts(bundle: OntologyBundle) -> dict[str, list[dict[str, Any]]]:
    return {
        "entity_types": [e.model_dump(mode="json") for e in bundle.entity_types],
        "relation_types": [r.model_dump(mode="json") for r in bundle.relation_types],
        "properties": [p.model_dump(mode="json") for p in bundle.properties],
        "parameter_catalog": [p.model_dump(mode="json") for p in bundle.parameter_catalog],
    }


def _reconcile_kg_upserts_against_baseline(
    *,
    upserts: dict[str, list[dict[str, Any]]],
    raw_kg_payload: dict[str, Any],
    baseline: OntologyBundle,
    import_mode: Literal["subgraph_upsert", "full_snapshot"],
    modeling_notes: dict[str, Any] | None,
) -> dict[str, list[dict[str, Any]]]:
    """Eliminate false `modify` diffs on unchanged baseline closure terms in Studio full-closure bundles.

    Studio `build_bundle.py` requires `ontology.json` to contain full parent/endpoint closure from
    baseline even when only adding a handful of terms. For terms already present in `baseline`:
    - Preserve superset `OntologyBundle` fields (`evidence`, `why_needed`, `audit_status`, `display_id`,
      `emmo_refs`, `extensions`, `lifecycle_status`, `replaced_by`) unless explicitly updated in
      `modeling-notes.json` or `raw_kg_payload`.
    - In `subgraph_upsert` mode, omit baseline closure terms that have zero semantic change relative
      to `baseline`, yielding a pure incremental `TopicDraftBundle`.
    """
    baseline_by_group: dict[str, dict[str, BaseOntologyTerm]] = {
        "entity_types": {t.code: t for t in baseline.entity_types},
        "relation_types": {t.code: t for t in baseline.relation_types},
        "properties": {t.code: t for t in baseline.properties},
        "parameter_catalog": {t.code: t for t in baseline.parameter_catalog},
    }
    if not any(baseline_by_group.values()):
        return upserts

    raw_by_group: dict[str, dict[str, dict[str, Any]]] = {}
    for grp in _GROUPS:
        raw_arr = raw_kg_payload.get(grp)
        raw_by_group[grp] = {
            str(item["code"]).strip(): item
            for item in (raw_arr if isinstance(raw_arr, list) else [])
            if isinstance(item, dict) and str(item.get("code") or "").strip()
        }

    notes_terms = (
        modeling_notes.get("terms")
        if isinstance(modeling_notes, dict) and isinstance(modeling_notes.get("terms"), dict)
        else {}
    )
    payload_domain = str(raw_kg_payload.get("domain") or baseline.domain_name)

    cleaned: dict[str, list[dict[str, Any]]] = {}
    for grp in _GROUPS:
        items = upserts.get(grp) or []
        base_map = baseline_by_group[grp]
        raw_map = raw_by_group[grp]
        out_items: list[dict[str, Any]] = []

        for item in items:
            code = str(item.get("code") or "").strip()
            base_term = base_map.get(code)
            if base_term is None:
                out_items.append(item)
                continue

            base_dump = base_term.model_dump(mode="json")
            raw_src = raw_map.get(code) or item
            has_note_override = code in notes_terms

            merged_item = copy.deepcopy(base_dump)
            # Apply standard kg-ontology-1 fields from incoming payload
            for field_k in ("name", "definition", "parent", "source", "target", "owners", "datatype", "units"):
                if field_k not in item or field_k not in base_dump:
                    continue
                # In kg-ontology/1, `owners` is not exported on `parameter_catalog`; preserve baseline owners unless raw_src set it.
                if grp == "parameter_catalog" and field_k == "owners" and "owners" not in raw_src:
                    continue
                merged_item[field_k] = item[field_k]

            if raw_src.get("module") is not None:
                # Studio parameter_catalog default synthesis sets "参数目录" when raw module was omitted;
                # only override baseline module if raw payload explicitly supplied one that differs.
                merged_item["module"] = raw_src.get("module")

            raw_iri = str(raw_src.get("iri") or "").strip()
            auto_payload_iri = default_project_iri(payload_domain, code)
            auto_base_iri = default_project_iri(baseline.domain_name, code)
            if raw_iri and raw_iri not in (base_term.iri, auto_payload_iri, auto_base_iri):
                merged_item["iri"] = raw_iri

            if raw_src.get("upstream_refs"):
                merged_item["upstream_refs"] = [str(x) for x in raw_src["upstream_refs"]]

            if str(raw_src.get("source_note") or "").strip():
                merged_item["source_note"] = str(raw_src["source_note"])

            if str(raw_src.get("adoption_status") or "").strip():
                merged_item["adoption_status"] = str(raw_src["adoption_status"])

            if has_note_override:
                if item.get("evidence"):
                    merged_item["evidence"] = item["evidence"]
                if item.get("why_needed"):
                    merged_item["why_needed"] = item["why_needed"]
                if item.get("audit_status"):
                    merged_item["audit_status"] = item["audit_status"]
            elif raw_src.get("evidence"):
                merged_item["evidence"] = item.get("evidence") or base_dump["evidence"]

            is_changed = any(merged_item.get(k) != base_dump.get(k) for k in base_dump)
            if import_mode == "subgraph_upsert" and not is_changed and not has_note_override:
                continue
            out_items.append(merged_item)

        if out_items:
            cleaned[grp] = out_items

    return cleaned


def _normalize_sources(raw_sources: Any) -> list[SourceRecord]:
    out: list[SourceRecord] = []
    if not isinstance(raw_sources, list):
        return out
    for raw in raw_sources:
        if isinstance(raw, SourceRecord):
            out.append(raw)
        elif isinstance(raw, dict) and raw.get("id"):
            out.append(
                SourceRecord(
                    id=str(raw["id"]),
                    name=str(raw.get("name") or raw["id"]),
                    kind=str(raw.get("kind") or "research_article"),
                    doi=raw.get("doi"),
                    url=raw.get("url"),
                    local_file=raw.get("local_file"),
                    reading_status=str(raw.get("reading_status") or ""),
                    code_number=str(raw.get("code_number") or ""),
                    sha256=raw.get("sha256"),
                    inclusion_status=raw.get("inclusion_status"),
                    exclusion_reason=raw.get("exclusion_reason"),
                    corpus_rel_path=raw.get("corpus_rel_path"),
                    pdf_rel_path=raw.get("pdf_rel_path"),
                    parsed_rel_path=raw.get("parsed_rel_path"),
                )
            )
    return out


def build_draft_from_raw_payload(
    payload: dict[str, Any],
    domain_id: str,
    baseline: OntologyBundle,
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    html_data: dict[str, Any] | None = None,
    domain_rules: str | None = None,
    modeling_notes: dict[str, Any] | None = None,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    generation_mode: Literal[
        "imported_bundle", "existing_asset", "manual_patch", "online_extraction"
    ]
    | None = None,
    auto_review: dict[str, Any] | None = None,
    source_session_id: str | None = None,
) -> TopicDraftBundle:
    """Build a TopicDraftBundle from a raw JSON payload (TopicDraftBundle, OntologyBundle, or ontology.json)."""
    now = utc_now_iso()
    effective_import_mode: Literal["subgraph_upsert", "full_snapshot"] = (
        import_mode or "subgraph_upsert"
    )
    effective_gen_mode: Literal[
        "imported_bundle", "existing_asset", "manual_patch", "online_extraction"
    ] = generation_mode or "imported_bundle"

    # Case 1: Already a TopicDraftBundle payload
    if "upserts" in payload or ("draft_id" in payload and "baseline_version" in payload):
        raw_copy = dict(payload)
        raw_copy["domain_id"] = domain_id
        raw_copy["baseline_version"] = str(raw_copy.get("baseline_version") or baseline.version)
        raw_copy["baseline_sha256"] = str(raw_copy.get("baseline_sha256") or baseline.sha256)
        raw_copy["draft_id"] = draft_id or str(
            raw_copy.get("draft_id") or f"draft-{uuid.uuid4().hex[:10]}"
        )
        raw_copy["title"] = title or str(
            raw_copy.get("title") or f"{baseline.domain_name} 导入草稿"
        )
        if draft_label:
            raw_copy["draft_label"] = draft_label
        if import_mode is not None:
            raw_copy["import_mode"] = import_mode
        if generation_mode is not None:
            raw_copy["generation_mode"] = generation_mode
        raw_copy["proposed_by"] = str(raw_copy.get("proposed_by") or actor.name)
        raw_copy["created_at"] = str(raw_copy.get("created_at") or now)
        if domain_rules is not None and not raw_copy.get("domain_rules"):
            raw_copy["domain_rules"] = domain_rules
        if modeling_notes is not None and not raw_copy.get("modeling_notes"):
            raw_copy["modeling_notes"] = modeling_notes
        if auto_review is not None and not raw_copy.get("auto_review"):
            raw_copy["auto_review"] = auto_review
        if source_session_id is not None and not raw_copy.get("source_session_id"):
            raw_copy["source_session_id"] = source_session_id
        return TopicDraftBundle.model_validate(raw_copy)

    # Case 2: Full OntologyBundle JSON
    if payload.get("bundle_format") == "ontology-bundle-1":
        bundle_obj = OntologyBundle.model_validate(payload)
        raw_upserts = _bundle_to_upserts(bundle_obj)
        reconciled_upserts = _reconcile_kg_upserts_against_baseline(
            upserts=raw_upserts,
            raw_kg_payload=raw_upserts,
            baseline=baseline,
            import_mode=effective_import_mode,
            modeling_notes=modeling_notes,
        )
        return TopicDraftBundle(
            draft_id=draft_id or f"draft-{uuid.uuid4().hex[:10]}",
            domain_id=domain_id,
            title=title or f"{bundle_obj.domain_name} 导入包 ({bundle_obj.version})",
            topic_description=f"Imported from OntologyBundle {bundle_obj.version}",
            baseline_version=baseline.version,
            baseline_sha256=baseline.sha256,
            draft_label=draft_label or "imported",
            status="draft_for_audit",
            generation_mode=effective_gen_mode,
            import_mode=effective_import_mode,
            proposed_by=actor.name,
            created_at=now,
            upserts=reconciled_upserts,
            sources=list(bundle_obj.sources),
            domain_rules=domain_rules if domain_rules is not None else bundle_obj.domain_rules,
            modeling_notes=modeling_notes,
            auto_review=auto_review,
            source_session_id=source_session_id,
        )

    # Case 3: kg-ontology-1 / design.json / ontology.json (+ native modeling-notes.json or legacy HTML exhibit)
    effective_notes = modeling_notes
    if effective_notes is None and isinstance(payload.get("modeling_notes"), dict):
        effective_notes = payload["modeling_notes"]

    if effective_notes is not None or html_data is not None:
        synthesized = synthesize_bundle_from_sources(
            domain_id=domain_id,
            release_ontology=payload,
            html_data=html_data if effective_notes is None else None,
            export_ontology=payload,
            domain_rules=domain_rules or "",
            modeling_notes=effective_notes,
            manifest=manifest,
            parsed_docs=parsed_docs,
        )
        if isinstance(effective_notes, dict) and isinstance(effective_notes.get("terms"), dict):
            effective_notes = copy.deepcopy(effective_notes)
            synth_ev_by_code = {
                t.code: t.evidence
                for coll in (
                    synthesized.entity_types,
                    synthesized.relation_types,
                    synthesized.properties,
                    synthesized.parameter_catalog,
                )
                for t in coll
            }
            for t_code, t_entry in effective_notes["terms"].items():
                if not isinstance(t_entry, dict) or not isinstance(t_entry.get("evidence"), list):
                    continue
                synth_evs = synth_ev_by_code.get(str(t_code)) or []
                for idx_ev, raw_ev in enumerate(t_entry["evidence"]):
                    if (
                        isinstance(raw_ev, dict)
                        and not str(raw_ev.get("location") or "").strip()
                        and idx_ev < len(synth_evs)
                        and synth_evs[idx_ev].location
                    ):
                        raw_ev["location"] = synth_evs[idx_ev].location
        upserts = _reconcile_kg_upserts_against_baseline(
            upserts=_bundle_to_upserts(synthesized),
            raw_kg_payload=payload,
            baseline=baseline,
            import_mode=effective_import_mode,
            modeling_notes=effective_notes,
        )
        sources = list(synthesized.sources)
        rules_val = domain_rules if domain_rules is not None else synthesized.domain_rules
    else:
        raw_upserts: dict[str, list[dict[str, Any]]] = {}
        for key in _GROUPS:
            if isinstance(payload.get(key), list) and payload[key]:
                raw_upserts[key] = list(payload[key])
        upserts = _reconcile_kg_upserts_against_baseline(
            upserts=raw_upserts,
            raw_kg_payload=payload,
            baseline=baseline,
            import_mode=effective_import_mode,
            modeling_notes=None,
        )
        sources = _normalize_sources(payload.get("sources"))
        rules_val = domain_rules
        if rules_val is None and isinstance(payload.get("extraction_rules"), str):
            rules_val = payload["extraction_rules"]

    topic_desc = f"Imported from ontology JSON ({payload.get('format', 'custom')})"
    if effective_notes and isinstance(effective_notes.get("scope"), str) and effective_notes["scope"].strip():
        topic_desc = effective_notes["scope"].strip()

    effective_auto_review = auto_review
    if (
        effective_auto_review is None
        and isinstance(effective_notes, dict)
        and isinstance(effective_notes.get("auto_review"), dict)
    ):
        effective_auto_review = effective_notes["auto_review"]

    return TopicDraftBundle(
        draft_id=draft_id or f"draft-{uuid.uuid4().hex[:10]}",
        domain_id=domain_id,
        title=title or f"{baseline.domain_name} 导入草稿 ({payload.get('version') or 'custom'})",
        topic_description=topic_desc,
        baseline_version=baseline.version,
        baseline_sha256=baseline.sha256,
        draft_label=draft_label or str(payload.get("version") or "imported"),
        status="draft_for_audit",
        generation_mode=effective_gen_mode,
        import_mode=effective_import_mode,
        proposed_by=actor.name,
        created_at=now,
        upserts=upserts,
        sources=sources,
        domain_rules=rules_val,
        modeling_notes=effective_notes,
        auto_review=effective_auto_review,
        source_session_id=source_session_id,
    )


def build_draft_from_studio_directory(
    pkg_dir: Path,
    *,
    domain_id: str,
    baseline: OntologyBundle,
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    generation_mode: Literal[
        "imported_bundle", "existing_asset", "manual_patch", "online_extraction"
    ]
    | None = None,
    auto_review: dict[str, Any] | None = None,
    source_session_id: str | None = None,
) -> tuple[TopicDraftBundle, dict[str, Any] | None]:
    """Convert a Studio bundle directory into `(TopicDraftBundle, raw_kg_payload)` without persisting to `drafts/`."""
    ont_candidates = sorted(pkg_dir.rglob("ontology.json"))
    if not ont_candidates:
        ont_candidates = sorted(pkg_dir.rglob("design.json"))
    draft_candidates = sorted(pkg_dir.rglob("draft.json"))

    if draft_candidates:
        raw_draft = json.loads(draft_candidates[0].read_text(encoding="utf-8"))
        return (
            build_draft_from_raw_payload(
                raw_draft,
                domain_id=domain_id,
                baseline=baseline,
                actor=actor,
                import_mode=import_mode,
                draft_id=draft_id,
                title=title,
                draft_label=draft_label,
                manifest=manifest,
                parsed_docs=parsed_docs,
                generation_mode=generation_mode,
                auto_review=auto_review,
                source_session_id=source_session_id,
            ),
            None,
        )

    if not ont_candidates:
        raise FileNotFoundError(
            f"Neither ontology.json, design.json, nor draft.json found in package directory: {pkg_dir}"
        )

    raw_ont = json.loads(ont_candidates[0].read_text(encoding="utf-8"))

    # Native D8 path: read modeling-notes.json directly when present
    modeling_notes: dict[str, Any] | None = None
    notes_candidates = sorted(pkg_dir.rglob("modeling-notes.json"))
    if notes_candidates:
        parsed_notes = json.loads(notes_candidates[0].read_text(encoding="utf-8"))
        if isinstance(parsed_notes, dict):
            modeling_notes = parsed_notes

    # Legacy fallback path: extract `#ontology-data` from exhibit HTML only if modeling-notes.json is absent
    html_data: dict[str, Any] | None = None
    if modeling_notes is None:
        for html_name in ("本体展示.html", "atlas.html"):
            found = list(pkg_dir.rglob(html_name))
            if found:
                html_data = extract_html_ontology_data(found[0].read_text(encoding="utf-8"))
                break

    domain_rules: str | None = None
    for rules_name in ("domain-rules.txt", "抽取规则.txt"):
        found = list(pkg_dir.rglob(rules_name))
        if found:
            domain_rules = found[0].read_text(encoding="utf-8")
            break

    draft = build_draft_from_raw_payload(
        raw_ont,
        domain_id=domain_id,
        baseline=baseline,
        actor=actor,
        import_mode=import_mode,
        draft_id=draft_id,
        title=title,
        draft_label=draft_label,
        html_data=html_data,
        domain_rules=domain_rules,
        modeling_notes=modeling_notes,
        manifest=manifest,
        parsed_docs=parsed_docs,
        generation_mode=generation_mode,
        auto_review=auto_review,
        source_session_id=source_session_id,
    )
    return draft, raw_ont


def _extract_safe_zip(zip_bytes: bytes, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe ZIP member path rejected: {info.filename!r}")
            target = (dest_resolved / member_path).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"Unsafe ZIP extraction path rejected: {info.filename!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info.filename))


def _finalize_import(
    data_dir: Path,
    domain_id: str,
    draft: TopicDraftBundle,
    actor: ActorContext,
    raw_kg_payload: dict[str, Any] | None = None,
) -> PluginImportResult:
    saved_draft, patch, gate_report, merged = submit_or_update_draft(
        data_dir,
        domain_id,
        draft,
        actor,
        raw_kg_payload=raw_kg_payload,
    )
    return PluginImportResult(
        draft=saved_draft,
        patch=patch,
        gate_report=gate_report,
        merged_counts={
            "entity_types": len(merged.entity_types),
            "relation_types": len(merged.relation_types),
            "properties": len(merged.properties),
            "parameter_catalog": len(merged.parameter_catalog),
        },
    )


def _import_zip_bytes(
    content: bytes,
    domain_id: str,
    baseline: OntologyBundle,
    actor: ActorContext,
    opts: DraftImportOptions,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
) -> tuple[TopicDraftBundle, dict[str, Any] | None]:
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        _extract_safe_zip(content, tmp_path)
        return build_draft_from_studio_directory(
            tmp_path,
            domain_id=domain_id,
            baseline=baseline,
            actor=actor,
            import_mode=opts.import_mode,
            draft_id=opts.draft_id,
            title=opts.title,
            draft_label=opts.draft_label,
            manifest=manifest,
            parsed_docs=parsed_docs,
            generation_mode=opts.generation_mode,
            auto_review=opts.auto_review,
            source_session_id=opts.source_session_id,
        )


def _is_raw_kg_ontology_payload(payload: dict[str, Any]) -> bool:
    return (
        "upserts" not in payload
        and payload.get("bundle_format") != "ontology-bundle-1"
        and "draft_id" not in payload
    )


def _resolve_baseline_for_import(
    data_dir: Path,
    domain_id: str,
    opts: DraftImportOptions,
    actor: ActorContext,
    payload: dict[str, Any] | None = None,
) -> OntologyBundle:
    requested_bver = str(
        (payload.get("baseline_version") if isinstance(payload, dict) else None)
        or opts.baseline_version
        or ""
    ).strip()
    try:
        meta = read_domain_meta(data_dir, domain_id)
    except FileNotFoundError:
        if requested_bver == "0.0.0" or opts.domain_name:
            inferred_name = (
                opts.domain_name
                or (str(payload.get("domain") or "").strip() if isinstance(payload, dict) else "")
                or domain_id
            )
            return ensure_cold_start_domain_baseline(
                data_dir=data_dir,
                domain_id=domain_id,
                domain_name=inferred_name,
                actor=actor,
                baseline_version="0.0.0",
            )
        raise

    baseline_ver = requested_bver or str(meta.get("head_version") or "0.0.0")
    if baseline_ver == "0.0.0" and not (
        release_dir(data_dir, domain_id, "0.0.0") / "bundle.json"
    ).is_file():
        return ensure_cold_start_domain_baseline(
            data_dir=data_dir,
            domain_id=domain_id,
            domain_name=str(meta.get("display_name") or opts.domain_name or domain_id),
            actor=actor,
            baseline_version="0.0.0",
        )
    return read_release_bundle(data_dir, domain_id, baseline_ver)


def import_draft_from_payload(
    data_dir: Path,
    domain_id: str,
    payload: dict[str, Any],
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    options: DraftImportOptions | None = None,
) -> PluginImportResult:
    """Import a JSON payload into a domain's drafts/ and run StructuralGate."""
    opts = options or DraftImportOptions(
        import_mode=import_mode,
        draft_id=draft_id,
        title=title,
        draft_label=draft_label,
    )
    baseline = _resolve_baseline_for_import(
        data_dir=data_dir,
        domain_id=domain_id,
        opts=opts,
        actor=actor,
        payload=payload,
    )
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)

    is_kg_payload = _is_raw_kg_ontology_payload(payload)
    draft = build_draft_from_raw_payload(
        payload,
        domain_id=domain_id,
        baseline=baseline,
        actor=actor,
        import_mode=opts.import_mode,
        draft_id=opts.draft_id,
        title=opts.title,
        draft_label=opts.draft_label,
        manifest=manifest,
        parsed_docs=parsed_docs,
        generation_mode=opts.generation_mode,
        auto_review=opts.auto_review,
        source_session_id=opts.source_session_id,
    )
    return _finalize_import(
        data_dir,
        domain_id,
        draft,
        actor,
        raw_kg_payload=payload if is_kg_payload else None,
    )


def import_draft_from_path(
    data_dir: Path,
    domain_id: str,
    source_path: Path,
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    options: DraftImportOptions | None = None,
) -> PluginImportResult:
    """Import a TopicDraftBundle from a local JSON file, ZIP archive, or standard Studio package directory."""
    if not source_path.exists():
        raise FileNotFoundError(f"Import source does not exist: {source_path}")

    opts = options or DraftImportOptions(
        import_mode=import_mode,
        draft_id=draft_id,
        title=title,
        draft_label=draft_label,
    )
    baseline = _resolve_baseline_for_import(
        data_dir=data_dir,
        domain_id=domain_id,
        opts=opts,
        actor=actor,
    )
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)

    raw_kg_payload: dict[str, Any] | None = None
    if source_path.is_dir():
        draft, raw_kg_payload = build_draft_from_studio_directory(
            source_path,
            domain_id=domain_id,
            baseline=baseline,
            actor=actor,
            import_mode=opts.import_mode,
            draft_id=opts.draft_id,
            title=opts.title,
            draft_label=opts.draft_label,
            manifest=manifest,
            parsed_docs=parsed_docs,
            generation_mode=opts.generation_mode,
            auto_review=opts.auto_review,
            source_session_id=opts.source_session_id,
        )
    elif source_path.suffix.lower() == ".zip":
        draft, raw_kg_payload = _import_zip_bytes(
            source_path.read_bytes(),
            domain_id=domain_id,
            baseline=baseline,
            actor=actor,
            opts=opts,
            manifest=manifest,
            parsed_docs=parsed_docs,
        )
    else:
        raw = json.loads(source_path.read_text(encoding="utf-8"))
        if raw.get("baseline_version") and raw["baseline_version"] != baseline.version:
            baseline = _resolve_baseline_for_import(
                data_dir=data_dir,
                domain_id=domain_id,
                opts=opts.model_copy(update={"baseline_version": str(raw["baseline_version"])}),
                actor=actor,
                payload=raw,
            )
        raw_kg_payload = raw if _is_raw_kg_ontology_payload(raw) else None
        draft = build_draft_from_raw_payload(
            raw,
            domain_id=domain_id,
            baseline=baseline,
            actor=actor,
            import_mode=opts.import_mode,
            draft_id=opts.draft_id,
            title=opts.title,
            draft_label=opts.draft_label,
            manifest=manifest,
            parsed_docs=parsed_docs,
            generation_mode=opts.generation_mode,
            auto_review=opts.auto_review,
            source_session_id=opts.source_session_id,
        )

    return _finalize_import(
        data_dir, domain_id, draft, actor, raw_kg_payload=raw_kg_payload
    )


def import_draft_from_bytes(
    data_dir: Path,
    domain_id: str,
    filename: str,
    content: bytes,
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    options: DraftImportOptions | None = None,
) -> PluginImportResult:
    """Import an uploaded JSON or ZIP draft payload into a domain."""
    opts = options or DraftImportOptions(
        import_mode=import_mode,
        draft_id=draft_id,
        title=title,
        draft_label=draft_label,
    )
    if filename.lower().endswith(".zip"):
        baseline = _resolve_baseline_for_import(
            data_dir=data_dir,
            domain_id=domain_id,
            opts=opts,
            actor=actor,
        )
        manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)
        draft, raw_kg_payload = _import_zip_bytes(
            content,
            domain_id=domain_id,
            baseline=baseline,
            actor=actor,
            opts=opts,
            manifest=manifest,
            parsed_docs=parsed_docs,
        )
        return _finalize_import(
            data_dir, domain_id, draft, actor, raw_kg_payload=raw_kg_payload
        )

    payload = json.loads(content.decode("utf-8"))
    return import_draft_from_payload(
        data_dir=data_dir,
        domain_id=domain_id,
        payload=payload,
        actor=actor,
        options=opts,
    )
