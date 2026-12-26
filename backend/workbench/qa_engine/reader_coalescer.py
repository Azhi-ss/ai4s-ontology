"""Display-layer coalescing for parsed PDF/XML literature blocks (SA-14).

Preserves underlying `block_index` and `¶N` anchor integrity while regrouping:
1. Single page/section divider per physical page (eliminating repeated `第 N 页` headers).
2. Fragmented PDF table cells and Markdown pipe tables into compact structured cards.
3. Mid-sentence PDF line breaks and cross-block continuations into readable prose.
"""

from __future__ import annotations

import re
from typing import Any

_TABLE_CAPTION_RE = re.compile(
    r"^(?:表\s*\d+(?:[.\-－—]\d+)*|Table\s+\d+(?:[.\-]\d+)*)\b",
    re.IGNORECASE,
)
_FIGURE_CAPTION_RE = re.compile(
    r"^(?:图\s*\d+(?:[.\-－—]\d+)*|Fig(?:ure)?\.?\s*\d+(?:[.\-]\d+)*)\b",
    re.IGNORECASE,
)
_HEADING_START_RE = re.compile(
    r"^(?:\d{1,2}(?:\.\d{1,2}){1,3}\s*[\u4e00-\u9fffA-Za-z]|第[一二三四五六七八九十\d]+[章节篇条]\s*\S|[（(]\d+[）)]\s*\S|[①②③④⑤⑥⑦⑧⑨⑩]\s*\S)",
)
_SENTENCE_END_RE = re.compile(r"[。！？；.!?:：”’」》）)\]]\s*$")
_PURE_NUMBER_RE = re.compile(r"^\s*[-—–]?\s*\d{1,4}\s*[-—–]?\s*$")
_PURE_PAGE_SEC_RE = re.compile(r"^(?:物理\s*第?\s*\d+\s*页|第\s*\d+\s*页|Page\s*\d+)$", re.IGNORECASE)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
_TRAILING_TABLE_CAP_RE = re.compile(r"\n((?:表\s*\d+(?:[.\-－—]\d+)*|Table\s+\d+(?:[.\-]\d+)*)[^\n]{0,40})\s*$", re.IGNORECASE)


def unwrap_pdf_soft_line_breaks(text: str) -> str:
    """Join PDF column-wrap newlines while keeping true paragraph/list/heading breaks."""
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw or "\n" not in raw:
        return raw
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    if len(lines) <= 1:
        return lines[0] if lines else ""

    out_parts: list[str] = [lines[0]]
    for nxt in lines[1:]:
        prev = out_parts[-1]
        starts_new_para = bool(
            _HEADING_START_RE.match(nxt)
            or _TABLE_CAPTION_RE.match(nxt)
            or _FIGURE_CAPTION_RE.match(nxt)
            or nxt.startswith(("•", "·", "- ", "* "))
        )
        prev_is_heading = len(prev) <= 36 and bool(_HEADING_START_RE.match(prev))
        prev_ended_sentence = bool(re.search(r"[。！？；.!?]\s*$", prev))
        if starts_new_para or prev_is_heading or (prev_ended_sentence and len(prev) >= 34):
            out_parts.append("\n" + nxt)
        else:
            prev_last = prev[-1]
            nxt_first = nxt[0]
            if _CJK_CHAR_RE.match(prev_last) or _CJK_CHAR_RE.match(nxt_first):
                out_parts.append(nxt)
            elif prev_last.endswith("-"):
                out_parts[-1] = prev[:-1]
                out_parts.append(nxt)
            else:
                out_parts.append(" " + nxt)
    return "".join(out_parts)


def _is_markdown_pipe_table(text: str) -> bool:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    pipe_lines = [ln for ln in lines if ln.count("|") >= 2]
    return len(pipe_lines) >= 2


def _parse_markdown_pipe_table(text: str) -> dict[str, Any] | None:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    rows: list[list[str]] = []
    for ln in lines:
        if ln.count("|") < 2:
            continue
        inner = ln.strip("|")
        cells = [c.strip() for c in inner.split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells if c):
            continue
        if any(cells):
            rows.append(cells)
    if len(rows) < 2:
        return None
    col_count = max(len(r) for r in rows)
    norm_rows = [r + [""] * (col_count - len(r)) for r in rows]
    return {"headers": norm_rows[0], "rows": norm_rows[1:]}


def _collect_repeated_running_headers(blocks: list[dict[str, Any]]) -> set[str]:
    """Detect running page headers repeated at top of >= 2 distinct physical pages."""
    pages_by_text: dict[str, set[int]] = {}
    for b in blocks:
        page = b.get("pdf_page")
        if page is None:
            continue
        pno = b.get("para_no")
        if pno is not None and pno > 2:
            continue
        clean = " ".join(str(b.get("text") or "").split())
        if not clean or len(clean) > 64 or "。" in clean:
            continue
        pages_by_text.setdefault(clean, set()).add(int(page))
    return {txt for txt, pgs in pages_by_text.items() if len(pgs) >= 2}


def _is_running_header_or_footer(
    text: str,
    doc_title: str,
    is_target: bool,
    repeated_headers: set[str] | None = None,
) -> bool:
    if is_target:
        return False
    clean = " ".join((text or "").split())
    if not clean:
        return True
    if _PURE_NUMBER_RE.match(clean):
        return True
    if repeated_headers and clean in repeated_headers:
        return True
    norm_t = re.sub(r"[\s《》\-—·]+", "", doc_title or "")
    norm_c = re.sub(r"[\s《》\-—·]+", "", clean)
    if len(norm_t) >= 8 and len(norm_c) >= 8:
        if norm_c == norm_t or (len(norm_c) <= len(norm_t) + 14 and norm_t[:10] in norm_c and "。" not in clean):
            return True
    return False


def _is_table_caption(text: str) -> bool:
    clean = " ".join((text or "").split())
    return bool(clean and len(clean) <= 64 and _TABLE_CAPTION_RE.match(clean))


def _is_short_table_subtitle(text: str) -> bool:
    clean = " ".join((text or "").split())
    if not clean or len(clean) > 40:
        return False
    if re.search(r"[。！？.!?]", clean):
        return False
    return not _HEADING_START_RE.match(clean)


def _is_fragment_cell_block(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or len(raw) > 120:
        return False
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return False
    first = lines[0]
    if _HEADING_START_RE.match(first) or _FIGURE_CAPTION_RE.match(first):
        return False
    if re.search(r"[。！？!?]", raw):
        return False
    if len(lines) >= 2:
        avg_len = sum(len(ln) for ln in lines) / len(lines)
        return avg_len <= 18.0 and max(len(ln) for ln in lines) <= 34
    return len(first) <= 34


def _format_para_range(blocks: list[dict[str, Any]]) -> str:
    if not blocks:
        return ""
    first_lbl = str(blocks[0].get("para_label") or "").strip()
    last_lbl = str(blocks[-1].get("para_label") or "").strip()
    if len(blocks) == 1 or first_lbl == last_lbl:
        return first_lbl
    p_first = blocks[0].get("para_no")
    p_last = blocks[-1].get("para_no")
    if isinstance(p_first, int) and isinstance(p_last, int):
        return f"¶{p_first}–{p_last}"
    return f"{first_lbl}–{last_lbl}"


def _build_structured_table_or_grid(cell_blocks: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert fragmented PDF table blocks into either a structured row table or compact cell tiles."""
    parsed_cells: list[dict[str, Any]] = []
    for b in cell_blocks:
        raw_lines = [ln.strip() for ln in str(b.get("text") or "").splitlines() if ln.strip()]
        # Strip trailing lone page number accidentally glued onto last line of a table row
        if len(raw_lines) >= 3 and _PURE_NUMBER_RE.match(raw_lines[-1]):
            prev_line = raw_lines[-2]
            if re.search(r"\d+\.\d+", prev_line) or len(raw_lines[-1]) <= 3:
                raw_lines = raw_lines[:-1]
        parsed_cells.append(
            {
                "block_index": b["block_index"],
                "para_label": str(b.get("para_label") or ""),
                "lines": raw_lines,
                "text": " ".join(raw_lines),
                "is_target": bool(b.get("is_target")),
                "highlight_quote": b.get("highlight_quote"),
            }
        )

    # Detect row-wise uniform blocks (e.g. 碳酸锂 / Li2CO3 / 73.89 across consecutive blocks)
    line_counts = [len(c["lines"]) for c in parsed_cells if len(c["lines"]) >= 2]
    if len(line_counts) >= 3:
        from collections import Counter

        mode_cols, mode_freq = Counter(line_counts).most_common(1)[0]
        if 2 <= mode_cols <= 6 and mode_freq >= 3:
            # Check if column-major (first line of every cell is a header word like 名称/单位/消耗量)
            first_lines = [c["lines"][0] for c in parsed_cells if len(c["lines"]) == mode_cols]
            looks_column_major = (
                mode_cols >= 3
                and all(len(fl) <= 6 and not any(ch.isdigit() for ch in fl) for fl in first_lines)
                and any(fl in {"名称", "单位", "消耗量", "来源", "用途", "储存方式", "项目", "指标"} for fl in first_lines)
            )
            if looks_column_major:
                col_cells = [c for c in parsed_cells if len(c["lines"]) == mode_cols]
                headers = [c["lines"][0] for c in col_cells]
                rows = [
                    [c["lines"][r_i] for c in col_cells]
                    for r_i in range(1, mode_cols)
                ]
                extra = [c for c in parsed_cells if len(c["lines"]) != mode_cols]
                return {
                    "layout": "table",
                    "headers": headers,
                    "rows": rows,
                    "column_blocks": col_cells,
                    "cells": parsed_cells,
                    "extra_cells": extra,
                }

            row_cells = [c for c in parsed_cells if len(c["lines"]) == mode_cols]
            extra_cells = [c for c in parsed_cells if len(c["lines"]) != mode_cols]
            return {
                "layout": "rows",
                "col_count": mode_cols,
                "row_blocks": row_cells,
                "cells": parsed_cells,
                "extra_cells": extra_cells,
            }

    return {"layout": "grid", "cells": parsed_cells}


def _can_merge_prose(prev_blk: dict[str, Any], next_blk: dict[str, Any]) -> bool:
    if prev_blk.get("section_title") != next_blk.get("section_title"):
        return False
    if prev_blk.get("pdf_page") != next_blk.get("pdf_page"):
        return False
    prev_txt = str(prev_blk.get("text") or "").strip()
    next_txt = str(next_blk.get("text") or "").strip()
    if not prev_txt or not next_txt:
        return False
    if _SENTENCE_END_RE.search(prev_txt):
        return False
    if len(prev_txt) <= 36 and (_HEADING_START_RE.match(prev_txt) or _TABLE_CAPTION_RE.match(prev_txt) or _FIGURE_CAPTION_RE.match(prev_txt)):
        return False
    if _HEADING_START_RE.match(next_txt) or _TABLE_CAPTION_RE.match(next_txt) or _FIGURE_CAPTION_RE.match(next_txt):
        return False
    if _PURE_NUMBER_RE.match(next_txt):
        return False
    return True


def coalesce_reader_blocks(
    blocks: list[dict[str, Any]],
    *,
    target_block_index: int | None = None,
    doc_title: str = "",
) -> list[dict[str, Any]]:
    """Coalesce raw reader `blocks` into clean display groups while keeping every `block_index` anchor."""
    if not blocks:
        return []

    prepared: list[dict[str, Any]] = []
    for raw in blocks:
        b = dict(raw)
        b_idx = int(b.get("block_index", 0))
        b["is_target"] = bool(b.get("is_target")) or (
            target_block_index is not None and b_idx == target_block_index
        )
        prepared.append(b)

    repeated_headers = _collect_repeated_running_headers(prepared)
    groups: list[dict[str, Any]] = []
    n = len(prepared)
    i = 0
    last_divider_key: tuple[str, int | None] | None = None
    pending_table_caption: str | None = None

    def _maybe_emit_divider(blk: dict[str, Any]) -> None:
        nonlocal last_divider_key
        sec = str(blk.get("section_title") or "正文").strip()
        page = blk.get("pdf_page")
        key = (sec, page)
        if key == last_divider_key:
            return
        last_divider_key = key
        is_pure_page = bool(_PURE_PAGE_SEC_RE.match(sec))
        label = f"物理第 {page} 页" if (is_pure_page and page is not None) else sec
        page_badge = None if is_pure_page else (f"第 {page} 页" if page is not None else None)
        groups.append(
            {
                "kind": "page_divider",
                "id": f"div-{blk['block_index']}",
                "label": label,
                "page_badge": page_badge,
                "pdf_page": page,
            }
        )

    while i < n:
        blk = prepared[i]
        _maybe_emit_divider(blk)
        sec = blk.get("section_title")
        page = blk.get("pdf_page")
        txt = str(blk.get("text") or "").strip()

        # 1. Running page header / bare page number footer
        if _is_running_header_or_footer(txt, doc_title, blk["is_target"], repeated_headers):
            groups.append(
                {
                    "kind": "running_note",
                    "id": f"note-{blk['block_index']}",
                    "text": txt,
                    "block_indices": [blk["block_index"]],
                    "para_range": str(blk.get("para_label") or ""),
                    "pdf_page": page,
                    "is_target": False,
                }
            )
            i += 1
            continue

        # 2. Markdown pipe table inside single block
        if _is_markdown_pipe_table(txt):
            parsed_md = _parse_markdown_pipe_table(txt)
            if parsed_md is not None:
                groups.append(
                    {
                        "kind": "markdown_table",
                        "id": f"mdtbl-{blk['block_index']}",
                        "caption": pending_table_caption or "",
                        "headers": parsed_md["headers"],
                        "rows": parsed_md["rows"],
                        "block_indices": [blk["block_index"]],
                        "para_range": str(blk.get("para_label") or ""),
                        "pdf_page": page,
                        "is_target": blk["is_target"],
                        "highlight_quote": blk.get("highlight_quote"),
                    }
                )
                pending_table_caption = None
                i += 1
                continue

        # 3. Table caption + fragmented table cells, OR run of >= 3 fragmented cell blocks on same page
        starts_table_cap = _is_table_caption(txt) or (pending_table_caption is not None and _is_short_table_subtitle(txt))
        if starts_table_cap or _is_fragment_cell_block(txt):
            j = i
            caption_parts: list[str] = []
            if pending_table_caption:
                caption_parts.append(pending_table_caption)
            cell_blocks: list[dict[str, Any]] = []
            all_blocks: list[dict[str, Any]] = []

            while j < n and prepared[j].get("section_title") == sec and prepared[j].get("pdf_page") == page:
                cand = prepared[j]
                ctxt = str(cand.get("text") or "").strip()
                if _is_running_header_or_footer(ctxt, doc_title, cand["is_target"], repeated_headers):
                    break
                if _is_table_caption(ctxt):
                    if cell_blocks and len(cell_blocks) >= 2:
                        break
                    caption_parts.append(" ".join(ctxt.split()))
                    all_blocks.append(cand)
                    j += 1
                    continue
                if caption_parts and not cell_blocks and _is_short_table_subtitle(ctxt) and "\n" not in ctxt:
                    caption_parts.append(" ".join(ctxt.split()))
                    all_blocks.append(cand)
                    j += 1
                    continue
                if _is_fragment_cell_block(ctxt):
                    cell_blocks.append(cand)
                    all_blocks.append(cand)
                    j += 1
                    continue
                break

            has_table_cluster = (bool(caption_parts) and len(cell_blocks) >= 2) or (len(cell_blocks) >= 3)
            if has_table_cluster:
                structured = _build_structured_table_or_grid(cell_blocks)
                caption_str = " · ".join(dict.fromkeys(p for p in caption_parts if p))
                groups.append(
                    {
                        "kind": "table_card",
                        "id": f"tbl-{all_blocks[0]['block_index']}",
                        "caption": caption_str or "表格与数据片段",
                        "block_indices": [b["block_index"] for b in all_blocks],
                        "para_range": _format_para_range(all_blocks),
                        "pdf_page": page,
                        "is_target": any(b["is_target"] for b in all_blocks),
                        "target_block_index": next((b["block_index"] for b in all_blocks if b["is_target"]), None),
                        **structured,
                    }
                )
                pending_table_caption = None
                i = j
                continue

        # 4. Normal prose (check if trailing line is a table caption like `...见表3.4-6。\n表 3.4-6`)
        pending_table_caption = None
        prose_blocks = [blk]
        trailing_cap_m = _TRAILING_TABLE_CAP_RE.search(txt)
        first_prose_override: str | None = None
        if trailing_cap_m and i + 1 < n and prepared[i + 1].get("pdf_page") == page:
            first_prose_override = txt[: trailing_cap_m.start()].strip()
            pending_table_caption = " ".join(trailing_cap_m.group(1).split())
            i += 1
        else:
            j = i + 1
            while j < n and _can_merge_prose(prose_blocks[-1], prepared[j]):
                # Stop before a table fragment cluster
                if _is_fragment_cell_block(str(prepared[j].get("text") or "")) and j + 2 < n and _is_fragment_cell_block(str(prepared[j + 1].get("text") or "")):
                    break
                prose_blocks.append(prepared[j])
                j += 1
            i = j

        segments: list[dict[str, Any]] = []
        for s_idx, sb in enumerate(prose_blocks):
            seg_raw = first_prose_override if (s_idx == 0 and first_prose_override is not None) else str(sb.get("text") or "")
            segments.append(
                {
                    "block_index": sb["block_index"],
                    "para_label": str(sb.get("para_label") or ""),
                    "text": unwrap_pdf_soft_line_breaks(seg_raw),
                    "is_target": bool(sb["is_target"]),
                    "highlight_quote": sb.get("highlight_quote"),
                }
            )

        groups.append(
            {
                "kind": "prose",
                "id": f"prose-{prose_blocks[0]['block_index']}",
                "block_indices": [b["block_index"] for b in prose_blocks],
                "para_range": _format_para_range(prose_blocks),
                "pdf_page": page,
                "is_target": any(b["is_target"] for b in prose_blocks),
                "target_block_index": next((b["block_index"] for b in prose_blocks if b["is_target"]), None),
                "segments": segments,
            }
        )

    return groups


__all__ = ["coalesce_reader_blocks", "unwrap_pdf_soft_line_breaks"]
