"""Deterministic atomic citation CLI (`qa_cite.py`) injected into QA sessions for v1/v2 harness."""

from __future__ import annotations

from pathlib import Path
from typing import Any

QA_CITE_CLI_FILENAME = "qa_cite.py"

_QA_CITE_SCRIPT = r'''#!/usr/bin/env python3
"""Atomic, heredoc-free, cwd-safe citation writer & instant verbatim verifier for QA sessions.

Always writes to `<session_dir>/citations.json` regardless of current working directory,
and immediately verifies library citations against `ONTOLOGY_DATA_DIR/domains/<id>/parsed/*.md`.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

SESSION_DIR = Path(__file__).resolve().parent
CITATIONS_PATH = SESSION_DIR / "citations.json"


def _load_existing() -> list[dict[str, Any]]:
    if not CITATIONS_PATH.is_file():
        return []
    try:
        raw = json.loads(CITATIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    return []


def _atomic_write(items: list[dict[str, Any]]) -> None:
    def _sort_key(it: dict[str, Any]) -> tuple[int, str]:
        try:
            return (int(it.get("ref") or 0), "")
        except (TypeError, ValueError):
            return (999999, str(it.get("ref") or ""))

    ordered = sorted(items, key=_sort_key)
    payload = json.dumps(ordered, ensure_ascii=False, indent=2) + "\n"
    tmp_path = SESSION_DIR / ".citations.json.tmp"
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, CITATIONS_PATH)


def _parse_allowed_scopes() -> list[dict[str, str]]:
    raw = (os.environ.get("WORKBENCH_ALLOWED_SCOPES") or "").strip()
    scopes: list[dict[str, str]] = []
    if not raw:
        return scopes
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            continue
        if "@" in tok:
            did, ver = tok.split("@", 1)
            scopes.append({"domain_id": did.strip(), "version": ver.strip()})
        else:
            scopes.append({"domain_id": tok, "version": ""})
    return scopes


def _verify_citations_stdlib_fallback(
    data_dir: Path,
    items: list[dict[str, Any]],
    scopes: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Pure-stdlib fallback verbatim verifier when third-party deps (e.g. pydantic) are unavailable."""
    allowed_doms = [s["domain_id"] for s in scopes if s.get("domain_id")]
    if not allowed_doms:
        return []
    manifests: dict[str, list[dict[str, Any]]] = {}
    for did in allowed_doms:
        mpath = data_dir / "domains" / did / "literature-manifest.json"
        if mpath.is_file():
            raw_m = json.loads(mpath.read_text(encoding="utf-8", errors="replace"))
            manifests[did] = [e for e in (raw_m.get("entries") or []) if isinstance(e, dict)]
        else:
            manifests[did] = []

    def _norm(s: str) -> str:
        s = re.sub(r"(?:°|◦|º|˚)\s*c\b|℃", "°c", (s or "").lower(), flags=re.I)
        s = re.sub(r"[–—−‑﹣－]", "-", s)
        return re.sub(r"\s+", " ", s).strip()

    verified: list[dict[str, Any]] = []
    for it in items:
        try:
            ref_i = int(it.get("ref") or 0)
        except (TypeError, ValueError):
            continue
        if ref_i < 1:
            continue
        stype = str(it.get("source_type") or "library").strip().lower()
        if stype == "web":
            continue
        req_dom = str(it.get("domain_id") or "").strip()
        cand_doms = [req_dom] if req_dom in allowed_doms else ([] if req_dom else allowed_doms)
        sid = str(it.get("source_id") or "").strip()
        if not sid or not cand_doms:
            continue
        sid_low = sid.lower().removesuffix(".md")
        matched_ent: dict[str, Any] | None = None
        for did in cand_doms:
            for ent in manifests.get(did, []):
                keys = [
                    str(ent.get("source_id") or ""),
                    str(ent.get("code_number") or ""),
                    *[str(a) for a in (ent.get("alias_source_ids") or [])],
                ]
                if ent.get("parsed_rel_path"):
                    keys.append(Path(str(ent["parsed_rel_path"])).stem)
                if any(k.strip().lower() == sid_low for k in keys if k):
                    if str(ent.get("inclusion_status") or "") == "included":
                        matched_ent = ent
                    else:
                        matched_ent = None
                    break
            if matched_ent is not None:
                break
        if matched_ent is None:
            continue
        raw_quote = str(it.get("quote") or "").strip()
        qkind = "source_summary"
        rel_p = str(matched_ent.get("parsed_rel_path") or "").strip()
        if raw_quote and rel_p:
            md_path = data_dir / rel_p
            if md_path.is_file():
                doc_text = md_path.read_text(encoding="utf-8", errors="replace")
                if raw_quote in doc_text or (_norm(raw_quote) and _norm(raw_quote) in _norm(doc_text)):
                    qkind = "verbatim_quote"
        verified.append(
            {
                "ref": ref_i,
                "source_type": "library",
                "source_id": str(matched_ent.get("source_id") or sid),
                "location": str(it.get("location") or ""),
                "quote_kind": qkind,
            }
        )
    return verified


def _verify_and_report(items: list[dict[str, Any]]) -> tuple[str, int]:
    if not items:
        return "OK: citations.json 已清空 ([])，当前共 0 条引用。", 0

    data_dir_raw = (os.environ.get("ONTOLOGY_DATA_DIR") or "").strip()
    if not data_dir_raw:
        return "ERROR: 未设置 ONTOLOGY_DATA_DIR，无法执行引用逐字校验。", 1

    data_dir = Path(data_dir_raw)
    scopes = _parse_allowed_scopes()
    if not scopes:
        seen_dids: list[str] = []
        for it in items:
            did = str(it.get("domain_id") or "").strip()
            if did and did not in seen_dids:
                seen_dids.append(did)
        scopes = [{"domain_id": d, "version": ""} for d in seen_dids]

    dummy_answer = " ".join(f"[{int(it['ref'])}]" for it in items if str(it.get("ref", "")).isdigit())
    has_web = any(str(it.get("source_type") or "").strip().lower() == "web" for it in items)
    try:
        from workbench.qa_engine.citation_verifier import verify_turn_citations_json

        verified = verify_turn_citations_json(
            data_dir=data_dir,
            session_dir=SESSION_DIR,
            answer_text=dummy_answer,
            scopes=scopes,
            web_search_enabled=has_web,
            recorded_web_urls={},
            offline_stub=False,
        )
    except ImportError:
        try:
            verified = _verify_citations_stdlib_fallback(data_dir, items, scopes)
        except Exception as exc:  # noqa: BLE001
            return f"ERROR: 引用校验失败（stdlib 回退异常）: {exc}", 1
    except Exception as exc:  # noqa: BLE001
        return f"ERROR: 引用校验失败: {exc}", 1
    by_ref = {int(c["ref"]): c for c in verified if isinstance(c, dict) and c.get("ref") is not None}

    lines: list[str] = [f"已写入 {len(items)} 条引用到 citations.json，逐条实时核验结果："]
    verbatim_cnt = 0
    lib_cnt = 0
    for it in items:
        try:
            ref_i = int(it.get("ref") or 0)
        except (TypeError, ValueError):
            ref_i = 0
        stype = str(it.get("source_type") or "library").strip().lower()
        sid = str(it.get("source_id") or it.get("url") or "").strip()
        if stype == "library":
            lib_cnt += 1
        rec = by_ref.get(ref_i)
        if rec is None:
            if stype == "web":
                lines.append(f"- [{ref_i}] WEB ({sid}): 将在回合结束由联网桥接核验。")
            else:
                lines.append(
                    f"- [{ref_i}] REJECTED ({sid}): 未在当前锁定领域 included 馆藏中匹配到该 source_id，"
                    "请检查 domain_id/source_id 或删除无效条目。"
                )
            continue
        qkind = str(rec.get("quote_kind") or "")
        loc = str(rec.get("location") or it.get("location") or "")
        if qkind == "verbatim_quote":
            verbatim_cnt += 1
            lines.append(f"- [{ref_i}] VERIFIED (verbatim_quote) | {sid} | {loc}")
        else:
            lines.append(
                f"- [{ref_i}] WARN (downgraded={qkind or 'source_summary'}) | {sid} | {loc} "
                "-> quote 未在 parsed 原文中逐字命中！请直接复制原文连续短句（保留原标点/符号/空格）后重新写入。"
            )
    if lib_cnt > 0:
        lines.append(f"汇总：馆藏引用 {lib_cnt} 条，逐字命中 {verbatim_cnt}/{lib_cnt} 条。")
    return "\n".join(lines), 0


def _cmd_clear(_args: argparse.Namespace) -> int:
    _atomic_write([])
    msg, rc = _verify_and_report([])
    print(msg, file=sys.stderr if rc else sys.stdout)
    return rc


def _cmd_add(args: argparse.Namespace) -> int:
    items = _load_existing()
    stype = (args.type or "library").strip().lower()
    if stype == "web":
        entry: dict[str, Any] = {
            "ref": int(args.ref),
            "source_type": "web",
            "title": args.title or "",
            "url": args.url or "",
            "snippet": args.snippet or "",
            "source_label": args.source_label or "",
        }
    else:
        entry = {
            "ref": int(args.ref),
            "source_type": "library",
            "domain_id": (args.domain or "").strip(),
            "source_id": (args.source or "").strip(),
            "location": (args.location or "").strip(),
            "quote": args.quote or "",
            "summary": args.summary or "",
        }
    items = [it for it in items if str(it.get("ref")) != str(entry["ref"])]
    items.append(entry)
    _atomic_write(items)
    msg, rc = _verify_and_report(items)
    print(msg, file=sys.stderr if rc else sys.stdout)
    return rc


def _cmd_set(args: argparse.Namespace) -> int:
    raw_text = ""
    if args.file:
        raw_text = Path(args.file).read_text(encoding="utf-8")
    elif args.json is not None:
        raw_text = args.json
    else:
        raw_text = sys.stdin.read()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        print(f"ERROR: JSON 解析失败: {exc}", file=sys.stderr)
        return 2
    if not isinstance(parsed, list):
        print("ERROR: citations 顶层必须是 JSON 数组 [...]", file=sys.stderr)
        return 2
    items = [x for x in parsed if isinstance(x, dict)]
    _atomic_write(items)
    msg, rc = _verify_and_report(items)
    print(msg, file=sys.stderr if rc else sys.stdout)
    return rc


def _cmd_verify(_args: argparse.Namespace) -> int:
    items = _load_existing()
    msg, rc = _verify_and_report(items)
    print(msg, file=sys.stderr if rc else sys.stdout)
    return rc


def main() -> int:
    parser = argparse.ArgumentParser(description="Atomic QA citations.json helper & verbatim verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_clear = sub.add_parser("clear", help="Clear citations.json to []")
    p_clear.set_defaults(func=_cmd_clear)

    p_add = sub.add_parser("add", help="Add or replace one citation entry by --ref")
    p_add.add_argument("--ref", type=int, required=True)
    p_add.add_argument("--type", choices=["library", "web"], default="library")
    p_add.add_argument("--domain", default="")
    p_add.add_argument("--source", default="")
    p_add.add_argument("--location", default="")
    p_add.add_argument("--quote", default="")
    p_add.add_argument("--summary", default="")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--url", default="")
    p_add.add_argument("--snippet", default="")
    p_add.add_argument("--source-label", default="")
    p_add.set_defaults(func=_cmd_add)

    p_set = sub.add_parser("set", help="Atomically replace citations.json with a JSON array")
    p_set.add_argument("--json", default=None, help="JSON array string")
    p_set.add_argument("--file", default=None, help="Path to JSON array file (e.g. $TMPDIR/c.json)")
    p_set.set_defaults(func=_cmd_set)

    p_ver = sub.add_parser("verify", help="Verify current citations.json against included corpus")
    p_ver.set_defaults(func=_cmd_verify)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
'''


def write_qa_cite_cli(session_dir: Path) -> Path:
    """Write read-only `qa_cite.py` helper atomically into a QA session directory (multi-turn safe)."""
    import os

    session_dir.mkdir(parents=True, exist_ok=True)
    out = session_dir / QA_CITE_CLI_FILENAME
    try:
        if out.is_file() and out.read_text(encoding="utf-8") == _QA_CITE_SCRIPT:
            return out
    except OSError:
        pass
    tmp = session_dir / f".{QA_CITE_CLI_FILENAME}.tmp"
    tmp.write_text(_QA_CITE_SCRIPT, encoding="utf-8")
    try:
        tmp.chmod(0o555)
    except OSError:
        pass
    os.replace(tmp, out)
    return out


__all__ = ["QA_CITE_CLI_FILENAME", "write_qa_cite_cli"]
