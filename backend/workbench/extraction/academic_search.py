"""Production 4-source open academic search and domain-whitelisted OA full-text fetcher (EXTRACTION-SPEC §8.3)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import re
import time
from typing import Any
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET


from workbench.meta_schema.models import LiteratureAlignmentManifest
from workbench.meta_schema.verbatim_matcher import normalize_doi_string
from workbench.extraction.academic_fetcher import (
    ACADEMIC_FETCH_WHITELIST,
    MAX_ACADEMIC_FETCH_BYTES,
    USER_AGENT,
    RestrictedSourceStoppedError,
    fetch_academic_fulltext,
    is_whitelisted_academic_url,
    normalize_pmcid,
    run_verify_file,
    unwrap_oai_pmh_article_if_present,
    whitelisted_get_bytes,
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
    known_dois: dict[str, tuple[str, str, LiteratureManifestEntry | None]] = {}
    if existing_dois:
        for d in existing_dois:
            nd = normalize_doi_string(d)
            if nd:
                known_dois[nd] = ("included", "", None)
    if manifest is not None:
        for ent in manifest.entries:
            nd = normalize_doi_string(ent.doi)
            if nd:
                known_dois[nd] = (ent.inclusion_status, ent.source_id, ent)

    for r in ranked:
        r_doi = normalize_doi_string(r.get("doi")) or ""
        hit = known_dois.get(r_doi) if r_doi else None
        in_manifest = hit is not None
        r["already_in_manifest"] = in_manifest
        r["already_in_baseline_manifest"] = in_manifest
        r["manifest_inclusion_status"] = hit[0] if hit else None
        r["manifest_source_id"] = (hit[1] or None) if hit else None
        ent = hit[2] if hit else None
        if ent is not None and ent.inclusion_status == "included":
            if ent.title:
                r["title"] = ent.title
            if ent.doi:
                r["doi"] = normalize_doi_string(ent.doi) or ent.doi
        r["fetchable_via_whitelist"] = bool(r.get("has_jats_xml") or r.get("oa_pdf_url"))


def build_offline_stub_search_results(
    query: str,
    *,
    limit: int = 8,
    manifest: LiteratureAlignmentManifest | None = None,
    existing_dois: set[str] | None = None,
) -> dict[str, Any]:
    """Return deterministic offline search candidates for air-gapped / E2E stub mode (`ONTOLOGY_LLM_OFFLINE=1`)."""
    first_existing_entry: LiteratureManifestEntry | None = None
    if manifest and manifest.entries:
        for e in manifest.entries:
            if e.doi and e.inclusion_status == "included":
                first_existing_entry = e
                break

    q_hash = hashlib.sha256(query.strip().lower().encode("utf-8")).hexdigest()[:8]
    candidates: list[dict[str, Any]] = [
        {
            "doi": None,
            "pmcid": None,
            "arxiv_id": None,
            "url": f"https://offline-stub.invalid/academic/{q_hash}-1",
            "title": "[离线模拟占位] 开放获取工艺与组织结构检索模拟条目 #1",
            "authors": ["[离线模拟占位]"],
            "year": None,
            "journal": "Offline Stub Sandbox",
            "abstract": (
                "离线沙箱模式下的确定性检索占位记录（未连接公网学术源，不代表真实论文）。"
            ),
            "is_oa": True,
            "has_jats_xml": True,
            "oa_pdf_url": f"https://offline-stub.invalid/academic/{q_hash}-1.pdf",
            "raw_oa_pdf_url": f"https://offline-stub.invalid/academic/{q_hash}-1.pdf",
            "sources_hit": ["offline_stub"],
        },
        {
            "doi": None,
            "pmcid": None,
            "arxiv_id": None,
            "url": f"https://offline-stub.invalid/academic/{q_hash}-2",
            "title": "[离线模拟占位] 工艺参数与材料性能关联检索模拟条目 #2",
            "authors": ["[离线模拟占位]"],
            "year": None,
            "journal": "Offline Stub Sandbox",
            "abstract": (
                "离线沙箱模式下的确定性检索占位记录（未连接公网学术源，不代表真实论文）。"
            ),
            "is_oa": True,
            "has_jats_xml": False,
            "oa_pdf_url": f"https://offline-stub.invalid/academic/{q_hash}-2.pdf",
            "raw_oa_pdf_url": f"https://offline-stub.invalid/academic/{q_hash}-2.pdf",
            "sources_hit": ["offline_stub"],
        },
    ]
    if first_existing_entry is not None:
        real_doi = normalize_doi_string(first_existing_entry.doi) or first_existing_entry.doi
        candidates.append(
            {
                "doi": real_doi,
                "pmcid": None,
                "arxiv_id": None,
                "title": first_existing_entry.title or first_existing_entry.source_id,
                "authors": [],
                "year": None,
                "journal": "领域馆藏已收录文献",
                "abstract": f"领域馆藏已收录文献（{first_existing_entry.source_id}）：{first_existing_entry.title}",
                "is_oa": True,
                "has_jats_xml": True,
                "oa_pdf_url": None,
                "raw_oa_pdf_url": None,
                "sources_hit": ["domain"],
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
