"""Multi-format document parser (PDF/XML/MD/TXT/CSV/TSV/JSON/HTML/DOCX) using stdlib + existing PDF/JATS parsers."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from workbench.corpus.parsers import parse_jats_xml_to_markdown, parse_pdf_to_markdown
from workbench.extraction.academic_search import run_verify_file, unwrap_oai_pmh_article_if_present
from workbench.extraction.xml_safety import reject_unsafe_xml_bytes
from workbench.meta_schema.verbatim_matcher import parse_structured_markdown

MAX_AGENT_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25 MB
_MAX_ZIP_ENTRIES = 500
_MAX_ZIP_UNCOMPRESSED_BYTES = 30 * 1024 * 1024  # 30 MB zip-bomb guard
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")

SUPPORTED_ATTACHMENT_EXTENSIONS = frozenset(
    {".pdf", ".xml", ".nxml", ".md", ".txt", ".csv", ".tsv", ".json", ".html", ".htm", ".docx"}
)


class AttachmentValidationError(ValueError):
    """Raised when an uploaded file fails security, extension, or parsing validation."""


class AttachmentTooLargeError(ValueError):
    """Raised when an uploaded file exceeds MAX_AGENT_ATTACHMENT_BYTES."""


@dataclass(frozen=True)
class ParsedAttachmentResult:
    display_name: str
    safe_stem: str
    ext: str
    format_badge: str
    byte_size: int
    char_count: int
    block_count: int
    readable: bool
    markdown_text: str
    preview_snippet: str
    warning: str | None = None


def sanitize_upload_filename(filename: str) -> tuple[str, str, str]:
    """Validate upload filename against traversal/control chars; return (display_name, safe_stem, ext)."""
    raw = (filename or "").strip()
    if not raw:
        raise AttachmentValidationError("上传文件名不能为空。")
    if ".." in raw or "/" in raw or "\\" in raw or "\x00" in raw:
        raise AttachmentValidationError(
            f"非法上传文件名 {raw!r}：禁止包含路径分隔符或目录穿越段 `..`。"
        )
    ext = Path(raw).suffix.lower()
    if ext not in SUPPORTED_ATTACHMENT_EXTENSIONS:
        allowed = " / ".join(sorted(e.lstrip(".").upper() for e in SUPPORTED_ATTACHMENT_EXTENSIONS))
        raise AttachmentValidationError(
            f"不支持的文件格式 {ext or '(无后缀)'}：支持 {allowed}。"
        )
    safe_stem = _SAFE_STEM_RE.sub("_", Path(raw).stem).strip("._-")[:48] or "document"
    return raw, safe_stem, ext


def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _chunks_to_structured_markdown(title: str, paragraphs: list[str], *, section: str = "正文") -> str:
    clean_paras: list[str] = []
    for p in paragraphs:
        text = re.sub(r"[ \t]+", " ", (p or "").replace("\r\n", "\n").replace("\r", "\n")).strip()
        if not text:
            continue
        # Split overly long single paragraphs into ~1200-char chunks for clean verbatim matching
        if len(text) > 1400:
            lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
            buf = ""
            for ln in lines:
                if buf and len(buf) + len(ln) + 1 > 1200:
                    clean_paras.append(buf)
                    buf = ln
                else:
                    buf = f"{buf}\n{ln}" if buf else ln
            if buf:
                clean_paras.append(buf)
        else:
            clean_paras.append(text)
    if not clean_paras:
        return ""
    lines_out = [f"# {title}", "", f"## {section}", ""]
    for idx, para in enumerate(clean_paras, start=1):
        lines_out.append(f"[¶{idx}] {para}")
        lines_out.append("")
    return "\n".join(lines_out).rstrip() + "\n"


def _extract_docx_paragraphs(raw_bytes: bytes) -> list[str]:
    """Safely extract paragraphs and table rows from `.docx` using stdlib zipfile + ElementTree."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise AttachmentValidationError("无效的 DOCX 文件（ZIP 容器损坏）。") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_ZIP_ENTRIES:
            raise AttachmentValidationError("DOCX 文件内部条目过多，疑似压缩包异常，已拒绝解析。")
        total_uncompressed = 0
        has_document_xml = False
        for info in infos:
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts:
                raise AttachmentValidationError("DOCX 文件包含非法路径条目，已拒绝解析。")
            total_uncompressed += max(0, int(info.file_size))
            if total_uncompressed > _MAX_ZIP_UNCOMPRESSED_BYTES:
                raise AttachmentValidationError("DOCX 解压后体积超过安全上限（30 MB），已拒绝解析。")
            if name == "word/document.xml":
                has_document_xml = True

        if not has_document_xml:
            raise AttachmentValidationError("DOCX 文件缺少 word/document.xml 正文内容。")

        doc_xml_bytes = zf.read("word/document.xml")
        try:
            reject_unsafe_xml_bytes(doc_xml_bytes, context="DOCX XML")
        except ValueError as exc:
            raise AttachmentValidationError(str(exc)) from exc

        try:
            root = ET.fromstring(doc_xml_bytes)
        except ET.ParseError as exc:
            raise AttachmentValidationError(f"DOCX XML 解析失败：{exc}") from exc

    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    body = root.find(f"{w_ns}body")
    container = body if body is not None else root

    for child in container:
        tag = child.tag
        if tag == f"{w_ns}p":
            texts = [t.text for t in child.iter(f"{w_ns}t") if t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
        elif tag == f"{w_ns}tbl":
            rows_md: list[str] = []
            for row in child.findall(f".//{w_ns}tr"):
                cells: list[str] = []
                for cell in row.findall(f"./{w_ns}tc"):
                    c_texts = [t.text for t in cell.iter(f"{w_ns}t") if t.text]
                    cells.append(" ".join("".join(c_texts).split()))
                if any(cells):
                    rows_md.append(" | ".join(cells))
            if rows_md:
                paragraphs.append("\n".join(rows_md))

    return paragraphs


class _SimpleHtmlTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._buf: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript"):
            self._skip_depth += 1
        elif t in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "article"):
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"):
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._buf.append(data)

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split()).strip()
        self._buf.clear()
        if text:
            self.paragraphs.append(text)

    def finalize(self) -> list[str]:
        self._flush()
        return self.paragraphs


def _extract_generic_xml_paragraphs(raw_bytes: bytes) -> list[str]:
    try:
        reject_unsafe_xml_bytes(raw_bytes, context="XML 文件")
    except ValueError as exc:
        raise AttachmentValidationError(str(exc)) from exc
    try:
        root = ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise AttachmentValidationError(f"XML 解析失败：{exc}") from exc
    paragraphs: list[str] = []
    for elem in root.iter():
        text = " ".join((elem.text or "").split()).strip()
        tail = " ".join((elem.tail or "").split()).strip()
        if text:
            tag_name = elem.tag.split("}")[-1]
            paragraphs.append(f"{tag_name}: {text}" if len(text) < 200 else text)
        if tail:
            paragraphs.append(tail)
    return paragraphs


def parse_agent_attachment(
    *,
    filename: str,
    content: bytes,
    max_bytes: int = MAX_AGENT_ATTACHMENT_BYTES,
) -> ParsedAttachmentResult:
    """Validate and parse any supported uploaded file into `[¶n]` structured Markdown."""
    display_name, safe_stem, ext = sanitize_upload_filename(filename)
    if not content:
        raise AttachmentValidationError("上传文件内容为空。")
    if len(content) > max_bytes:
        raise AttachmentTooLargeError(
            f"上传文件大小超过上限（{len(content):,} > {max_bytes:,} 字节，最大 25 MB）。"
        )

    title_hint = Path(display_name).stem or display_name
    format_badge = ext.lstrip(".").upper()
    if format_badge == "NXML":
        format_badge = "XML"
    elif format_badge == "HTM":
        format_badge = "HTML"

    if ext == ".pdf":
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_pdf = Path(tmpdir) / "upload.pdf"
            tmp_pdf.write_bytes(content)
            verify_res = run_verify_file(tmp_pdf, "pdf")
            if not verify_res.get("format_matches"):
                raise AttachmentValidationError(
                    f"PDF 文件头核验失败（实际检测到 {verify_res.get('detected_format')!r}）。"
                )
            pdf_res = parse_pdf_to_markdown(tmp_pdf, title_hint=title_hint)
        if not pdf_res.readable or not pdf_res.markdown:
            warn = pdf_res.unreadable_reason or "PDF 为扫描件或无可读文本层，暂无法全文检索。"
            return ParsedAttachmentResult(
                display_name=display_name,
                safe_stem=safe_stem,
                ext=".pdf",
                format_badge="PDF",
                byte_size=len(content),
                char_count=0,
                block_count=0,
                readable=False,
                markdown_text="",
                preview_snippet="",
                warning=warn,
            )
        pdoc = parse_structured_markdown(pdf_res.markdown, source_id=safe_stem)
        preview = (pdoc.blocks[0].text[:180] if pdoc.blocks else "").strip()
        return ParsedAttachmentResult(
            display_name=display_name,
            safe_stem=safe_stem,
            ext=".pdf",
            format_badge="PDF",
            byte_size=len(content),
            char_count=len(pdf_res.markdown),
            block_count=len(pdoc.blocks),
            readable=True,
            markdown_text=pdf_res.markdown,
            preview_snippet=preview,
        )

    if ext in (".xml", ".nxml"):
        try:
            reject_unsafe_xml_bytes(content, context="XML 文件")
        except ValueError as exc:
            raise AttachmentValidationError(str(exc)) from exc
        md_text = ""
        try:
            unwrapped = unwrap_oai_pmh_article_if_present(content)
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_xml = Path(tmpdir) / "upload.xml"
                tmp_xml.write_bytes(unwrapped)
                jats_md, _ = parse_jats_xml_to_markdown(tmp_xml, title_hint=title_hint)
            if parse_structured_markdown(jats_md, source_id=safe_stem).blocks:
                md_text = jats_md
        except Exception:
            md_text = ""
        if not md_text:
            paras = _extract_generic_xml_paragraphs(content)
            md_text = _chunks_to_structured_markdown(title_hint, paras, section="XML 内容")
        if not md_text.strip():
            raise AttachmentValidationError("XML 文件未提取出任何可读文本内容。")
        pdoc = parse_structured_markdown(md_text, source_id=safe_stem)
        preview = (pdoc.blocks[0].text[:180] if pdoc.blocks else "").strip()
        return ParsedAttachmentResult(
            display_name=display_name,
            safe_stem=safe_stem,
            ext=".xml",
            format_badge="XML",
            byte_size=len(content),
            char_count=len(md_text),
            block_count=len(pdoc.blocks),
            readable=bool(pdoc.blocks),
            markdown_text=md_text,
            preview_snippet=preview,
        )

    if ext == ".docx":
        paras = _extract_docx_paragraphs(content)
        md_text = _chunks_to_structured_markdown(title_hint, paras, section="文档正文")
        if not md_text.strip():
            raise AttachmentValidationError("DOCX 文档未包含可读正文文本。")
        pdoc = parse_structured_markdown(md_text, source_id=safe_stem)
        preview = (pdoc.blocks[0].text[:180] if pdoc.blocks else "").strip()
        return ParsedAttachmentResult(
            display_name=display_name,
            safe_stem=safe_stem,
            ext=".docx",
            format_badge="DOCX",
            byte_size=len(content),
            char_count=len(md_text),
            block_count=len(pdoc.blocks),
            readable=True,
            markdown_text=md_text,
            preview_snippet=preview,
        )

    decoded = _decode_text_bytes(content)
    if ext in (".md", ".txt"):
        raw_blocks = [b.strip() for b in re.split(r"\n\s*\n+", decoded) if b.strip()]
        if not raw_blocks and decoded.strip():
            raw_blocks = [decoded.strip()]
        md_text = _chunks_to_structured_markdown(title_hint, raw_blocks, section="文档正文")
    elif ext in (".csv", ".tsv"):
        delimiter = "\t" if ext == ".tsv" else ","
        reader = csv.reader(io.StringIO(decoded), delimiter=delimiter)
        rows = [row for row in reader if any((cell or "").strip() for cell in row)]
        if not rows:
            raise AttachmentValidationError("表格文件不包含有效数据行。")
        header = [c.strip() for c in rows[0]]
        chunk_paras: list[str] = ["表头：" + " | ".join(header)]
        batch: list[str] = []
        for r_idx, row in enumerate(rows[1:], start=1):
            line = f"行{r_idx}: " + " | ".join(
                f"{header[i] if i < len(header) else f'列{i+1}'}={c.strip()}"
                for i, c in enumerate(row)
                if c.strip()
            )
            batch.append(line)
            if len(batch) >= 15:
                chunk_paras.append("\n".join(batch))
                batch = []
        if batch:
            chunk_paras.append("\n".join(batch))
        md_text = _chunks_to_structured_markdown(title_hint, chunk_paras, section="表格数据")
    elif ext == ".json":
        try:
            obj = json.loads(decoded)
            pretty = json.dumps(obj, ensure_ascii=False, indent=2)
        except json.JSONDecodeError as exc:
            raise AttachmentValidationError(f"JSON 格式无效：{exc.msg}") from exc
        raw_lines = pretty.splitlines()
        chunk_paras = [
            "\n".join(raw_lines[i : i + 30])
            for i in range(0, len(raw_lines), 30)
            if any(ln.strip() for ln in raw_lines[i : i + 30])
        ]
        md_text = _chunks_to_structured_markdown(title_hint, chunk_paras, section="JSON 内容")
    else:  # .html / .htm
        parser = _SimpleHtmlTextExtractor()
        parser.feed(decoded)
        paras = parser.finalize()
        md_text = _chunks_to_structured_markdown(title_hint, paras, section="网页正文")

    if not md_text.strip():
        raise AttachmentValidationError("文件内容为空，未能提取出可读文本。")

    pdoc = parse_structured_markdown(md_text, source_id=safe_stem)
    preview = (pdoc.blocks[0].text[:180] if pdoc.blocks else "").strip()
    return ParsedAttachmentResult(
        display_name=display_name,
        safe_stem=safe_stem,
        ext=ext,
        format_badge=format_badge,
        byte_size=len(content),
        char_count=len(md_text),
        block_count=len(pdoc.blocks),
        readable=bool(pdoc.blocks),
        markdown_text=md_text,
        preview_snippet=preview,
    )
