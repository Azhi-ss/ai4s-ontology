"""Draft bundle importer supporting standard Studio packages (ontology.json + modeling-notes.json + domain-rules.txt), legacy HTML exhibits, TopicDraftBundle JSON, and ZIP archives (D8)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Literal
import zipfile

from workbench.actor import ActorContext
from workbench.governance.release_service import submit_or_update_draft
from workbench.governance.store import (
    load_domain_corpus,
    read_domain_meta,
    read_release_bundle,
    release_dir,
)
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle, TopicDraftBundle
from workbench.meta_schema.verbatim_matcher import ParsedDocument
from workbench.plugin_host.contract import DraftImportOptions, PluginImportResult

_GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")
from workbench.plugin_host.payload_normalizer import (
    build_draft_from_raw_payload,
    build_draft_from_studio_directory,
    build_empty_baseline_bundle,
    ensure_cold_start_domain_baseline,
)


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
