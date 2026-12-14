"""Production 4-source open academic search and domain-whitelisted OA full-text fetcher (EXTRACTION-SPEC §8.3)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
from urllib.parse import quote, urljoin, urlparse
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


def normalize_pmcid(raw: str | None) -> str | None:
    """Normalize PMCID like '3913080' or 'pmc3913080' to 'PMC3913080'."""
    if not raw:
        return None
    m = re.search(r"(PMC\d+|\b\d{5,9}\b)", str(raw).strip(), re.IGNORECASE)
    if not m:
        return None
    tok = m.group(1).upper()
    return tok if tok.startswith("PMC") else f"PMC{tok}"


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
    stub_mode: bool = False,
) -> dict[str, Any]:
    """Fetch open JATS XML or OA PDF from whitelisted academic hosts, verify header, parse `[¶n]` Markdown, and register in workspace manifest."""
    norm_pmc = normalize_pmcid(pmcid)
    norm_doi = normalize_doi_string(doi)
    norm_arxiv = (arxiv_id or "").strip() or None
    resolved_title = ""
    candidate_pdf_url = (pdf_url or "").strip() or None

    if stub_mode:
        stub_key = norm_doi or norm_pmc or norm_arxiv or candidate_pdf_url or "10.3390/stub.2026.0101"
        stub_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<article article-type="research-article"><front><article-meta>'
            f'<article-id pub-id-type="doi">{norm_doi or "10.3390/stub.2026.0101"}</article-id>'
            f"<title-group><article-title>Thermal Processing Stage and Surface Microstructure Study ({stub_key})</article-title></title-group>"
            "</article-meta></front><body>"
            "<sec><title>2. Experimental Processing</title>"
            "<p>Controlled thermal conditioning stage refines the precursor microstructure at 650 °C for 4 h under inert atmosphere.</p>"
            "<p>Secondary microstructure characterization evaluates surface layer uniformity and interfacial stability across specimens.</p>"
            "</sec></body></article>\n"
        ).encode("utf-8")
        auth_root = (vault_dir or workspace_dir).resolve()
        sha_stub = hashlib.sha256(stub_xml).hexdigest()
        sid_stub = f"SRC_{sha_stub[:10]}"
        rel_raw_stub = f"raw_fetched/{sid_stub}.xml"
        raw_path_stub = safe_write_bytes_no_symlink(auth_root, rel_raw_stub, stub_xml)
        md_stub, title_stub = parse_jats_xml_to_markdown(raw_path_stub, title_hint=sid_stub)
        parsed_rel_stub = f"papers/{sid_stub}.md"
        safe_write_bytes_no_symlink(auth_root, parsed_rel_stub, md_stub.encode("utf-8"))
        safe_write_bytes_no_symlink(auth_root, f"sources/{sid_stub}.md", md_stub.encode("utf-8"))
        parsed_doc_stub = parse_structured_markdown(md_stub, source_id=sid_stub)
        mpath_stub = resolve_contained_no_symlink(auth_root, "literature-manifest.json", must_exist=False)
        manifest_stub = (
            LiteratureAlignmentManifest.model_validate_json(mpath_stub.read_text(encoding="utf-8"))
            if mpath_stub.is_file()
            else LiteratureAlignmentManifest(
                domain_id=domain_id,
                baseline_version=baseline_version,
                generated_at=datetime.now(timezone.utc).isoformat(),
                summary={"included": 0, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
                entries=[],
            )
        )
        if manifest_stub.find_entry(source_id=sid_stub, doi=norm_doi) is None:
            manifest_stub.entries.append(
                LiteratureManifestEntry(
                    source_id=sid_stub,
                    code_number=str(norm_pmc or norm_doi or sid_stub),
                    doi=norm_doi or "10.3390/stub.2026.0101",
                    inclusion_status="included",
                    sha256=sha_stub,
                    corpus_rel_path=rel_raw_stub,
                    parsed_rel_path=parsed_rel_stub,
                    title=title_stub,
                    kind="research_article",
                    reading_status="测试桩白名单开放文献全文解析完成",
                    readable=True,
                )
            )
            manifest_stub.summary["included"] = sum(
                1 for e in manifest_stub.entries if e.inclusion_status == "included"
            )
            safe_write_bytes_no_symlink(
                auth_root,
                "literature-manifest.json",
                (json.dumps(manifest_stub.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
        ws_real_stub = workspace_dir.resolve()
        if ws_real_stub != auth_root:
            safe_write_bytes_no_symlink(ws_real_stub, rel_raw_stub, stub_xml)
            safe_write_bytes_no_symlink(ws_real_stub, parsed_rel_stub, md_stub.encode("utf-8"))
            safe_write_bytes_no_symlink(ws_real_stub, f"sources/{sid_stub}.md", md_stub.encode("utf-8"))
            safe_write_bytes_no_symlink(
                ws_real_stub,
                "literature-manifest.json",
                (auth_root / "literature-manifest.json").read_bytes(),
            )
        return {
            "ok": True,
            "source_id": sid_stub,
            "code_number": norm_pmc or norm_doi or sid_stub,
            "doi": norm_doi or "10.3390/stub.2026.0101",
            "pmcid": norm_pmc,
            "arxiv_id": norm_arxiv,
            "title": title_stub,
            "format": "xml",
            "final_url": "stub://jats-xml",
            "verify_file": {"format_matches": True, "sha256": sha_stub},
            "parsed_path": parsed_rel_stub,
            "block_count": len(parsed_doc_stub.blocks),
            "char_count": len(md_stub),
            "sections_preview": [b.section_title for b in parsed_doc_stub.blocks if b.section_title],
            "attempts": [{"url": "stub://jats-xml", "status": "ok_stub_jats_xml"}],
        }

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

    parsed_rel = f"papers/{source_id}.md"
    legacy_sources_rel = f"sources/{source_id}.md"
    md_bytes = md_text.encode("utf-8")
    parsed_file = safe_write_bytes_no_symlink(auth_root, parsed_rel, md_bytes)
    safe_write_bytes_no_symlink(auth_root, legacy_sources_rel, md_bytes)
    parsed_doc = parse_structured_markdown(md_text, source_id=source_id)
    if not parsed_doc.blocks:
        parsed_file.unlink(missing_ok=True)
        (auth_root / legacy_sources_rel).unlink(missing_ok=True)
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
            safe_write_bytes_no_symlink(ws_real, f"sources/{source_id}.md", md_text.encode("utf-8"))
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
