"""Blind Eyes testing, visual-diff, structural validation, parser, and corpus harness."""

from __future__ import annotations

from .copypaste import run_copypaste_test
from .corpus import CORPUS_BUILDERS, generate_corpus, get_corpus_manifest
from .report import (
    HONEST_LIMITATIONS,
    VIEWER_COMPATIBILITY_MATRIX,
    generate_html_report,
    generate_json_report,
)
from .parsers import (
    extract_all_docx,
    extract_all_pdf,
    extract_docx2txt,
    extract_pandoc,
    extract_pdf_pdfminer,
    extract_pdf_pdftotext,
    extract_pdf_pymupdf,
    extract_python_docx,
    extract_raw_xml,
)
from .structural import (
    StructuralDiffItem,
    StructuralReport,
    validate_structural_integrity,
)
from .visual_diff import (
    OffendingParagraph,
    PageDiffResult,
    VisualDiffReport,
    compare_documents_visually,
    find_libreoffice,
    is_word_available,
    rasterize_pdf,
    render_docx_to_pdf,
)

__all__ = [
    # Visual diff
    "OffendingParagraph",
    "PageDiffResult",
    "VisualDiffReport",
    "compare_documents_visually",
    "find_libreoffice",
    "is_word_available",
    "rasterize_pdf",
    "render_docx_to_pdf",
    # Structural validation
    "StructuralDiffItem",
    "StructuralReport",
    "validate_structural_integrity",
    # Parsers
    "extract_all_docx",
    "extract_all_pdf",
    "extract_docx2txt",
    "extract_pandoc",
    "extract_pdf_pdfminer",
    "extract_pdf_pdftotext",
    "extract_pdf_pymupdf",
    "extract_python_docx",
    "extract_raw_xml",
    # Corpus generator
    "CORPUS_BUILDERS",
    "generate_corpus",
    "get_corpus_manifest",
    # Copy-paste & report
    "run_copypaste_test",
    "HONEST_LIMITATIONS",
    "VIEWER_COMPATIBILITY_MATRIX",
    "generate_html_report",
    "generate_json_report",
]
