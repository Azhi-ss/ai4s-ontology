"""Filesystem snapshot persistence for ontology releases, drafts, maturity, and exhibits (ADR 0005, 0009)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from workbench.meta_schema.evidence_mappers import apply_evidence_annotations_to_bundle
from workbench.meta_schema.models import (
    GateReport,
    LiteratureAlignmentManifest,
    MaturityCell,
    OntologyBundle,
    OntologyPatch,
    ProcessStageId,
    StageMappingSpec,
    TopicDraftBundle,
)
from workbench.meta_schema.verbatim_matcher import ParsedDocument, parse_structured_markdown

STAGES: tuple[ProcessStageId, ...] = ("recipe", "process", "characterize", "quality")


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _validate_segment(value: str, label: str) -> str:
    if not value or "/" in value or "\\" in value or value in {".", ".."} or ".." in value:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def domain_dir(data_dir: Path, domain_id: str) -> Path:
    """Return path to domains/<domain_id> safely."""
    return data_dir / "domains" / _validate_segment(domain_id, "domain_id")


def release_dir(data_dir: Path, domain_id: str, version: str) -> Path:
    """Return path to domains/<domain_id>/releases/<version> safely."""
    return domain_dir(data_dir, domain_id) / "releases" / _validate_segment(version, "version")


def draft_dir(data_dir: Path, domain_id: str, draft_id: str) -> Path:
    """Return path to domains/<domain_id>/drafts/<draft_id> safely."""
    return domain_dir(data_dir, domain_id) / "drafts" / _validate_segment(draft_id, "draft_id")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)


def read_registry(data_dir: Path) -> dict[str, Any]:
    """Read registry.json or return an empty structure if absent."""
    reg_path = data_dir / "registry.json"
    if not reg_path.exists():
        return {"domains": [], "updated_at": ""}
    return json.loads(reg_path.read_text(encoding="utf-8"))


def write_registry(data_dir: Path, registry: dict[str, Any]) -> None:
    """Persist registry.json atomically."""
    _write_json(data_dir / "registry.json", registry)


def read_domain_meta(data_dir: Path, domain_id: str) -> dict[str, Any]:
    """Read domains/<domain_id>/domain.json."""
    path = domain_dir(data_dir, domain_id) / "domain.json"
    if not path.exists():
        raise FileNotFoundError(f"Domain metadata not found for {domain_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_domain_meta(data_dir: Path, domain_id: str, meta: dict[str, Any]) -> None:
    """Write domains/<domain_id>/domain.json."""
    _write_json(domain_dir(data_dir, domain_id) / "domain.json", meta)


def list_release_versions(data_dir: Path, domain_id: str) -> list[str]:
    """Return available formal release versions for a domain (excluding synthetic 0.0.0 cold-start baseline)."""
    releases_root = domain_dir(data_dir, domain_id) / "releases"
    if not releases_root.exists():
        return []
    versions: list[str] = []
    for entry in sorted(releases_root.iterdir()):
        if entry.name == "0.0.0":
            continue
        if entry.is_dir() and (entry / "bundle.json").exists():
            versions.append(entry.name)
    return versions


def _normalize_suggested_questions(raw: Any) -> list[str]:
    """Normalize optional domain-curated starter questions to a clean string list."""
    if not isinstance(raw, list):
        return []
    cleaned: list[str] = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
            if text:
                cleaned.append(text)
    return cleaned


def list_domains(data_dir: Path) -> list[dict[str, Any]]:
    """Dynamically list domains from registry.json AND domains/*/domain.json."""
    registry = read_registry(data_dir)
    ordered_ids: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}

    for item in registry.get("domains", []):
        if isinstance(item, dict) and item.get("id"):
            did = str(item["id"])
            ordered_ids.append(did)
            by_id[did] = dict(item)

    domains_root = data_dir / "domains"
    if domains_root.exists():
        for entry in sorted(domains_root.iterdir()):
            if not entry.is_dir():
                continue
            djson = entry / "domain.json"
            if not djson.exists():
                continue
            try:
                meta = json.loads(djson.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            did = str(meta.get("id") or entry.name)
            if did not in by_id:
                ordered_ids.append(did)
                by_id[did] = meta
            else:
                if "suggested_questions" not in meta:
                    by_id[did].pop("suggested_questions", None)
                by_id[did].update(meta)

    result: list[dict[str, Any]] = []
    for did in ordered_ids:
        entry = dict(by_id[did])
        versions = list_release_versions(data_dir, did)
        head_version = entry.get("head_version")
        if entry.get("is_cold_start_draft") is True or head_version == "0.0.0" or not versions:
            # Cold-start draft domains remain staged out of public registry/selectors until first owner-approved release.
            continue
        if not head_version and versions:
            head_version = versions[-1]
        entry["id"] = did
        entry["head_version"] = head_version
        entry["versions"] = versions
        entry["suggested_questions"] = _normalize_suggested_questions(
            entry.get("suggested_questions")
        )
        if head_version:
            bpath = release_dir(data_dir, did, head_version) / "bundle.json"
            if bpath.exists():
                bdata = json.loads(bpath.read_text(encoding="utf-8"))
                entry["counts"] = {
                    "entity_types": len(bdata.get("entity_types", [])),
                    "relation_types": len(bdata.get("relation_types", [])),
                    "properties": len(bdata.get("properties", [])),
                    "parameter_catalog": len(bdata.get("parameter_catalog", [])),
                    "sources": len(bdata.get("sources", [])),
                }
        result.append(entry)
    return result


def read_evidence_annotations(
    data_dir: Path, domain_id: str, version: str
) -> dict[str, Any] | None:
    """Read derived evidence annotations for a published release if present."""
    path = (
        domain_dir(data_dir, domain_id)
        / "evidence-annotations"
        / f"{_validate_segment(version, 'version')}.json"
    )
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_evidence_annotations(
    data_dir: Path, domain_id: str, version: str, payload: dict[str, Any]
) -> Path:
    """Persist derived evidence annotations without modifying `releases/<version>/`."""
    path = (
        domain_dir(data_dir, domain_id)
        / "evidence-annotations"
        / f"{_validate_segment(version, 'version')}.json"
    )
    _write_json(path, payload)
    return path


def read_literature_manifest(
    data_dir: Path, domain_id: str
) -> LiteratureAlignmentManifest | None:
    """Read `domains/<domain_id>/literature-manifest.json` if present."""
    path = domain_dir(data_dir, domain_id) / "literature-manifest.json"
    if not path.exists():
        return None
    return LiteratureAlignmentManifest.model_validate_json(path.read_text(encoding="utf-8"))


def write_literature_manifest(
    data_dir: Path, domain_id: str, manifest: LiteratureAlignmentManifest
) -> Path:
    """Persist `domains/<domain_id>/literature-manifest.json`."""
    path = domain_dir(data_dir, domain_id) / "literature-manifest.json"
    _write_json(path, manifest.model_dump(mode="json"))
    return path


def load_domain_parsed_docs(
    data_dir: Path,
    domain_id: str,
    manifest: LiteratureAlignmentManifest | None = None,
) -> dict[str, ParsedDocument] | None:
    """Load parsed Markdown documents for all `included` entries of a domain."""
    effective_manifest = manifest or read_literature_manifest(data_dir, domain_id)
    if effective_manifest is None:
        return None
    docs: dict[str, ParsedDocument] = {}
    ddir = domain_dir(data_dir, domain_id)
    cache_by_path: dict[Path, ParsedDocument] = {}
    for entry in effective_manifest.entries:
        if entry.inclusion_status != "included" or not entry.parsed_rel_path:
            continue
        rel = Path(entry.parsed_rel_path)
        candidate = data_dir / rel
        if not candidate.exists():
            candidate = ddir / rel
        if not candidate.exists():
            continue
        resolved = candidate.resolve()
        if resolved not in cache_by_path:
            md_text = resolved.read_text(encoding="utf-8")
            cache_by_path[resolved] = parse_structured_markdown(
                md_text, source_id=entry.source_id
            )
        doc = cache_by_path[resolved]
        docs[entry.source_id] = doc
        for alias_id in entry.alias_source_ids:
            docs.setdefault(alias_id, doc)
    return docs


def load_domain_corpus(
    data_dir: Path,
    domain_id: str,
) -> tuple[LiteratureAlignmentManifest | None, dict[str, ParsedDocument] | None]:
    """Load both the domain literature manifest and its parsed Markdown documents in one call."""
    manifest = read_literature_manifest(data_dir, domain_id)
    parsed_docs = load_domain_parsed_docs(data_dir, domain_id, manifest)
    return manifest, parsed_docs


def read_release_bundle(
    data_dir: Path,
    domain_id: str,
    version: str | None = None,
    *,
    apply_annotations: bool = True,
) -> OntologyBundle:
    """Load OntologyBundle for a release version (defaulting to head_version)."""
    if version is None:
        meta = read_domain_meta(data_dir, domain_id)
        version = str(meta.get("head_version") or "")
        if not version:
            versions = list_release_versions(data_dir, domain_id)
            if not versions:
                raise FileNotFoundError(f"No releases found for domain {domain_id!r}")
            version = versions[-1]
    bpath = release_dir(data_dir, domain_id, version) / "bundle.json"
    if not bpath.exists():
        cold_bpath = domain_dir(data_dir, domain_id) / ".cold-start-baseline.json"
        if version == "0.0.0" and cold_bpath.is_file():
            return OntologyBundle.model_validate_json(
                cold_bpath.read_text(encoding="utf-8")
            )
        raise FileNotFoundError(f"Release bundle not found: {domain_id}@{version}")
    bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    if apply_annotations:
        annotations = read_evidence_annotations(data_dir, domain_id, version)
        if annotations is not None or any(
            ev.source_id == "S0"
            for coll in (
                bundle.entity_types,
                bundle.relation_types,
                bundle.properties,
                bundle.parameter_catalog,
            )
            for t in coll
            for ev in t.evidence
        ):
            bundle = apply_evidence_annotations_to_bundle(bundle, annotations)
    return bundle


def read_release_ontology_json(
    data_dir: Path, domain_id: str, version: str
) -> dict[str, Any]:
    """Read standard kg-ontology-1 ontology.json for a release."""
    path = release_dir(data_dir, domain_id, version) / "ontology.json"
    if not path.exists():
        raise FileNotFoundError(f"Release ontology.json not found: {domain_id}@{version}")
    return json.loads(path.read_text(encoding="utf-8"))


def read_release_manifest(
    data_dir: Path, domain_id: str, version: str
) -> dict[str, Any]:
    """Read manifest.json for a release if present."""
    path = release_dir(data_dir, domain_id, version) / "manifest.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def read_release_rules(data_dir: Path, domain_id: str, version: str) -> str:
    """Read domain-rules.txt for a release (or bundle.domain_rules fallback)."""
    path = release_dir(data_dir, domain_id, version) / "domain-rules.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    bundle = read_release_bundle(data_dir, domain_id, version)
    return bundle.domain_rules or ""


def read_release_atlas_html(data_dir: Path, domain_id: str, version: str) -> str | None:
    """Read pre-compiled offline atlas.html for a release if it exists."""
    path = release_dir(data_dir, domain_id, version) / "atlas.html"
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def write_release_snapshot(
    data_dir: Path,
    domain_id: str,
    version: str,
    bundle: OntologyBundle,
    ontology_json_dict: dict[str, Any],
    domain_rules: str,
    atlas_html: str,
    manifest: dict[str, Any],
) -> Path:
    """Write all release artifacts into domains/<domain_id>/releases/<version>/."""
    rdir = release_dir(data_dir, domain_id, version)
    rdir.mkdir(parents=True, exist_ok=True)
    _write_json(rdir / "bundle.json", bundle.model_dump(mode="json"))
    _write_json(rdir / "ontology.json", ontology_json_dict)
    _write_text(rdir / "domain-rules.txt", domain_rules)
    _write_text(rdir / "atlas.html", atlas_html)
    _write_json(rdir / "manifest.json", manifest)
    return rdir


def sync_registry_for_domain(
    data_dir: Path,
    domain_id: str,
    display_name: str,
    owner: str,
    head_version: str,
) -> None:
    """Upsert domain metadata in both domain.json and registry.json."""
    now = utc_now_iso()
    dpath = domain_dir(data_dir, domain_id) / "domain.json"
    existing_meta: dict[str, Any] = {}
    if dpath.exists():
        existing_meta = json.loads(dpath.read_text(encoding="utf-8"))
    meta = {
        **existing_meta,
        "id": domain_id,
        "display_name": display_name,
        "owner": owner,
        "head_version": head_version,
        "created_at": existing_meta.get("created_at") or now,
        "updated_at": now,
    }
    write_domain_meta(data_dir, domain_id, meta)

    registry = read_registry(data_dir)
    domains_list: list[dict[str, Any]] = list(registry.get("domains", []))
    normalized_questions = _normalize_suggested_questions(meta.get("suggested_questions"))

    def _build_registry_entry(base: dict[str, Any] | None = None) -> dict[str, Any]:
        entry_item: dict[str, Any] = {
            **(base or {}),
            "id": domain_id,
            "display_name": display_name,
            "owner": owner,
            "head_version": head_version,
        }
        if normalized_questions:
            entry_item["suggested_questions"] = normalized_questions
        else:
            entry_item.pop("suggested_questions", None)
        return entry_item

    found = False
    for idx, item in enumerate(domains_list):
        if item.get("id") == domain_id:
            domains_list[idx] = _build_registry_entry(item)
            found = True
            break
    if not found:
        domains_list.append(_build_registry_entry())
    write_registry(data_dir, {"domains": domains_list, "updated_at": now})


def read_stage_mapping(data_dir: Path, domain_id: str) -> StageMappingSpec:
    """Read stage-mapping.json or return an empty StageMappingSpec."""
    path = domain_dir(data_dir, domain_id) / "stage-mapping.json"
    if not path.exists():
        return StageMappingSpec(domain_id=domain_id)
    return StageMappingSpec.model_validate_json(path.read_text(encoding="utf-8"))


def write_stage_mapping(
    data_dir: Path, domain_id: str, spec: StageMappingSpec
) -> None:
    """Persist stage-mapping.json for a domain."""
    _write_json(
        domain_dir(data_dir, domain_id) / "stage-mapping.json",
        spec.model_dump(mode="json"),
    )


def read_maturity(data_dir: Path, domain_id: str) -> dict[str, MaturityCell]:
    """Read maturity.json into a stage -> MaturityCell map."""
    path = domain_dir(data_dir, domain_id) / "maturity.json"
    cells: dict[str, MaturityCell] = {}
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "cells" in raw and isinstance(raw["cells"], dict):
            for stage, cell_data in raw["cells"].items():
                cells[stage] = MaturityCell.model_validate(
                    {"domain_id": domain_id, "stage": stage, **cell_data}
                )
        elif isinstance(raw, list):
            for item in raw:
                cell = MaturityCell.model_validate({"domain_id": domain_id, **item})
                cells[cell.stage] = cell

    for stage in STAGES:
        if stage not in cells:
            cells[stage] = MaturityCell(
                domain_id=domain_id,
                stage=stage,
                level=None,
                source_kind="seed_demo",
                note="待评估（尚未写入成熟度评估）",
            )
    return cells


def write_maturity(
    data_dir: Path, domain_id: str, cells: dict[str, MaturityCell]
) -> None:
    """Write maturity.json for a domain."""
    payload = {
        "domain_id": domain_id,
        "cells": {
            stage: cell.model_dump(mode="json") for stage, cell in cells.items()
        },
    }
    _write_json(domain_dir(data_dir, domain_id) / "maturity.json", payload)


def list_drafts(data_dir: Path, domain_id: str) -> list[TopicDraftBundle]:
    """List all TopicDraftBundles under domains/<domain_id>/drafts/."""
    drafts_root = domain_dir(data_dir, domain_id) / "drafts"
    if not drafts_root.exists():
        return []
    drafts: list[TopicDraftBundle] = []
    for entry in sorted(drafts_root.iterdir()):
        dfile = entry / "draft.json"
        if entry.is_dir() and dfile.exists():
            drafts.append(TopicDraftBundle.model_validate_json(dfile.read_text(encoding="utf-8")))
    drafts.sort(key=lambda d: d.created_at or "", reverse=True)
    return drafts


def read_draft_artifacts(
    data_dir: Path, domain_id: str, draft_id: str
) -> tuple[TopicDraftBundle, OntologyPatch | None, GateReport | None]:
    """Read draft.json, optional patch.json, and optional gate-report.json."""
    ddir = draft_dir(data_dir, domain_id, draft_id)
    dfile = ddir / "draft.json"
    if not dfile.exists():
        raise FileNotFoundError(f"Draft not found: {domain_id}/{draft_id}")
    draft = TopicDraftBundle.model_validate_json(dfile.read_text(encoding="utf-8"))

    pfile = ddir / "patch.json"
    patch = (
        OntologyPatch.model_validate_json(pfile.read_text(encoding="utf-8"))
        if pfile.exists()
        else None
    )

    gfile = ddir / "gate-report.json"
    gate_report = (
        GateReport.model_validate_json(gfile.read_text(encoding="utf-8"))
        if gfile.exists()
        else None
    )
    return draft, patch, gate_report


def write_draft_artifacts(
    data_dir: Path,
    domain_id: str,
    draft: TopicDraftBundle,
    patch: OntologyPatch | None = None,
    gate_report: GateReport | None = None,
) -> Path:
    """Write draft.json, patch.json, and gate-report.json into domains/<domain_id>/drafts/<draft_id>/."""
    ddir = draft_dir(data_dir, domain_id, draft.draft_id)
    ddir.mkdir(parents=True, exist_ok=True)
    _write_json(ddir / "draft.json", draft.model_dump(mode="json"))
    if patch is not None:
        _write_json(ddir / "patch.json", patch.model_dump(mode="json"))
    if gate_report is not None:
        _write_json(ddir / "gate-report.json", gate_report.model_dump(mode="json"))
    return ddir
