"""Decoupled SQLite FTS5 trigram index manager owned by qa_engine (ADR 0008)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import OntologyBundle

FTS_SCHEMA_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS fts_terms USING fts5(
    domain_id UNINDEXED,
    version UNINDEXED,
    kind UNINDEXED,
    code,
    name,
    definition,
    module,
    why_needed,
    source_note,
    evidence_text,
    units_or_datatype,
    tokenize='trigram'
);
"""


def _format_evidence_text(
    evidence_list: list[Any], source_doi_by_id: dict[str, str]
) -> str:
    parts: list[str] = []
    for ev in evidence_list:
        doi = ev.doi or source_doi_by_id.get(ev.source_id, "")
        chunks = [x for x in [ev.source_id, doi, ev.location, ev.quote] if x]
        if chunks:
            parts.append(" | ".join(chunks))
    return "\n".join(parts)


def ensure_fts_table(conn: sqlite3.Connection) -> None:
    """Create the fts_terms virtual table if it does not yet exist."""
    conn.executescript(FTS_SCHEMA_SQL)


def rebuild_bundle_fts(
    sqlite_path: Path, domain_id: str, bundle: OntologyBundle
) -> int:
    """Rebuild FTS5 trigram index rows for a domain from active terms in its OntologyBundle."""
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
    rows: list[tuple[str, ...]] = []

    for kind, items in (
        ("entity", bundle.entity_types),
        ("relation", bundle.relation_types),
        ("attribute", bundle.properties),
        ("parameter", bundle.parameter_catalog),
    ):
        for term in items:
            if term.lifecycle_status == "deprecated":
                continue
            extra = ""
            if kind == "attribute":
                extra = getattr(term, "datatype", "") or ""
            elif kind == "parameter":
                extra = " ".join(getattr(term, "units", []) or [])
            rows.append(
                (
                    domain_id,
                    bundle.version,
                    kind,
                    term.code,
                    term.name,
                    term.definition,
                    term.module or "",
                    term.why_needed,
                    term.source_note,
                    _format_evidence_text(term.evidence, source_doi_by_id),
                    extra,
                )
            )

    conn = sqlite3.connect(str(sqlite_path), timeout=30.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        ensure_fts_table(conn)
        with conn:
            conn.execute("DELETE FROM fts_terms WHERE domain_id = ?", (domain_id,))
            conn.executemany(
                """
                INSERT INTO fts_terms (
                    domain_id, version, kind, code, name, definition,
                    module, why_needed, source_note, evidence_text, units_or_datatype
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
    finally:
        conn.close()
    return len(rows)


def query_fts_codes(
    sqlite_path: Path, domain_id: str, query_text: str, limit: int
) -> list[str]:
    """Safely query SQLite FTS5 trigram index using double-quoted phrases."""
    if not sqlite_path.exists():
        return []
    tokens = [t.strip() for t in query_text.split() if len(t.strip()) >= 3]
    if not tokens:
        if len(query_text.strip()) >= 3:
            tokens = [query_text.strip()]
        else:
            return []
    match_expr = " AND ".join('"' + tok.replace('"', '""') + '"' for tok in tokens)
    try:
        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=10.0)
    except sqlite3.Error:
        try:
            conn = sqlite3.connect(str(sqlite_path), timeout=10.0)
        except sqlite3.Error:
            return []

    try:
        rows = conn.execute(
            """
            SELECT code
            FROM fts_terms
            WHERE domain_id = ? AND fts_terms MATCH ?
            ORDER BY bm25(fts_terms)
            LIMIT ?
            """,
            (domain_id, match_expr, limit),
        ).fetchall()
        return [str(r[0]) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
