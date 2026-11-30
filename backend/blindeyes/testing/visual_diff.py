"""Visual-diff harness for Blind Eyes.

Renders original and encoded `.docx` files to PDF (via LibreOffice with an isolated
per-run user profile, or optionally Microsoft Word on Windows), rasterizes each page
at 150 DPI using PyMuPDF, computes per-page SSIM and pixel-diff statistics, generates
red-highlight and side-by-side PNG overlays, and locates offending paragraphs using
PyMuPDF text block bounding boxes.
"""

from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

import pymupdf as fitz  # PyMuPDF
import numpy as np
from PIL import Image
from pydantic import BaseModel, Field
from skimage.metrics import structural_similarity as ssim


# ---------------------------------------------------------------------------
# Pydantic report models
# ---------------------------------------------------------------------------


class OffendingParagraph(BaseModel):
    """A paragraph/text block whose bounding box overlaps differing pixels."""

    page_number: int = Field(description="1-based page number")
    block_index: int = Field(description="PyMuPDF block number on the page")
    bbox: Tuple[float, float, float, float] = Field(
        description="PDF point bounding box (x0, y0, x1, y1)"
    )
    text: str = Field(description="Text extracted from the offending block")
    diff_pixel_count: int = Field(description="Number of differing pixels inside this block")
    diff_pixel_percent: float = Field(
        description="Percentage of pixels inside this block that differed"
    )


class PageDiffResult(BaseModel):
    """Per-page visual comparison result."""

    page_number: int = Field(description="1-based page number")
    passed: bool
    ssim: float = Field(description="Structural Similarity Index in [-1, 1]")
    max_pixel_diff: int = Field(description="Maximum per-channel absolute pixel diff (0..255)")
    diff_pixel_count: int = Field(
        description="Count of pixels with max channel diff > diff_pixel_threshold"
    )
    diff_pixel_percent: float = Field(
        description="Percentage of pixels exceeding diff_pixel_threshold"
    )
    original_size: Tuple[int, int] = Field(description="(width, height) in pixels")
    encoded_size: Tuple[int, int] = Field(description="(width, height) in pixels")
    dimension_mismatch: bool = False
    diff_overlay_path: Optional[str] = None
    side_by_side_path: Optional[str] = None
    diff_overlay_base64: Optional[str] = None
    side_by_side_base64: Optional[str] = None


class VisualDiffReport(BaseModel):
    """Structured visual comparison report between original and encoded documents."""

    passed: bool
    engine: str
    dpi: int
    ssim_threshold: float
    diff_pixel_threshold: int = 10
    original_pdf_path: str
    encoded_pdf_path: str
    original_page_count: int
    encoded_page_count: int
    page_count_match: bool
    min_ssim: float
    mean_ssim: float
    max_pixel_diff: int
    pages: List[PageDiffResult] = Field(default_factory=list)
    offending_paragraphs: List[OffendingParagraph] = Field(default_factory=list)
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Engine detection & PDF rendering
# ---------------------------------------------------------------------------


def find_libreoffice() -> Optional[str]:
    """Locate the LibreOffice `soffice` executable on PATH or standard install locations."""
    on_path = shutil.which("soffice") or shutil.which("libreoffice")
    if on_path:
        return on_path

    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/usr/local/bin/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def is_word_available() -> bool:
    """Return True if Microsoft Word COM automation or docx2pdf is usable on Windows."""
    if os.name != "nt":
        return False
    try:
        import docx2pdf  # noqa: F401
        return True
    except ImportError:
        pass
    try:
        import win32com.client  # noqa: F401
        return True
    except ImportError:
        return False


def _render_with_libreoffice(docx_path: Path, out_dir: Path, timeout: int = 180) -> Path:
    soffice = find_libreoffice()
    if not soffice:
        raise RuntimeError(
            "LibreOffice (`soffice`) not found on PATH or at "
            r"`C:\Program Files\LibreOffice\program\soffice.exe`."
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    # Isolated per-invocation user profile so concurrent conversions never collide.
    profile_dir = Path(tempfile.mkdtemp(prefix=f"lo_profile_{uuid.uuid4().hex[:8]}_"))
    try:
        profile_uri = profile_dir.resolve().as_uri()
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir.resolve()),
            str(docx_path.resolve()),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        expected_pdf = out_dir / f"{docx_path.stem}.pdf"
        if result.returncode != 0 or not expected_pdf.is_file():
            raise RuntimeError(
                f"LibreOffice conversion failed (exit={result.returncode}): "
                f"stdout={result.stdout.strip()!r} stderr={result.stderr.strip()!r}"
            )
        return expected_pdf
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def _render_with_word(docx_path: Path, out_dir: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("Microsoft Word rendering is only supported on Windows.")

    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{docx_path.stem}.pdf"

    # Prefer docx2pdf if installed
    try:
        from docx2pdf import convert as docx2pdf_convert

        docx2pdf_convert(str(docx_path.resolve()), str(pdf_path.resolve()))
        if pdf_path.is_file():
            return pdf_path
    except ImportError:
        pass

    # Fallback to win32com.client
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        word = None
        doc = None
        try:
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            doc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=True)
            # 17 == wdExportFormatPDF
            doc.ExportAsFixedFormat(str(pdf_path.resolve()), 17)
        finally:
            if doc is not None:
                try:
                    doc.Close(False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()
        if pdf_path.is_file():
            return pdf_path
        raise RuntimeError("Word COM automation completed but PDF file was not created.")
    except ImportError as exc:
        raise RuntimeError(
            "Microsoft Word rendering requires `docx2pdf` or `pywin32` on Windows."
        ) from exc


def render_docx_to_pdf(
    docx_path: str,
    out_dir: str,
    engine: str = "libreoffice",
    use_word: bool = False,
    timeout: int = 180,
) -> str:
    """Render a `.docx` file to PDF and return the output PDF path.

    Args:
        docx_path: Path to the source `.docx` file.
        out_dir: Directory where the output `.pdf` will be saved.
        engine: ``"libreoffice"`` (default) or ``"word"``.
        use_word: Convenience flag; if True, overrides ``engine`` to ``"word"``.
        timeout: Subprocess timeout in seconds for LibreOffice.
    """
    src = Path(docx_path)
    if not src.is_file():
        raise FileNotFoundError(f"DOCX file not found: {docx_path}")

    dest_dir = Path(out_dir)
    selected_engine = "word" if use_word else engine.lower().strip()
    if selected_engine == "auto":
        if find_libreoffice():
            selected_engine = "libreoffice"
        elif is_word_available():
            selected_engine = "word"
        else:
            raise RuntimeError(
                "No PDF rendering engine available (neither LibreOffice nor Microsoft Word)."
            )

    if selected_engine == "libreoffice":
        pdf_path = _render_with_libreoffice(src, dest_dir, timeout=timeout)
    elif selected_engine == "word":
        pdf_path = _render_with_word(src, dest_dir)
    else:
        raise ValueError(f"Unsupported rendering engine: {engine!r}. Use 'libreoffice' or 'word'.")

    return str(pdf_path)


# ---------------------------------------------------------------------------
# PDF rasterization
# ---------------------------------------------------------------------------


def rasterize_pdf(pdf_path: str, dpi: int = 150) -> List[np.ndarray]:
    """Rasterize every page of a PDF into RGB ``uint8`` numpy arrays at ``dpi``."""
    pdf_file = Path(pdf_path)
    if not pdf_file.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    scale = dpi / 72.0
    matrix = fitz.Matrix(scale, scale)
    pages: List[np.ndarray] = []

    with fitz.open(str(pdf_file)) as doc:
        for page in doc:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            pages.append(arr.copy())

    return pages


# ---------------------------------------------------------------------------
# Diff image & offending paragraph helpers
# ---------------------------------------------------------------------------


def _pad_to_match(img_a: np.ndarray, img_b: np.ndarray) -> Tuple[np.ndarray, np.ndarray, bool]:
    """Pad two RGB images with white so they share the same (H, W, 3) shape."""
    if img_a.shape == img_b.shape:
        return img_a, img_b, False

    max_h = max(img_a.shape[0], img_b.shape[0])
    max_w = max(img_a.shape[1], img_b.shape[1])

    out_a = np.full((max_h, max_w, 3), 255, dtype=np.uint8)
    out_b = np.full((max_h, max_w, 3), 255, dtype=np.uint8)
    out_a[: img_a.shape[0], : img_a.shape[1], :] = img_a
    out_b[: img_b.shape[0], : img_b.shape[1], :] = img_b
    return out_a, out_b, True


def _make_diff_overlay(orig: np.ndarray, diff_mask: np.ndarray) -> np.ndarray:
    """Return an RGB image highlighting differing pixels in bright red (255, 0, 0)."""
    overlay = orig.copy()
    # Slightly dim unchanged pixels so red highlights pop visually
    overlay = ((overlay.astype(np.float32) * 0.85) + (255.0 * 0.15)).astype(np.uint8)
    overlay[diff_mask] = np.array([255, 0, 0], dtype=np.uint8)
    return overlay


def _make_side_by_side(
    orig: np.ndarray, encoded: np.ndarray, overlay: np.ndarray
) -> np.ndarray:
    """Create a horizontal [Original | Encoded | Red Diff] composite image."""
    h = orig.shape[0]
    sep = np.full((h, 4, 3), 160, dtype=np.uint8)
    return np.concatenate([orig, sep, encoded, sep, overlay], axis=1)


def _image_to_base64_png(arr: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _locate_offending_paragraphs(
    pdf_path: str,
    page_index: int,
    diff_mask: np.ndarray,
    dpi: int,
) -> List[OffendingParagraph]:
    """Map differing pixel regions on a page back to PyMuPDF text blocks."""
    offending: List[OffendingParagraph] = []
    scale = dpi / 72.0
    img_h, img_w = diff_mask.shape

    with fitz.open(pdf_path) as doc:
        if page_index >= len(doc):
            return offending
        page = doc[page_index]
        blocks = page.get_text("blocks")

    for block in blocks:
        # block tuple: (x0, y0, x1, y1, text, block_no, block_type)
        x0, y0, x1, y1, text, block_no, block_type = block[:7]
        if block_type != 0:
            # Skip non-text (image) blocks
            continue
        cleaned = " ".join(str(text).split())
        if not cleaned:
            continue

        # Expand slightly (2px) to catch edge anti-aliasing or glyph overhang
        px0 = max(0, int(np.floor(x0 * scale)) - 2)
        py0 = max(0, int(np.floor(y0 * scale)) - 2)
        px1 = min(img_w, int(np.ceil(x1 * scale)) + 2)
        py1 = min(img_h, int(np.ceil(y1 * scale)) + 2)

        if px1 <= px0 or py1 <= py0:
            continue

        region = diff_mask[py0:py1, px0:px1]
        count = int(region.sum())
        if count > 0:
            pct = float(count / region.size * 100.0)
            offending.append(
                OffendingParagraph(
                    page_number=page_index + 1,
                    block_index=int(block_no),
                    bbox=(round(float(x0), 2), round(float(y0), 2), round(float(x1), 2), round(float(y1), 2)),
                    text=cleaned[:300],
                    diff_pixel_count=count,
                    diff_pixel_percent=round(pct, 4),
                )
            )

    offending.sort(key=lambda item: item.diff_pixel_count, reverse=True)
    return offending


# ---------------------------------------------------------------------------
# Main visual comparison API
# ---------------------------------------------------------------------------


def compare_documents_visually(
    original_docx: str,
    encoded_docx: str,
    out_dir: str,
    dpi: int = 150,
    ssim_threshold: float = 0.999,
    engine: str = "libreoffice",
    use_word: bool = False,
    diff_pixel_threshold: int = 10,
    include_base64: bool = False,
    save_all_overlays: bool = True,
) -> VisualDiffReport:
    """Compare two `.docx` files visually via PDF rendering + PyMuPDF + SSIM.

    Args:
        original_docx: Path to the original `.docx`.
        encoded_docx: Path to the encoded `.docx`.
        out_dir: Directory where PDFs and diff PNG overlays will be written.
        dpi: Rasterization DPI (default 150).
        ssim_threshold: Minimum acceptable per-page SSIM (default 0.999).
        engine: ``"libreoffice"`` or ``"word"``.
        use_word: If True, forces Microsoft Word rendering on Windows.
        diff_pixel_threshold: Per-channel abs diff above which a pixel counts as
            differing (tolerates minor anti-aliasing).
        include_base64: If True, embeds base64 PNG strings in ``PageDiffResult``.
        save_all_overlays: If True, saves diff & side-by-side PNGs for every page;
            if False, saves them only for failing pages.
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    orig_pdf_dir = out_path / "pdf_original"
    enc_pdf_dir = out_path / "pdf_encoded"
    diffs_dir = out_path / "diffs"
    diffs_dir.mkdir(parents=True, exist_ok=True)

    selected_engine = "word" if use_word else engine.lower().strip()

    orig_pdf = render_docx_to_pdf(original_docx, str(orig_pdf_dir), engine=selected_engine)
    enc_pdf = render_docx_to_pdf(encoded_docx, str(enc_pdf_dir), engine=selected_engine)

    orig_pages = rasterize_pdf(orig_pdf, dpi=dpi)
    enc_pages = rasterize_pdf(enc_pdf, dpi=dpi)

    orig_count = len(orig_pages)
    enc_count = len(enc_pages)
    page_count_match = orig_count == enc_count

    compared_count = min(orig_count, enc_count)
    page_results: List[PageDiffResult] = []
    all_offending: List[OffendingParagraph] = []

    for idx in range(compared_count):
        orig_raw = orig_pages[idx]
        enc_raw = enc_pages[idx]
        orig_h, orig_w = orig_raw.shape[:2]
        enc_h, enc_w = enc_raw.shape[:2]

        orig_img, enc_img, dim_mismatch = _pad_to_match(orig_raw, enc_raw)

        # Compute SSIM with safe win_size for very small images
        min_dim = min(orig_img.shape[0], orig_img.shape[1])
        win_size = 7 if min_dim >= 7 else (min_dim if min_dim % 2 == 1 else max(3, min_dim - 1))
        page_ssim = float(
            ssim(orig_img, enc_img, channel_axis=2, data_range=255, win_size=win_size)
        )

        abs_diff = np.abs(orig_img.astype(np.int16) - enc_img.astype(np.int16))
        max_channel_diff = abs_diff.max(axis=2)
        max_px_diff = int(max_channel_diff.max()) if max_channel_diff.size else 0

        diff_mask = max_channel_diff > diff_pixel_threshold
        diff_px_count = int(diff_mask.sum())
        diff_px_pct = float(diff_px_count / diff_mask.size * 100.0) if diff_mask.size else 0.0

        page_passed = (page_ssim >= ssim_threshold) and (not dim_mismatch)

        overlay_path_str: Optional[str] = None
        sbs_path_str: Optional[str] = None
        overlay_b64: Optional[str] = None
        sbs_b64: Optional[str] = None

        if save_all_overlays or not page_passed:
            overlay_img = _make_diff_overlay(orig_img, diff_mask)
            sbs_img = _make_side_by_side(orig_img, enc_img, overlay_img)

            overlay_file = diffs_dir / f"page_{idx + 1:03d}_diff.png"
            sbs_file = diffs_dir / f"page_{idx + 1:03d}_side_by_side.png"
            Image.fromarray(overlay_img).save(overlay_file)
            Image.fromarray(sbs_img).save(sbs_file)

            overlay_path_str = str(overlay_file)
            sbs_path_str = str(sbs_file)

            if include_base64:
                overlay_b64 = _image_to_base64_png(overlay_img)
                sbs_b64 = _image_to_base64_png(sbs_img)

        if not page_passed and diff_px_count > 0:
            offending = _locate_offending_paragraphs(
                pdf_path=orig_pdf,
                page_index=idx,
                diff_mask=diff_mask,
                dpi=dpi,
            )
            all_offending.extend(offending)

        page_results.append(
            PageDiffResult(
                page_number=idx + 1,
                passed=page_passed,
                ssim=round(page_ssim, 6),
                max_pixel_diff=max_px_diff,
                diff_pixel_count=diff_px_count,
                diff_pixel_percent=round(diff_px_pct, 6),
                original_size=(orig_w, orig_h),
                encoded_size=(enc_w, enc_h),
                dimension_mismatch=dim_mismatch,
                diff_overlay_path=overlay_path_str,
                side_by_side_path=sbs_path_str,
                diff_overlay_base64=overlay_b64,
                side_by_side_base64=sbs_b64,
            )
        )

    ssim_values = [p.ssim for p in page_results]
    min_ssim = min(ssim_values) if ssim_values else 0.0
    mean_ssim = float(sum(ssim_values) / len(ssim_values)) if ssim_values else 0.0
    overall_max_diff = max((p.max_pixel_diff for p in page_results), default=0)

    overall_passed = (
        page_count_match
        and orig_count > 0
        and all(p.passed for p in page_results)
    )

    return VisualDiffReport(
        passed=overall_passed,
        engine=selected_engine,
        dpi=dpi,
        ssim_threshold=ssim_threshold,
        diff_pixel_threshold=diff_pixel_threshold,
        original_pdf_path=orig_pdf,
        encoded_pdf_path=enc_pdf,
        original_page_count=orig_count,
        encoded_page_count=enc_count,
        page_count_match=page_count_match,
        min_ssim=round(min_ssim, 6),
        mean_ssim=round(mean_ssim, 6),
        max_pixel_diff=overall_max_diff,
        pages=page_results,
        offending_paragraphs=all_offending,
    )
