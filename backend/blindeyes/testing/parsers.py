"""Multi-parser text extractors for `.docx` and `.pdf` files.

Simulates how downstream LLM ingestion pipelines, scripts, and CLI utilities
extract text from document documents.
"""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

import docx
import docx2txt
import pymupdf as fitz  # PyMuPDF
from lxml import etree
from pdfminer.high_level import extract_text as pdfminer_extract_text

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_P = f"{{{W_NS}}}p"
W_T = f"{{{W_NS}}}t"
W_TAB = f"{{{W_NS}}}tab"
W_BR = f"{{{W_NS}}}br"
M_T = f"{{{M_NS}}}t"


# ---------------------------------------------------------------------------
# DOCX extractors
# ---------------------------------------------------------------------------


def extract_python_docx(path: str) -> str:
    """Extract text from paragraphs, tables, headers, and footers via `python-docx`."""
    doc = docx.Document(path)
    lines: List[str] = []

    # Headers (deduplicated per section)
    seen_headers = set()
    for section in doc.sections:
        hdr = section.header
        if hdr is not None and id(hdr._element) not in seen_headers:
            seen_headers.add(id(hdr._element))
            for p in hdr.paragraphs:
                if p.text:
                    lines.append(p.text)

    # Body paragraphs
    for p in doc.paragraphs:
        if p.text:
            lines.append(p.text)

    # Tables
    for table in doc.tables:
        for row in table.rows:
            cell_texts = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cell_texts:
                lines.append("\t".join(cell_texts))

    # Footers (deduplicated per section)
    seen_footers = set()
    for section in doc.sections:
        ftr = section.footer
        if ftr is not None and id(ftr._element) not in seen_footers:
            seen_footers.add(id(ftr._element))
            for p in ftr.paragraphs:
                if p.text:
                    lines.append(p.text)

    return "\n".join(lines)


def extract_docx2txt(path: str) -> str:
    """Extract text from a `.docx` file using `docx2txt`."""
    text = docx2txt.process(path)
    return text or ""


def _extract_part_text_xml(xml_bytes: bytes) -> List[str]:
    """Extract paragraph-grouped text (`w:t` and `m:t`) from an OOXML XML part."""
    root = etree.fromstring(xml_bytes)
    lines: List[str] = []
    for p in root.iter(W_P):
        buf: List[str] = []
        for node in p.iter():
            if node.tag in (W_T, M_T):
                if node.text:
                    buf.append(node.text)
            elif node.tag == W_TAB:
                buf.append("\t")
            elif node.tag == W_BR:
                buf.append("\n")
        line = "".join(buf)
        if line:
            lines.append(line)
    return lines


def extract_raw_xml(path: str) -> str:
    """Extract all `w:t` and `m:t` text directly from OOXML XML parts (incl. textboxes, equations, footnotes)."""
    lines: List[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        # Deterministic ordering: document.xml first, then headers, footers, footnotes, endnotes, comments
        ordered: List[str] = []
        if "word/document.xml" in names:
            ordered.append("word/document.xml")
        for prefix in ("word/header", "word/footer", "word/footnotes", "word/endnotes", "word/comments"):
            ordered.extend(
                sorted(n for n in names if n.startswith(prefix) and n.endswith(".xml"))
            )
        for part_name in ordered:
            try:
                lines.extend(_extract_part_text_xml(zf.read(part_name)))
            except etree.XMLSyntaxError:
                continue
    return "\n".join(lines)


def extract_pandoc(path: str, timeout: int = 60) -> Optional[str]:
    """Extract plain text from `.docx` using `pandoc` if installed; return None if absent."""
    pandoc_bin = shutil.which("pandoc")
    if not pandoc_bin:
        return None
    result = subprocess.run(
        [pandoc_bin, "-f", "docx", "-t", "plain", str(Path(path).resolve())],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def extract_all_docx(path: str) -> Dict[str, Optional[str]]:
    """Run all available `.docx` parsers and return a mapping of parser name -> text."""
    return {
        "python_docx": extract_python_docx(path),
        "docx2txt": extract_docx2txt(path),
        "raw_xml": extract_raw_xml(path),
        "pandoc": extract_pandoc(path),
    }


# ---------------------------------------------------------------------------
# PDF extractors
# ---------------------------------------------------------------------------


def extract_pdf_pymupdf(pdf_path: str) -> str:
    """Extract text from a PDF using PyMuPDF (`fitz`)."""
    chunks: List[str] = []
    with fitz.open(pdf_path) as doc:
        for page in doc:
            chunks.append(page.get_text("text"))
    return "\n".join(chunks)


def extract_pdf_pdfminer(pdf_path: str) -> str:
    """Extract text from a PDF using `pdfminer.six`."""
    return pdfminer_extract_text(pdf_path) or ""


def extract_pdf_pdftotext(pdf_path: str, timeout: int = 60) -> Optional[str]:
    """Extract text from a PDF using Poppler's `pdftotext` if installed; return None if absent."""
    pdftotext_bin = shutil.which("pdftotext")
    if not pdftotext_bin:
        return None
    result = subprocess.run(
        [pdftotext_bin, "-enc", "UTF-8", str(Path(pdf_path).resolve()), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def extract_all_pdf(pdf_path: str) -> Dict[str, Optional[str]]:
    """Run all available `.pdf` parsers and return a mapping of parser name -> text."""
    return {
        "pymupdf": extract_pdf_pymupdf(pdf_path),
        "pdfminer": extract_pdf_pdfminer(pdf_path),
        "pdftotext": extract_pdf_pdftotext(pdf_path),
    }
