"""Shared read-only bundle cache, stage/maturity readers, and formatting helpers for QA engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import (
    build_panorama_coverage_from_entries,
    classify_bundle_atlas_modules,
    filter_bundle_term_codes_by_module,
)
from workbench.meta_schema.evidence_mappers import apply_evidence_annotations_to_bundle
from workbench.meta_schema.models import (
    MaturityCell,
    OntologyBundle,
    StageMappingSpec,
)
from workbench.meta_schema.stage_gaps import resolve_term_stages

_BUNDLE_MEM_CACHE: dict[tuple[str, int, int], OntologyBundle] = {}


def validate_path_segment(seg: str, label: str) -> str:
    if not seg or "/" in seg or "\\" in seg or seg in {".", ".."} or ".." in seg:
        raise ValueError(f"Invalid {label}: {seg!r}")
    return seg


def safe_domain_dir(data_dir: Path, domain_id: str) -> Path:
    return data_dir / "domains" / validate_path_segment(domain_id, "domain_id")


def clip_text(text: str, max_len: int, full: bool) -> str:
    s = (text or "").strip()
    if full or max_len <= 0 or len(s) <= max_len:
        return s
    return s[:max_len] + "…"


def format_code_label(code: str, name_by_code: dict[str, str]) -> str:
    label = name_by_code.get(code)
    return f"{code}({label})" if label else code


def format_ref_short(evs: list[dict[str, Any]], clean_note: str) -> str:
    if evs:
        ev0 = evs[0]
        if ev0.get("doi") and ev0.get("source_id"):
            return f"{ev0['source_id']}/{ev0['doi']}"
        return str(ev0.get("source_id") or ev0.get("doi") or clean_note or "")
    return clean_note


def load_cached_bundle(
    data_dir: Path, domain_id: str, version: str | None = None
) -> OntologyBundle:
    """Load and mtime-cache a published OntologyBundle with derived evidence annotations merged."""
    ddir = safe_domain_dir(data_dir, domain_id)
    if not ddir.is_dir():
        raise FileNotFoundError(f"Domain not found: {domain_id}")
    ver = (version or "").strip()
    if not ver:
        dmeta = ddir / "domain.json"
        if dmeta.is_file():
            ver = str(
                json.loads(dmeta.read_text(encoding="utf-8")).get("head_version") or ""
            ).strip()
    if not ver:
        raise FileNotFoundError(f"No head_version found for domain: {domain_id}")
    validate_path_segment(ver, "version")
    bpath = (ddir / "releases" / ver / "bundle.json").resolve()
    if not bpath.is_file():
        raise FileNotFoundError(f"Release bundle not found: {domain_id}@{ver}")
    apath = ddir / "evidence-annotations" / f"{ver}.json"
    b_mtime_ns = bpath.stat().st_mtime_ns
    a_mtime_ns = apath.stat().st_mtime_ns if apath.is_file() else 0
    cache_key = (str(bpath), b_mtime_ns, a_mtime_ns)
    cached = _BUNDLE_MEM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if len(_BUNDLE_MEM_CACHE) > 32:
        _BUNDLE_MEM_CACHE.clear()
    loaded = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    annotations: dict[str, Any] | None = None
    if apath.is_file():
        annotations = json.loads(apath.read_text(encoding="utf-8"))
    if annotations is not None or any(
        ev.source_id == "S0"
        for coll in (
            loaded.entity_types,
            loaded.relation_types,
            loaded.properties,
            loaded.parameter_catalog,
        )
        for t in coll
        for ev in t.evidence
    ):
        loaded = apply_evidence_annotations_to_bundle(loaded, annotations)
    _BUNDLE_MEM_CACHE[cache_key] = loaded
    return loaded


def load_optional_bundle(
    data_dir: Path, domain_id: str, version: str | None = None
) -> OntologyBundle | None:
    """Best-effort wrapper around `load_cached_bundle` returning None on missing/invalid scope."""
    try:
        return load_cached_bundle(data_dir, domain_id, version)
    except Exception:
        return None


def read_domain_display_name(data_dir: Path, domain_id: str, fallback: str = "") -> str:
    dmeta = safe_domain_dir(data_dir, domain_id) / "domain.json"
    if dmeta.is_file():
        try:
            raw = json.loads(dmeta.read_text(encoding="utf-8"))
            name = str(raw.get("display_name") or "").strip()
            if name:
                return name
        except Exception:
            pass
    return fallback or domain_id


def read_stage_spec(data_dir: Path, domain_id: str) -> StageMappingSpec:
    spath = safe_domain_dir(data_dir, domain_id) / "stage-mapping.json"
    if spath.is_file():
        try:
            return StageMappingSpec.model_validate_json(spath.read_text(encoding="utf-8"))
        except Exception:
            pass
    return StageMappingSpec(domain_id=domain_id)


def read_stage_assignments(
    data_dir: Path, domain_id: str, bundle: OntologyBundle
) -> dict[str, list[str]]:
    spec = read_stage_spec(data_dir, domain_id)
    resolved = resolve_term_stages(bundle, spec)
    raw_map = resolved.get("term_stages") or {}
    return {k: [str(st) for st in v] for k, v in raw_map.items()}


def read_optional_atlas_v1_mapping(data_dir: Path, domain_id: str) -> dict[str, Any] | None:
    """Safely read optional declarative `domains/<domain_id>/atlas-v1-mapping.json` (read-only)."""
    try:
        mpath = safe_domain_dir(data_dir, domain_id) / "atlas-v1-mapping.json"
    except ValueError:
        return None
    if not mpath.is_file():
        return None
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def classify_domain_bundle_readonly(
    data_dir: Path,
    domain_id: str,
    bundle: OntologyBundle,
) -> tuple[dict[str, list[str]], dict[str, str], dict[str, int]]:
    """Classify a domain bundle using optional `atlas-v1-mapping.json` plus pure Atlas V1.0 rules."""
    mapping_spec = read_optional_atlas_v1_mapping(data_dir, domain_id)
    return classify_bundle_atlas_modules(bundle, mapping_spec=mapping_spec)


def filter_domain_bundle_codes_readonly(
    data_dir: Path,
    domain_id: str,
    bundle: OntologyBundle,
    module_id: str,
) -> set[str]:
    """Filter active term codes of `domain_id`'s bundle belonging to `module_id` (read-only)."""
    mapping_spec = read_optional_atlas_v1_mapping(data_dir, domain_id)
    return filter_bundle_term_codes_by_module(bundle, module_id, mapping_spec=mapping_spec)


def _discover_readonly_domain_ids(data_dir: Path) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    reg_path = data_dir / "registry.json"
    if reg_path.is_file():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
            for item in reg.get("domains") or []:
                if isinstance(item, dict):
                    did = str(item.get("id") or "").strip()
                    if did and did not in seen:
                        seen.add(did)
                        ordered.append(did)
        except (OSError, json.JSONDecodeError):
            pass
    domains_root = data_dir / "domains"
    if domains_root.is_dir():
        for d in sorted(domains_root.iterdir()):
            if d.is_dir() and (d / "domain.json").is_file() and d.name not in seen:
                seen.add(d.name)
                ordered.append(d.name)
    return ordered


def _resolve_readonly_head_version(data_dir: Path, domain_id: str) -> str:
    ddir = safe_domain_dir(data_dir, domain_id)
    dmeta = ddir / "domain.json"
    if dmeta.is_file():
        try:
            ver = str(json.loads(dmeta.read_text(encoding="utf-8")).get("head_version") or "").strip()
            if ver:
                return ver
        except (OSError, json.JSONDecodeError):
            pass
    releases_root = ddir / "releases"
    if not releases_root.is_dir():
        return ""
    versions = [
        entry.name
        for entry in sorted(releases_root.iterdir())
        if entry.name != "0.0.0" and entry.is_dir() and (entry / "bundle.json").is_file()
    ]
    return versions[-1] if versions else ""


def load_panorama_coverage_readonly(data_dir: Path) -> dict[str, Any]:
    """Read-only Panorama coverage loader for QA engine (never imports `workbench.governance`)."""
    entries: list[dict[str, Any]] = []
    for did in _discover_readonly_domain_ids(data_dir):
        try:
            ver = _resolve_readonly_head_version(data_dir, did)
        except ValueError:
            continue
        dname = read_domain_display_name(data_dir, did, did)
        bundle = load_optional_bundle(data_dir, did, ver) if ver else None
        entries.append(
            {
                "domain_id": did,
                "domain_name": dname,
                "version": ver,
                "bundle": bundle,
                "mapping_spec": read_optional_atlas_v1_mapping(data_dir, did),
            }
        )
    return build_panorama_coverage_from_entries(entries)


def read_maturity_summary(
    data_dir: Path,
    domain_id: str,
    *,
    full: bool = False,
    include_modeling: bool = False,
) -> dict[str, Any]:
    mpath = safe_domain_dir(data_dir, domain_id) / "maturity.json"
    if not mpath.is_file():
        return {}
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception:
        return {}
    cells_raw = (
        raw.get("cells")
        if isinstance(raw, dict) and isinstance(raw.get("cells"), dict)
        else raw
    )
    if not isinstance(cells_raw, dict):
        return {}
    out: dict[str, Any] = {}
    for st, item in cells_raw.items():
        if not isinstance(item, dict):
            continue
        try:
            cell = MaturityCell.model_validate(item)
            if full and include_modeling:
                out[st] = cell.model_dump(mode="json")
            elif include_modeling:
                out[st] = {"level": cell.level, "source_kind": cell.source_kind}
            else:
                out[st] = {"level": cell.level}
        except Exception:
            out[st] = {"level": item.get("level")}
    return out
