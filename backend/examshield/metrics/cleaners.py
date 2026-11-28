"""Section 8b Adversarial Cleaner Suite (Routes 1-13 + Chained Cleaners) & Leak Matrix."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from examshield.metrics.llm_test import LLMTestConfig, run_llm_confusion_test
from examshield.metrics.normalization import (
    confusable_skeleton,
    normalize_nfc,
    normalize_nfkc,
    strip_default_ignorables,
)
from examshield.metrics.similarity import compute_similarity_metrics

try:
    from unidecode import unidecode as _unidecode
    _HAS_UNIDECODE = True
except ImportError:  # pragma: no cover
    _unidecode = None
    _HAS_UNIDECODE = False

try:
    from anyascii import anyascii as _anyascii
    _HAS_ANYASCII = True
except ImportError:  # pragma: no cover
    _anyascii = None
    _HAS_ANYASCII = False

try:
    import ftfy as _ftfy
    _HAS_FTFY = True
except ImportError:  # pragma: no cover
    _ftfy = None
    _HAS_FTFY = False


SOFFICE_DEFAULT_PATH = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")

# Balanced / Strong preset pass thresholds (Section 8b)
STRONG_RECOVERY_THRESHOLD = 0.20      # < 20% word recovery
CHAIN_AMPLIFICATION_LIMIT = 0.10      # <= 10 percentage points over best single step

_NON_ASCII_RE = re.compile(r"[^\x00-\x7F]+")
_ONLINE_ZW_REMOVER_RE = re.compile(
    "["
    "\u200b-\u200f"
    "\u202a-\u202e"
    "\u2060-\u206f"
    "\ufeff"
    "\u00ad"
    "\u034f"
    "\u061c"
    "\u180e"
    "\ufe00-\ufe0f"
    "\U000e0000-\U000e007f"
    "\U000e0100-\U000e01ef"
    "]+"
)
_PLAG_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")
_INLINE_WS_RE = re.compile(r"[ \t]+")


# ---------------------------------------------------------------------------
# Individual text cleaner functions (Routes 1-7 + Chained)
# ---------------------------------------------------------------------------

def clean_route_1_nfc(text: str) -> str:
    """Route 1a: Unicode NFC normalization."""
    return normalize_nfc(text)


def clean_route_1_nfkc(text: str) -> str:
    """Route 1b: Unicode NFKC normalization."""
    return normalize_nfkc(text)


def clean_route_2_unidecode(text: str) -> str:
    """Route 2a: unidecode ASCII transliteration."""
    if _HAS_UNIDECODE and _unidecode is not None:
        return _unidecode(text)
    return normalize_nfkc(text).encode("ascii", errors="ignore").decode("ascii")


def clean_route_2_anyascii(text: str) -> str:
    """Route 2b: anyascii ASCII transliteration."""
    if _HAS_ANYASCII and _anyascii is not None:
        return _anyascii(text)
    return normalize_nfkc(text).encode("ascii", errors="ignore").decode("ascii")


def clean_route_3_ftfy(text: str) -> str:
    """Route 3: ftfy.fix_text mojibake & Unicode repair."""
    if _HAS_FTFY and _ftfy is not None:
        return _ftfy.fix_text(text)
    return normalize_nfkc(text)


def clean_route_4_ascii_only(text: str) -> str:
    """Route 4: ASCII-only regex filter removing [^\\x00-\\x7F]."""
    return _NON_ASCII_RE.sub("", text)


def clean_route_5_strip_invisibles(text: str) -> str:
    """Route 5: Remove invisible / control characters, variation selectors, and ZW chars."""
    stripped = strip_default_ignorables(text)
    return _ONLINE_ZW_REMOVER_RE.sub("", stripped)


def clean_route_6_confusable_skeleton(text: str) -> str:
    """Route 6: UTS #39 confusable-skeleton mapping."""
    return confusable_skeleton(text)


def clean_route_7_plagiarism_norm(text: str) -> str:
    """Route 7: Plagiarism pre-processing (lowercase, strip punctuation, collapse spaces)."""
    lowered = text.lower()
    no_punct = _PLAG_PUNCT_RE.sub(" ", lowered)
    return _WHITESPACE_RE.sub(" ", no_punct).strip()


def clean_chain_inv_unidecode_nfkc(text: str) -> str:
    """Chain 1: Route 5 (strip invisibles) -> Route 2 (unidecode) -> Route 1 (NFKC)."""
    return clean_route_1_nfkc(clean_route_2_unidecode(clean_route_5_strip_invisibles(text)))


def clean_chain_inv_skeleton_plag(text: str) -> str:
    """Chain 2: Route 5 (strip invisibles) -> Route 6 (skeleton) -> Route 7 (plagiarism norm)."""
    return clean_route_7_plagiarism_norm(
        clean_route_6_confusable_skeleton(clean_route_5_strip_invisibles(text))
    )


def clean_chain_ftfy_ascii_plag(text: str) -> str:
    """Chain 3: Route 3 (ftfy) -> Route 4 (ASCII-only) -> Route 7 (plagiarism norm)."""
    return clean_route_7_plagiarism_norm(
        clean_route_4_ascii_only(clean_route_3_ftfy(text))
    )


def simulate_browser_copy_paste(text: str) -> str:
    """Simulate browser selection copy-paste whitespace/newline normalization."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_INLINE_WS_RE.sub(" ", line).strip() for line in normalized.split("\n")]
    return "\n".join(lines).strip()


# Registry of deterministic text-only cleaners (Routes 1-7 + 3 chains)
TEXT_CLEANER_SPECS: List[Tuple[str, str, str, Callable[[str], str], Optional[List[str]]]] = [
    ("route_1_nfc", "Route 1a: Unicode NFC", "1", clean_route_1_nfc, None),
    ("route_1_nfkc", "Route 1b: Unicode NFKC", "1", clean_route_1_nfkc, None),
    ("route_2_unidecode", "Route 2a: unidecode transliteration", "2", clean_route_2_unidecode, None),
    ("route_2_anyascii", "Route 2b: anyascii transliteration", "2", clean_route_2_anyascii, None),
    ("route_3_ftfy", "Route 3: ftfy.fix_text", "3", clean_route_3_ftfy, None),
    ("route_4_ascii_only", "Route 4: ASCII-only regex [^\\x00-\\x7F]", "4", clean_route_4_ascii_only, None),
    ("route_5_strip_invisibles", "Route 5: Strip invisible/control chars", "5", clean_route_5_strip_invisibles, None),
    ("route_6_confusable_skeleton", "Route 6: UTS #39 confusable skeleton", "6", clean_route_6_confusable_skeleton, None),
    ("route_7_plagiarism_norm", "Route 7: Plagiarism whitespace/punct norm", "7", clean_route_7_plagiarism_norm, None),
    (
        "chain_inv_unidecode_nfkc",
        "Chain 1: Strip Invisibles -> unidecode -> NFKC",
        "chain",
        clean_chain_inv_unidecode_nfkc,
        ["route_5_strip_invisibles", "route_2_unidecode", "route_1_nfkc"],
    ),
    (
        "chain_inv_skeleton_plag",
        "Chain 2: Strip Invisibles -> Skeleton -> Plagiarism Norm",
        "chain",
        clean_chain_inv_skeleton_plag,
        ["route_5_strip_invisibles", "route_6_confusable_skeleton", "route_7_plagiarism_norm"],
    ),
    (
        "chain_ftfy_ascii_plag",
        "Chain 3: ftfy -> ASCII-only -> Plagiarism Norm",
        "chain",
        clean_chain_ftfy_ascii_plag,
        ["route_3_ftfy", "route_4_ascii_only", "route_7_plagiarism_norm"],
    ),
]

CLEANER_REGISTRY: Dict[str, Callable[[str], str]] = {
    cid: fn for cid, _, _, fn, _ in TEXT_CLEANER_SPECS
}

CHAIN_DEFINITIONS: Dict[str, List[str]] = {
    cid: steps for cid, _, _, _, steps in TEXT_CLEANER_SPECS if steps is not None
}

REQUIRED_STRONG_ROUTES: Tuple[str, ...] = (
    "route_1_nfc",
    "route_1_nfkc",
    "route_2_unidecode",
    "route_2_anyascii",
    "route_3_ftfy",
    "route_4_ascii_only",
    "route_5_strip_invisibles",
    "route_6_confusable_skeleton",
    "route_7_plagiarism_norm",
    "route_10_libreoffice_txt_utf8",
    "route_10_libreoffice_txt_ansi",
    "route_11_browser_copy",
    "chain_inv_unidecode_nfkc",
    "chain_inv_skeleton_plag",
    "chain_ftfy_ascii_plag",
)


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------

@dataclass
class CleanerResult:
    """Evaluation result for a single adversarial cleaner route or chain."""

    cleaner_id: str
    name: str
    route: str
    status: str  # "ok" | "not_run" | "not_protected" | "error"
    word_recovery_rate: Optional[float] = None
    similarity_metrics: Optional[Dict[str, float]] = None
    cleaned_preview: str = ""
    chain_steps: Optional[List[str]] = None
    best_single_step_recovery: Optional[float] = None
    chain_amplification: Optional[float] = None
    passed: Optional[bool] = None
    notes: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cleaner_id": self.cleaner_id,
            "name": self.name,
            "route": self.route,
            "status": self.status,
            "word_recovery_rate": self.word_recovery_rate,
            "word_recovery_pct": (
                round(self.word_recovery_rate * 100.0, 2)
                if self.word_recovery_rate is not None
                else None
            ),
            "similarity_metrics": self.similarity_metrics,
            "cleaned_preview": self.cleaned_preview,
            "chain_steps": self.chain_steps,
            "best_single_step_recovery": self.best_single_step_recovery,
            "chain_amplification": self.chain_amplification,
            "passed": self.passed,
            "notes": self.notes,
            "metadata": self.metadata,
        }


@dataclass
class AdversarialSuiteResult:
    """Full Section 8b Adversarial Cleaner Suite result."""

    results: Dict[str, CleanerResult]
    strong_preset_passed: bool
    max_evaluated_recovery: float
    worst_cleaner_id: Optional[str]
    failure_reasons: List[str] = field(default_factory=list)
    pass_thresholds: Dict[str, float] = field(
        default_factory=lambda: {
            "max_word_recovery": STRONG_RECOVERY_THRESHOLD,
            "max_chain_amplification": CHAIN_AMPLIFICATION_LIMIT,
        }
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "strong_preset_passed": self.strong_preset_passed,
            "max_evaluated_recovery": self.max_evaluated_recovery,
            "max_evaluated_recovery_pct": round(self.max_evaluated_recovery * 100.0, 2),
            "worst_cleaner_id": self.worst_cleaner_id,
            "failure_reasons": list(self.failure_reasons),
            "pass_thresholds": dict(self.pass_thresholds),
            "results": {k: v.to_dict() for k, v in self.results.items()},
        }


# ---------------------------------------------------------------------------
# External document route helpers (Route 8 PDF, Route 10 LibreOffice TXT)
# ---------------------------------------------------------------------------

def _find_soffice(soffice_path: Optional[Union[str, Path]] = None) -> Optional[Path]:
    if soffice_path is not None:
        p = Path(soffice_path)
        return p if p.exists() else None
    if SOFFICE_DEFAULT_PATH.exists():
        return SOFFICE_DEFAULT_PATH
    found = shutil.which("soffice")
    return Path(found) if found else None


def _run_route_8_pdf(
    original: str,
    encoded_docx_path: Optional[Union[str, Path]],
    pdf_extracted_texts: Optional[Dict[str, str]] = None,
    soffice_path: Optional[Union[str, Path]] = None,
) -> CleanerResult:
    """Route 8: PDF export -> text extraction via PyMuPDF / pdfminer / pdftotext."""
    extractors_out: Dict[str, str] = {}

    if pdf_extracted_texts:
        extractors_out.update(pdf_extracted_texts)
    elif encoded_docx_path is not None:
        docx_p = Path(encoded_docx_path)
        if not docx_p.exists():
            return CleanerResult(
                cleaner_id="route_8_pdf_extract",
                name="Route 8: PDF Export -> Text Extraction",
                route="8",
                status="error",
                notes=f"DOCX path does not exist: {docx_p}",
            )

        with tempfile.TemporaryDirectory(prefix="examshield_r8_") as tmpdir:
            tmp_path = Path(tmpdir)
            pdf_path: Optional[Path] = None

            # Prefer examshield.testing.visual_diff.render_docx_to_pdf if available
            try:
                from examshield.testing.visual_diff import render_docx_to_pdf  # type: ignore
                pdf_path = Path(render_docx_to_pdf(docx_p, tmp_path))
            except Exception:
                soffice = _find_soffice(soffice_path)
                if soffice is not None:
                    profile_uri = (tmp_path / "lo_profile").as_uri()
                    cmd = [
                        str(soffice),
                        f"-env:UserInstallation={profile_uri}",
                        "--headless",
                        "--norestore",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        str(tmp_path),
                        str(docx_p),
                    ]
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    candidate = tmp_path / f"{docx_p.stem}.pdf"
                    if proc.returncode == 0 and candidate.exists():
                        pdf_path = candidate

            if pdf_path is None or not pdf_path.exists():
                return CleanerResult(
                    cleaner_id="route_8_pdf_extract",
                    name="Route 8: PDF Export -> Text Extraction",
                    route="8",
                    status="error",
                    notes="Failed to render DOCX to PDF via LibreOffice.",
                )

            # Extract with examshield.testing.parsers when available, else direct libraries
            try:
                from examshield.testing import parsers as _testing_parsers  # type: ignore

                for label, fn_name in (
                    ("pymupdf", "extract_pdf_pymupdf"),
                    ("pdfminer", "extract_pdf_pdfminer"),
                    ("pdftotext", "extract_pdf_pdftotext"),
                ):
                    fn = getattr(_testing_parsers, fn_name, None)
                    if callable(fn):
                        try:
                            text_out = fn(pdf_path)
                            if text_out is not None:
                                extractors_out[label] = str(text_out)
                        except Exception:
                            pass
            except Exception:
                pass

            if "pymupdf" not in extractors_out:
                try:
                    import fitz  # type: ignore

                    with fitz.open(str(pdf_path)) as doc:
                        extractors_out["pymupdf"] = "\n".join(page.get_text("text") for page in doc)
                except Exception:
                    pass

            if "pdfminer" not in extractors_out:
                try:
                    from pdfminer.high_level import extract_text as _pdfminer_extract  # type: ignore

                    extractors_out["pdfminer"] = _pdfminer_extract(str(pdf_path))
                except Exception:
                    pass

            if "pdftotext" not in extractors_out and shutil.which("pdftotext"):
                try:
                    proc = subprocess.run(
                        ["pdftotext", str(pdf_path), "-"],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=60,
                    )
                    if proc.returncode == 0:
                        extractors_out["pdftotext"] = proc.stdout
                except Exception:
                    pass
    else:
        return CleanerResult(
            cleaner_id="route_8_pdf_extract",
            name="Route 8: PDF Export -> Text Extraction",
            route="8",
            status="not_run",
            notes="No encoded_docx_path or pdf_extracted_texts supplied.",
        )

    if not extractors_out:
        return CleanerResult(
            cleaner_id="route_8_pdf_extract",
            name="Route 8: PDF Export -> Text Extraction",
            route="8",
            status="error",
            notes="PDF was created but no PDF text extractor succeeded.",
        )

    per_extractor: Dict[str, Dict[str, Any]] = {}
    worst_name = ""
    worst_metrics: Optional[Dict[str, float]] = None
    worst_text = ""

    for ext_name, ext_text in extractors_out.items():
        sim = compute_similarity_metrics(original, ext_text)
        per_extractor[ext_name] = {
            "word_recovery_rate": sim["word_recovery_rate"],
            "similarity_metrics": sim,
        }
        if worst_metrics is None or sim["word_recovery_rate"] > worst_metrics["word_recovery_rate"]:
            worst_name = ext_name
            worst_metrics = sim
            worst_text = ext_text

    assert worst_metrics is not None
    rec = worst_metrics["word_recovery_rate"]
    return CleanerResult(
        cleaner_id="route_8_pdf_extract",
        name="Route 8: PDF Export -> Text Extraction",
        route="8",
        status="ok",
        word_recovery_rate=rec,
        similarity_metrics=worst_metrics,
        cleaned_preview=worst_text[:300],
        passed=rec < STRONG_RECOVERY_THRESHOLD,
        notes=f"Worst-case PDF extractor: {worst_name}",
        metadata={"worst_extractor": worst_name, "extractors": per_extractor},
    )


def _run_route_10_libreoffice_txt(
    original: str,
    encoded: str,
    encoded_docx_path: Optional[Union[str, Path]],
    libreoffice_txt_utf8: Optional[str] = None,
    libreoffice_txt_ansi: Optional[str] = None,
    soffice_path: Optional[Union[str, Path]] = None,
) -> Tuple[CleanerResult, CleanerResult]:
    """Route 10: LibreOffice headless 'Save as plain text' (UTF-8 and ANSI/cp1252)."""
    utf8_text = libreoffice_txt_utf8
    ansi_text = libreoffice_txt_ansi
    simulated = False

    if (utf8_text is None or ansi_text is None) and encoded_docx_path is not None:
        docx_p = Path(encoded_docx_path)
        soffice = _find_soffice(soffice_path)
        if docx_p.exists() and soffice is not None:
            with tempfile.TemporaryDirectory(prefix="examshield_r10_") as tmpdir:
                tmp_path = Path(tmpdir)
                profile_uri = (tmp_path / "lo_profile").as_uri()
                cmd = [
                    str(soffice),
                    f"-env:UserInstallation={profile_uri}",
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "txt:Text (encoded):UTF8",
                    "--outdir",
                    str(tmp_path),
                    str(docx_p),
                ]
                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    txt_file = tmp_path / f"{docx_p.stem}.txt"
                    if proc.returncode != 0 or not txt_file.exists():
                        # Fallback to generic --convert-to txt
                        cmd_fallback = [
                            str(soffice),
                            f"-env:UserInstallation={profile_uri}",
                            "--headless",
                            "--norestore",
                            "--convert-to",
                            "txt",
                            "--outdir",
                            str(tmp_path),
                            str(docx_p),
                        ]
                        subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=120)
                    if txt_file.exists():
                        raw_utf8 = txt_file.read_text(encoding="utf-8", errors="replace")
                        if utf8_text is None:
                            utf8_text = raw_utf8
                        if ansi_text is None:
                            ansi_text = raw_utf8.encode("cp1252", errors="ignore").decode("cp1252")
                except Exception:
                    pass

    if utf8_text is None:
        utf8_text = encoded.encode("utf-8", errors="ignore").decode("utf-8")
        simulated = True
    if ansi_text is None:
        ansi_text = encoded.encode("cp1252", errors="ignore").decode("cp1252")
        simulated = True

    sim_utf8 = compute_similarity_metrics(original, utf8_text)
    sim_ansi = compute_similarity_metrics(original, ansi_text)

    res_utf8 = CleanerResult(
        cleaner_id="route_10_libreoffice_txt_utf8",
        name="Route 10a: LibreOffice Save as Text (UTF-8)",
        route="10",
        status="ok",
        word_recovery_rate=sim_utf8["word_recovery_rate"],
        similarity_metrics=sim_utf8,
        cleaned_preview=utf8_text[:300],
        passed=sim_utf8["word_recovery_rate"] < STRONG_RECOVERY_THRESHOLD,
        notes="Simulated UTF-8 plain text export (no DOCX supplied)." if simulated else "LibreOffice headless UTF-8 export.",
        metadata={"simulated": simulated, "encoding": "utf-8"},
    )
    res_ansi = CleanerResult(
        cleaner_id="route_10_libreoffice_txt_ansi",
        name="Route 10b: LibreOffice Save as Text (ANSI/cp1252)",
        route="10",
        status="ok",
        word_recovery_rate=sim_ansi["word_recovery_rate"],
        similarity_metrics=sim_ansi,
        cleaned_preview=ansi_text[:300],
        passed=sim_ansi["word_recovery_rate"] < STRONG_RECOVERY_THRESHOLD,
        notes="Simulated ANSI/cp1252 plain text export (no DOCX supplied)." if simulated else "LibreOffice headless ANSI/cp1252 export.",
        metadata={"simulated": simulated, "encoding": "cp1252"},
    )
    return res_utf8, res_ansi


# ---------------------------------------------------------------------------
# Pass-rule evaluation & main suite runner
# ---------------------------------------------------------------------------

def is_strong_preset(suite_result: Union[AdversarialSuiteResult, Dict[str, Any]]) -> bool:
    """Return True ONLY if all Section 8b Balanced/Strong preset pass rules hold.

    Pass rules:
      1. Every route in Routes 1-7 and 10-11 (alone AND all 3 chains) must be
         executed (``status == "ok"``) and achieve ``word_recovery_rate < 0.20``.
      2. No chained cleaner may exceed its best single constituent step by more
         than 10 percentage points (``0.10``).
    """
    if isinstance(suite_result, AdversarialSuiteResult):
        results_map = {k: v.to_dict() for k, v in suite_result.results.items()}
    else:
        results_map = suite_result.get("results", {})

    for cid in REQUIRED_STRONG_ROUTES:
        entry = results_map.get(cid)
        if not entry or entry.get("status") != "ok":
            return False
        rec = entry.get("word_recovery_rate")
        if rec is None or rec >= STRONG_RECOVERY_THRESHOLD:
            return False

    for chain_id, step_ids in CHAIN_DEFINITIONS.items():
        chain_entry = results_map.get(chain_id)
        if not chain_entry or chain_entry.get("status") != "ok":
            return False
        chain_rec = chain_entry.get("word_recovery_rate")
        if chain_rec is None:
            return False
        step_recs = [
            results_map[sid]["word_recovery_rate"]
            for sid in step_ids
            if sid in results_map and results_map[sid].get("word_recovery_rate") is not None
        ]
        if len(step_recs) != len(step_ids):
            return False
        best_step = max(step_recs)
        if (chain_rec - best_step) > (CHAIN_AMPLIFICATION_LIMIT + 1e-9):
            return False

    return True


def run_adversarial_cleaner_suite(
    original: str,
    encoded: str,
    *,
    encoded_docx_path: Optional[Union[str, Path]] = None,
    pdf_extracted_texts: Optional[Dict[str, str]] = None,
    google_docs_text: Optional[str] = None,
    libreoffice_txt_utf8: Optional[str] = None,
    libreoffice_txt_ansi: Optional[str] = None,
    browser_copy_text: Optional[str] = None,
    llm_config: Optional[LLMTestConfig] = None,
    soffice_path: Optional[Union[str, Path]] = None,
) -> AdversarialSuiteResult:
    """Execute the complete Section 8b Adversarial Cleaner Suite (Routes 1-13 + chains)."""
    results: Dict[str, CleanerResult] = {}

    # Routes 1-7 and 3 chained cleaners
    for cid, name, route, fn, chain_steps in TEXT_CLEANER_SPECS:
        cleaned = fn(encoded)
        sim = compute_similarity_metrics(original, cleaned)
        rec = sim["word_recovery_rate"]
        results[cid] = CleanerResult(
            cleaner_id=cid,
            name=name,
            route=route,
            status="ok",
            word_recovery_rate=rec,
            similarity_metrics=sim,
            cleaned_preview=cleaned[:300],
            chain_steps=list(chain_steps) if chain_steps else None,
            passed=rec < STRONG_RECOVERY_THRESHOLD,
        )

    # Populate chain amplification diagnostics
    for chain_id, step_ids in CHAIN_DEFINITIONS.items():
        chain_res = results[chain_id]
        step_recs = [
            results[sid].word_recovery_rate
            for sid in step_ids
            if sid in results and results[sid].word_recovery_rate is not None
        ]
        if step_recs and chain_res.word_recovery_rate is not None:
            best_step = max(step_recs)
            amp = round(chain_res.word_recovery_rate - best_step, 6)
            chain_res.best_single_step_recovery = best_step
            chain_res.chain_amplification = amp
            chain_res.passed = bool(
                chain_res.word_recovery_rate < STRONG_RECOVERY_THRESHOLD
                and amp <= (CHAIN_AMPLIFICATION_LIMIT + 1e-9)
            )

    # Route 8: PDF export -> text extraction
    results["route_8_pdf_extract"] = _run_route_8_pdf(
        original=original,
        encoded_docx_path=encoded_docx_path,
        pdf_extracted_texts=pdf_extracted_texts,
        soffice_path=soffice_path,
    )

    # Route 9: Google Docs import -> export .txt
    if google_docs_text is not None:
        sim_gdocs = compute_similarity_metrics(original, google_docs_text)
        rec_gdocs = sim_gdocs["word_recovery_rate"]
        results["route_9_google_docs"] = CleanerResult(
            cleaner_id="route_9_google_docs",
            name="Route 9: Google Docs Import -> Export .txt",
            route="9",
            status="ok",
            word_recovery_rate=rec_gdocs,
            similarity_metrics=sim_gdocs,
            cleaned_preview=google_docs_text[:300],
            passed=rec_gdocs < STRONG_RECOVERY_THRESHOLD,
        )
    else:
        results["route_9_google_docs"] = CleanerResult(
            cleaner_id="route_9_google_docs",
            name="Route 9: Google Docs Import -> Export .txt",
            route="9",
            status="not_run",
            notes="Manual/external route; supply google_docs_text to score.",
        )

    # Route 10: LibreOffice headless plain text (UTF-8 + ANSI/cp1252)
    r10_utf8, r10_ansi = _run_route_10_libreoffice_txt(
        original=original,
        encoded=encoded,
        encoded_docx_path=encoded_docx_path,
        libreoffice_txt_utf8=libreoffice_txt_utf8,
        libreoffice_txt_ansi=libreoffice_txt_ansi,
        soffice_path=soffice_path,
    )
    results[r10_utf8.cleaner_id] = r10_utf8
    results[r10_ansi.cleaner_id] = r10_ansi

    # Route 11: Browser copy-paste
    r11_simulated = browser_copy_text is None
    r11_text = browser_copy_text if browser_copy_text is not None else simulate_browser_copy_paste(encoded)
    sim_r11 = compute_similarity_metrics(original, r11_text)
    rec_r11 = sim_r11["word_recovery_rate"]
    results["route_11_browser_copy"] = CleanerResult(
        cleaner_id="route_11_browser_copy",
        name="Route 11: Browser Copy-Paste",
        route="11",
        status="ok",
        word_recovery_rate=rec_r11,
        similarity_metrics=sim_r11,
        cleaned_preview=r11_text[:300],
        passed=rec_r11 < STRONG_RECOVERY_THRESHOLD,
        notes="Simulated browser clipboard text (no Playwright text supplied)." if r11_simulated else "Playwright browser copy-paste capture.",
        metadata={"simulated": r11_simulated},
    )

    # Route 12: Opt-in LLM confusion test
    llm_res = run_llm_confusion_test(original, encoded, llm_config)
    if llm_res.status == "ok":
        results["route_12_llm"] = CleanerResult(
            cleaner_id="route_12_llm",
            name=f"Route 12: Opt-in LLM ({llm_res.provider}/{llm_res.model})",
            route="12",
            status="ok",
            word_recovery_rate=llm_res.transcription_word_recovery,
            cleaned_preview=llm_res.transcription_output[:300],
            passed=not llm_res.flagged,
            notes=llm_res.warning or "Model transcription recovery <= 50%.",
            metadata=llm_res.to_dict(),
        )
    else:
        results["route_12_llm"] = CleanerResult(
            cleaner_id="route_12_llm",
            name="Route 12: Opt-in LLM Confusion Test",
            route="12",
            status=llm_res.status,
            notes=llm_res.error or "Not run (opt-in disabled or no API key provided).",
            metadata=llm_res.to_dict(),
        )

    # Route 13: Screenshot -> OCR / Vision LLM (always not_protected)
    results["route_13_ocr_vision"] = CleanerResult(
        cleaner_id="route_13_ocr_vision",
        name="Route 13: Screenshot -> OCR / Vision LLM",
        route="13",
        status="not_protected",
        word_recovery_rate=None,
        passed=False,
        notes=(
            "Not protected by design: visual rendering remains identical for human "
            "readers, so screenshots can be read by OCR or Vision LLMs."
        ),
    )

    # Aggregate pass/fail diagnostics
    failure_reasons: List[str] = []
    max_rec = 0.0
    worst_id: Optional[str] = None

    for cid in REQUIRED_STRONG_ROUTES:
        res = results.get(cid)
        if res is None or res.status != "ok" or res.word_recovery_rate is None:
            failure_reasons.append(f"{cid}: did not complete (status={res.status if res else 'missing'}).")
            continue
        if res.word_recovery_rate >= max_rec:
            max_rec = res.word_recovery_rate
            worst_id = cid
        if res.word_recovery_rate >= STRONG_RECOVERY_THRESHOLD:
            failure_reasons.append(
                f"{cid}: word recovery {res.word_recovery_rate * 100:.1f}% >= {STRONG_RECOVERY_THRESHOLD * 100:.0f}% limit."
            )

    for chain_id, step_ids in CHAIN_DEFINITIONS.items():
        res = results[chain_id]
        if res.chain_amplification is not None and res.chain_amplification > (CHAIN_AMPLIFICATION_LIMIT + 1e-9):
            failure_reasons.append(
                f"{chain_id}: chain amplification +{res.chain_amplification * 100:.1f}pp exceeds "
                f"+{CHAIN_AMPLIFICATION_LIMIT * 100:.0f}pp limit over best single step "
                f"({(res.best_single_step_recovery or 0.0) * 100:.1f}%)."
            )

    suite = AdversarialSuiteResult(
        results=results,
        strong_preset_passed=False,
        max_evaluated_recovery=round(max_rec, 6),
        worst_cleaner_id=worst_id,
        failure_reasons=failure_reasons,
    )
    suite.strong_preset_passed = is_strong_preset(suite)
    return suite


# ---------------------------------------------------------------------------
# Leak Matrix builder (Cleaner x Layer Combination recovery % matrix)
# ---------------------------------------------------------------------------

def build_leak_matrix(
    original: str,
    layer_variants: Dict[str, str],
    *,
    include_routes_10_11: bool = True,
) -> Dict[str, Any]:
    """Build a cleaner x layer-combination word-recovery % matrix for UI & reports.

    Parameters
    ----------
    original:
        Original unencoded plain text.
    layer_variants:
        Mapping from layer combination label (e.g. ``"A_only"``, ``"B_only"``,
        ``"C_only"``, ``"A+B"``, ``"A+C"``, ``"B+C"``, ``"A+B+C"``) to its
        encoded text string.
    include_routes_10_11:
        If True, includes simulated Route 10 (UTF-8, ANSI) and Route 11 rows
        alongside Routes 1-7 and the 3 chains.

    Returns
    -------
    Dict with keys: ``layers``, ``cleaners``, ``matrix``, ``rows``, ``layer_summary``.
    """
    layer_names = list(layer_variants.keys())
    suites: Dict[str, AdversarialSuiteResult] = {
        layer_name: run_adversarial_cleaner_suite(original, enc_text)
        for layer_name, enc_text in layer_variants.items()
    }

    selected_cleaners: List[str] = [cid for cid, _, _, _, _ in TEXT_CLEANER_SPECS]
    if include_routes_10_11:
        selected_cleaners.extend(
            [
                "route_10_libreoffice_txt_utf8",
                "route_10_libreoffice_txt_ansi",
                "route_11_browser_copy",
            ]
        )

    matrix: Dict[str, Dict[str, float]] = {}
    rows: List[Dict[str, Any]] = []
    cleaners_meta: List[Dict[str, str]] = []

    for cid in selected_cleaners:
        sample_res = next(
            (s.results[cid] for s in suites.values() if cid in s.results),
            None,
        )
        cname = sample_res.name if sample_res else cid
        croute = sample_res.route if sample_res else ""
        cleaners_meta.append({"cleaner_id": cid, "name": cname, "route": croute})

        row_values: Dict[str, float] = {}
        for layer_name in layer_names:
            res = suites[layer_name].results.get(cid)
            rate = res.word_recovery_rate if (res and res.word_recovery_rate is not None) else 0.0
            row_values[layer_name] = round(rate * 100.0, 2)

        matrix[cid] = row_values
        rows.append(
            {
                "cleaner_id": cid,
                "name": cname,
                "route": croute,
                "recovery_pct": row_values,
            }
        )

    layer_summary: Dict[str, Dict[str, Any]] = {}
    for layer_name, suite in suites.items():
        layer_summary[layer_name] = {
            "strong_preset_passed": suite.strong_preset_passed,
            "max_recovery_pct": round(suite.max_evaluated_recovery * 100.0, 2),
            "worst_cleaner_id": suite.worst_cleaner_id,
            "failure_count": len(suite.failure_reasons),
        }

    return {
        "layers": layer_names,
        "cleaners": cleaners_meta,
        "matrix": matrix,
        "rows": rows,
        "layer_summary": layer_summary,
    }
