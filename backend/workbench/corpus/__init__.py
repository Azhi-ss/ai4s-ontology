"""Corpus alignment manifest builder, JATS XML/PDF/HTML parsers, and derived release evidence annotator."""

from workbench.corpus.manifest_builder import (
    build_all_corpus_artifacts,
    build_domain_corpus_artifacts,
)
from workbench.corpus.parsers import (
    PdfParseResult,
    parse_html_to_markdown,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
)
from workbench.corpus.release_annotator import (
    annotate_all_published_releases,
    annotate_release_evidence,
)

__all__ = [
    "PdfParseResult",
    "annotate_all_published_releases",
    "annotate_release_evidence",
    "build_all_corpus_artifacts",
    "build_domain_corpus_artifacts",
    "parse_html_to_markdown",
    "parse_jats_xml_to_markdown",
    "parse_pdf_to_markdown",
]
