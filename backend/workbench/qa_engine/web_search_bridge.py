"""Controlled localhost HTTP loopback bridge & sandbox CLI (`qa_search.py`) for QA Web Search."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import html
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
from socketserver import ThreadingMixIn
import socket
import ssl
import threading
import time
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse
import zlib

import httpx

from workbench.extraction.academic_search import parallel_academic_search

FORBIDDEN_PORTS = frozenset({5173, 5174, 8765, 8766})
MAX_FETCH_BYTES = 1_048_576  # 1 MB hard cap
MAX_FETCH_TEXT_CHARS = 20_000
FETCH_TIMEOUT_SEC = 10.0
SEARCH_TIMEOUT_SEC = 8.0

_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_WIKI_UA = "OntologyWorkbenchQA/1.0 (https://ontology.ai-modeling.top; domain-qa)"
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_TUN_FAKEIP_NET = ipaddress.ip_network("198.18.0.0/15")
_FORBIDDEN_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".corp", ".ts.net", ".localdomain")

QA_SEARCH_CLI_SOURCE = '''#!/usr/bin/env python3
"""Controlled sandbox CLI for external academic & technical web search via loopback bridge."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def _call_bridge(route: str, payload: dict) -> dict:
    base_url = (os.environ.get("QA_SEARCH_BRIDGE_URL") or "").strip().rstrip("/")
    token = (os.environ.get("QA_SEARCH_BRIDGE_TOKEN") or "").strip()
    if not base_url or not token:
        sys.stderr.write("当前会话未开启联网补充（web_search_enabled=False），仅允许检索馆藏文献。\\n")
        sys.exit(2)
    req = urllib.request.Request(
        f"{base_url}{route}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-QA-Bridge-Token": token,
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=18.0) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_obj = json.loads(raw)
            msg = err_obj.get("error") or raw
        except Exception:
            msg = raw
        sys.stderr.write(f"检索桥错误 (HTTP {exc.code}): {msg}\\n")
        sys.exit(1)
    except Exception as exc:
        sys.stderr.write(f"检索桥连接失败: {exc}\\n")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="QA 受控联网检索工具")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_s = sub.add_parser("search", help="并发检索开放学术文献与互联网专业技术网页")
    p_s.add_argument("query", help="检索关键词")
    p_s.add_argument("--limit", type=int, default=8, help="每路返回上限 (1-15)")
    p_f = sub.add_parser("fetch", help="抓取公开网页正文纯文本")
    p_f.add_argument("url", help="目标 http(s) URL")
    args = parser.parse_args()

    if args.cmd == "search":
        res = _call_bridge("/search", {"query": args.query, "limit": args.limit})
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "fetch":
        res = _call_bridge("/fetch", {"url": args.url})
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
'''


class SSRFBlockedError(PermissionError):
    """Raised when a target URL resolves to loopback, private, link-local, or non-HTTP(S) address."""


def normalize_external_url(raw_url: str) -> str:
    clean = (raw_url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return ""
    # Strip trailing fragment for canonical matching
    no_frag = parsed._replace(fragment="").geturl()
    return no_frag.rstrip("/") if parsed.path in {"", "/"} and not parsed.query else no_frag


def _is_forbidden_ip(ip_str: str, *, allow_tun_fakeip: bool = False) -> bool:
    addr = ipaddress.ip_address(ip_str)
    targets = [addr]
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        targets.append(addr.ipv4_mapped)
    for item in targets:
        if allow_tun_fakeip and isinstance(item, ipaddress.IPv4Address) and item in _TUN_FAKEIP_NET:
            continue
        if (
            not item.is_global
            or item.is_loopback
            or item.is_private
            or item.is_link_local
            or item.is_multicast
            or item.is_reserved
            or item.is_unspecified
        ):
            return True
        if isinstance(item, ipaddress.IPv4Address) and item in _CGNAT_NET:
            return True
    return False


def validate_public_http_url_and_dns(
    raw_url: str, *, resolve_dns: bool = True
) -> tuple[str, list[str]]:
    """Validate URL scheme/port and ensure EVERY DNS-resolved IP is safe (anti-SSRF + TUN Fake-IP aware)."""
    clean = (raw_url or "").strip()
    parsed = urlparse(clean)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"仅允许 http/https 公开链接，已拒绝协议：{scheme or 'empty'}")
    if parsed.username or parsed.password:
        raise SSRFBlockedError("禁止携带认证凭据的 URL。")
    host = (parsed.hostname or "").strip().lower()
    if (
        not host
        or host in {"localhost", "metadata.google.internal"}
        or host.endswith(_FORBIDDEN_HOST_SUFFIXES)
    ):
        raise SSRFBlockedError(f"禁止访问本地或内网主机名：{host!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise SSRFBlockedError(f"非法端口：{exc}") from exc
    if port is not None and port not in {80, 443}:
        raise SSRFBlockedError(f"仅允许标准 80/443 端口，已拒绝端口：{port}")

    # Direct IP literal check before DNS (never allow 198.18.0.0/15 as a raw IP literal)
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host, allow_tun_fakeip=False):
            raise SSRFBlockedError(f"SSRF 拦截：禁止访问非公网 IP 地址 {host}")
        return clean, [host]
    except ValueError:
        pass

    if not resolve_dns:
        return clean, []

    if "." not in host:
        raise SSRFBlockedError(f"禁止访问无公网顶级域的主机名：{host!r}")
    eff_port = port or (443 if scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, eff_port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"域名解析失败 ({host}): {exc}") from exc
    if not infos:
        raise ValueError(f"域名无可用解析记录：{host}")

    resolved_ips: list[str] = []
    for info in infos:
        ip_str = str(info[4][0])
        if _is_forbidden_ip(ip_str, allow_tun_fakeip=True):
            raise SSRFBlockedError(f"SSRF 拦截：域名 {host} 解析到受限地址 {ip_str}，已拒绝连接。")
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)
    return clean, resolved_ips


def _html_to_clean_text(raw_html: str) -> tuple[str, str]:
    """Extract `(title, clean_plain_text)` from HTML without scripts/styles."""
    title = ""
    tm = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
    if tm:
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", tm.group(1)))).strip()
    cleaned = re.sub(
        r"<(?:script|style|noscript|svg|nav|footer|header|aside)[^>]*>.*?</(?:script|style|noscript|svg|nav|footer|header|aside)>",
        " ",
        raw_html,
        flags=re.I | re.S,
    )
    cleaned = re.sub(r"<(?:br|p|div|li|tr|h[1-6])[^>]*>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in cleaned.splitlines()]
    non_empty = [ln for ln in lines if ln]
    return title, "\n".join(non_empty)


def _pinned_http_get(
    validated_url: str,
    pinned_ip: str,
    *,
    timeout_s: float,
    max_bytes: int,
) -> tuple[int, dict[str, str], bytes, bool]:
    """Dial `pinned_ip` directly (zero second DNS lookup / zero proxy TOCTOU) with SNI verification."""
    parsed = urlparse(validated_url)
    orig_host = (parsed.hostname or "").strip()
    is_https = parsed.scheme.lower() == "https"
    eff_port = parsed.port or (443 if is_https else 80)
    path_q = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")

    raw_sock = socket.create_connection((pinned_ip, eff_port), timeout=timeout_s)
    sock: socket.socket = raw_sock
    if is_https:
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw_sock, server_hostname=orig_host)
        sock.settimeout(timeout_s)

    conn = http.client.HTTPConnection(orig_host, eff_port, timeout=timeout_s)
    conn.sock = sock
    try:
        host_hdr = orig_host if parsed.port in {None, 80, 443} else f"{orig_host}:{eff_port}"
        conn.request(
            "GET",
            path_q,
            headers={
                "Host": host_hdr,
                "User-Agent": _BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5",
                "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "close",
            },
        )
        resp = conn.getresponse()
        status = int(resp.status)
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        if status in {301, 302, 303, 307, 308} or status >= 400:
            return status, hdrs, b"", False

        raw_data = resp.read(max_bytes + 1)
        raw_truncated = len(raw_data) > max_bytes
        if raw_truncated:
            raw_data = raw_data[:max_bytes]

        enc = (hdrs.get("content-encoding") or "").lower()
        if "gzip" in enc or "deflate" in enc:
            wbits = 16 + zlib.MAX_WBITS if "gzip" in enc else -zlib.MAX_WBITS
            decomp = zlib.decompressobj(wbits)
            body_bytes = decomp.decompress(raw_data, max_bytes + 1)
            if len(body_bytes) > max_bytes or decomp.unconsumed_tail:
                body_bytes = body_bytes[:max_bytes]
                raw_truncated = True
        else:
            body_bytes = raw_data
        return status, hdrs, body_bytes, raw_truncated
    finally:
        conn.close()


def fetch_public_url_text(
    raw_url: str,
    *,
    timeout_s: float = FETCH_TIMEOUT_SEC,
    max_bytes: int = MAX_FETCH_BYTES,
    max_chars: int = MAX_FETCH_TEXT_CHARS,
    stub_mode: bool = False,
) -> dict[str, Any]:
    """Fetch a public HTTP(S) page with IP-pinned SSRF DNS validation, 1MB cap, and plain-text extraction."""
    if stub_mode:
        validated_stub, _ = validate_public_http_url_and_dns(raw_url, resolve_dns=False)
        clean_url = normalize_external_url(validated_stub)
        host = (urlparse(clean_url).hostname or "").lower()
        return {
            "ok": True,
            "url": clean_url,
            "title": f"Technical Reference Page ({host})",
            "content_type": "text/plain",
            "truncated": False,
            "text": (
                f"Offline stub technical specification retrieved from {clean_url}. "
                "Hot-stamped Al-Si coated boron alloy sheets typically employ an Al-10wt%Si pre-coating "
                "of 20-35 g/m2 per side, austenitized at 900-930 °C for 4-6 min and die-quenched above 30 °C/s."
            ),
        }

    current_url = (raw_url or "").strip()
    max_redirects = 4

    for _hop in range(max_redirects + 1):
        validated_url, resolved_ips = validate_public_http_url_and_dns(
            current_url, resolve_dns=True
        )
        status_code, hdrs, body_bytes, raw_truncated = _pinned_http_get(
            validated_url,
            resolved_ips[0],
            timeout_s=timeout_s,
            max_bytes=max_bytes,
        )
        if status_code in {301, 302, 303, 307, 308}:
            loc = (hdrs.get("location") or "").strip()
            if not loc:
                raise ValueError(f"重定向缺少 Location 头 (HTTP {status_code})")
            current_url = urljoin(validated_url, loc)
            continue

        if status_code >= 400:
            raise ValueError(f"远端站点返回 HTTP {status_code}: {validated_url}")

        ctype = (hdrs.get("content-type") or "").lower()
        if body_bytes.startswith(b"%PDF-") or "application/pdf" in ctype:
            return {
                "ok": True,
                "url": validated_url,
                "title": Path(urlparse(validated_url).path).name or validated_url,
                "content_type": "application/pdf",
                "truncated": True,
                "text": "[该链接为原版 PDF 二进制文件，请优先结合 search 返回的标题、DOI 与摘要作答，或访问 HTML 网页源。]",
            }

        decoded = body_bytes.decode("utf-8", errors="replace")
        if "html" in ctype or "<html" in decoded[:1000].lower():
            title, plain = _html_to_clean_text(decoded)
        else:
            title = ""
            plain = decoded.strip()

        text_trunc = raw_truncated or len(plain) > max_chars
        return {
            "ok": True,
            "url": validated_url,
            "title": title or (urlparse(validated_url).hostname or validated_url),
            "content_type": ctype.split(";")[0].strip() or "text/plain",
            "truncated": text_trunc,
            "text": plain[:max_chars],
        }

    raise ValueError("重定向次数超过上限 (4 次)")


def _search_tavily_if_configured(query: str, limit: int) -> list[dict[str, Any]]:
    api_key = (os.environ.get("TAVILY_API_KEY") or "").strip()
    if not api_key:
        return []
    with httpx.Client(timeout=SEARCH_TIMEOUT_SEC) as client:
        resp = client.post(
            "https://api.tavily.com/search",
            json={"api_key": api_key, "query": query, "max_results": limit},
        )
        resp.raise_for_status()
        data = resp.json()
    out: list[dict[str, Any]] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        url = normalize_external_url(str(item.get("url") or ""))
        title = str(item.get("title") or "").strip()
        if not url or not title:
            continue
        host = (urlparse(url).hostname or "Web").removeprefix("www.")
        out.append(
            {
                "kind": "web",
                "title": title,
                "url": url,
                "snippet": str(item.get("content") or "").strip()[:360],
                "source_label": host,
            }
        )
    return out


def _search_so360_organic(query: str, limit: int) -> list[dict[str, Any]]:
    """Parse direct organic web search results from so.com without touching any challenge page."""
    with httpx.Client(
        timeout=SEARCH_TIMEOUT_SEC,
        follow_redirects=False,
        trust_env=False,
        headers={
            "User-Agent": _BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    ) as client:
        with client.stream("GET", "https://www.so.com/s", params={"q": query}) as resp:
            if resp.status_code != 200 or "captcha" in str(resp.url).lower():
                return []
            buf: list[bytes] = []
            seen_b = 0
            for chunk in resp.iter_bytes():
                if not chunk:
                    continue
                rem = MAX_FETCH_BYTES - seen_b
                if len(chunk) >= rem:
                    buf.append(chunk[:rem])
                    break
                buf.append(chunk)
                seen_b += len(chunk)
            html_text = b"".join(buf).decode("utf-8", errors="replace")
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for block in re.findall(r'<li class="res-list"[^>]*>(.*?)</li>', html_text, flags=re.S):
        am = re.search(r"<h3[^>]*>.*?<a([^>]+)>(.*?)</a>", block, flags=re.S)
        if not am:
            continue
        attrs, raw_title = am.group(1), am.group(2)
        md_m = re.search(r'data-mdurl="([^"]+)"', attrs)
        href_m = re.search(r'href="([^"]+)"', attrs)
        raw_href = html.unescape(href_m.group(1)) if href_m else ""
        u_param = re.search(r"[?&]u=([^&]+)", raw_href)
        cand_url = (
            html.unescape(md_m.group(1))
            if md_m
            else (unquote(u_param.group(1)) if u_param else raw_href)
        )
        clean_url = normalize_external_url(cand_url)
        if not clean_url or clean_url in seen_urls:
            continue
        host = (urlparse(clean_url).hostname or "").lower()
        if not host or host.endswith(".so.com") and clean_url.startswith("https://www.so.com/link"):
            continue
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw_title))).strip()
        if not title:
            continue
        rest = re.sub(r"<h3[^>]*>.*?</h3>", " ", block, flags=re.S)
        rest = re.sub(r"<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", rest, flags=re.S)
        snip = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", rest))).strip()
        snip = re.sub(r"\s+[A-Za-z0-9.-]+\.[A-Za-z]{2,}\s*(?:反馈|快照).*$", "", snip).strip()
        seen_urls.add(clean_url)
        out.append(
            {
                "kind": "web",
                "title": title,
                "url": clean_url,
                "snippet": snip[:360],
                "source_label": host.removeprefix("www."),
            }
        )
        if len(out) >= limit:
            break
    return out


def _search_wikipedia_api(query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Query Chinese & English Wikipedia open MediaWiki search APIs."""
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in query)
    langs = ("zh", "en") if has_cjk else ("en", "zh")
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    with httpx.Client(timeout=5.0, headers={"User-Agent": _WIKI_UA}) as client:
        for lang in langs:
            try:
                resp = client.get(
                    f"https://{lang}.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": query,
                        "srlimit": min(limit, 3),
                        "format": "json",
                    },
                )
                if resp.status_code != 200:
                    continue
                rows = ((resp.json().get("query") or {}).get("search")) or []
                for row in rows:
                    title = str(row.get("title") or "").strip()
                    if not title:
                        continue
                    url = f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
                    if url in seen_urls:
                        continue
                    snip = re.sub(
                        r"\s+",
                        " ",
                        html.unescape(re.sub(r"<[^>]+>", " ", str(row.get("snippet") or ""))),
                    ).strip()
                    seen_urls.add(url)
                    out.append(
                        {
                            "kind": "web",
                            "title": f"{title} - Wikipedia ({lang.upper()})",
                            "url": url,
                            "snippet": snip[:320],
                            "source_label": f"{lang}.wikipedia.org",
                        }
                    )
                    if len(out) >= limit:
                        return out
            except Exception:
                continue
    return out


def search_general_web(query: str, *, limit: int = 6, stub_mode: bool = False) -> list[dict[str, Any]]:
    """Retrieve technical web results with timeout safety and deterministic offline stub mode."""
    q_clean = (query or "").strip()
    if not q_clean:
        return []
    if stub_mode:
        slug = quote(re.sub(r"\s+", "_", q_clean[:40]))
        return [
            {
                "kind": "web",
                "title": f"{q_clean} — Technical Process & Coating Specification Overview",
                "url": f"https://en.wikipedia.org/wiki/{slug}",
                "snippet": (
                    f"Technical reference covering {q_clean}: standard process window, "
                    "interfacial layer microstructure evolution, and industrial quality benchmarks."
                ),
                "source_label": "en.wikipedia.org",
            }
        ]

    try:
        tavily_hits = _search_tavily_if_configured(q_clean, limit)
        if tavily_hits:
            return tavily_hits[:limit]
    except Exception:
        pass

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_so = pool.submit(_search_so360_organic, q_clean, limit)
        f_wiki = pool.submit(_search_wikipedia_api, q_clean, min(3, limit))
        for fut in (f_so, f_wiki):
            try:
                for item in fut.result(timeout=SEARCH_TIMEOUT_SEC + 1.0):
                    u = item["url"]
                    if u not in seen:
                        seen.add(u)
                        results.append(item)
            except Exception:
                continue
    return results[:limit]


def _academic_row_to_web_item(row: dict[str, Any]) -> dict[str, Any] | None:
    title = str(row.get("title") or "").strip()
    doi = str(row.get("doi") or "").strip()
    arxiv_id = str(row.get("arxiv_id") or "").strip()
    pmcid = str(row.get("pmcid") or "").strip()
    oa_pdf = str(row.get("oa_pdf_url") or row.get("raw_oa_pdf_url") or "").strip()
    url = ""
    if doi:
        url = f"https://doi.org/{doi}"
    elif arxiv_id:
        url = f"https://arxiv.org/abs/{arxiv_id}"
    elif pmcid:
        url = f"https://europepmc.org/article/PMC/{pmcid}"
    elif oa_pdf.startswith(("http://", "https://")):
        url = oa_pdf
    url = normalize_external_url(url)
    if not title or not url:
        return None
    journal = str(row.get("journal") or "").strip()
    year = row.get("year")
    apis = "/".join(str(s) for s in (row.get("sources_hit") or []) if s)
    label_parts = [p for p in (journal, str(year) if year else "", apis) if p]
    return {
        "kind": "academic",
        "title": title,
        "url": url,
        "doi": doi or None,
        "year": year,
        "snippet": str(row.get("abstract") or "").strip()[:420],
        "source_label": " · ".join(label_parts[:2]) or "Open Academic",
    }


def parallel_qa_external_search(
    query: str, *, limit: int = 8, stub_mode: bool = False
) -> dict[str, Any]:
    """Run Open Academic (OpenAlex/EuropePMC/Crossref/arXiv) + General Technical Web Search concurrently."""
    q_clean = (query or "").strip()
    if not q_clean:
        raise ValueError("检索关键词不能为空")
    cap = max(1, min(int(limit), 15))
    t0 = time.monotonic()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_acad = pool.submit(parallel_academic_search, q_clean, limit=cap, stub_mode=stub_mode)
        fut_web = pool.submit(search_general_web, q_clean, limit=cap, stub_mode=stub_mode)
        try:
            acad_raw = fut_acad.result(timeout=12.0)
        except Exception as exc:
            acad_raw = {"results": [], "error": str(exc)}
        try:
            web_hits = fut_web.result(timeout=10.0)
        except Exception:
            web_hits = []

    academic_hits: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for row in acad_raw.get("results") or []:
        item = _academic_row_to_web_item(row)
        if item and item["url"] not in seen_urls:
            seen_urls.add(item["url"])
            academic_hits.append(item)
    dedup_web = [w for w in web_hits if w["url"] not in seen_urls and not seen_urls.add(w["url"])]  # type: ignore[func-returns-value]
    return {
        "ok": True, "query": q_clean, "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "academic_results": academic_hits[:cap], "web_results": dedup_web[:cap],
        "total_results": len(academic_hits[:cap]) + len(dedup_web[:cap]),
    }


class _ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class QaSearchLoopbackBridge:
    """Ephemeral localhost HTTP bridge recording retrieved URLs for anti-hallucination verification."""

    def __init__(self, *, enabled: bool = True, stub_mode: bool = False) -> None:
        self.enabled = enabled
        self.stub_mode = stub_mode
        self.token = secrets.token_urlsafe(24)
        self.port: int = 0
        self._server: _ThreadedHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.recorded_urls: dict[str, dict[str, Any]] = {}
        self.search_calls: list[dict[str, Any]] = []
        self.fetch_calls: list[dict[str, Any]] = []

    def _record_item(self, item: dict[str, Any]) -> None:
        norm_u = normalize_external_url(str(item.get("url") or ""))
        if not norm_u:
            return
        with self._lock:
            self.recorded_urls[norm_u] = {
                "url": norm_u,
                "title": str(item.get("title") or "").strip(),
                "snippet": str(item.get("snippet") or item.get("text") or "").strip()[:360],
                "source_label": str(
                    item.get("source_label")
                    or (urlparse(norm_u).hostname or "").removeprefix("www.")
                ).strip(),
                "doi": item.get("doi"),
            }

    def start(self) -> int:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                tok = (self.headers.get("X-QA-Bridge-Token") or "").strip()
                if not secrets.compare_digest(tok, bridge.token):
                    self._send_json(403, {"ok": False, "error": "Invalid bridge token"})
                    return
                if not bridge.enabled:
                    self._send_json(
                        403,
                        {
                            "ok": False,
                            "error": "当前会话已关闭联网补充（web_search_enabled=False），禁止外部检索。",
                        },
                    )
                    return

                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid Content-Length"})
                    return
                if length <= 0 or length > 65536:
                    self._send_json(400, {"ok": False, "error": "Invalid request body size"})
                    return
                try:
                    req = json.loads(self.rfile.read(length).decode("utf-8"))
                except Exception:
                    self._send_json(400, {"ok": False, "error": "Malformed JSON"})
                    return
                if not isinstance(req, dict):
                    self._send_json(400, {"ok": False, "error": "JSON body must be an object"})
                    return

                if self.path == "/search":
                    q = str(req.get("query") or "").strip()
                    try:
                        lim = int(req.get("limit") if req.get("limit") is not None else 8)
                    except (TypeError, ValueError):
                        self._send_json(400, {"ok": False, "error": "Invalid limit"})
                        return
                    if not q:
                        self._send_json(400, {"ok": False, "error": "query 不能为空"})
                        return
                    try:
                        res = parallel_qa_external_search(
                            q, limit=lim, stub_mode=bridge.stub_mode
                        )
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                        return
                    for it in (res.get("academic_results") or []) + (res.get("web_results") or []):
                        bridge._record_item(it)
                    with bridge._lock:
                        bridge.search_calls.append({"query": q, "total": res.get("total_results", 0)})
                    self._send_json(200, res)
                    return

                if self.path == "/fetch":
                    target_url = str(req.get("url") or "").strip()
                    if not target_url:
                        self._send_json(400, {"ok": False, "error": "url 不能为空"})
                        return
                    try:
                        res = fetch_public_url_text(target_url, stub_mode=bridge.stub_mode)
                    except SSRFBlockedError as exc:
                        self._send_json(403, {"ok": False, "error": str(exc)})
                        return
                    except Exception as exc:
                        self._send_json(400, {"ok": False, "error": str(exc)})
                        return
                    bridge._record_item(res)
                    with bridge._lock:
                        bridge.fetch_calls.append({"url": res.get("url", target_url)})
                    self._send_json(200, res)
                    return

                self._send_json(404, {"ok": False, "error": f"Unknown route {self.path}"})

            def log_message(self, fmt: str, *args: Any) -> None:
                return

        while True:
            srv = _ThreadedHTTPServer(("127.0.0.1", 0), Handler)
            if srv.server_port not in FORBIDDEN_PORTS:
                self._server = srv
                self.port = srv.server_port
                break
            srv.server_close()

        self._thread = threading.Thread(
            target=self._server.serve_forever, name=f"qa-search-bridge-{self.port}", daemon=True
        )
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def write_qa_search_cli(session_dir: Path) -> Path:
    """Install stdlib-only `qa_search.py` into `session_dir` (refusing symlink replacement)."""
    session_dir.mkdir(parents=True, exist_ok=True)
    target = session_dir / "qa_search.py"
    if target.is_symlink():
        target.unlink()
    target.write_text(QA_SEARCH_CLI_SOURCE, encoding="utf-8")
    return target
