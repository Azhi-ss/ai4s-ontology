"""Production 4-source open academic search and domain-whitelisted OA full-text fetcher (EXTRACTION-SPEC §8.3)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any
from urllib.parse import quote, quote_plus, urljoin, urlparse
import xml.etree.ElementTree as ET

import httpx

from workbench.corpus.parsers import (
    extract_jats_metadata_safe,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
)
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.extraction.skills_registry import RESEARCH_FILES_SCRIPT
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
)
from workbench.meta_schema.verbatim_matcher import (
    normalize_doi_string,
    parse_structured_markdown,
)

USER_AGENT = "OntologyWorkbench/1.0 (mailto:owner@ontology-workbench.local)"
MAX_ACADEMIC_FETCH_BYTES = 50 * 1024 * 1024  # 50 MB
_ARXIV_ID_RE = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[A-Za-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$"
)

# Strict academic domain whitelist for full-text fetching (checked on every redirect hop).
ACADEMIC_FETCH_WHITELIST: frozenset[str] = frozenset(
    {
        "pmc.ncbi.nlm.nih.gov",
        "www.ncbi.nlm.nih.gov",
        "eutils.ncbi.nlm.nih.gov",
        "api.ncbi.nlm.nih.gov",
        "ftp.ncbi.nlm.nih.gov",
        "www.ebi.ac.uk",
        "europepmc.org",
        "api.openalex.org",
        "openalex.org",
        "api.crossref.org",
        "doi.org",
        "dx.doi.org",
        "arxiv.org",
        "export.arxiv.org",
        # Open-access academic publishers & institutional repositories
        "www.mdpi.com",
        "mdpi-res.com",
        "res.mdpi.com",
        "www.jstage.jst.go.jp",
        "downloads.hindawi.com",
        "journals.plos.org",
        "www.frontiersin.org",
        "peerj.com",
        "iopscience.iop.org",
        "link.springer.com",
        "springeropen.com",
        "www.nature.com",
        "pp.bme.hu",
        "ir.library.osaka-u.ac.jp",
        "zenodo.org",
    }
)

_CAPTCHA_OR_WALL_MARKERS = (
    "cf-chl-bypass",
    "cloudflare turnstile",
    "verify you are human",
    "g-recaptcha",
    "hcaptcha",
    "access institutional sign in",
    "sign in via your institution",
    "purchase this article",
    "subscribe to read",
)


class RestrictedSourceStoppedError(PermissionError):
    """Raised immediately when encountering a non-whitelisted host, login wall, paywall, or CAPTCHA."""

    def __init__(self, message: str, *, stop_reason: str = "restricted_wall") -> None:
        super().__init__(message)
        self.stop_reason = stop_reason


def is_whitelisted_academic_url(url: str) -> bool:
    """Return True iff URL is HTTPS/HTTP and its hostname is in ACADEMIC_FETCH_WHITELIST."""
    if not url:
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(
        host == allowed or host.endswith("." + allowed)
        for allowed in ACADEMIC_FETCH_WHITELIST
    )


def _strip_xml_tags(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", cleaned).strip()


def _reconstruct_openalex_abstract(inv: dict[str, list[int]] | None) -> str:
    if not isinstance(inv, dict) or not inv:
        return ""
    pos_to_word: dict[int, str] = {}
    for word, positions in inv.items():
        if isinstance(positions, list):
            for p in positions:
                if isinstance(p, int):
                    pos_to_word[p] = word
    if not pos_to_word:
        return ""
    if max(pos_to_word) > 5000:
        return ""
    return " ".join(pos_to_word[i] for i in sorted(pos_to_word)).strip()


def normalize_pmcid(raw: str | None) -> str | None:
    """Normalize PMCID like '3913080' or 'pmc3913080' to 'PMC3913080'."""
    if not raw:
        return None
    m = re.search(r"(PMC\d+|\b\d{5,9}\b)", str(raw).strip(), re.IGNORECASE)
    if not m:
        return None
    tok = m.group(1).upper()
    return tok if tok.startswith("PMC") else f"PMC{tok}"


def _norm_title_key(title: str, year: Any, first_author: str) -> str:
    t = "".join(c for c in title.lower() if c.isalnum())
    a = "".join(c for c in first_author.lower() if c.isalnum())
    return f"title:{t[:120]}|{year or ''}|{a[:40]}"


def _search_openalex(query: str, limit: int, timeout_s: float = 10.0) -> list[dict[str, Any]]:
    url = f"https://api.openalex.org/works?search={quote_plus(query)}&per-page={limit}"
    raw_bytes, _, _ = whitelisted_get_bytes(url, timeout_s=timeout_s)
    data = json.loads(raw_bytes.decode("utf-8"))

    out: list[dict[str, Any]] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        doi = normalize_doi_string(item.get("doi"))
        ids = item.get("ids") if isinstance(item.get("ids"), dict) else {}
        pmcid = normalize_pmcid(ids.get("pmcid"))
        authors = [
            str(((a or {}).get("author") or {}).get("display_name") or "").strip()
            for a in (item.get("authorships") or [])
            if isinstance(a, dict)
        ]
        authors = [a for a in authors if a]
        prim = item.get("primary_location") if isinstance(item.get("primary_location"), dict) else {}
        src = prim.get("source") if isinstance(prim.get("source"), dict) else {}
        journal = str(src.get("display_name") or "").strip()

        pdf_candidates: list[str] = []
        best_oa = item.get("best_oa_location") if isinstance(item.get("best_oa_location"), dict) else {}
        if best_oa.get("pdf_url"):
            pdf_candidates.append(str(best_oa["pdf_url"]))
        for loc in item.get("locations") or []:
            if isinstance(loc, dict) and loc.get("pdf_url"):
                pdf_candidates.append(str(loc["pdf_url"]))
        whitelisted_pdf = next((u for u in pdf_candidates if is_whitelisted_academic_url(u)), None)

        out.append(
            {
                "source_api": "openalex",
                "doi": doi,
                "pmcid": pmcid,
                "arxiv_id": None,
                "title": str(item.get("title") or item.get("display_name") or "").strip(),
                "authors": authors[:8],
                "year": item.get("publication_year"),
                "journal": journal,
                "abstract": _reconstruct_openalex_abstract(item.get("abstract_inverted_index")),
                "is_oa": bool((item.get("open_access") or {}).get("is_oa")) or bool(pmcid or whitelisted_pdf),
                "has_jats_xml": bool(pmcid),
                "oa_pdf_url": whitelisted_pdf,
                "raw_oa_pdf_url": pdf_candidates[0] if pdf_candidates else None,
            }
        )
    return out


def _search_europe_pmc(query: str, limit: int, timeout_s: float = 9.0) -> list[dict[str, Any]]:
    url = (
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
        f"?query={quote_plus(query)}&resultType=core&format=json&pageSize={limit}"
    )
    raw_bytes, _, _ = whitelisted_get_bytes(url, timeout_s=timeout_s)
    data = json.loads(raw_bytes.decode("utf-8"))

    out: list[dict[str, Any]] = []
    results = ((data.get("resultList") or {}).get("result")) or []
    for item in results:
        if not isinstance(item, dict):
            continue
        doi = normalize_doi_string(item.get("doi"))
        pmcid = normalize_pmcid(item.get("pmcid"))
        author_str = str(item.get("authorString") or "").strip()
        authors = [a.strip() for a in author_str.split(",") if a.strip()][:8]
        pdf_url: str | None = None
        for ft in ((item.get("fullTextUrlList") or {}).get("fullTextUrl")) or []:
            if isinstance(ft, dict) and str(ft.get("documentStyle") or "").lower() == "pdf":
                cand = str(ft.get("url") or "").strip()
                if is_whitelisted_academic_url(cand):
                    pdf_url = cand
                    break
        year_raw = str(item.get("pubYear") or "").strip()
        out.append(
            {
                "source_api": "europe_pmc",
                "doi": doi,
                "pmcid": pmcid,
                "arxiv_id": None,
                "title": str(item.get("title") or "").strip(),
                "authors": authors,
                "year": int(year_raw) if year_raw.isdigit() else None,
                "journal": str(item.get("journalTitle") or "").strip(),
                "abstract": _strip_xml_tags(str(item.get("abstractText") or "")),
                "is_oa": str(item.get("isOpenAccess") or "").upper() == "Y" or bool(pmcid),
                "has_jats_xml": bool(pmcid) and str(item.get("inEPMC") or "Y").upper() == "Y",
                "oa_pdf_url": pdf_url,
                "raw_oa_pdf_url": pdf_url,
            }
        )
    return out


def _search_crossref(query: str, limit: int, timeout_s: float = 10.0) -> list[dict[str, Any]]:
    url = f"https://api.crossref.org/works?query={quote_plus(query)}&rows={limit}"
    raw_bytes, _, _ = whitelisted_get_bytes(url, timeout_s=timeout_s)
    data = json.loads(raw_bytes.decode("utf-8"))

    out: list[dict[str, Any]] = []
    for item in ((data.get("message") or {}).get("items")) or []:
        if not isinstance(item, dict):
            continue
        doi = normalize_doi_string(item.get("DOI"))
        titles = item.get("title") or []
        title = str(titles[0] if titles else "").strip()
        authors = []
        for a in item.get("author") or []:
            if isinstance(a, dict):
                nm = f"{a.get('given', '')} {a.get('family', '')}".strip() or str(a.get("name") or "").strip()
                if nm:
                    authors.append(nm)
        year = None
        for date_key in ("published-print", "published-online", "issued"):
            parts = ((item.get(date_key) or {}).get("date-parts")) or []
            if parts and isinstance(parts[0], list) and parts[0]:
                year = parts[0][0]
                break
        containers = item.get("container-title") or []
        journal = str(containers[0] if containers else "").strip()
        pdf_url: str | None = None
        has_xml = False
        for lnk in item.get("link") or []:
            if not isinstance(lnk, dict):
                continue
            ctype = str(lnk.get("content-type") or "").lower()
            lurl = str(lnk.get("URL") or "").strip()
            if "pdf" in ctype and is_whitelisted_academic_url(lurl):
                pdf_url = pdf_url or lurl
            if "xml" in ctype and is_whitelisted_academic_url(lurl):
                has_xml = True
        out.append(
            {
                "source_api": "crossref",
                "doi": doi,
                "pmcid": None,
                "arxiv_id": None,
                "title": title,
                "authors": authors[:8],
                "year": year,
                "journal": journal,
                "abstract": _strip_xml_tags(str(item.get("abstract") or "")),
                "is_oa": bool(pdf_url or has_xml),
                "has_jats_xml": has_xml,
                "oa_pdf_url": pdf_url,
                "raw_oa_pdf_url": pdf_url,
            }
        )
    return out


def _search_arxiv(query: str, limit: int, timeout_s: float = 10.0) -> list[dict[str, Any]]:
    words = [w for w in re.findall(r"[A-Za-z0-9-]+", query) if len(w) >= 2][:6]
    arxiv_q = "+AND+".join(f"all:{quote_plus(w)}" for w in words) if words else f"all:{quote_plus(query)}"
    url = f"https://export.arxiv.org/api/query?search_query={arxiv_q}&start=0&max_results={limit}"
    raw_bytes, _, _ = whitelisted_get_bytes(url, timeout_s=timeout_s)
    xml_text = raw_bytes.decode("utf-8", errors="replace")

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(xml_text)
    out: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        id_text = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        arxiv_id = id_text.rsplit("/abs/", 1)[-1].strip() if "/abs/" in id_text else ""
        if not arxiv_id:
            continue
        arxiv_base = re.sub(r"v\d+$", "", arxiv_id)
        doi_el = entry.findtext("arxiv:doi", default="", namespaces=ns)
        doi = normalize_doi_string(doi_el) or normalize_doi_string(f"10.48550/arXiv.{arxiv_base}")
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", default="", namespaces=ns) or "")).strip()
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", default="", namespaces=ns) or "")).strip()
        published = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
        year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ]
        authors = [a for a in authors if a][:8]
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        out.append(
            {
                "source_api": "arxiv",
                "doi": doi,
                "pmcid": None,
                "arxiv_id": arxiv_id,
                "title": title,
                "authors": authors,
                "year": year,
                "journal": "arXiv",
                "abstract": summary,
                "is_oa": True,
                "has_jats_xml": False,
                "oa_pdf_url": pdf_url,
                "raw_oa_pdf_url": pdf_url,
            }
        )
    return out


def _annotate_manifest_status(
    ranked: list[dict[str, Any]],
    manifest: LiteratureAlignmentManifest | None,
    existing_dois: set[str] | None,
) -> None:
    known_dois: dict[str, tuple[str, str]] = {}
    if existing_dois:
        for d in existing_dois:
            nd = normalize_doi_string(d)
            if nd:
                known_dois[nd] = ("included", "")
    if manifest is not None:
        for ent in manifest.entries:
            nd = normalize_doi_string(ent.doi)
            if nd:
                known_dois[nd] = (ent.inclusion_status, ent.source_id)

    for r in ranked:
        r_doi = normalize_doi_string(r.get("doi")) or ""
        hit = known_dois.get(r_doi) if r_doi else None
        in_manifest = hit is not None
        r["already_in_manifest"] = in_manifest
        r["already_in_baseline_manifest"] = in_manifest
        r["manifest_inclusion_status"] = hit[0] if hit else None
        r["manifest_source_id"] = (hit[1] or None) if hit else None
        r["fetchable_via_whitelist"] = bool(r.get("has_jats_xml") or r.get("oa_pdf_url"))


def build_offline_stub_search_results(
    query: str,
    *,
    limit: int = 8,
    manifest: LiteratureAlignmentManifest | None = None,
    existing_dois: set[str] | None = None,
) -> dict[str, Any]:
    """Return deterministic offline search candidates for air-gapped / E2E stub mode (`ONTOLOGY_LLM_OFFLINE=1`)."""
    first_existing_doi = None
    if manifest and manifest.entries:
        for e in manifest.entries:
            if e.doi and e.inclusion_status == "included":
                first_existing_doi = normalize_doi_string(e.doi)
                break

    candidates: list[dict[str, Any]] = [
        {
            "doi": "10.3390/ma19214515",
            "pmcid": "PMC13763855",
            "arxiv_id": None,
            "title": f"Open-Access Multilayer Processing and Microstructure Study for {query[:60]}",
            "authors": ["A. Researcher", "B. Metallurgist"],
            "year": 2025,
            "journal": "Materials",
            "abstract": (
                f"Systematic experimental investigation of {query} covering processing parameters, "
                "microstructural characterization, and quantitative quality control metrics."
            ),
            "is_oa": True,
            "has_jats_xml": True,
            "oa_pdf_url": None,
            "raw_oa_pdf_url": None,
            "sources_hit": ["openalex", "europe_pmc"],
        },
        {
            "doi": "10.48550/arxiv.2501.01234",
            "pmcid": None,
            "arxiv_id": "2501.01234",
            "title": f"Domain Ontology Modeling and Process Parameter Correlation in {query[:50]}",
            "authors": ["C. Scientist", "D. Engineer"],
            "year": 2025,
            "journal": "arXiv",
            "abstract": (
                "Preprint surveying reusable process execution classes, equipment roles, and measurement units."
            ),
            "is_oa": True,
            "has_jats_xml": False,
            "oa_pdf_url": "https://arxiv.org/pdf/2501.01234.pdf",
            "raw_oa_pdf_url": "https://arxiv.org/pdf/2501.01234.pdf",
            "sources_hit": ["arxiv", "openalex"],
        },
    ]
    if first_existing_doi:
        candidates.append(
            {
                "doi": first_existing_doi,
                "pmcid": None,
                "arxiv_id": None,
                "title": "Existing Domain Baseline Corpus Reference Paper",
                "authors": ["E. Baseline"],
                "year": 2024,
                "journal": "Journal of Materials Processing",
                "abstract": "Reference paper already registered in the target domain literature manifest.",
                "is_oa": True,
                "has_jats_xml": True,
                "oa_pdf_url": None,
                "raw_oa_pdf_url": None,
                "sources_hit": ["crossref"],
            }
        )

    _annotate_manifest_status(candidates, manifest, existing_dois)
    sliced = candidates[: max(1, min(int(limit), 25))]
    return {
        "query": query,
        "stub_mode": True,
        "total_raw_hits": len(sliced),
        "deduplicated_count": len(sliced),
        "elapsed_ms": 5,
        "source_status": {
            "openalex": {"status": "stub_offline", "count": 2, "latency_ms": 1},
            "europe_pmc": {"status": "stub_offline", "count": 1, "latency_ms": 1},
            "crossref": {"status": "stub_offline", "count": 1, "latency_ms": 1},
            "arxiv": {"status": "stub_offline", "count": 1, "latency_ms": 1},
        },
        "results": sliced,
    }


def parallel_academic_search(
    query: str,
    *,
    limit: int = 8,
    manifest: LiteratureAlignmentManifest | None = None,
    existing_dois: set[str] | None = None,
    stub_mode: bool = False,
) -> dict[str, Any]:
    """Query OpenAlex, Europe PMC, Crossref, and arXiv in parallel and deduplicate by DOI."""
    q_clean = (query or "").strip()
    if not q_clean:
        raise ValueError("检索关键词不能为空。")
    if stub_mode:
        return build_offline_stub_search_results(
            q_clean, limit=limit, manifest=manifest, existing_dois=existing_dois
        )

    limit = max(1, min(int(limit), 25))
    per_source_limit = min(max(limit, 5), 25)
    providers = {
        "openalex": _search_openalex,
        "europe_pmc": _search_europe_pmc,
        "crossref": _search_crossref,
        "arxiv": _search_arxiv,
    }
    source_status: dict[str, dict[str, Any]] = {}
    raw_records: list[dict[str, Any]] = []

    t_start = time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        fut_map = {
            pool.submit(fn, q_clean, per_source_limit): (name, time.monotonic())
            for name, fn in providers.items()
        }
        for fut in as_completed(fut_map):
            name, t0 = fut_map[fut]
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            try:
                rows = fut.result()
                source_status[name] = {
                    "status": "ok",
                    "count": len(rows),
                    "latency_ms": elapsed_ms,
                }
                raw_records.extend(rows)
            except Exception as exc:  # noqa: BLE001
                source_status[name] = {
                    "status": f"error:{type(exc).__name__}",
                    "error": str(exc)[:180],
                    "count": 0,
                    "latency_ms": elapsed_ms,
                }

    merged_by_key: dict[str, dict[str, Any]] = {}
    for row in raw_records:
        doi = row.get("doi")
        first_author = row["authors"][0] if row.get("authors") else ""
        key = (
            f"doi:{doi}"
            if doi
            else _norm_title_key(row.get("title") or "", row.get("year"), first_author)
        )
        if key not in merged_by_key:
            entry = dict(row)
            entry["sources_hit"] = [row["source_api"]]
            entry.pop("source_api", None)
            merged_by_key[key] = entry
        else:
            cur = merged_by_key[key]
            if row["source_api"] not in cur["sources_hit"]:
                cur["sources_hit"].append(row["source_api"])
            if not cur.get("pmcid") and row.get("pmcid"):
                cur["pmcid"] = row["pmcid"]
            if not cur.get("arxiv_id") and row.get("arxiv_id"):
                cur["arxiv_id"] = row["arxiv_id"]
            if len(row.get("abstract") or "") > len(cur.get("abstract") or ""):
                cur["abstract"] = row["abstract"]
            if not cur.get("journal") and row.get("journal"):
                cur["journal"] = row["journal"]
            if not cur.get("authors") and row.get("authors"):
                cur["authors"] = row["authors"]
            if not cur.get("year") and row.get("year"):
                cur["year"] = row["year"]
            cur["has_jats_xml"] = bool(
                cur.get("has_jats_xml") or row.get("has_jats_xml") or cur.get("pmcid")
            )
            cur["oa_pdf_url"] = cur.get("oa_pdf_url") or row.get("oa_pdf_url")
            cur["is_oa"] = bool(
                cur.get("is_oa") or row.get("is_oa") or cur["has_jats_xml"] or cur["oa_pdf_url"]
            )

    ranked = list(merged_by_key.values())
    ranked.sort(
        key=lambda r: (
            1 if r.get("has_jats_xml") else 0,
            1 if r.get("oa_pdf_url") else 0,
            1 if r.get("abstract") else 0,
            len(r.get("sources_hit") or []),
        ),
        reverse=True,
    )
    _annotate_manifest_status(ranked, manifest, existing_dois)

    return {
        "query": q_clean,
        "stub_mode": False,
        "total_raw_hits": len(raw_records),
        "deduplicated_count": len(ranked),
        "elapsed_ms": int((time.monotonic() - t_start) * 1000),
        "source_status": source_status,
        "results": ranked[:limit],
    }


def whitelisted_get_bytes(
    url: str, *, timeout_s: float = 20.0, max_hops: int = 5
) -> tuple[bytes, str, str]:
    """GET bytes enforcing ACADEMIC_FETCH_WHITELIST on every redirect hop and stopping immediately on walls."""
    current = url.strip()
    with httpx.Client(
        timeout=timeout_s, headers={"User-Agent": USER_AGENT}, follow_redirects=False
    ) as client:
        for _ in range(max_hops + 1):
            if not is_whitelisted_academic_url(current):
                raise RestrictedSourceStoppedError(
                    f"目标域名不在学术白名单内，已拦截请求：{current}",
                    stop_reason="whitelist_blocked",
                )
            resp = client.get(current)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location") or ""
                if not loc:
                    raise RuntimeError(
                        f"Redirect HTTP {resp.status_code} without Location header from {current}"
                    )
                current = urljoin(current, loc)
                continue
            if resp.status_code in (401, 403, 407, 429, 451):
                raise RestrictedSourceStoppedError(
                    f"遇到受限/限流状态 HTTP {resp.status_code}，按遇阻即停原则立即停止（不尝试绕过）：{current}",
                    stop_reason=f"http_{resp.status_code}_stopped",
                )
            resp.raise_for_status()
            clen_hdr = resp.headers.get("Content-Length")
            if clen_hdr and clen_hdr.isdigit() and int(clen_hdr) > MAX_ACADEMIC_FETCH_BYTES:
                raise RestrictedSourceStoppedError(
                    f"目标文献大小超过 50 MB 上限（{clen_hdr} bytes），已停止拉取：{current}",
                    stop_reason="file_too_large_stopped",
                )
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.content
            if len(raw) > MAX_ACADEMIC_FETCH_BYTES:
                raise RestrictedSourceStoppedError(
                    f"目标文献大小超过 50 MB 上限（{len(raw)} bytes），已停止拉取：{current}",
                    stop_reason="file_too_large_stopped",
                )
            head_str = raw[:4096].decode("utf-8", errors="ignore").lower()
            if any(marker in head_str for marker in _CAPTCHA_OR_WALL_MARKERS):
                raise RestrictedSourceStoppedError(
                    f"检测到登录墙/验证码/付费墙伪装页，按遇阻即停原则立即停止：{current}",
                    stop_reason="captcha_or_paywall_stopped",
                )
            return raw, current, ctype
    raise RuntimeError(f"Too many redirects fetching {url}")


def run_verify_file(file_path: Path, expected: str) -> dict[str, Any]:
    """Invoke vendored `materials-kg-method/scripts/research_files.py verify-file` subprocess."""
    proc = subprocess.run(
        [
            sys.executable,
            str(RESEARCH_FILES_SCRIPT),
            "verify-file",
            str(file_path),
            "--expected",
            expected,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    payload: dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {"raw_stdout": proc.stdout.strip()}
    payload["exit_code"] = proc.returncode
    return payload


def unwrap_oai_pmh_article_if_present(raw_xml: bytes) -> bytes:
    """If `raw_xml` is an NCBI PMC `<OAI-PMH>` envelope, unwrap and return the inner `<article>` JATS XML."""
    head = raw_xml[:1024]
    if b"OAI-PMH" not in head and b"oai_pmh" not in head.lower():
        return raw_xml
    root = ET.fromstring(raw_xml)
    for el in root.iter():
        ltag = el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag
        if ltag == "error":
            code = el.attrib.get("code", "oai_error")
            msg = (el.text or "").strip()
            raise ValueError(f"PMC OAI-PMH returned {code}: {msg}")
    for el in root.iter():
        ltag = el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag
        if ltag == "article":
            # Strip inherited default namespace (e.g. OAI-PMH or JATS archiving default xmlns) so output starts with <article>
            if el.tag.startswith("{"):
                default_ns = el.tag[1:].split("}", 1)[0]
                prefix = f"{{{default_ns}}}"
                for sub in el.iter():
                    if sub.tag.startswith(prefix):
                        sub.tag = sub.tag[len(prefix) :]
            xml_str = ET.tostring(el, encoding="unicode")
            return xml_str.encode("utf-8")
    raise ValueError("No <article> JATS element found inside OAI-PMH payload")


def _lookup_openalex_by_doi(doi: str) -> dict[str, Any]:
    encoded_doi = quote(doi.strip(), safe="/")
    url = f"https://api.openalex.org/works/https://doi.org/{encoded_doi}"
    try:
        raw_bytes, _, _ = whitelisted_get_bytes(url, timeout_s=8.0)
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            return {}
    except Exception:  # noqa: BLE001
        return {}
    ids = data.get("ids") if isinstance(data.get("ids"), dict) else {}
    pmcid = normalize_pmcid(ids.get("pmcid"))
    pdf_candidates: list[str] = []
    best_oa = data.get("best_oa_location") if isinstance(data.get("best_oa_location"), dict) else {}
    if best_oa.get("pdf_url"):
        pdf_candidates.append(str(best_oa["pdf_url"]))
    for loc in data.get("locations") or []:
        if isinstance(loc, dict) and loc.get("pdf_url"):
            pdf_candidates.append(str(loc["pdf_url"]))
    return {
        "title": str(data.get("title") or data.get("display_name") or "").strip(),
        "pmcid": pmcid,
        "oa_pdf_url": next((u for u in pdf_candidates if is_whitelisted_academic_url(u)), None),
    }


def fetch_academic_fulltext(
    *,
    workspace_dir: Path,
    domain_id: str,
    baseline_version: str,
    pmcid: str | None = None,
    doi: str | None = None,
    arxiv_id: str | None = None,
    pdf_url: str | None = None,
    vault_dir: Path | None = None,
    domain_manifest: LiteratureAlignmentManifest | None = None,
) -> dict[str, Any]:
    """Fetch open JATS XML or OA PDF from whitelisted academic hosts, verify header, parse `[¶n]` Markdown, and register in workspace manifest."""
    norm_pmc = normalize_pmcid(pmcid)
    norm_doi = normalize_doi_string(doi)
    norm_arxiv = (arxiv_id or "").strip() or None
    resolved_title = ""
    candidate_pdf_url = (pdf_url or "").strip() or None

    if domain_manifest is not None:
        excl_pre = domain_manifest.find_excluded_entry(doi=norm_doi, code_number=norm_pmc)
        if excl_pre is not None:
            return {
                "ok": False,
                "stop_reason": "excluded_in_domain_manifest",
                "error": (
                    f"目标文献（{excl_pre.source_id}）在当前领域清单中已被标记为候选排除待复核（excluded_pending_review），"
                    "按 EXTRACTION-SPEC §3.1 禁止拉取入库或用于取证。"
                ),
                "attempts": [],
            }

    if norm_doi and (not norm_pmc or not candidate_pdf_url):
        meta = _lookup_openalex_by_doi(norm_doi)
        resolved_title = meta.get("title") or ""
        if not norm_pmc and meta.get("pmcid"):
            norm_pmc = meta["pmcid"]
        if not candidate_pdf_url and meta.get("oa_pdf_url"):
            candidate_pdf_url = meta["oa_pdf_url"]

    if norm_arxiv and not candidate_pdf_url:
        clean_ax = re.sub(r"^arXiv:\s*", "", norm_arxiv, flags=re.IGNORECASE).strip()
        if not _ARXIV_ID_RE.fullmatch(clean_ax):
            raise ValueError(f"非法的 arXiv 标识符格式：{arxiv_id!r}")
        candidate_pdf_url = f"https://arxiv.org/pdf/{clean_ax}.pdf"
        if not norm_doi:
            ax_base = re.sub(r"v\d+$", "", clean_ax)
            norm_doi = normalize_doi_string(f"10.48550/arXiv.{ax_base}")

    if domain_manifest is not None:
        excl_resolved = domain_manifest.find_excluded_entry(
            doi=norm_doi, code_number=norm_pmc
        )
        if excl_resolved is not None:
            return {
                "ok": False,
                "stop_reason": "excluded_in_domain_manifest",
                "error": (
                    f"目标文献（{excl_resolved.source_id}）在当前领域清单中处于候选排除待复核（excluded_pending_review），"
                    "禁止拉取用于本体取证。"
                ),
                "attempts": [],
            }

    auth_root = (vault_dir or workspace_dir).resolve()
    raw_dir = resolve_contained_no_symlink(auth_root, "raw_fetched", must_exist=False)
    sources_dir = resolve_contained_no_symlink(auth_root, "sources", must_exist=False)
    raw_dir.mkdir(parents=True, exist_ok=True)
    sources_dir.mkdir(parents=True, exist_ok=True)

    attempts: list[dict[str, Any]] = []
    acquired_path: Path | None = None
    acquired_fmt: str | None = None
    verify_report: dict[str, Any] = {}
    final_url = ""
    stop_reason: str | None = None

    # 1. Prefer NCBI PMC OAI-PMH JATS XML, then Europe PMC fullTextXML
    if norm_pmc:
        pmc_digits = norm_pmc[3:]
        xml_endpoints = [
            f"https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&identifier=oai:pubmedcentral.nih.gov:{pmc_digits}&metadataPrefix=pmc",
            f"https://www.ebi.ac.uk/europepmc/webservices/rest/{norm_pmc}/fullTextXML",
        ]
        for ep in xml_endpoints:
            try:
                raw_bytes, final_u, _ctype = whitelisted_get_bytes(ep, timeout_s=14.0)
                raw_bytes = unwrap_oai_pmh_article_if_present(raw_bytes)
                cand_file = safe_write_bytes_no_symlink(
                    auth_root, f"raw_fetched/{norm_pmc}.xml", raw_bytes
                )
                ver = run_verify_file(cand_file, "xml")
                if not ver.get("format_matches"):
                    cand_file.unlink(missing_ok=True)
                    stop_reason = "non_xml_disguise_page"
                    attempts.append(
                        {"url": ep, "status": "stopped_verify_failed", "verify": ver}
                    )
                    continue
                acquired_path = cand_file
                acquired_fmt = "xml"
                verify_report = ver
                final_url = final_u
                attempts.append({"url": ep, "status": "ok_jats_xml", "bytes": len(raw_bytes)})
                break
            except RestrictedSourceStoppedError as exc:
                stop_reason = exc.stop_reason
                attempts.append(
                    {"url": ep, "status": f"stopped:{exc.stop_reason}", "detail": str(exc)[:200]}
                )
            except Exception as exc:  # noqa: BLE001
                attempts.append(
                    {"url": ep, "status": f"failed:{type(exc).__name__}", "detail": str(exc)[:200]}
                )

    # 2. Fallback to whitelisted OA PDF
    if acquired_path is None and candidate_pdf_url:
        try:
            raw_bytes, final_u, _ctype = whitelisted_get_bytes(candidate_pdf_url, timeout_s=25.0)
            slug_base = re.sub(
                r"[^A-Za-z0-9._-]+",
                "_",
                (norm_pmc or norm_arxiv or norm_doi or "oa_paper"),
            )[:60]
            cand_file = safe_write_bytes_no_symlink(
                auth_root, f"raw_fetched/{slug_base}.pdf", raw_bytes
            )
            ver = run_verify_file(cand_file, "pdf")
            if not ver.get("format_matches"):
                cand_file.unlink(missing_ok=True)
                stop_reason = "non_pdf_login_or_html_wall"
                attempts.append(
                    {
                        "url": candidate_pdf_url,
                        "status": "stopped_non_pdf_header",
                        "verify": ver,
                    }
                )
            else:
                acquired_path = cand_file
                acquired_fmt = "pdf"
                verify_report = ver
                final_url = final_u
                attempts.append(
                    {"url": candidate_pdf_url, "status": "ok_oa_pdf", "bytes": len(raw_bytes)}
                )
        except RestrictedSourceStoppedError as exc:
            stop_reason = exc.stop_reason
            attempts.append(
                {
                    "url": candidate_pdf_url,
                    "status": f"stopped:{exc.stop_reason}",
                    "detail": str(exc)[:200],
                }
            )
        except Exception as exc:  # noqa: BLE001
            attempts.append(
                {
                    "url": candidate_pdf_url,
                    "status": f"failed:{type(exc).__name__}",
                    "detail": str(exc)[:200],
                }
            )

    if acquired_path is None or acquired_fmt is None:
        return {
            "ok": False,
            "stop_reason": stop_reason or "oa_fulltext_unavailable",
            "error": "未能从白名单开放学术源获取通过文件头核验的 JATS XML 或 OA PDF（遇登录页/验证码/付费墙即停，不尝试绕过）。",
            "attempts": attempts,
        }

    sha256_hex = str(
        verify_report.get("sha256")
        or hashlib.sha256(acquired_path.read_bytes()).hexdigest()
    )
    source_id = f"SRC_{sha256_hex[:10]}"

    if acquired_fmt == "xml":
        x_doi, x_pmc, x_title = extract_jats_metadata_safe(acquired_path)
        norm_doi = norm_doi or normalize_doi_string(x_doi)
        norm_pmc = norm_pmc or normalize_pmcid(x_pmc)
        if domain_manifest is not None:
            excl_xml = domain_manifest.find_excluded_entry(
                doi=norm_doi, code_number=norm_pmc
            )
            if excl_xml is not None:
                acquired_path.unlink(missing_ok=True)
                return {
                    "ok": False,
                    "stop_reason": "excluded_in_domain_manifest",
                    "error": (
                        f"解析 XML 元数据发现 DOI={norm_doi} 对应候选排除待复核文献（{excl_xml.source_id}），已立即丢弃并禁止取证。"
                    ),
                    "attempts": attempts,
                }
        md_text, doc_title = parse_jats_xml_to_markdown(
            acquired_path, title_hint=x_title or resolved_title or source_id
        )
        code_number = norm_pmc or norm_doi or source_id
        reading_status = "已获取并解析 JATS XML 全文章节与段落（待阅读取证）"
    else:
        pdf_res = parse_pdf_to_markdown(
            acquired_path, title_hint=resolved_title or acquired_path.stem
        )
        if not pdf_res.readable or not pdf_res.markdown:
            return {
                "ok": False,
                "stop_reason": "unreadable_scan",
                "error": pdf_res.unreadable_reason or "PDF 无可读文本层（扫描件），拒绝入库取证。",
                "verify_file": verify_report,
                "attempts": attempts,
            }
        md_text = pdf_res.markdown
        doc_title = resolved_title or acquired_path.stem
        code_number = norm_pmc or norm_arxiv or norm_doi or source_id
        reading_status = f"已获取并解析 OA PDF 全文（共 {pdf_res.page_count} 页，待阅读取证）"

    # Reuse canonical domain source_id if paper is already included in domain_manifest
    if domain_manifest is not None:
        for dom_ent in domain_manifest.entries:
            same_sha = bool(dom_ent.sha256 and dom_ent.sha256 == sha256_hex)
            same_doi = bool(
                norm_doi
                and dom_ent.doi
                and normalize_doi_string(dom_ent.doi) == norm_doi
            )
            if same_sha or same_doi:
                if dom_ent.inclusion_status == "excluded_pending_review":
                    acquired_path.unlink(missing_ok=True)
                    return {
                        "ok": False,
                        "stop_reason": "excluded_in_domain_manifest",
                        "error": f"文献（{dom_ent.source_id}）在领域清单中处于候选排除待复核，禁止用于取证。",
                        "attempts": attempts,
                    }
                if dom_ent.inclusion_status == "included":
                    source_id = dom_ent.source_id
                    break

    parsed_rel = f"sources/{source_id}.md"
    parsed_file = safe_write_bytes_no_symlink(
        auth_root, parsed_rel, md_text.encode("utf-8")
    )
    parsed_doc = parse_structured_markdown(md_text, source_id=source_id)
    if not parsed_doc.blocks:
        parsed_file.unlink(missing_ok=True)
        return {
            "ok": False,
            "stop_reason": "empty_parsed_blocks",
            "error": "文献解析后未提取到任何有效正文段落块，无法用于逐字取证。",
            "verify_file": verify_report,
            "attempts": attempts,
        }

    manifest_path = resolve_contained_no_symlink(
        auth_root, "literature-manifest.json", must_exist=False
    )
    if manifest_path.is_file():
        manifest = LiteratureAlignmentManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
    else:
        manifest = LiteratureAlignmentManifest(
            domain_id=domain_id,
            baseline_version=baseline_version,
            generated_at=datetime.now(timezone.utc).isoformat(),
            summary={
                "included": 0,
                "excluded_pending_review": 0,
                "unaligned": 0,
                "unreadable_scan": 0,
            },
            entries=[],
        )

    rel_raw = acquired_path.relative_to(auth_root).as_posix()
    existing_entry = manifest.find_entry(source_id=source_id, doi=norm_doi)
    if existing_entry is None:
        new_entry = LiteratureManifestEntry(
            source_id=source_id,
            code_number=str(code_number),
            doi=norm_doi,
            inclusion_status="included",
            sha256=sha256_hex,
            corpus_rel_path=rel_raw,
            pdf_rel_path=rel_raw if acquired_fmt == "pdf" else None,
            parsed_rel_path=parsed_rel,
            title=doc_title,
            kind="research_article",
            reading_status=reading_status,
            readable=True,
        )
        manifest.entries.append(new_entry)
        manifest.summary["included"] = sum(
            1 for e in manifest.entries if e.inclusion_status == "included"
        )
        manifest_bytes = (
            json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
            + "\n"
        ).encode("utf-8")
        safe_write_bytes_no_symlink(auth_root, "literature-manifest.json", manifest_bytes)
    else:
        source_id = existing_entry.source_id
        parsed_rel = existing_entry.parsed_rel_path or parsed_rel

    # Mirror read-only copies into sandbox workspace_dir when vault_dir is separate from workspace_dir
    ws_real = workspace_dir.resolve()
    if ws_real != auth_root:
        try:
            safe_write_bytes_no_symlink(ws_real, rel_raw, acquired_path.read_bytes())
            safe_write_bytes_no_symlink(ws_real, parsed_rel, md_text.encode("utf-8"))
            safe_write_bytes_no_symlink(
                ws_real,
                "literature-manifest.json",
                (auth_root / "literature-manifest.json").read_bytes(),
            )
        except UnsafeWorkspacePathError as exc:
            return {
                "ok": False,
                "stop_reason": "workspace_symlink_rejected",
                "error": f"工作区路径校验失败（拒绝符号链接篡改）：{exc}",
                "attempts": attempts,
            }

    return {
        "ok": True,
        "source_id": source_id,
        "code_number": code_number,
        "doi": norm_doi,
        "pmcid": norm_pmc,
        "arxiv_id": norm_arxiv,
        "title": doc_title,
        "format": acquired_fmt,
        "final_url": final_url,
        "verify_file": verify_report,
        "parsed_path": parsed_rel,
        "block_count": len(parsed_doc.blocks),
        "char_count": len(md_text),
        "sections_preview": list(
            dict.fromkeys(b.section_title for b in parsed_doc.blocks if b.section_title)
        )[:15],
        "attempts": attempts,
    }
