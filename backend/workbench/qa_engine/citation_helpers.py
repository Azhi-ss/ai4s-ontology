"""Helpers for citation claim extraction and full-sentence quote boundary expansion (SA-15)."""

from __future__ import annotations

import json
import re
from typing import Any

from workbench.qa_engine.reader_coalescer import unwrap_pdf_soft_line_breaks

_FENCED_RE = re.compile(r"```([A-Za-z0-9_-]*)\s*\n(.*?)```", re.DOTALL)
_SENTENCE_END_CHARS = set("。！？；.!?\n")
_CLAUSE_SEP_CHARS = set("，,、；;：:")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _find_span_whitespace_tolerant(haystack: str, needle: str) -> tuple[int, int] | None:
    """Locate `needle` inside `haystack`, tolerating PDF line-wrap whitespace differences."""
    if not haystack or not needle:
        return None
    low_h = haystack.lower()
    low_n = needle.lower()
    idx = low_h.find(low_n)
    if idx >= 0:
        return idx, idx + len(needle)

    compact_n = re.sub(r"\s+", "", low_n)
    if len(compact_n) < 4:
        return None
    idx_map: list[int] = []
    chars: list[str] = []
    for i, ch in enumerate(haystack):
        if not ch.isspace():
            idx_map.append(i)
            chars.append(ch.lower())
    compact_h = "".join(chars)
    pos = compact_h.find(compact_n)
    if pos < 0:
        return None
    return idx_map[pos], idx_map[pos + len(compact_n) - 1] + 1


def _is_sentence_boundary_at(text: str, pos: int) -> bool:
    """Return True if `text[pos]` is a genuine sentence terminator (not a decimal point like 3.4)."""
    ch = text[pos]
    if ch in "。！？；!?\n":
        return True
    if ch == ".":
        # Avoid splitting decimals like 3.4 or abbreviations like Fig. 2
        prev_ch = text[pos - 1] if pos > 0 else ""
        next_ch = text[pos + 1] if pos + 1 < len(text) else ""
        if prev_ch.isdigit() and next_ch.isdigit():
            return False
        if next_ch and not next_ch.isspace() and not _CJK_RE.match(next_ch) and next_ch not in '”"\'）)]':
            return False
        return True
    return False


def expand_quote_to_sentence_bounds(
    block_text: str,
    matched_quote: str,
    *,
    max_chars: int = 260,
) -> str:
    """Expand a mid-sentence verbatim quote to the nearest sentence boundaries within `block_text`."""
    raw_quote = unwrap_pdf_soft_line_breaks(matched_quote or "").strip()
    if not raw_quote:
        return ""
    clean_block = unwrap_pdf_soft_line_breaks(block_text or "").strip()
    if not clean_block:
        return raw_quote

    span = _find_span_whitespace_tolerant(clean_block, raw_quote)
    if span is None:
        return raw_quote
    start, end = span

    # 1. Walk backward to sentence start (up to 110 chars)
    left = start
    max_back = max(0, start - 110)
    # Check if immediately preceded by a sentence boundary (skipping whitespace/quotes)
    probe = start - 1
    while probe >= 0 and clean_block[probe] in ' \t“”"\'':
        probe -= 1
    already_at_start = probe < 0 or _is_sentence_boundary_at(clean_block, probe)
    if not already_at_start:
        cur = start - 1
        found_boundary = False
        while cur >= max_back:
            if _is_sentence_boundary_at(clean_block, cur):
                left = cur + 1
                found_boundary = True
                break
            cur -= 1
        if not found_boundary and max_back == 0:
            left = 0

    while left < start and clean_block[left].isspace():
        left += 1

    # 2. Walk forward to sentence end (up to 130 chars)
    right = end
    max_fwd = min(len(clean_block), end + 130)
    tail_probe = end - 1
    while tail_probe >= start and clean_block[tail_probe] in ' \t”"\'':
        tail_probe -= 1
    already_at_end = tail_probe >= start and _is_sentence_boundary_at(clean_block, tail_probe)
    if not already_at_end:
        cur = end
        while cur < max_fwd:
            if _is_sentence_boundary_at(clean_block, cur):
                right = cur if clean_block[cur] == "\n" else cur + 1
                break
            cur += 1
        else:
            if max_fwd == len(clean_block):
                right = len(clean_block)

    expanded = clean_block[left:right].strip()
    if not expanded:
        return raw_quote
    if len(expanded) <= max_chars:
        return expanded

    # If expanded sentence exceeds max_chars, keep the matched quote centered within max_chars
    if len(raw_quote) >= max_chars:
        return raw_quote[: max_chars - 1].rstrip() + "…"
    budget = max_chars - (end - start)
    pad_l = budget // 2
    pad_r = budget - pad_l
    clip_l = max(left, start - pad_l)
    clip_r = min(right, end + pad_r)
    # Snap clip boundaries to clause punctuation when nearby
    for k in range(clip_l, min(start, clip_l + 24)):
        if clean_block[k] in _CLAUSE_SEP_CHARS or clean_block[k].isspace():
            clip_l = k + 1
            break
    for k in range(clip_r - 1, max(end, clip_r - 24), -1):
        if clean_block[k] in _CLAUSE_SEP_CHARS or _is_sentence_boundary_at(clean_block, k):
            clip_r = k + 1
            break
    snippet = clean_block[clip_l:clip_r].strip()
    prefix = "…" if clip_l > left else ""
    suffix = "…" if clip_r < right else ""
    return f"{prefix}{snippet}{suffix}"


def _clean_claim_markdown(text: str) -> str:
    s = re.sub(r"^\s*(?:>+\s*|#{1,6}\s*|[-*•]\s*|\d+[.)、]\s*)+", "", text.strip())
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\s*\[\d{1,2}\](?!\()", "", s)
    s = re.sub(r"^(?:核心论断|结论|要点)\s*[：:]\s*", "", s)
    s = " ".join(s.split()).strip("；;，, ")
    return s


def extract_claim_for_ref(answer_text: str, ref_num: int, *, max_chars: int = 120) -> str:
    """Extract the Chinese conclusion sentence in `answer_text` containing `[ref_num]`."""
    if not answer_text or ref_num < 1:
        return ""
    ref_re = re.compile(rf"(?<!\[)\[{ref_num}\](?!\()")
    prose = _FENCED_RE.sub("\n", answer_text)

    for raw_line in prose.splitlines():
        line = raw_line.strip()
        if not line or not ref_re.search(line):
            continue
        # Split line into sentences keeping punctuation
        parts = re.split(r"(?<=[。！？!?])\s*", line)
        for seg in parts:
            if ref_re.search(seg):
                cleaned = _clean_claim_markdown(seg)
                if len(cleaned) >= 4:
                    if len(cleaned) > max_chars:
                        return cleaned[: max_chars - 1].rstrip() + "…"
                    return cleaned

    # Fallback: check fenced qa-flow / qa-chart blocks referencing ref_num
    for m in _FENCED_RE.finditer(answer_text):
        lang = m.group(1).strip().lower()
        if lang not in ("qa-flow", "qa-chart"):
            continue
        try:
            obj: Any = json.loads(m.group(2))
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if lang == "qa-flow":
            for st in obj.get("steps") or []:
                if isinstance(st, dict) and ref_num in (st.get("cite_refs") or []):
                    title = str(st.get("title") or "").strip()
                    summary = str(st.get("summary") or "").strip()
                    txt = f"{title}：{summary}" if title and summary else (title or summary)
                    if txt:
                        return txt[: max_chars - 1].rstrip() + "…" if len(txt) > max_chars else txt
            for kpi in obj.get("kpis") or []:
                if isinstance(kpi, dict) and kpi.get("cite_ref") == ref_num:
                    lbl = str(kpi.get("label") or "").strip()
                    val = str(kpi.get("value") or "").strip()
                    if lbl or val:
                        return f"{lbl}：{val}".strip("：")
        elif lang == "qa-chart":
            if ref_num in (obj.get("cite_refs") or []):
                title = str(obj.get("title") or "").strip()
                if title:
                    return title[: max_chars - 1].rstrip() + "…" if len(title) > max_chars else title
    return ""


__all__ = ["expand_quote_to_sentence_bounds", "extract_claim_for_ref"]
