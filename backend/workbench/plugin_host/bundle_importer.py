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
    load_domain_corpus,
    read_domain_meta,
    read_release_bundle,
    utc_now_iso,
)
from workbench.meta_schema.converter import (
    extract_html_ontology_data,
    synthesize_bundle_from_sources,
)
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    OntologyBundle,
    SourceRecord,
    TopicDraftBundle,
)
from workbench.meta_schema.verbatim_matcher import ParsedDocument
from workbench.plugin_host.contract import DraftImportOptions, PluginImportResult


def _bundle_to_upserts(bundle: OntologyBundle) -> dict[str, list[dict[str, Any]]]:
    return {
        "entity_types": [e.model_dump(mode="json") for e in bundle.entity_types],
        "relation_types": [r.model_dump(mode="json") for r in bundle.relation_types],
        "properties": [p.model_dump(mode="json") for p in bundle.properties],
        "parameter_catalog": [p.model_dump(mode="json") for p in bundle.parameter_catalog],
    }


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
) -> TopicDraftBundle:
    """Build a TopicDraftBundle from a raw JSON payload (TopicDraftBundle, OntologyBundle, or ontology.json)."""
    now = utc_now_iso()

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
        raw_copy["proposed_by"] = str(raw_copy.get("proposed_by") or actor.name)
        raw_copy["created_at"] = str(raw_copy.get("created_at") or now)
        if domain_rules is not None and not raw_copy.get("domain_rules"):
            raw_copy["domain_rules"] = domain_rules
        if modeling_notes is not None and not raw_copy.get("modeling_notes"):
            raw_copy["modeling_notes"] = modeling_notes
        return TopicDraftBundle.model_validate(raw_copy)

    # Case 2: Full OntologyBundle JSON
    if payload.get("bundle_format") == "ontology-bundle-1":
        bundle_obj = OntologyBundle.model_validate(payload)
        return TopicDraftBundle(
            draft_id=draft_id or f"draft-{uuid.uuid4().hex[:10]}",
            domain_id=domain_id,
            title=title or f"{bundle_obj.domain_name} 导入包 ({bundle_obj.version})",
            topic_description=f"Imported from OntologyBundle {bundle_obj.version}",
            baseline_version=baseline.version,
            baseline_sha256=baseline.sha256,
            draft_label=draft_label or "imported",
            status="draft_for_audit",
            generation_mode="imported_bundle",
            import_mode=import_mode or "subgraph_upsert",
            proposed_by=actor.name,
            created_at=now,
            upserts=_bundle_to_upserts(bundle_obj),
            sources=list(bundle_obj.sources),
            domain_rules=domain_rules if domain_rules is not None else bundle_obj.domain_rules,
            modeling_notes=modeling_notes,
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
        upserts = _bundle_to_upserts(synthesized)
        sources = list(synthesized.sources)
        rules_val = domain_rules if domain_rules is not None else synthesized.domain_rules
    else:
        upserts = {}
        for key in ("entity_types", "relation_types", "properties", "parameter_catalog"):
            if isinstance(payload.get(key), list) and payload[key]:
                upserts[key] = list(payload[key])
        sources = _normalize_sources(payload.get("sources"))
        rules_val = domain_rules
        if rules_val is None and isinstance(payload.get("extraction_rules"), str):
            rules_val = payload["extraction_rules"]

    topic_desc = f"Imported from ontology JSON ({payload.get('format', 'custom')})"
    if effective_notes and isinstance(effective_notes.get("scope"), str) and effective_notes["scope"].strip():
        topic_desc = effective_notes["scope"].strip()

    return TopicDraftBundle(
        draft_id=draft_id or f"draft-{uuid.uuid4().hex[:10]}",
        domain_id=domain_id,
        title=title or f"{baseline.domain_name} 导入草稿 ({payload.get('version') or 'custom'})",
        topic_description=topic_desc,
        baseline_version=baseline.version,
        baseline_sha256=baseline.sha256,
        draft_label=draft_label or str(payload.get("version") or "imported"),
        status="draft_for_audit",
        generation_mode="imported_bundle",
        import_mode=import_mode or "subgraph_upsert",
        proposed_by=actor.name,
        created_at=now,
        upserts=upserts,
        sources=sources,
        domain_rules=rules_val,
        modeling_notes=effective_notes,
    )


def _import_from_directory(
    pkg_dir: Path,
    domain_id: str,
    baseline: OntologyBundle,
    actor: ActorContext,
    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None,
    draft_id: str | None = None,
    title: str | None = None,
    draft_label: str | None = None,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
) -> tuple[TopicDraftBundle, dict[str, Any] | None]:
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
        return _import_from_directory(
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
        )


def _is_raw_kg_ontology_payload(payload: dict[str, Any]) -> bool:
    return (
        "upserts" not in payload
        and payload.get("bundle_format") != "ontology-bundle-1"
        and "draft_id" not in payload
    )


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
    meta = read_domain_meta(data_dir, domain_id)
    baseline_ver = str(
        payload.get("baseline_version") or opts.baseline_version or meta["head_version"]
    )
    baseline = read_release_bundle(data_dir, domain_id, baseline_ver)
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
    meta = read_domain_meta(data_dir, domain_id)
    baseline = read_release_bundle(
        data_dir, domain_id, str(opts.baseline_version or meta["head_version"])
    )
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)

    raw_kg_payload: dict[str, Any] | None = None
    if source_path.is_dir():
        draft, raw_kg_payload = _import_from_directory(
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
            baseline = read_release_bundle(data_dir, domain_id, str(raw["baseline_version"]))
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
        meta = read_domain_meta(data_dir, domain_id)
        baseline = read_release_bundle(
            data_dir, domain_id, str(opts.baseline_version or meta["head_version"])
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
