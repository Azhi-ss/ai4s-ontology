"""Deterministic JATS XML, PDF (pdftotext), and HTML parsers producing section/paragraph-numbered Markdown (§3.1)."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from workbench.extraction.xml_safety import reject_unsafe_xml_file


@dataclass(frozen=True)
class PdfParseResult:
    """Result of physical-page PDF text extraction with scan detection."""

    readable: bool
    page_count: int
    non_ws_chars: int
    markdown: str | None
    unreadable_reason: str | None = None


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _collapse_inline_ws(raw: str) -> str:
    # Collapse internal newlines/tabs/multiple spaces inside an XML inline paragraph to single spaces
    return re.sub(r"[ \t\r\n]+", " ", raw).strip()


def _extract_jats_text(elem: ET.Element) -> str:
    """Extract clean inline text from a JATS XML element without duplicating `<alternatives>` representations."""
    parts: list[str] = []

    def _walk(node: ET.Element) -> None:
        ltag = _local_tag(node.tag)
        if ltag in ("ref-list", "tex-math") and node is not elem:
            # Handled specifically inside alternatives; standalone tex-math fallback below
            pass
        if ltag == "alternatives":
            # Prefer mml:math or plain text child; fallback to tex-math without preamble
            chosen: ET.Element | None = None
            for child in node:
                ctag = _local_tag(child.tag)
                if ctag == "math":
                    chosen = child
                    break
            if chosen is None:
                for child in node:
                    ctag = _local_tag(child.tag)
                    if ctag not in ("graphic", "inline-graphic", "media"):
                        chosen = child
                        break
            if chosen is not None:
                _walk(chosen)
            if node.tail:
                parts.append(node.tail)
            return

        if ltag == "tex-math":
            tex = "".join(node.itertext())
            # Strip verbose LaTeX document preamble if PMC wrapped inline formula in \documentclass...\begin{document}
            doc_m = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", tex, re.DOTALL)
            if doc_m:
                tex = doc_m.group(1)
            parts.append(tex.strip())
            if node.tail:
                parts.append(node.tail)
            return

        if node.text:
            parts.append(node.text)
        for child in node:
            _walk(child)
        if node is not elem and node.tail:
            parts.append(node.tail)

    _walk(elem)
    return _collapse_inline_ws("".join(parts))


def extract_jats_metadata_safe(xml_path: Path) -> tuple[str | None, str | None, str | None]:
    """Extract `(doi, pmcid, title)` from a JATS XML file, falling back to regex if XML is truncated."""
    raw_text = reject_unsafe_xml_file(
        xml_path, context="JATS XML", allow_public_jats_dtd=True
    ).decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(raw_text)
        doi: str | None = None
        pmcid: str | None = None
        for aid in root.findall(".//*"):
            if _local_tag(aid.tag) == "article-id" and aid.text:
                pub_type = (aid.attrib.get("pub-id-type") or "").lower()
                if pub_type == "doi" and not doi:
                    doi = aid.text.strip().lower()
                elif pub_type in ("pmc", "pmcid") and not pmcid:
                    val = aid.text.strip().upper()
                    pmcid = val if val.startswith("PMC") else f"PMC{val}"
        title: str | None = None
        for t_node in root.findall(".//*"):
            if _local_tag(t_node.tag) == "article-title":
                t_str = _extract_jats_text(t_node)
                if t_str:
                    title = t_str
                    break
        return doi, pmcid, title
    except ET.ParseError:
        doi_m = re.search(
            r'<article-id[^>]*pub-id-type=["\']doi["\'][^>]*>([^<]+)</article-id>',
            raw_text,
            re.IGNORECASE,
        )
        pmc_m = re.search(
            r'<article-id[^>]*pub-id-type=["\']pmc(?:id)?["\'][^>]*>([^<]+)</article-id>',
            raw_text,
            re.IGNORECASE,
        )
        ttl_m = re.search(
            r"<article-title[^>]*>(.*?)</article-title>",
            raw_text,
            re.IGNORECASE | re.DOTALL,
        )
        doi = doi_m.group(1).strip().lower() if doi_m else None
        pmcid = None
        if pmc_m:
            raw_pmc = pmc_m.group(1).strip().upper()
            pmcid = raw_pmc if raw_pmc.startswith("PMC") else f"PMC{raw_pmc}"
        title = None
        if ttl_m:
            stripped_ttl = re.sub(r"<[^>]+>", " ", ttl_m.group(1))
            title = _collapse_inline_ws(stripped_ttl) or None
        return doi, pmcid, title


def _format_table_wrap(tw: ET.Element, fallback_idx: int) -> tuple[str, str]:
    label_text = ""
    caption_text = ""
    rows_out: list[str] = []
    foot_out: list[str] = []

    for child in tw:
        ctag = _local_tag(child.tag)
        if ctag == "label":
            label_text = _extract_jats_text(child)
        elif ctag == "caption":
            caption_text = _extract_jats_text(child)
        elif ctag in ("table-wrap-foot", "attrib"):
            ft = _extract_jats_text(child)
            if ft:
                foot_out.append(ft)

    for tr in tw.findall(".//*"):
        if _local_tag(tr.tag) == "tr":
            cells = [
                _extract_jats_text(cell)
                for cell in tr
                if _local_tag(cell.tag) in ("th", "td")
            ]
            non_empty = [c for c in cells if c]
            if non_empty:
                rows_out.append(" | ".join(cells).strip())

    norm_label = label_text.rstrip(".:：").strip()
    if not norm_label or not norm_label.lower().startswith("table"):
        norm_label = f"Table {fallback_idx}"

    pieces = [p for p in [caption_text, " ; ".join(rows_out), " ".join(foot_out)] if p]
    return norm_label, " ".join(pieces).strip()


def _format_figure(fig: ET.Element, fallback_idx: int) -> tuple[str, str]:
    label_text = ""
    caption_parts: list[str] = []
    for child in fig:
        ctag = _local_tag(child.tag)
        if ctag == "label":
            label_text = _extract_jats_text(child)
        elif ctag in ("caption", "p"):
            ct = _extract_jats_text(child)
            if ct:
                caption_parts.append(ct)

    norm_label = label_text.rstrip(".:：").strip()
    if not norm_label or not (
        norm_label.lower().startswith("fig") or norm_label.startswith("图")
    ):
        norm_label = f"Figure {fallback_idx}"
    else:
        norm_label = re.sub(r"^Fig\.?\s*", "Figure ", norm_label, flags=re.IGNORECASE)

    return norm_label, " ".join(caption_parts).strip()


def parse_jats_xml_to_markdown(xml_path: Path, title_hint: str = "") -> tuple[str, str]:
    """Convert a JATS XML article into structured Markdown with `## Section` and `[¶n]` numbering."""
    safe_bytes = reject_unsafe_xml_file(
        xml_path, context="JATS XML", allow_public_jats_dtd=True
    )
    root = ET.fromstring(safe_bytes)
    _doi, _pmcid, extracted_title = extract_jats_metadata_safe(xml_path)
    doc_title = extracted_title or title_hint or xml_path.stem

    md_lines: list[str] = [f"# {doc_title}", ""]
    table_counter = 0
    fig_counter = 0

    def _emit_table(tw: ET.Element) -> None:
        nonlocal table_counter
        table_counter += 1
        lbl, content = _format_table_wrap(tw, table_counter)
        if content:
            md_lines.append(f"[{lbl}] {content}")
            md_lines.append("")

    def _emit_fig(fig: ET.Element) -> None:
        nonlocal fig_counter
        fig_counter += 1
        lbl, content = _format_figure(fig, fig_counter)
        if content:
            md_lines.append(f"[{lbl}] {content}")
            md_lines.append("")

    # 1. Abstract(s)
    abstract_nodes = [
        el
        for el in root.findall(".//*")
        if _local_tag(el.tag) == "abstract"
        and el.attrib.get("abstract-type") not in ("graphical", "toc")
    ]
    if abstract_nodes:
        md_lines.append("## Abstract")
        md_lines.append("")
        abs_p_idx = 0
        for abs_node in abstract_nodes:
            p_children = [
                el for el in abs_node.findall(".//*") if _local_tag(el.tag) == "p"
            ]
            if p_children:
                for p_el in p_children:
                    txt = _extract_jats_text(p_el)
                    if txt:
                        abs_p_idx += 1
                        md_lines.append(f"[¶{abs_p_idx}] {txt}")
                        md_lines.append("")
            else:
                txt = _extract_jats_text(abs_node)
                if txt:
                    abs_p_idx += 1
                    md_lines.append(f"[¶{abs_p_idx}] {txt}")
                    md_lines.append("")

    # 2. Body section tree
    def _walk_sec(sec_el: ET.Element, depth: int) -> None:
        lbl_str = ""
        ttl_str = ""
        for ch in sec_el:
            ctag = _local_tag(ch.tag)
            if ctag == "label" and not lbl_str:
                lbl_str = _extract_jats_text(ch)
            elif ctag == "title" and not ttl_str:
                ttl_str = _extract_jats_text(ch)

        if lbl_str and ttl_str and not ttl_str.lower().startswith(lbl_str.lower()):
            heading = f"{lbl_str} {ttl_str}".strip()
        else:
            heading = ttl_str or lbl_str or "Section"

        hashes = "#" * min(max(depth + 1, 2), 6)
        md_lines.append(f"{hashes} {heading}")
        md_lines.append("")

        para_no = 0
        for ch in sec_el:
            ctag = _local_tag(ch.tag)
            if ctag in ("label", "title"):
                continue
            if ctag == "sec":
                _walk_sec(ch, depth + 1)
            elif ctag == "table-wrap":
                _emit_table(ch)
            elif ctag == "fig":
                _emit_fig(ch)
            elif ctag in ("p", "disp-quote", "list", "def-list", "boxed-text"):
                # Also extract nested table-wrap or fig inside `<p>` if publisher embedded them inside `<p>`
                nested_tables = [sub for sub in ch if _local_tag(sub.tag) == "table-wrap"]
                nested_figs = [sub for sub in ch if _local_tag(sub.tag) == "fig"]
                txt = _extract_jats_text(ch)
                if txt:
                    para_no += 1
                    md_lines.append(f"[¶{para_no}] {txt}")
                    md_lines.append("")
                for ntw in nested_tables:
                    _emit_table(ntw)
                for nfg in nested_figs:
                    _emit_fig(nfg)

    body_nodes = [ch for ch in root if _local_tag(ch.tag) == "body"]
    if body_nodes:
        body = body_nodes[0]
        root_para_no = 0
        has_root_prose = False
        for ch in body:
            ctag = _local_tag(ch.tag)
            if ctag == "sec":
                _walk_sec(ch, 1)
            elif ctag == "table-wrap":
                _emit_table(ch)
            elif ctag == "fig":
                _emit_fig(ch)
            elif ctag in ("p", "disp-quote", "list"):
                txt = _extract_jats_text(ch)
                if txt:
                    if not has_root_prose:
                        md_lines.append("## Main Text")
                        md_lines.append("")
                        has_root_prose = True
                    root_para_no += 1
                    md_lines.append(f"[¶{root_para_no}] {txt}")
                    md_lines.append("")

    # 3. Floating tables/figures group or appendices in `<back>` / `<floats-group>` (excluding `<ref-list>`)
    for container_tag in ("floats-group", "app-group"):
        for grp in root.findall(".//*"):
            if _local_tag(grp.tag) == container_tag:
                for ch in grp:
                    ctag = _local_tag(ch.tag)
                    if ctag == "table-wrap":
                        _emit_table(ch)
                    elif ctag == "fig":
                        _emit_fig(ch)
                    elif ctag in ("app", "sec"):
                        _walk_sec(ch, 1)

    return "\n".join(md_lines).rstrip() + "\n", doc_title


def resolve_poppler_binary(tool_name: str, preferred_path: str | None = None) -> str:
    """Resolve a Poppler CLI binary (`pdftotext`, `pdfinfo`), preferring Homebrew on macOS."""
    candidates = [preferred_path] if preferred_path else [f"/opt/homebrew/bin/{tool_name}"]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return shutil.which(tool_name) or (preferred_path or tool_name)


def parse_pdf_to_markdown(
    pdf_path: Path,
    title_hint: str = "",
    *,
    pdftotext_bin: str = "/opt/homebrew/bin/pdftotext",
    min_total_chars: int = 200,
    min_avg_chars_per_page: int = 40,
) -> PdfParseResult:
    """Extract physical pages and paragraphs from a PDF via `pdftotext`, flagging scanned PDFs."""
    exe = resolve_poppler_binary("pdftotext", pdftotext_bin)
    proc = subprocess.run(
        [exe, "-enc", "UTF-8", str(pdf_path), "-"],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if proc.returncode != 0 and not proc.stdout.strip():
        err_msg = (proc.stderr or "").strip()[:160] or f"exit code {proc.returncode}"
        return PdfParseResult(
            readable=False,
            page_count=0,
            non_ws_chars=0,
            markdown=None,
            unreadable_reason=f"pdftotext 解析失败：{err_msg}",
        )

    pages = proc.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    page_count = len(pages)
    non_ws = sum(len("".join(pg.split())) for pg in pages)
    avg_chars = non_ws / max(page_count, 1)

    if page_count == 0 or non_ws < min_total_chars or avg_chars < min_avg_chars_per_page:
        return PdfParseResult(
            readable=False,
            page_count=page_count,
            non_ws_chars=non_ws,
            markdown=None,
            unreadable_reason=(
                f"扫描件或无文本层 PDF（共 {page_count} 页，pdftotext 提取有效非空白字符仅 {non_ws} 字）"
            ),
        )

    doc_title = title_hint or pdf_path.stem
    md_lines: list[str] = [f"# {doc_title}", ""]

    for page_idx, page_raw in enumerate(pages, start=1):
        cleaned_page = page_raw.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not cleaned_page:
            continue
        md_lines.append(f"## 物理第{page_idx}页")
        md_lines.append("")
        raw_paras = re.split(r"\n\s*\n+", cleaned_page)
        para_no = 0
        for rp in raw_paras:
            lines = [ln.strip() for ln in rp.splitlines() if ln.strip()]
            if not lines:
                continue
            para_no += 1
            # Keep newline inside multi-line PDF block so end-of-line word-break hyphen matcher sees `-\n`
            joined_para = "\n".join(lines)
            md_lines.append(f"[¶{para_no}] {joined_para}")
            md_lines.append("")

    return PdfParseResult(
        readable=True,
        page_count=page_count,
        non_ws_chars=non_ws,
        markdown="\n".join(md_lines).rstrip() + "\n",
        unreadable_reason=None,
    )


class _SimpleHtmlExtractor(HTMLParser):
    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "head"})
    _HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
    _BLOCK_TAGS = frozenset({"p", "li", "tr", "dd", "dt", "blockquote", "section", "article"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_title = False
        self.title_chunks: list[str] = []
        self.current_heading: list[str] | None = None
        self.current_block: list[str] = []
        self.items: list[tuple[str, str]] = []  # ("heading" | "para", text)

    def _flush_block(self) -> None:
        if self.current_block:
            txt = _collapse_inline_ws("".join(self.current_block))
            if txt:
                self.items.append(("para", txt))
            self.current_block = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = True
        if t in self._SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return
        if t in self._HEADING_TAGS:
            self._flush_block()
            self.current_heading = []
        elif t in self._BLOCK_TAGS:
            self._flush_block()
        elif t == "br":
            if self.current_heading is not None:
                self.current_heading.append(" ")
            else:
                self._flush_block()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        if t in self._SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth > 0:
            return
        if t in self._HEADING_TAGS and self.current_heading is not None:
            htxt = _collapse_inline_ws("".join(self.current_heading))
            self.current_heading = None
            if htxt:
                self.items.append(("heading", htxt))
        elif t in self._BLOCK_TAGS:
            self._flush_block()
        elif t in ("td", "th"):
            self.current_block.append(" | ")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_chunks.append(data)
        if self.skip_depth > 0:
            return
        if self.current_heading is not None:
            self.current_heading.append(data)
        else:
            self.current_block.append(data)


def parse_html_to_markdown(html_path: Path, title_hint: str = "") -> tuple[str, str]:
    """Convert a handbook or standard information HTML page into section/paragraph-numbered Markdown."""
    raw_html = html_path.read_text(encoding="utf-8", errors="replace")
    parser = _SimpleHtmlExtractor()
    parser.feed(raw_html)
    parser._flush_block()

    extracted_title = _collapse_inline_ws("".join(parser.title_chunks))
    doc_title = title_hint or extracted_title or html_path.stem
    md_lines: list[str] = [f"# {doc_title}", ""]

    has_heading = False
    para_no = 0
    for kind, text in parser.items:
        if kind == "heading":
            has_heading = True
            para_no = 0
            md_lines.append(f"## {text}")
            md_lines.append("")
        else:
            if not has_heading:
                has_heading = True
                md_lines.append("## 正文")
                md_lines.append("")
            para_no += 1
            md_lines.append(f"[¶{para_no}] {text}")
            md_lines.append("")

    return "\n".join(md_lines).rstrip() + "\n", doc_title
