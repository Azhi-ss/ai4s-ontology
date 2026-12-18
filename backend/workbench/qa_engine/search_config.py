"""Dedicated workbench search.json loader and anti-SSRF IP/DNS validation."""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any
from urllib.parse import urlparse

from workbench.qa_engine.llm_config import (
    _read_json_if_exists,
    resolve_workbench_config_dir,
)

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_TUN_FAKEIP_NET = ipaddress.ip_network("198.18.0.0/15")
_HARD_FORBIDDEN_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    _CGNAT_NET,
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
_FORBIDDEN_HOST_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".lan",
    ".corp",
    ".ts.net",
    ".localdomain",
)


class SSRFBlockedError(PermissionError):
    """Raised when a target URL resolves to loopback, private, link-local, or non-HTTP(S) address."""


def load_workbench_search_config() -> dict[str, Any]:
    """Read optional `<workbench_config_dir>/search.json`."""
    return _read_json_if_exists(resolve_workbench_config_dir() / "search.json")


def resolve_tavily_api_key() -> str:
    """Resolve `TAVILY_API_KEY` from env or fallback `search.json` (`tavily_api_key` / `tavilyApiKey`)."""
    api_key = (os.environ.get("TAVILY_API_KEY") or "").strip()
    if api_key:
        return api_key
    cfg = load_workbench_search_config()
    raw = str(cfg.get("tavily_api_key") or cfg.get("tavilyApiKey") or "").strip()
    if raw.startswith("$"):
        return os.environ.get(raw[1:], "").strip()
    return raw


def resolve_ssrf_allow_nets(
    cfg: dict[str, Any],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Parse `ssrf.allowRanges` while strictly rejecting loopback/private/link-local/CGNAT overlaps."""
    ssrf_obj = cfg.get("ssrf")
    raw_ranges = ssrf_obj.get("allowRanges") if isinstance(ssrf_obj, dict) else None
    if not isinstance(raw_ranges, list):
        return ()
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in raw_ranges:
        if not isinstance(entry, str) or not entry.strip():
            continue
        try:
            net = ipaddress.ip_network(entry.strip(), strict=False)
        except ValueError:
            continue
        if any(net.version == bad.version and net.overlaps(bad) for bad in _HARD_FORBIDDEN_NETS):
            continue
        nets.append(net)
    return tuple(nets)


def is_forbidden_ip(
    ip_str: str,
    *,
    allow_tun_fakeip: bool = False,
    extra_allow_nets: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (),
) -> bool:
    """Return True if `ip_str` is loopback, private, link-local, CGNAT, or non-global (unless allowed TUN range)."""
    addr = ipaddress.ip_address(ip_str)
    targets = [addr]
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        targets.append(addr.ipv4_mapped)
    for item in targets:
        if (
            item.is_loopback
            or item.is_link_local
            or item.is_multicast
            or item.is_reserved
            or item.is_unspecified
            or any(item in bad for bad in _HARD_FORBIDDEN_NETS)
        ):
            return True
        if allow_tun_fakeip and (
            (isinstance(item, ipaddress.IPv4Address) and item in _TUN_FAKEIP_NET)
            or any(item in net for net in extra_allow_nets)
        ):
            continue
        if not item.is_global or item.is_private:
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

    # Direct IP literal check before DNS (never allow 198.18.0.0/15 or allowRanges as raw IP literal)
    try:
        ipaddress.ip_address(host)
        if is_forbidden_ip(host, allow_tun_fakeip=False):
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

    extra_allow_nets = resolve_ssrf_allow_nets(load_workbench_search_config())
    resolved_ips: list[str] = []
    for info in infos:
        ip_str = str(info[4][0])
        if is_forbidden_ip(
            ip_str, allow_tun_fakeip=True, extra_allow_nets=extra_allow_nets
        ):
            raise SSRFBlockedError(f"SSRF 拦截：域名 {host} 解析到受限地址 {ip_str}，已拒绝连接。")
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)
    return clean, resolved_ips
