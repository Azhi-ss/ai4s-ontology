"""Minimal-engineering native Function-Calling tools (`library_read`, `submit_citations`) for v2 harness.

Mounted through vendored `freehand_runtime.agent.Agent`'s existing `extra_tools` / `tool_handlers`
single seam with ZERO modifications to `freehand_runtime/`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any, Callable

from workbench.qa_engine.citation_verifier import (
    _get_cached_parsed_doc_and_blocks,
    verify_turn_citations_json,
)
from workbench.qa_engine.literature_locator import _build_structured_blocks_and_toc
from workbench.qa_engine.literature_reader import read_domain_literature_manifest
from workbench.qa_engine.qa_attachments import load_session_uploaded_docs

_DEGREE_C_RE = re.compile(r"(?:°|◦|º|˚)\s*c\b|℃", re.IGNORECASE)
_DASH_RE = re.compile(r"[–—−‑﹣－]")
_SPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[a-z0-9_./+%-]{2,}|[\u4e00-\u9fff]{2,}")
_ZH_STOP = (
    "请问", "什么", "是多少", "有哪些", "如何", "怎么", "为什么",
    "文献", "馆藏", "当前", "领域", "入库", "规定", "具体", "以及",
)

LIBRARY_READ_SPEC: dict[str, Any] = {
    "type": "function",
    "name": "library_read",
    "description": (
        "Read locked domain catalog, run Unicode-normalized fulltext search across included parsed "
        "literature (automatically matching variants like `400 °C` / `400 ◦ C` / `400℃`), or read "
        "a specific included paper's TOC and verbatim paragraph window. Strictly limited to locked "
        "domains and `included` papers."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["catalog", "search", "read"],
                "description": "`catalog`: read CATALOG.md; `search`: fulltext search; `read`: read paper TOC/blocks/page.",
            },
            "query": {
                "type": "string",
                "description": "Search query keywords or phrase (used when action='search').",
            },
            "domain_id": {
                "type": "string",
                "description": "Optional locked domain_id (defaults to active locked domain).",
            },
            "source_id": {
                "type": "string",
                "description": "Included source_id (required for action='read'; optional filter for action='search').",
            },
            "page": {
                "type": "integer",
                "description": "Optional 1-based physical PDF page number to read (action='read').",
            },
            "start_block": {
                "type": "integer",
                "description": "Optional 0-based paragraph block index to start reading from (action='read').",
            },
            "limit": {
                "type": "integer",
                "description": "Max hits for search (default 8, max 16) or max blocks for read (default 12, max 24).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}

SUBMIT_CITATIONS_SPEC: dict[str, Any] = {
    "type": "function",
    "name": "submit_citations",
    "description": (
        "Atomically write `./citations.json` and immediately verify every library citation against "
        "locked included `parsed/*.md`, returning per-ref `verbatim_quote` hit status and exact "
        "location. Pass `citations: []` when refusing or when no citations are used."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "citations": {
                "type": "array",
                "description": "Full ordered list of citations referenced as [1], [2], ... in the final answer (or [] to clear).",
                "items": {
                    "type": "object",
                    "properties": {
                        "ref": {"type": "integer", "description": "1-based footnote number matching [ref] in prose."},
                        "source_type": {
                            "type": "string",
                            "enum": ["library", "web"],
                            "description": "Source type (`library` or `web`).",
                        },
                        "domain_id": {"type": "string", "description": "Locked domain_id for library sources."},
                        "source_id": {"type": "string", "description": "Included source_id for library sources."},
                        "location": {"type": "string", "description": "Location such as `物理第2页 ¶3` or `章节 ¶n`."},
                        "quote": {
                            "type": "string",
                            "description": "Exact continuous verbatim sentence copied from parsed text (preserve symbols/spacing).",
                        },
                        "summary": {"type": "string", "description": "Concise Chinese summary of the cited evidence."},
                        "claim": {"type": "string", "description": "Optional short Chinese sentence stating which conclusion in the answer this citation supports."},
                        "title": {"type": "string", "description": "Web page/paper title (web only)."},
                        "url": {"type": "string", "description": "Verified http/https URL (web only)."},
                        "snippet": {"type": "string", "description": "Web snippet (web only)."},
                        "source_label": {"type": "string", "description": "Web publisher/source label (web only)."},
                    },
                    "required": ["ref", "source_type"],
                    "additionalProperties": True,
                },
            },
        },
        "required": ["citations"],
        "additionalProperties": False,
    },
}


def normalize_sci_text(text: str) -> str:
    """Normalize scientific symbols (`◦ C`/`℃`/`°C`, dashes, Greek micro, spaces) for robust matching."""
    s = (text or "").lower()
    s = _DEGREE_C_RE.sub("°c", s)
    s = _DASH_RE.sub("-", s)
    s = s.replace("µ", "u").replace("μ", "u")
    s = _SPACE_RE.sub(" ", s).strip()
    return s


def _tokenize_query(query: str) -> list[str]:
    norm = normalize_sci_text(query)
    if not norm:
        return []
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(norm):
        if re.fullmatch(r"[\u4e00-\u9fff]+", raw):
            cleaned = raw
            for sw in _ZH_STOP:
                cleaned = cleaned.replace(sw, " ")
            for part in cleaned.split():
                if 2 <= len(part) <= 12 and part not in tokens:
                    tokens.append(part)
                if len(part) > 3:
                    for i in range(len(part) - 1):
                        bg = part[i : i + 2]
                        if bg not in tokens:
                            tokens.append(bg)
        else:
            if raw not in tokens:
                tokens.append(raw)
            # Also split numeric + unit e.g. 400°c -> 400
            num_m = re.match(r"^(\d+(?:\.\d+)?)°c$", raw)
            if num_m and num_m.group(1) not in tokens:
                tokens.append(num_m.group(1))
    return tokens[:24]


def _slice_around_match(text: str, query_norm: str, tokens: list[str], max_chars: int = 720) -> str:
    if len(text) <= max_chars:
        return text
    # Find best center in original text via case-insensitive token search
    low = text.lower()
    pos = -1
    for probe in [query_norm, *tokens]:
        if not probe:
            continue
        p = low.find(probe)
        if p >= 0:
            pos = p
            break
    if pos < 0:
        return text[:max_chars].rstrip() + "…"
    half = max_chars // 2
    start = max(0, pos - half)
    end = min(len(text), start + max_chars)
    start = max(0, end - max_chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end]}{suffix}"


def _format_block_line(blk: dict[str, Any], *, max_chars: int = 900) -> str:
    idx = int(blk.get("block_index") or 0)
    loc = str(blk.get("location") or "").strip()
    page = blk.get("pdf_page")
    sec = str(blk.get("section_title") or "").strip()
    txt = str(blk.get("text") or "").strip()
    if len(txt) > max_chars:
        txt = txt[:max_chars].rstrip() + "…"
    page_tag = f"物理第{page}页 | " if page is not None and f"第{page}页" not in loc else ""
    return f"[block={idx}] {page_tag}{loc} ({sec})\n{txt}"


def build_v2_native_tools(
    *,
    data_dir: Path,
    session_dir: Path,
    allowed_scopes: list[dict[str, str]],
    corpus_dir: Path | None = None,
    web_search_enabled: bool = False,
    bridge: Any | None = None,
    is_offline: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Callable[[dict[str, Any], int], str]]]:
    """Build `(extra_tools, tool_handlers)` for `v2` strictly bound to `allowed_scopes`."""
    allowed_dids = [
        str(sc.get("domain_id") or "").strip()
        for sc in (allowed_scopes or [])
        if str(sc.get("domain_id") or "").strip()
    ]
    allowed_did_set = set(allowed_dids)
    persisted_scopes = [
        {
            "domain_id": str(sc.get("domain_id") or "").strip(),
            "version": str(sc.get("version") or "").strip(),
            **(
                {"module_id": str(sc["module_id"]).strip()}
                if sc.get("module_id")
                else {}
            ),
        }
        for sc in (allowed_scopes or [])
        if str(sc.get("domain_id") or "").strip()
    ]

    def _resolve_target_domains(req_did: str | None) -> tuple[list[str], str | None]:
        clean = (req_did or "").strip()
        if not clean:
            return list(dict.fromkeys(allowed_dids)), None
        if clean not in allowed_did_set:
            return [], (
                f"ACCESS_DENIED: 领域 `{clean}` 不在当前锁定范围 "
                f"({', '.join(sorted(allowed_did_set))}) 内，严禁跨领域读取。"
            )
        return [clean], None

    def _handle_library_read(args: dict[str, Any], _call_idx: int) -> str:
        action = str(args.get("action") or "").strip().lower()
        if action == "catalog":
            cat_path = session_dir / "CATALOG.md"
            if not cat_path.is_file():
                return "CATALOG.md 不存在。"
            txt = cat_path.read_text(encoding="utf-8", errors="replace")
            if len(txt) > 18000:
                return txt[:18000] + "\n...[CATALOG.md 已截断，请用 search/read 查询具体文献]..."
            return txt

        target_dids, deny_msg = _resolve_target_domains(args.get("domain_id"))
        if deny_msg:
            return deny_msg
        if not target_dids:
            return "ACCESS_DENIED: 未锁定任何领域知识库。"

        if action == "search":
            query = str(args.get("query") or "").strip()
            if not query:
                return "ERROR: action='search' 需要提供非空 `query`。"
            sid_filter = str(args.get("source_id") or "").strip()
            limit = max(1, min(int(args.get("limit") or 8), 16))
            q_norm = normalize_sci_text(query)
            tokens = _tokenize_query(query)
            if not tokens and not q_norm:
                return "ERROR: 检索词无效，请提供具体材料/工艺/数值关键词。"

            scored: list[tuple[float, dict[str, Any]]] = []
            included_count = 0
            excluded_hit = False
            for did in target_dids:
                mf = read_domain_literature_manifest(data_dir, did)
                if mf is None:
                    continue
                for ent in mf.entries:
                    if ent.inclusion_status != "included":
                        if sid_filter and ent.source_id == sid_filter:
                            excluded_hit = True
                        continue
                    included_count += 1
                    if sid_filter and ent.source_id != sid_filter:
                        continue
                    _pdoc, pblocks = _get_cached_parsed_doc_and_blocks(data_dir, did, ent)
                    if not pblocks:
                        continue
                    title_norm = normalize_sci_text(ent.title or ent.source_id)
                    paper_hits: list[tuple[float, dict[str, Any]]] = []
                    for blk in pblocks:
                        raw_txt = str(blk.get("text") or "")
                        if not raw_txt.strip():
                            continue
                        norm_txt = normalize_sci_text(raw_txt)
                        score = 0.0
                        matched_toks = 0
                        if q_norm and len(q_norm) >= 2 and q_norm in norm_txt:
                            score += 14.0
                        for tok in tokens:
                            if tok in norm_txt:
                                matched_toks += 1
                                # Boost numeric/alloy/scientific specificity
                                if any(ch.isdigit() for ch in tok):
                                    score += 4.5
                                elif len(tok) >= 4:
                                    score += 3.0
                                else:
                                    score += 1.6
                        if score <= 0.0:
                            continue
                        if tokens:
                            score += 5.0 * (matched_toks / len(tokens))
                        if q_norm and q_norm in title_norm:
                            score += 2.0
                        paper_hits.append(
                            (
                                score,
                                {
                                    "domain_id": did,
                                    "source_id": ent.source_id,
                                    "title": ent.title or ent.source_id,
                                    "block": blk,
                                },
                            )
                        )
                    paper_hits.sort(key=lambda x: x[0], reverse=True)
                    scored.extend(paper_hits[:3])

            # Also search user-uploaded attachments synced into `session_dir/uploads/`
            for up_meta, _up_doc, up_blocks in load_session_uploaded_docs(session_dir):
                up_sid = str(up_meta.get("source_id") or up_meta.get("attachment_id") or "")
                if not up_sid or not up_blocks:
                    continue
                if sid_filter and up_sid != sid_filter:
                    continue
                included_count += 1
                up_title = str(up_meta.get("filename") or up_sid)
                up_title_norm = normalize_sci_text(up_title)
                up_hits: list[tuple[float, dict[str, Any]]] = []
                for blk in up_blocks:
                    raw_txt = str(blk.get("text") or "")
                    if not raw_txt.strip():
                        continue
                    norm_txt = normalize_sci_text(raw_txt)
                    score = 0.0
                    matched_toks = 0
                    if q_norm and len(q_norm) >= 2 and q_norm in norm_txt:
                        score += 16.0
                    for tok in tokens:
                        if tok in norm_txt:
                            matched_toks += 1
                            score += 4.5 if any(ch.isdigit() for ch in tok) else (3.0 if len(tok) >= 4 else 1.8)
                    if score <= 0.0:
                        continue
                    if tokens:
                        score += 5.0 * (matched_toks / len(tokens))
                    if q_norm and q_norm in up_title_norm:
                        score += 2.0
                    up_hits.append(
                        (
                            score,
                            {
                                "domain_id": target_dids[0] if target_dids else "uploaded",
                                "source_id": up_sid,
                                "title": f"[用户上传] {up_title}",
                                "block": blk,
                            },
                        )
                    )
                up_hits.sort(key=lambda x: x[0], reverse=True)
                scored.extend(up_hits[:4])

            if excluded_hit and not scored:
                return f"ACCESS_DENIED: `{sid_filter}` 属于未入库待审文献，当前会话禁止读取。"
            if not scored:
                return (
                    f"0 命中：在已锁定领域（{', '.join(target_dids)}）全部 {included_count} 篇 "
                    f"included 入库馆藏中未检索到与 `{query}` 匹配的内容。"
                )

            scored.sort(key=lambda x: x[0], reverse=True)
            top = scored[:limit]
            out_lines = [
                f"检索 `{query}` 命中 {len(scored)} 个段落（展示前 {len(top)} 条，共扫描 {included_count} 篇 included 文献）："
            ]
            for rank, (sc_val, item) in enumerate(top, 1):
                blk = item["block"]
                snippet = _slice_around_match(str(blk.get("text") or ""), q_norm, tokens)
                page = blk.get("pdf_page")
                loc = str(blk.get("location") or "")
                page_hint = f"物理第{page}页 | " if page is not None and f"第{page}页" not in loc else ""
                out_lines.append(
                    f"\n[{rank}] domain={item['domain_id']} | source_id={item['source_id']} | "
                    f"block={blk.get('block_index')} | {page_hint}{loc} | score={sc_val:.1f}\n"
                    f"标题：{item['title']}\n"
                    f"原文：{snippet}"
                )
            return "\n".join(out_lines)

        if action == "read":
            sid = str(args.get("source_id") or "").strip()
            if not sid:
                return "ERROR: action='read' 需要提供 `source_id`。"
            limit = max(1, min(int(args.get("limit") or 12), 24))
            found_pair = None
            excluded_seen = False
            for did in target_dids:
                mf = read_domain_literature_manifest(data_dir, did)
                if mf is None:
                    continue
                for ent in mf.entries:
                    if ent.source_id != sid:
                        continue
                    if ent.inclusion_status != "included":
                        excluded_seen = True
                        continue
                    found_pair = (did, ent)
                    break
                if found_pair is not None:
                    break
            if found_pair is None:
                # Check user-uploaded session attachments (`UPL_*` or matching filename)
                for up_meta, up_doc, up_blocks in load_session_uploaded_docs(session_dir):
                    up_sid = str(up_meta.get("source_id") or up_meta.get("attachment_id") or "")
                    up_fname = str(up_meta.get("filename") or "")
                    if sid != up_sid and sid.lower() != up_fname.lower():
                        continue
                    if not up_blocks:
                        return f"EMPTY: 上传文件 `{up_fname or up_sid}` 尚无已解析段落。"
                    start_arg = args.get("start_block")
                    if start_arg is not None:
                        sb = max(0, min(int(start_arg), max(0, len(up_blocks) - 1)))
                        selected = up_blocks[sb : sb + limit]
                        return (
                            f"上传文件 `{up_sid}`（{up_fname}，共 {len(up_blocks)} 段）block {sb}..{sb + len(selected) - 1}：\n\n"
                            + "\n\n".join(_format_block_line(b) for b in selected)
                        )
                    head_blocks = up_blocks[: min(10, limit)]
                    return (
                        f"上传文件 `{up_sid}` | 文件名：{up_fname} | 总段落数={len(up_blocks)}\n\n"
                        + "\n\n".join(_format_block_line(b, max_chars=700) for b in head_blocks)
                    )
                if excluded_seen:
                    return f"ACCESS_DENIED: `{sid}` 属于未入库待审文献（excluded），禁止读取。"
                return f"NOT_FOUND: 在已锁定领域（{', '.join(target_dids)}）的 included 馆藏中未找到 `{sid}`。"

            did, ent = found_pair
            pdoc, pblocks = _get_cached_parsed_doc_and_blocks(data_dir, did, ent)
            if not pblocks:
                return f"EMPTY: `{sid}` 尚无已解析段落内容。"

            page_arg = args.get("page")
            start_arg = args.get("start_block")
            if page_arg is not None:
                target_page = int(page_arg)
                matched = [b for b in pblocks if b.get("pdf_page") == target_page]
                if not matched:
                    avail = sorted({int(b["pdf_page"]) for b in pblocks if b.get("pdf_page") is not None})
                    return (
                        f"NOT_FOUND: `{sid}` 未找到物理第 {target_page} 页。"
                        f"可用页码范围：{avail[0]}–{avail[-1]}" if avail else f"`{sid}` 无物理页码标记，请用 start_block 读取。"
                    )
                selected = matched[:limit]
                header = f"文献 `{sid}`（{ent.title or sid}）物理第 {target_page} 页（共 {len(matched)} 段，展示 {len(selected)} 段）："
                return header + "\n\n" + "\n\n".join(_format_block_line(b) for b in selected)

            if start_arg is not None:
                sb = max(0, min(int(start_arg), max(0, len(pblocks) - 1)))
                selected = pblocks[sb : sb + limit]
                header = f"文献 `{sid}`（共 {len(pblocks)} 段）block {sb}..{sb + len(selected) - 1}："
                return header + "\n\n" + "\n\n".join(_format_block_line(b) for b in selected)

            # Default overview: compact TOC + first 6 blocks
            toc = _build_structured_blocks_and_toc(pdoc)[1] if pdoc is not None else []
            toc_lines = [
                f"- {sec['section_title']} (blocks {sec['start_block']}..{sec['end_block']}, {sec['para_range']})"
                for sec in toc[:35]
            ]
            head_blocks = pblocks[: min(6, limit)]
            return (
                f"文献 `{sid}` | domain={did} | 总段落数={len(pblocks)}\n"
                f"标题：{ent.title or sid}\n"
                f"目录概览（前 {len(toc_lines)} 节）：\n"
                + ("\n".join(toc_lines) if toc_lines else "- (无分节)")
                + "\n\n正文前段：\n\n"
                + "\n\n".join(_format_block_line(b, max_chars=600) for b in head_blocks)
            )

        return f"ERROR: 不支持的 action `{action}`（仅支持 catalog / search / read）。"

    def _handle_submit_citations(args: dict[str, Any], _call_idx: int) -> str:
        raw_list = args.get("citations")
        if not isinstance(raw_list, list):
            return "ERROR: `citations` 必须是 JSON 数组（无引用请传 []）。"
        clean_items: list[dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            if not entry.get("domain_id") and len(allowed_dids) == 1 and entry.get("source_type", "library") == "library":
                entry["domain_id"] = allowed_dids[0]
            clean_items.append(entry)

        def _ref_key(it: dict[str, Any]) -> tuple[int, str]:
            try:
                return (int(it.get("ref") or 0), "")
            except (TypeError, ValueError):
                return (999999, str(it.get("ref") or ""))

        dedup: dict[str, dict[str, Any]] = {}
        for it in clean_items:
            dedup[str(it.get("ref"))] = it
        ordered = sorted(dedup.values(), key=_ref_key)

        cpath = session_dir / "citations.json"
        tmp = session_dir / ".citations.json.tmp"
        tmp.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, cpath)

        if not ordered:
            return "OK: citations.json 已清空 ([])，当前共 0 条引用。"

        dummy_answer = " ".join(
            f"[{int(it['ref'])}]" for it in ordered if str(it.get("ref", "")).isdigit()
        )
        rec_urls = dict(bridge.recorded_urls) if bridge is not None else {}
        verified = verify_turn_citations_json(
            data_dir=data_dir,
            session_dir=session_dir,
            answer_text=dummy_answer,
            scopes=persisted_scopes,
            corpus_dir=corpus_dir,
            web_search_enabled=web_search_enabled,
            recorded_web_urls=rec_urls,
            offline_stub=is_offline,
        )
        by_ref = {
            int(c["ref"]): c for c in verified if isinstance(c, dict) and c.get("ref") is not None
        }
        lines = [f"已原子写入 {len(ordered)} 条引用，实时逐字核验结果："]
        lib_cnt = 0
        verb_cnt = 0
        for it in ordered:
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
                lines.append(
                    f"- [{ref_i}] REJECTED ({sid}): 未通过锁定馆藏/联网核验（请勿引用未收录或越权文献）。"
                )
                continue
            qkind = str(rec.get("quote_kind") or "")
            loc = str(rec.get("location") or it.get("location") or "")
            if stype == "web":
                lines.append(f"- [{ref_i}] VERIFIED (web) | {sid}")
            elif qkind == "verbatim_quote":
                verb_cnt += 1
                lines.append(f"- [{ref_i}] VERIFIED (verbatim_quote) | {sid} | {loc}")
            else:
                lines.append(
                    f"- [{ref_i}] WARN (downgraded={qkind or 'source_summary'}) | {sid} | {loc} "
                    "-> quote 未逐字命中原文！请直接复制 library_read 返回的连续原文短句后重新调用 submit_citations。"
                )
        if lib_cnt > 0:
            lines.append(f"汇总：馆藏引用 {lib_cnt} 条，逐字命中 {verb_cnt}/{lib_cnt} 条。")
        return "\n".join(lines)

    return (
        [LIBRARY_READ_SPEC, SUBMIT_CITATIONS_SPEC],
        {
            "library_read": _handle_library_read,
            "submit_citations": _handle_submit_citations,
        },
    )


__all__ = [
    "LIBRARY_READ_SPEC",
    "SUBMIT_CITATIONS_SPEC",
    "build_v2_native_tools",
    "normalize_sci_text",
]
