"""Governance-layer loader bridging data-repo domain bundles & optional `atlas-v1-mapping.json` into pure `meta_schema.atlas_v1`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.governance.store import list_domains, read_release_bundle
from workbench.meta_schema.atlas_v1 import (
    build_panorama_coverage_from_entries,
    classify_bundle_atlas_modules,
    filter_bundle_term_codes_by_module,
)
from workbench.meta_schema.models import OntologyBundle

ATLAS_MAPPING_FILENAME = "atlas-v1-mapping.json"


def read_atlas_v1_mapping(data_dir: Path, domain_id: str) -> dict[str, Any] | None:
    """Read optional declarative `domains/<domain_id>/atlas-v1-mapping.json` from the data repo (never writes)."""
    did = (domain_id or "").strip()
    if not did or "/" in did or "\\" in did or ".." in did:
        return None
    mapping_path = data_dir / "domains" / did / ATLAS_MAPPING_FILENAME
    if not mapping_path.is_file():
        return None
    try:
        raw = json.loads(mapping_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def classify_domain_release_modules(
    data_dir: Path,
    domain_id: str,
    bundle: dict[str, Any] | OntologyBundle,
) -> tuple[dict[str, list[str]], dict[str, str], dict[str, int]]:
    """Classify one domain bundle using its optional data-repo mapping file plus generic Atlas V1.0 rules."""
    mapping_spec = read_atlas_v1_mapping(data_dir, domain_id)
    return classify_bundle_atlas_modules(bundle, mapping_spec=mapping_spec)


def filter_domain_term_codes_by_module(
    data_dir: Path,
    domain_id: str,
    bundle: dict[str, Any] | OntologyBundle,
    module_id: str,
) -> set[str]:
    """Filter active term codes of `domain_id`'s bundle belonging to `module_id`."""
    mapping_spec = read_atlas_v1_mapping(data_dir, domain_id)
    return filter_bundle_term_codes_by_module(bundle, module_id, mapping_spec=mapping_spec)


def _resolve_head_version(domain: dict[str, Any]) -> str:
    head = str(domain.get("head_version") or "").strip()
    if head:
        return head
    versions = [str(v) for v in (domain.get("release_versions") or []) if v]
    return versions[-1] if versions else ""


def load_panorama_coverage(data_dir: Path) -> dict[str, Any]:
    """Load registered domain bundles and build canonical `PanoramaCoverageResponse`."""
    entries: list[dict[str, Any]] = []
    for dom in list_domains(data_dir):
        did = str(dom.get("id") or "").strip()
        if not did:
            continue
        dname = str(dom.get("display_name") or did).strip()
        ver = _resolve_head_version(dom)
        bundle: OntologyBundle | None = None
        if ver:
            try:
                bundle = read_release_bundle(data_dir, did, ver)
            except (FileNotFoundError, ValueError):
                bundle = None
        entries.append(
            {
                "domain_id": did,
                "domain_name": dname,
                "version": ver,
                "bundle": bundle,
                "mapping_spec": read_atlas_v1_mapping(data_dir, did),
            }
        )
    cov = build_panorama_coverage_from_entries(entries)
    from workbench.governance.module_review import build_domains_world_model_overview

    cov["domains_overview"] = build_domains_world_model_overview(data_dir)
    return cov


__all__ = [
    "ATLAS_MAPPING_FILENAME",
    "classify_domain_release_modules",
    "filter_domain_term_codes_by_module",
    "load_panorama_coverage",
    "read_atlas_v1_mapping",
]
