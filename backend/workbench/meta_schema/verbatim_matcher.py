"""Deterministic 4-step verbatim quote matcher and location back-resolver (EXTRACTION-SPEC §4.3, §5.1)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Literal
import unicodedata

from workbench.meta_schema.models import LiteratureAlignmentManifest, LiteratureManifestEntry

MatchStage = Literal["exact", "normalized", "formula_projected"]

_HYPHEN_CHARS = frozenset({"\u002d", "\u2010", "\u2011", "\u2013", "\u2212"})
_SINGLE_QUOTE_CHARS = frozenset({"\u2018", "\u2019", "\u201a", "\u201b", "`"})
_DOUBLE_QUOTE_CHARS = frozenset({"\u201c", "\u201d", "\u201e", "\u201f"})

_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]")
_PDF_LINEBREAK_HYPHEN_RE = re.compile(r"([A-Za-z])([-\u2010\u2011])\r?\n\s*([A-Za-z])")

# Conservative TeX formula format projection (adapted from steelkg/evidence_alignment.py)
_TEX_FORMAT_CMDS = frozenset(
    {"mathrm", "textrm", "textnormal", "text", "mathit", "mathbf", "operatorname"}
)
_TEX_SYMBOLS: dict[str, str] = {
    "sim": "∼",
    "le": "≤",
    "leq": "≤",
    "leqslant": "≤",
    "ge": "≥",
    "geq": "≥",
    "geqslant": "≥",
    "pm": "±",
    "times": "×",
    "cdot": "·",
    "mu": "μ",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "Delta": "Δ",
    "Omega": "Ω",
    "approx": "≈",
}
_TEX_COMMAND_RE = re.compile(r"\\+([A-Za-z]+|[%_{}$#&!,;: ])")
_TEX_DELIMITER_RE = re.compile(r"\\+([(\[])")
_TEX_CELSIUS_RE = re.compile(r"(?:\^\s*\{\s*\\+circ\s*\}|\\+circ)\s*(?:\\+mathrm\{C\}|C)")
_PDF_CELSIUS_RE = re.compile(r"[°◦∘]\s*C(?![A-Za-z0-9_])")
_PDF_CHEM_SUB_RE = re.compile(r"([A-Z][a-z]?\d+)\s+([A-Z][a-z]?\d*)(?![a-z])")
_CITATION_SUP_RE = re.compile(
    r"(?<=[\u4e00-\u9fff])\s*"
    r"\$\s*\^\{\[\d{1,4}\](?:\s*\\+sim\s*\[\d{1,4}\])?\}\s*\$"
    r"(?:\s*、\s*\$\s*\^\{\[\d{1,4}\](?:\s*\\+sim\s*\[\d{1,4}\])?\}\s*\$)*"
    r"(?=\s*[，。；：])"
)
_FORMULA_HINT_RE = re.compile(
    r"[\\$°◦∘℃−∼～~≤≥±×·⋅μµαβγδΔΩ≈]|[A-Z][a-z]?\d+\s+[A-Z]"
)

_HEADING_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*$")
_PARA_MARKER_RE = re.compile(r"^\[¶(\d+)\]\s*(.*)$")
_CAPTION_MARKER_RE = re.compile(r"^\[((?:Table|Figure)\s+[^\]]+)\]\s*(.*)$", re.IGNORECASE)


class VerbatimAmbiguityError(ValueError):
    """Raised when conservative formula projection matches multiple ambiguous spans (§5.1 ④)."""


@dataclass(frozen=True)
class ParsedBlock:
    """Single paragraph, table, or figure block with canonical location metadata."""

    location: str
    section_title: str
    text: str
    doc_start: int
    doc_end: int


@dataclass(frozen=True)
class ParsedDocument:
    """Structured parsed representation of an `included` JATS XML or PDF Markdown file."""

    source_id: str
    raw_text: str
    blocks: list[ParsedBlock]


@dataclass(frozen=True)
class VerbatimMatch:
    """Exact match result with untouched source substring, canonical location, and offsets."""

    matched_quote: str
    location: str
    start: int
    end: int
    stage: MatchStage


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


def parse_structured_markdown(markdown_text: str, source_id: str = "") -> ParsedDocument:
    """Parse standardized JATS XML or PDF Markdown into addressable blocks without crossing headings."""
    blocks: list[ParsedBlock] = []
    current_section = "正文"
    lines = markdown_text.splitlines(keepends=True)

    offset = 0
    active_loc: str | None = None
    active_sec: str = current_section
    active_start: int = 0
    active_end: int = 0
    active_chunks: list[str] = []

    def _flush() -> None:
        nonlocal active_loc, active_chunks, active_start, active_end
        if active_loc and active_chunks:
            joined = "".join(active_chunks).strip()
            if joined:
                blocks.append(
                    ParsedBlock(
                        location=active_loc,
                        section_title=active_sec,
                        text=joined,
                        doc_start=active_start,
                        doc_end=active_end,
                    )
                )
        active_loc = None
        active_chunks = []

    for line in lines:
        line_start = offset
        line_end = offset + len(line)
        offset = line_end
        stripped = line.strip()

        if line.startswith("# "):
            _flush()
            continue

        h_match = _HEADING_RE.match(stripped)
        if h_match:
            _flush()
            current_section = h_match.group(2).strip()
            continue

        if not stripped:
            _flush()
            continue

        cap_match = _CAPTION_MARKER_RE.match(stripped)
        if cap_match:
            _flush()
            cap_label = cap_match.group(1).strip()
            body = cap_match.group(2)
            body_idx = line.find(body) if body else line.find("]") + 1
            active_loc = cap_label
            active_sec = current_section
            active_start = line_start + max(body_idx, 0)
            active_end = line_end
            active_chunks = [body]
            continue

        p_match = _PARA_MARKER_RE.match(stripped)
        if p_match:
            _flush()
            p_num = p_match.group(1)
            body = p_match.group(2)
            marker_str = f"[¶{p_num}]"
            marker_pos = line.find(marker_str)
            content_offset = marker_pos + len(marker_str)
            while content_offset < len(line) and line[content_offset] == " ":
                content_offset += 1
            active_loc = f"{current_section} ¶{p_num}"
            active_sec = current_section
            active_start = line_start + content_offset
            active_end = line_end
            active_chunks = [line[content_offset:]]
            continue

        if active_loc is not None:
            active_chunks.append(line)
            active_end = line_end
        else:
            # Unmarked paragraph fallback
            active_loc = current_section
            active_sec = current_section
            active_start = line_start
            active_end = line_end
            active_chunks = [line]

    _flush()

    if not blocks and markdown_text.strip():
        blocks.append(
            ParsedBlock(
                location="¶1",
                section_title="",
                text=markdown_text,
                doc_start=0,
                doc_end=len(markdown_text),
            )
        )

    return ParsedDocument(source_id=source_id, raw_text=markdown_text, blocks=blocks)


def _compute_linebreak_hyphen_skips(
    text: str, mode: Literal["drop", "keep", "none"]
) -> set[int]:
    """Compute character indices to elide for PDF line-break hyphens.

    - `'drop'`: elide hyphen + newline + leading indent when followed by lowercase (`calcina-\\nted` -> `calcinated`)
    - `'keep'`: keep the hyphen and elide only newline + leading indent (`solid-\\nstate` -> `solid-state`)
    - `'none'`: elide nothing
    """
    skip_indices: set[int] = set()
    if mode == "none" or "\n" not in text:
        return skip_indices
    for m in _PDF_LINEBREAK_HYPHEN_RE.finditer(text):
        if mode == "drop":
            if m.group(3).islower():
                for idx in range(m.start(2), m.start(3)):
                    skip_indices.add(idx)
        elif mode == "keep":
            for idx in range(m.end(2), m.start(3)):
                skip_indices.add(idx)
    return skip_indices


@lru_cache(maxsize=16384)
def _normalize_chars_with_offsets(
    text: str,
    *,
    elide_cjk_whitespace: bool = True,
    linebreak_hyphen_mode: Literal["drop", "keep", "none"] = "drop",
) -> tuple[str, tuple[tuple[int, int], ...]]:
    """Apply Steps ① NFKC, ② whitespace folding, and ③ hyphen/quote unification with char offsets."""
    skip_indices = _compute_linebreak_hyphen_skips(text, linebreak_hyphen_mode)

    raw_stream: list[tuple[str, int, int]] = []
    for idx, ch in enumerate(text):
        if idx in skip_indices:
            continue
        # Step ①: Unicode NFKC
        nfkc = unicodedata.normalize("NFKC", ch)
        for sub in nfkc:
            # Step ③: Hyphen & quote unification
            if sub in _HYPHEN_CHARS:
                sub = "-"
            elif sub in _SINGLE_QUOTE_CHARS:
                sub = "'"
            elif sub in _DOUBLE_QUOTE_CHARS:
                sub = '"'
            elif sub == "\u00a0" or sub.isspace():
                sub = " "
            raw_stream.append((sub, idx, idx + 1))

    # Step ②: Fold consecutive spaces; elide CJK-to-CJK hard-wrap spaces while keeping Latin/digit word space
    folded_chars: list[str] = []
    folded_offsets: list[tuple[int, int]] = []
    n = len(raw_stream)
    i = 0
    while i < n:
        ch, s_off, e_off = raw_stream[i]
        if ch == " ":
            j = i + 1
            last_end = e_off
            while j < n and raw_stream[j][0] == " ":
                last_end = raw_stream[j][2]
                j += 1
            if not folded_chars or j >= n:
                i = j
                continue
            prev_ch = folded_chars[-1]
            next_ch = raw_stream[j][0]
            if elide_cjk_whitespace and _is_cjk(prev_ch) and _is_cjk(next_ch):
                i = j
                continue
            folded_chars.append(" ")
            folded_offsets.append((s_off, last_end))
            i = j
        else:
            folded_chars.append(ch)
            folded_offsets.append((s_off, e_off))
            i += 1

    return "".join(folded_chars), tuple(folded_offsets)


@lru_cache(maxsize=8192)
def _formula_projection(
    text: str,
    linebreak_hyphen_mode: Literal["drop", "keep", "none"] = "drop",
) -> tuple[str, tuple[tuple[str, int, int], ...], bool]:
    """Step ④: Conservative TeX formula/unit format projection with untouched character spans."""
    skip_indices = _compute_linebreak_hyphen_skips(text, linebreak_hyphen_mode)

    out: list[tuple[str, int, int]] = []
    formatted = False

    def append_str(val: str, start: int, end: int) -> None:
        for ch in val:
            if ch in _HYPHEN_CHARS:
                ch = "-"
            elif ch in _SINGLE_QUOTE_CHARS:
                ch = "'"
            elif ch in _DOUBLE_QUOTE_CHARS:
                ch = '"'
            out.append((ch, start, end))

    def enclosed(start: int, end: int, outer_span: tuple[int, int], depth: int) -> None:
        nonlocal formatted
        before = len(out)
        render(start, end, depth + 1)
        formatted = True
        visible = [k for k in range(before, len(out)) if not out[k][0].isspace()]
        if visible:
            first, last = visible[0], visible[-1]
            ch_f, _a_f, b_f = out[first]
            out[first] = (ch_f, outer_span[0], b_f)
            ch_l, a_l, _b_l = out[last]
            out[last] = (ch_l, a_l, outer_span[1])

    def render(start: int, end: int, depth: int = 0) -> None:
        nonlocal formatted
        if depth > 24:
            for idx in range(start, end):
                append_str(unicodedata.normalize("NFKC", text[idx]), idx, idx + 1)
            return
        i = start
        while i < end:
            if i in skip_indices:
                formatted = True
                i += 1
                continue
            ref_m = _CITATION_SUP_RE.match(text, i, end)
            if ref_m:
                formatted = True
                i = ref_m.end()
                continue
            pdf_cel = _PDF_CELSIUS_RE.match(text, i, end)
            if pdf_cel:
                append_str("℃", i, pdf_cel.end())
                formatted = True
                i = pdf_cel.end()
                continue
            if text.startswith("℃", i):
                append_str("℃", i, i + 1)
                formatted = True
                i += 1
                continue
            if text[i] in ("◦", "∘"):
                append_str("°", i, i + 1)
                formatted = True
                i += 1
                continue
            chem_sub = _PDF_CHEM_SUB_RE.match(text, i, end)
            if chem_sub:
                append_str(chem_sub.group(1) + chem_sub.group(2), i, chem_sub.end())
                formatted = True
                i = chem_sub.end()
                continue
            if text.startswith("−", i):
                append_str("-", i, i + 1)
                formatted = True
                i += 1
                continue
            if text[i] == "$":
                delim = "$$" if text.startswith("$$", i) else "$"
                j = text.find(delim, i + len(delim), end)
                if j >= 0:
                    inner = text[i + len(delim) : j]
                    if _TEX_COMMAND_RE.search(inner) or re.fullmatch(
                        r"\s*[A-Za-z0-9.+*/^_=<>%°℃{}\-]+\s*", inner
                    ):
                        enclosed(i + len(delim), j, (i, j + len(delim)), depth)
                        i = j + len(delim)
                        continue
            cel_m = _TEX_CELSIUS_RE.match(text, i, end)
            if cel_m:
                append_str("℃", i, cel_m.end())
                formatted = True
                i = cel_m.end()
                continue
            cmd_m = _TEX_COMMAND_RE.match(text, i, end)
            if cmd_m:
                name = cmd_m.group(1)
                j = cmd_m.end()
                if name in _TEX_FORMAT_CMDS and j < end and text[j] == "{":
                    level = 1
                    k = j + 1
                    while k < end and level:
                        if text[k] == "{":
                            level += 1
                        elif text[k] == "}":
                            level -= 1
                        k += 1
                    if level == 0:
                        enclosed(j + 1, k - 1, (i, k), depth)
                        i = k
                        continue
                if name in _TEX_SYMBOLS or name in ("%", "_", "{", "}", "$", "#", "&"):
                    append_str(_TEX_SYMBOLS.get(name, name), i, j)
                    formatted = True
                    i = j
                    continue
                if name in (",", ";", ":", "!", " "):
                    append_str(" ", i, j)
                    formatted = True
                    i = j
                    continue
            delim_m = _TEX_DELIMITER_RE.match(text, i, end)
            if delim_m:
                close_ch = ")" if delim_m.group(1) == "(" else "]"
                closing = re.search(r"\\+" + re.escape(close_ch), text[delim_m.end() : end])
                if closing:
                    j = delim_m.end() + closing.start()
                    k = delim_m.end() + closing.end()
                    enclosed(delim_m.end(), j, (i, k), depth)
                    i = k
                    continue
            norm_ch = unicodedata.normalize("NFKC", text[i])
            if norm_ch == "°C":
                append_str("℃", i, i + 1)
            else:
                append_str(norm_ch, i, i + 1)
            i += 1

    render(0, len(text))

    compact: list[tuple[str, int, int]] = []
    i = 0
    while i < len(out):
        if out[i][0].isspace():
            j = i + 1
            while j < len(out) and out[j][0].isspace():
                j += 1
            if (
                compact
                and j < len(out)
                and _ASCII_WORD_RE.fullmatch(compact[-1][0])
                and _ASCII_WORD_RE.fullmatch(out[j][0])
            ):
                compact.append((" ", out[i][1], out[j - 1][2]))
            i = j
            continue
        compact.append(out[i])
        i += 1

    for idx, (ch, a, b) in enumerate(compact):
        if (
            ch in ("∼", "～", "~")
            and idx > 0
            and idx + 1 < len(compact)
            and compact[idx - 1][0] in "0123456789%℃"
            and compact[idx + 1][0] in "+-.0123456789"
        ):
            compact[idx] = ("～", a, b)
            formatted = True

    return "".join(c for c, _a, _b in compact), tuple(compact), formatted


def locate_in_text_span(text: str, quote: str) -> tuple[str, int, int, MatchStage] | None:
    """Locate `quote` in `text` using only the 4 permitted normalizations (§5.1).

    Raises `VerbatimAmbiguityError` if Step ④ formula projection hits multiple ambiguous spans.
    """
    if not isinstance(quote, str):
        return None
    stripped_quote = quote.strip()
    if len(stripped_quote) < 2:
        return None

    # Fast path: exact substring
    exact_idx = text.find(stripped_quote)
    if exact_idx >= 0:
        return stripped_quote, exact_idx, exact_idx + len(stripped_quote), "exact"

    # Steps ①–③: NFKC + whitespace folding + hyphen/quote unification
    # Try dropping line-break word-split hyphens first (`calcina-\nted`), then preserving compound hyphens (`solid-\nstate`)
    lb_modes: tuple[Literal["drop", "keep"], ...] = ("drop", "keep") if "\n" in text else ("drop",)
    for lb_mode in lb_modes:
        for elide_cjk in (False, True):
            norm_src, src_offsets = _normalize_chars_with_offsets(
                text, elide_cjk_whitespace=elide_cjk, linebreak_hyphen_mode=lb_mode
            )
            norm_q, _ = _normalize_chars_with_offsets(
                stripped_quote, elide_cjk_whitespace=elide_cjk, linebreak_hyphen_mode=lb_mode
            )
            if len(norm_q) < 2:
                continue
            pos = norm_src.find(norm_q)
            if pos >= 0:
                end_pos = pos + len(norm_q)
                orig_start = src_offsets[pos][0]
                orig_end = src_offsets[end_pos - 1][1]
                return text[orig_start:orig_end], orig_start, orig_end, "normalized"

    # Step ④: Conservative TeX formula format projection (refuse multi-match ambiguity)
    if not (_FORMULA_HINT_RE.search(stripped_quote) or _FORMULA_HINT_RE.search(text)):
        return None

    for lb_mode in lb_modes:
        proj_src, positions, src_has_fmt = _formula_projection(text, lb_mode)
        proj_q, _, q_formatted = _formula_projection(stripped_quote, lb_mode)
        if len(proj_q) < 3 or not (src_has_fmt or q_formatted):
            continue

        matches: set[tuple[int, int]] = set()
        search_from = 0
        while True:
            idx = proj_src.find(proj_q, search_from)
            if idx < 0:
                break
            j = idx + len(proj_q)
            search_from = idx + 1
            if (
                idx > 0
                and _ASCII_WORD_RE.fullmatch(proj_q[0])
                and _ASCII_WORD_RE.fullmatch(proj_src[idx - 1])
            ):
                continue
            if (
                j < len(proj_src)
                and _ASCII_WORD_RE.fullmatch(proj_q[-1])
                and _ASCII_WORD_RE.fullmatch(proj_src[j])
            ):
                continue
            s_off = positions[idx][1]
            e_off = positions[j - 1][2]
            original_slice = text[s_off:e_off]
            re_proj, _, src_formatted = _formula_projection(original_slice, lb_mode)
            if re_proj == proj_q and (src_formatted or q_formatted):
                matches.add((s_off, e_off))
                if len(matches) > 1:
                    raise VerbatimAmbiguityError(
                        "公式格式投影后在原文中命中多处歧义区间，拒绝模糊匹配（§5.1 ④）"
                    )

        if len(matches) == 1:
            s_off, e_off = next(iter(matches))
            return text[s_off:e_off], s_off, e_off, "formula_projected"

    return None


def locate_quote_in_document(
    doc: ParsedDocument,
    quote: str,
) -> VerbatimMatch | None:
    """Locate `quote` within a single addressable block of `ParsedDocument` without crossing headings or paragraphs (§5.1 ②)."""
    if not quote or not quote.strip():
        return None

    formula_matches: list[VerbatimMatch] = []

    for blk in doc.blocks:
        res = locate_in_text_span(blk.text, quote)
        if res is not None:
            matched_str, s_off, e_off, stage = res
            vm = VerbatimMatch(
                matched_quote=matched_str,
                location=blk.location,
                start=blk.doc_start + s_off,
                end=blk.doc_start + e_off,
                stage=stage,
            )
            if stage in ("exact", "normalized"):
                return vm
            formula_matches.append(vm)
            if len(formula_matches) > 1:
                raise VerbatimAmbiguityError(
                    "公式格式投影后在同篇文献多个段落命中歧义匹配，拒绝通过（§5.1 ④）"
                )

    if len(formula_matches) == 1:
        return formula_matches[0]
    return None


def is_coarse_or_empty_location(location: str) -> bool:
    """Return True if `location` is empty or lacks paragraph `¶n` / Table / Figure / Clause detail."""
    loc = (location or "").strip()
    if not loc:
        return True
    if "¶" in loc or "Table" in loc or "Figure" in loc or "Fig." in loc or "表" in loc or "图" in loc:
        return False
    return True


def normalize_doi_string(raw_doi: str | None) -> str | None:
    """Normalize a DOI to lowercase stripped of URL prefix; return None if not a valid `10.xxxx/...` DOI."""
    if not raw_doi:
        return None
    s = raw_doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if s.lower().startswith(prefix):
            s = s[len(prefix) :].strip()
    s_low = s.lower()
    if re.match(r"^10\.\d{4,9}/\S+$", s_low):
        return s_low
    return None


def resolve_source_id_deterministic(
    *,
    manifest: LiteratureAlignmentManifest | None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    slot_source_id: str | None = None,
    doi: str | None = None,
    pmcid: str | None = None,
    code_number: str | None = None,
    local_file: str | None = None,
    quote: str | None = None,
    locked_source_ids: set[str] | None = None,
) -> str | None:
    """Deterministically resolve `source_id` following EXTRACTION-SPEC §4.3 step 1."""
    if slot_source_id and slot_source_id.strip():
        return slot_source_id.strip()

    if manifest is None:
        return None

    included_entries: list[LiteratureManifestEntry] = [
        e for e in manifest.entries if e.inclusion_status == "included"
    ]
    if locked_source_ids is not None:
        included_entries = [
            e
            for e in included_entries
            if e.source_id in locked_source_ids or bool(set(e.alias_source_ids) & locked_source_ids)
        ]

    norm_doi = normalize_doi_string(doi)
    if norm_doi:
        hits = [e for e in included_entries if (e.doi or "").lower() == norm_doi]
        if len(hits) == 1:
            return hits[0].source_id

    if pmcid and pmcid.strip():
        pmc_norm = pmcid.strip().upper()
        hits = [
            e
            for e in included_entries
            if pmc_norm in e.corpus_rel_path.upper() or e.code_number.upper() == pmc_norm
        ]
        if len(hits) == 1:
            return hits[0].source_id

    if code_number and code_number.strip():
        cn_norm = code_number.strip().lower()
        hits = [
            e
            for e in included_entries
            if e.code_number.lower() == cn_norm or e.source_id.lower() == cn_norm
        ]
        if len(hits) == 1:
            return hits[0].source_id

    if local_file and local_file.strip():
        lf_norm = local_file.strip().replace("\\", "/")
        lf_name = lf_norm.rsplit("/", 1)[-1].lower()
        hits = [
            e
            for e in included_entries
            if e.corpus_rel_path.lower().endswith(lf_name)
            or (e.pdf_rel_path and e.pdf_rel_path.lower().endswith(lf_name))
        ]
        if len(hits) == 1:
            return hits[0].source_id

    # Fallback: fulltext reverse search across locked `included` parsed documents (unique hit only!)
    if quote and quote.strip() and parsed_docs:
        candidate_ids = {e.source_id for e in included_entries}
        matched_sids: list[str] = []
        for sid in sorted(candidate_ids):
            doc = parsed_docs.get(sid)
            if doc is None:
                continue
            try:
                if locate_quote_in_document(doc, quote) is not None:
                    matched_sids.append(sid)
            except VerbatimAmbiguityError:
                # Ambiguous inside a doc still means this doc is a candidate collision
                matched_sids.append(sid)
        if len(matched_sids) == 1:
            return matched_sids[0]

    return None
