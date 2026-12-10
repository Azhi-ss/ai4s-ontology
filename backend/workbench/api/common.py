"""Shared FastAPI route dependencies and response helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import HTTPException

from workbench.governance.release_service import recommend_next_version
from workbench.governance.store import read_domain_meta


def ensure_domain_exists(data_dir: Path, domain_id: str) -> dict[str, Any]:
    """Read domain.json or translate missing/invalid domain errors into HTTP 404/400."""
    try:
        return read_domain_meta(data_dir, domain_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def recommended_versions_list(head_version: str) -> list[str]:
    """Return ordered list of suggested next release versions."""
    if head_version.strip() == "0.0.0":
        return ["0.1.0", "0.0.1", "1.0.0"]
    v_patch = recommend_next_version(head_version, bump="patch")
    v_minor = recommend_next_version(head_version, bump="minor")
    out = [v_patch]
    if v_minor != v_patch:
        out.append(v_minor)
    return out
