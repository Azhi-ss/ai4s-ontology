"""Shared fail-closed XML DTD/ENTITY (XXE) guard used before any stdlib ElementTree parsing."""

from __future__ import annotations

from pathlib import Path
import re

_ENTITY_FORBIDDEN_RE = re.compile(rb"<!\s*ENTITY\b", re.IGNORECASE)
_DOCTYPE_ANY_RE = re.compile(rb"<!\s*DOCTYPE\b", re.IGNORECASE)
_BENIGN_JATS_BIOC_DOCTYPE_RE = re.compile(
    rb"<!DOCTYPE\s+(?:"
    rb'article\s+PUBLIC\s+"[^"\[\]<>]+"\s+"[A-Za-z0-9._-]+\.dtd"'
    rb"|"
    rb'collection\s+SYSTEM\s+"BioC\.dtd"'
    rb")\s*>",
    re.IGNORECASE,
)


def reject_unsafe_xml_bytes(
    raw_bytes: bytes,
    *,
    context: str = "XML",
    allow_public_jats_dtd: bool = False,
) -> bytes:
    """Reject raw XML bytes containing unsafe DTD/ENTITY declarations before ElementTree parsing.

    When `allow_public_jats_dtd=True` (used for scientific JATS/BioC corpus articles), bare-filename
    standard NLM JATS `PUBLIC` / `BioC.dtd` declarations without internal `[...]` subsets or
    `<!ENTITY` definitions are stripped safely; all `<!ENTITY`, internal subsets, URIs, and other
    `<!DOCTYPE` declarations are rejected fail-closed.
    """
    payload = raw_bytes or b""
    if _ENTITY_FORBIDDEN_RE.search(payload):
        raise ValueError(f"{context} 包含受禁 DTD/ENTITY 声明，已拒绝解析。")
    if allow_public_jats_dtd:
        stripped = _BENIGN_JATS_BIOC_DOCTYPE_RE.sub(b"", payload)
        if _DOCTYPE_ANY_RE.search(stripped):
            raise ValueError(f"{context} 包含受禁 DTD/ENTITY 声明，已拒绝解析。")
        return stripped
    if _DOCTYPE_ANY_RE.search(payload):
        raise ValueError(f"{context} 包含受禁 DTD/ENTITY 声明，已拒绝解析。")
    return payload


def reject_unsafe_xml_file(
    xml_path: Path,
    *,
    context: str = "XML",
    allow_public_jats_dtd: bool = False,
) -> bytes:
    """Read XML file bytes and fail closed if unsafe DTD/ENTITY declarations are present."""
    raw = xml_path.read_bytes()
    return reject_unsafe_xml_bytes(
        raw,
        context=context,
        allow_public_jats_dtd=allow_public_jats_dtd,
    )
