"""Blind Eyes FastAPI backend application.

Provides REST endpoints for:
  - Health & preset discovery (`/api/health`, `/api/presets`)
  - Single & batch `.docx`/`.docm` upload & inspection (`/api/upload`)
  - Non-destructive encoding with similarity/token/normalization metrics (`/api/sessions/{id}/encode`)
  - Visual-diff PDF/PNG rendering & per-page image serving (`/api/sessions/{id}/preview`)
  - Structural, multi-parser, Section 8b robustness suite & leak-matrix testing (`/api/sessions/{id}/test`)
  - Strictly opt-in Route 12 LLM extraction test (`/api/sessions/{id}/llm-test`)
  - Artifact downloads: encoded `.docx`, `.key.json`, accessible original `.docx`, HTML/JSON reports
  - Reversible decoding (`/api/decode`)
  - Automatic background session purging + manual session deletion (`DELETE /api/sessions/{id}`)
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import datetime as dt
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from blindeyes import __version__
from blindeyes.config import (
    DEFAULT_CS_WORD_SWAPS,
    PROPRIETARY_TO_OPEN_FONT,
    EncodeConfig,
    LayerAConfig,
    LayerBConfig,
    LayerCConfig,
    LayerDConfig,
    LayerEConfig,
    PresetName,
    get_output_suffix,
    get_preset_config,
)
from blindeyes.metrics.cleaners import (
    build_recovery_matrix,
    run_robustness_cleaner_suite,
)
from blindeyes.metrics.llm_test import LLMTestConfig, run_llm_extraction_test
from blindeyes.metrics.normalization import compute_normalization_resistance
from blindeyes.metrics.similarity import compute_similarity_metrics
from blindeyes.metrics.tokens import compute_token_metrics
from blindeyes.ooxml.highlight_targeter import (
    HighlightExtractionResult,
    compute_highlight_coverage,
    extract_pdf_highlights,
)
from blindeyes.ooxml.processor import (
    DocxFormatError,
    decode_docx,
    encode_docx,
    extract_plain_text,
    inspect_docx,
)
from blindeyes.testing.parsers import extract_all_docx
from blindeyes.testing.report import (
    HONEST_LIMITATIONS,
    VIEWER_COMPATIBILITY_MATRIX,
    generate_html_report,
    generate_json_report,
)
from blindeyes.testing.structural import validate_structural_integrity
from blindeyes.testing.visual_diff import (
    compare_documents_visually,
    find_libreoffice,
    is_word_available,
    rasterize_pdf,
    render_docx_to_pdf,
)


# ---------------------------------------------------------------------------
# Session Store & Auto-Purge
# ---------------------------------------------------------------------------

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ALLOWED_EXTENSIONS = {".docx", ".docm"}


def _sanitize_filename(name: Optional[str]) -> str:
    raw = Path(name or "document.docx").name
    cleaned = _SAFE_FILENAME_RE.sub("_", raw).strip("._")
    if not cleaned:
        cleaned = "document.docx"
    ext = Path(cleaned).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        cleaned = f"{cleaned}.docx"
    return cleaned


def _get_purge_minutes() -> int:
    try:
        val = int(os.environ.get("BLINDEYES_PURGE_MINUTES", "30"))
        return max(1, val)
    except ValueError:
        return 30


class SessionFileRecord(BaseModel):
    file_id: str
    filename: str
    original_path: str
    encoded_path: Optional[str] = None
    encoded_pdf_path: Optional[str] = None
    key_path: Optional[str] = None
    target_pdf_path: Optional[str] = None
    target_highlights: Optional[Dict[str, Any]] = None
    target_coverage: Optional[Dict[str, Any]] = None
    report_html_path: Optional[str] = None
    report_json_path: Optional[str] = None
    preview_dir: Optional[str] = None
    inspection: Dict[str, Any] = Field(default_factory=dict)
    last_encode_config: Optional[Dict[str, Any]] = None
    last_encode_result: Optional[Dict[str, Any]] = None
    last_visual_report: Optional[Dict[str, Any]] = None
    last_test_report: Optional[Dict[str, Any]] = None


class SessionRecord(BaseModel):
    session_id: str
    workspace_dir: str
    created_at: float
    last_accessed: float
    files: Dict[str, SessionFileRecord] = Field(default_factory=dict)
    restored_files: Dict[str, Dict[str, str]] = Field(default_factory=dict)


class SessionManager:
    """In-memory index backed by an isolated temporary workspace root."""

    def __init__(self, root_dir: Optional[str] = None) -> None:
        self.root_dir = Path(
            root_dir or os.environ.get("BLINDEYES_WORKSPACE_DIR") or tempfile.mkdtemp(prefix="blindeyes_sessions_")
        )
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.sessions: Dict[str, SessionRecord] = {}
        self.decoded_artifacts: Dict[str, Dict[str, Any]] = {}

    def create_session(self) -> SessionRecord:
        sid = uuid.uuid4().hex[:16]
        ws = self.root_dir / sid
        ws.mkdir(parents=True, exist_ok=True)
        now = dt.datetime.now(dt.timezone.utc).timestamp()
        rec = SessionRecord(
            session_id=sid,
            workspace_dir=str(ws),
            created_at=now,
            last_accessed=now,
        )
        self.sessions[sid] = rec
        return rec

    def get_session(self, session_id: str) -> SessionRecord:
        rec = self.sessions.get(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found or expired.")
        rec.last_accessed = dt.datetime.now(dt.timezone.utc).timestamp()
        return rec

    def get_file(self, session: SessionRecord, file_id: Optional[str] = None) -> SessionFileRecord:
        if not session.files:
            raise HTTPException(status_code=400, detail="Session has no uploaded files.")
        if file_id is None:
            return next(iter(session.files.values()))
        f = session.files.get(file_id)
        if f is None:
            raise HTTPException(status_code=404, detail=f"File '{file_id}' not found in session '{session.session_id}'.")
        return f

    def delete_session(self, session_id: str) -> bool:
        rec = self.sessions.pop(session_id, None)
        if rec is None:
            return False
        shutil.rmtree(rec.workspace_dir, ignore_errors=True)
        return True

    def purge_expired(self, max_age_minutes: Optional[int] = None) -> int:
        ttl_sec = (max_age_minutes or _get_purge_minutes()) * 60
        now = dt.datetime.now(dt.timezone.utc).timestamp()
        expired_sids = [
            sid for sid, rec in list(self.sessions.items())
            if (now - rec.last_accessed) > ttl_sec
        ]
        for sid in expired_sids:
            self.delete_session(sid)

        expired_decodes = [
            rid for rid, info in list(self.decoded_artifacts.items())
            if (now - float(info.get("created_at", 0.0))) > ttl_sec
        ]
        for rid in expired_decodes:
            info = self.decoded_artifacts.pop(rid, None)
            if info and info.get("dir"):
                shutil.rmtree(info["dir"], ignore_errors=True)

        return len(expired_sids) + len(expired_decodes)


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class EncodeRequest(EncodeConfig):
    """Accepts all EncodeConfig fields plus optional file_id for single-file targeting."""

    file_id: Optional[str] = Field(default=None, description="Optional file_id; encodes all session files if omitted")


class PreviewRequest(BaseModel):
    file_id: Optional[str] = None
    engine: str = Field(default="libreoffice", description="'libreoffice' or 'word'")
    dpi: int = Field(default=150, ge=72, le=300)
    ssim_threshold: float = Field(default=0.999, ge=0.5, le=1.0)
    include_base64: bool = False


class TestRequest(BaseModel):
    file_id: Optional[str] = None
    include_recovery_matrix: bool = True
    run_visual_if_missing: bool = False
    engine: str = Field(default="libreoffice", description="'libreoffice' or 'word'")


class LLMTestRequest(BaseModel):
    opt_in: bool = False
    provider: str = Field(default="openai", description="'openai', 'anthropic', or 'gemini'")
    api_key: str = Field(default="")
    model: Optional[str] = None
    question_number: int = Field(default=1, ge=1)
    file_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------


def _build_download_urls(
    session_id: str,
    file_id: str,
    has_reports: bool = False,
    has_encoded_pdf: bool = False,
) -> Dict[str, Optional[str]]:
    base = f"/api/sessions/{session_id}/download/{file_id}"
    return {
        "encoded": f"{base}/encoded",
        "encoded_pdf": f"{base}/encoded_pdf" if has_encoded_pdf else None,
        "key": f"{base}/key",
        "accessible": f"{base}/accessible",
        "report_html": f"{base}/report_html" if has_reports else None,
        "report_json": f"{base}/report_json" if has_reports else None,
    }


def _compute_recovery_matrix_for_file(
    original_path: str,
    base_config: EncodeConfig,
    seed: int,
) -> Dict[str, Any]:
    """Encode original_path under 5 layer combinations (A, B, C, A+C, A+B+C) and build recovery matrix."""
    orig_text = extract_plain_text(original_path)

    combos = {
        "A": EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=seed,
            layer_a=LayerAConfig(
                enabled=True,
                intensity=max(base_config.layer_a.intensity, 0.90),
                chunk_mode=base_config.layer_a.chunk_mode,
                bidi_mode=base_config.layer_a.bidi_mode,
                min_word_length=base_config.layer_a.min_word_length,
            ),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=False),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=base_config.scope,
            extra_font_dirs=base_config.extra_font_dirs,
        ),
        "B": EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(
                enabled=True,
                intensity=max(base_config.layer_b.intensity, 0.70),
                selectors_per_letter=base_config.layer_b.selectors_per_letter,
                use_supplemental_plane=base_config.layer_b.use_supplemental_plane,
            ),
            layer_c=LayerCConfig(enabled=False),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=base_config.scope,
            extra_font_dirs=base_config.extra_font_dirs,
        ),
        "C": EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(
                enabled=True,
                intensity=max(base_config.layer_c.intensity, 0.75),
                enable_homoglyphs=True,
                enable_zero_width=True,
                zero_width_rate=base_config.layer_c.zero_width_rate,
            ),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=base_config.scope,
            extra_font_dirs=base_config.extra_font_dirs,
        ),
        "A+C": EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=seed,
            layer_a=LayerAConfig(
                enabled=True,
                intensity=max(base_config.layer_a.intensity, 0.90),
                chunk_mode=base_config.layer_a.chunk_mode,
                bidi_mode=base_config.layer_a.bidi_mode,
                min_word_length=base_config.layer_a.min_word_length,
            ),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(
                enabled=True,
                intensity=max(base_config.layer_c.intensity, 0.75),
                enable_homoglyphs=True,
                enable_zero_width=True,
                zero_width_rate=base_config.layer_c.zero_width_rate,
            ),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=base_config.scope,
            extra_font_dirs=base_config.extra_font_dirs,
        ),
        "A+B+C": EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=seed,
            layer_a=LayerAConfig(
                enabled=True,
                intensity=max(base_config.layer_a.intensity, 0.90),
                chunk_mode=base_config.layer_a.chunk_mode,
                bidi_mode=base_config.layer_a.bidi_mode,
                min_word_length=base_config.layer_a.min_word_length,
            ),
            layer_b=LayerBConfig(
                enabled=True,
                intensity=max(base_config.layer_b.intensity, 0.70),
                selectors_per_letter=base_config.layer_b.selectors_per_letter,
                use_supplemental_plane=base_config.layer_b.use_supplemental_plane,
            ),
            layer_c=LayerCConfig(
                enabled=True,
                intensity=max(base_config.layer_c.intensity, 0.75),
                enable_homoglyphs=True,
                enable_zero_width=True,
                zero_width_rate=base_config.layer_c.zero_width_rate,
            ),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=base_config.scope,
            extra_font_dirs=base_config.extra_font_dirs,
        ),
    }

    layer_variants: Dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="blindeyes_leak_") as tmpdir:
        for label, cfg in combos.items():
            out_docx = str(Path(tmpdir) / f"variant_{label.replace('+', '_')}.docx")
            encode_docx(original_path, out_docx, cfg)
            layer_variants[label] = extract_plain_text(out_docx)

    return build_recovery_matrix(orig_text, layer_variants, include_routes_10_11=True)


# ---------------------------------------------------------------------------
# FastAPI App Factory
# ---------------------------------------------------------------------------


def create_app(workspace_dir: Optional[str] = None) -> FastAPI:
    manager = SessionManager(root_dir=workspace_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async def _purge_loop() -> None:
            while True:
                try:
                    await asyncio.sleep(60)
                    manager.purge_expired()
                except asyncio.CancelledError:
                    break
                except Exception:
                    pass

        task = asyncio.create_task(_purge_loop())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    application = FastAPI(
        title="Blind Eyes API",
        version=__version__,
        description=(
            "Document-fidelity research API: reversible OOXML transforms, embedded-font "
            "experiments, rendering verification and text-extraction profiling for .docx files."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.state.session_manager = manager

    # ------------------------------------------------------------------
    # GET /api/health
    # ------------------------------------------------------------------
    @application.get("/api/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "libreoffice": find_libreoffice() is not None,
            "word": is_word_available(),
            "version": __version__,
        }

    # ------------------------------------------------------------------
    # GET /api/presets
    # ------------------------------------------------------------------
    @application.get("/api/presets")
    def presets() -> Dict[str, Any]:
        preset_map = {
            p.value: get_preset_config(p).model_dump()
            for p in (
                PresetName.LIGHT,
                PresetName.BALANCED,
                PresetName.MAXIMUM,
                PresetName.SEARCH_PROOF,
                PresetName.VISUAL_EXACT,
                PresetName.VISUAL_EXACT_TARGETED,
                PresetName.PDF_VARIANT,
            )
        }
        return {
            "presets": preset_map,
            "default_cs_word_swaps": [w.model_dump() for w in DEFAULT_CS_WORD_SWAPS],
            "proprietary_to_open_font": PROPRIETARY_TO_OPEN_FONT,
            "viewer_compatibility_matrix": VIEWER_COMPATIBILITY_MATRIX,
            "honest_limitations": HONEST_LIMITATIONS,
        }

    # ------------------------------------------------------------------
    # POST /api/upload
    # ------------------------------------------------------------------
    @application.post("/api/upload")
    async def upload_files(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="No files uploaded.")

        session = manager.create_session()
        uploaded_summaries: List[Dict[str, Any]] = []
        all_font_warnings: List[str] = []
        all_rtl_warnings: List[str] = []
        all_tracked_warnings: List[str] = []
        all_proprietary_suggestions: Dict[str, str] = {}
        all_e2_candidates: List[Dict[str, Any]] = []

        for upload in files:
            safe_name = _sanitize_filename(upload.filename)
            ext = Path(safe_name).suffix.lower()
            if ext not in _ALLOWED_EXTENSIONS:
                manager.delete_session(session.session_id)
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported file extension '{ext}'. Only .docx and .docm are supported.",
                )

            file_id = uuid.uuid4().hex[:12]
            file_dir = Path(session.workspace_dir) / file_id
            file_dir.mkdir(parents=True, exist_ok=True)
            orig_path = file_dir / f"original_{safe_name}"

            data = await upload.read()
            if not data:
                manager.delete_session(session.session_id)
                raise HTTPException(status_code=400, detail=f"Uploaded file '{safe_name}' is empty.")
            orig_path.write_bytes(data)

            try:
                inspection = inspect_docx(str(orig_path))
            except DocxFormatError as exc:
                manager.delete_session(session.session_id)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                manager.delete_session(session.session_id)
                raise HTTPException(status_code=400, detail=f"Failed to inspect '{safe_name}': {exc}") from exc

            rec = SessionFileRecord(
                file_id=file_id,
                filename=safe_name,
                original_path=str(orig_path),
                inspection=inspection,
            )
            session.files[file_id] = rec

            # Aggregate structured warnings
            missing_fonts = inspection.get("missing_fonts", [])
            if missing_fonts:
                all_font_warnings.append(
                    f"{safe_name}: missing system fonts: {', '.join(missing_fonts)}"
                )
            if inspection.get("rtl_run_count", 0) > 0:
                all_rtl_warnings.append(
                    f"{safe_name}: {inspection['rtl_run_count']} RTL run(s) detected; Layer A will skip RTL runs automatically."
                )
            tc = inspection.get("tracked_changes", {})
            if tc.get("has_tracked_changes"):
                all_tracked_warnings.append(
                    f"{safe_name}: tracked changes detected ({tc.get('insertions', 0)} insertions, {tc.get('deletions', 0)} deletions)."
                )
            for prop_font, open_font in inspection.get("proprietary_fonts_needing_open_switch", {}).items():
                all_proprietary_suggestions[prop_font] = open_font
            for cand in inspection.get("e2_candidates", []):
                all_e2_candidates.append({"file_id": file_id, "filename": safe_name, **cand})

            uploaded_summaries.append(
                {
                    "file_id": file_id,
                    "filename": safe_name,
                    "size_bytes": len(data),
                    "inspection": inspection,
                }
            )

        return {
            "session_id": session.session_id,
            "files": uploaded_summaries,
            "font_warnings": all_font_warnings,
            "rtl_warnings": all_rtl_warnings,
            "tracked_changes_warnings": all_tracked_warnings,
            "proprietary_font_suggestions": all_proprietary_suggestions,
            "e2_candidates": all_e2_candidates,
            "purge_minutes": _get_purge_minutes(),
        }

    # ------------------------------------------------------------------
    # DELETE /api/sessions/{session_id}
    # ------------------------------------------------------------------
    @application.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> Dict[str, Any]:
        deleted = manager.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        return {"status": "deleted", "session_id": session_id}

    # ------------------------------------------------------------------
    # POST /api/sessions/{session_id}/target-pdf
    # ------------------------------------------------------------------
    @application.post("/api/sessions/{session_id}/target-pdf")
    async def upload_target_pdf(
        session_id: str,
        file: UploadFile = File(...),
        file_id: Optional[str] = Query(default=None),
        color_mode: str = Query(default="blue"),
    ) -> Dict[str, Any]:
        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, file_id)

        pdf_dir = Path(f_rec.original_path).parent
        pdf_dest = pdf_dir / "mirrored_target.pdf"
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")
        pdf_dest.write_bytes(content)

        try:
            hl = extract_pdf_highlights(str(pdf_dest), color_mode=color_mode)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse highlighted PDF: {exc}") from exc

        f_rec.target_pdf_path = str(pdf_dest)
        f_rec.target_highlights = hl.model_dump()
        return {
            "session_id": session_id,
            "file_id": f_rec.file_id,
            "color_mode": hl.color_mode,
            "total_pages": hl.total_pages,
            "pages_with_highlights": hl.pages_with_highlights,
            "total_pdf_words": hl.total_pdf_words,
            "highlighted_word_count": hl.highlighted_word_count,
            "highlighted_ratio": hl.highlighted_ratio,
            "phrase_count": len(hl.phrases),
            "sample_phrases": hl.phrases[:10],
        }

    # ------------------------------------------------------------------
    # POST /api/sessions/{session_id}/encode
    # ------------------------------------------------------------------
    @application.post("/api/sessions/{session_id}/encode")
    def encode_session(
        session_id: str,
        request: EncodeRequest,
        file_id: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        session = manager.get_session(session_id)
        target_file_id = file_id or request.file_id

        if target_file_id:
            target_files = [manager.get_file(session, target_file_id)]
        else:
            target_files = list(session.files.values())
            if not target_files:
                raise HTTPException(status_code=400, detail="No files in session.")

        encode_cfg = EncodeConfig(**request.model_dump(exclude={"file_id"}))
        encoded_items: List[Dict[str, Any]] = []

        for f_rec in target_files:
            file_dir = Path(f_rec.original_path).parent
            stem = Path(f_rec.filename).stem
            ext = Path(f_rec.filename).suffix or ".docx"

            file_cfg = encode_cfg.model_copy(deep=True)
            if (
                file_cfg.scope.target_only_highlighted
                and not file_cfg.scope.target_phrases
                and f_rec.target_highlights
            ):
                file_cfg.scope.target_phrases = list(f_rec.target_highlights.get("phrases") or [])

            out_suffix = get_output_suffix(file_cfg)
            out_docx = file_dir / f"{stem}{out_suffix}{ext}"
            out_key = file_dir / f"{stem}{out_suffix}.key.json"

            # Never overwrite original!
            assert Path(out_docx).resolve() != Path(f_rec.original_path).resolve()

            try:
                enc_result = encode_docx(
                    input_path=f_rec.original_path,
                    output_path=str(out_docx),
                    config=file_cfg,
                    key_path=str(out_key),
                )
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Encoding failed for '{f_rec.filename}': {exc}") from exc

            # Render encoded .pdf alongside .docx if Word/LibreOffice is available
            # Prefer native Microsoft Word ExportAsFixedFormat when available (exact Word PDF simulation)
            encoded_pdf_path: Optional[str] = None
            try:
                pdf_engine = "word" if is_word_available() else "auto"
                encoded_pdf_path = render_docx_to_pdf(str(out_docx), str(file_dir), engine=pdf_engine)
            except Exception:
                encoded_pdf_path = None

            target_coverage_dict: Optional[Dict[str, Any]] = None
            if f_rec.target_highlights:
                hl_obj = HighlightExtractionResult(**f_rec.target_highlights)
                cov_obj = compute_highlight_coverage(hl_obj, f_rec.original_path, str(out_docx))
                target_coverage_dict = cov_obj.model_dump()

            orig_text = extract_plain_text(f_rec.original_path)
            enc_text = extract_plain_text(str(out_docx))

            similarity = compute_similarity_metrics(orig_text, enc_text)
            tokens = compute_token_metrics(orig_text, enc_text)
            normalization = compute_normalization_resistance(orig_text, enc_text)

            f_rec.encoded_path = str(out_docx)
            f_rec.encoded_pdf_path = encoded_pdf_path
            f_rec.key_path = str(out_key)
            f_rec.target_coverage = target_coverage_dict
            f_rec.last_encode_config = file_cfg.model_dump()
            f_rec.last_encode_result = enc_result.model_dump()

            item_payload = {
                "file_id": f_rec.file_id,
                "filename": f_rec.filename,
                "encode_result": enc_result.model_dump(),
                "similarity": similarity,
                "tokens": tokens,
                "normalization": normalization,
                "machine_view": enc_result.machine_view,
                "target_coverage": target_coverage_dict,
                "downloads": _build_download_urls(
                    session_id,
                    f_rec.file_id,
                    has_reports=bool(f_rec.report_html_path),
                    has_encoded_pdf=bool(encoded_pdf_path),
                ),
            }
            encoded_items.append(item_payload)

        primary = encoded_items[0]
        return {
            "session_id": session_id,
            "file_id": primary["file_id"],
            "encode_result": primary["encode_result"],
            "similarity": primary["similarity"],
            "tokens": primary["tokens"],
            "normalization": primary["normalization"],
            "machine_view": primary["machine_view"],
            "target_coverage": primary.get("target_coverage"),
            "downloads": primary["downloads"],
            "files": encoded_items,
        }

    # ------------------------------------------------------------------
    # POST /api/sessions/{session_id}/preview
    # ------------------------------------------------------------------
    @application.post("/api/sessions/{session_id}/preview")
    def preview_session(
        session_id: str,
        request: Optional[PreviewRequest] = None,
    ) -> Dict[str, Any]:
        req = request or PreviewRequest()
        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, req.file_id)

        if not f_rec.encoded_path or not Path(f_rec.encoded_path).is_file():
            raise HTTPException(status_code=400, detail="File must be encoded before generating visual preview.")

        preview_dir = Path(f_rec.original_path).parent / "preview"
        if preview_dir.exists():
            shutil.rmtree(preview_dir, ignore_errors=True)
        preview_dir.mkdir(parents=True, exist_ok=True)

        try:
            report = compare_documents_visually(
                original_docx=f_rec.original_path,
                encoded_docx=f_rec.encoded_path,
                out_dir=str(preview_dir),
                dpi=req.dpi,
                ssim_threshold=req.ssim_threshold,
                engine=req.engine,
                include_base64=req.include_base64,
                save_all_overlays=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Visual preview rendering failed: {exc}") from exc

        # Save per-page original and encoded PNGs for direct URL serving
        pages_dir = preview_dir / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        orig_imgs = rasterize_pdf(report.original_pdf_path, dpi=req.dpi)
        enc_imgs = rasterize_pdf(report.encoded_pdf_path, dpi=req.dpi)
        for idx, arr in enumerate(orig_imgs, start=1):
            Image.fromarray(arr).save(pages_dir / f"page_{idx:03d}_original.png")
        for idx, arr in enumerate(enc_imgs, start=1):
            Image.fromarray(arr).save(pages_dir / f"page_{idx:03d}_encoded.png")

        f_rec.preview_dir = str(preview_dir)
        report_dict = report.model_dump()
        f_rec.last_visual_report = report_dict

        # Attach image URLs per page
        for page_entry in report_dict["pages"]:
            pnum = page_entry["page_number"]
            base_url = f"/api/sessions/{session_id}/preview/{f_rec.file_id}/page/{pnum}"
            page_entry["urls"] = {
                "original": f"{base_url}/original",
                "encoded": f"{base_url}/encoded",
                "diff": f"{base_url}/diff",
                "side_by_side": f"{base_url}/side_by_side",
            }

        return {
            "session_id": session_id,
            "file_id": f_rec.file_id,
            "filename": f_rec.filename,
            "visual_report": report_dict,
        }

    # ------------------------------------------------------------------
    # GET /api/sessions/{session_id}/preview/{file_id}/page/{page_num}/{kind}
    # ------------------------------------------------------------------
    @application.get("/api/sessions/{session_id}/preview/{file_id}/page/{page_num}/{kind}")
    def get_preview_image(
        session_id: str,
        file_id: str,
        page_num: int,
        kind: str,
    ) -> FileResponse:
        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, file_id)
        if not f_rec.preview_dir:
            raise HTTPException(status_code=404, detail="No visual preview generated for this file yet.")

        preview_dir = Path(f_rec.preview_dir)
        kind_norm = kind.lower().strip()
        if kind_norm == "original":
            img_path = preview_dir / "pages" / f"page_{page_num:03d}_original.png"
        elif kind_norm == "encoded":
            img_path = preview_dir / "pages" / f"page_{page_num:03d}_encoded.png"
        elif kind_norm == "diff":
            img_path = preview_dir / "diffs" / f"page_{page_num:03d}_diff.png"
        elif kind_norm == "side_by_side":
            img_path = preview_dir / "diffs" / f"page_{page_num:03d}_side_by_side.png"
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid kind. Expected one of: original, encoded, diff, side_by_side.",
            )

        if not img_path.is_file():
            raise HTTPException(status_code=404, detail=f"Preview image not found: {img_path.name}")
        return FileResponse(str(img_path), media_type="image/png")

    # ------------------------------------------------------------------
    # POST /api/sessions/{session_id}/test
    # ------------------------------------------------------------------
    @application.post("/api/sessions/{session_id}/test")
    def test_session(
        session_id: str,
        request: Optional[TestRequest] = None,
    ) -> Dict[str, Any]:
        req = request or TestRequest()
        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, req.file_id)

        if not f_rec.encoded_path or not Path(f_rec.encoded_path).is_file():
            raise HTTPException(status_code=400, detail="File must be encoded before running the test suite.")

        encode_cfg = EncodeConfig(**(f_rec.last_encode_config or {}))
        allow_fonts = bool(
            encode_cfg.layer_d.enabled
            or encode_cfg.layer_e.enabled
            or (f_rec.last_encode_result or {}).get("embedded_fonts")
        )

        # 1. Structural OOXML validation
        structural_report = validate_structural_integrity(
            original_docx=f_rec.original_path,
            encoded_docx=f_rec.encoded_path,
            allow_added_fonts=allow_fonts,
        ).model_dump()

        # 2. Multi-parser extraction
        orig_text = extract_plain_text(f_rec.original_path)
        enc_text = extract_plain_text(f_rec.encoded_path)
        raw_parsers = extract_all_docx(f_rec.encoded_path)
        parsers_summary: Dict[str, Any] = {}
        for pname, ptext in raw_parsers.items():
            if ptext is None:
                parsers_summary[pname] = {
                    "available": False,
                    "word_recovery_rate": None,
                    "exact_match_rate": None,
                    "char_count": None,
                }
            else:
                psim = compute_similarity_metrics(orig_text, ptext)
                parsers_summary[pname] = {
                    "available": True,
                    "word_recovery_rate": psim["word_recovery_rate"],
                    "exact_match_rate": psim["exact_match_rate"],
                    "char_count": len(ptext),
                    "preview": ptext[:300],
                }

        # 3. Similarity, token bloat, normalization resistance
        similarity = compute_similarity_metrics(orig_text, enc_text)
        tokens = compute_token_metrics(orig_text, enc_text)
        normalization = compute_normalization_resistance(orig_text, enc_text)

        # 4. Section 8b Robustness Cleaner Suite (incl. Route 8 PDF & Route 10 LibreOffice TXT)
        robustness = run_robustness_cleaner_suite(
            original=orig_text,
            encoded=enc_text,
            encoded_docx_path=f_rec.encoded_path,
        ).to_dict()

        # 5. Leak matrix across layer combinations (A, B, C, A+C, A+B+C)
        seed = int((f_rec.last_encode_result or {}).get("seed") or encode_cfg.seed or 42)
        recovery_matrix: Optional[Dict[str, Any]] = None
        if req.include_recovery_matrix:
            recovery_matrix = _compute_recovery_matrix_for_file(f_rec.original_path, encode_cfg, seed)

        # 6. Optional visual diff if requested and not yet cached
        visual_dict = f_rec.last_visual_report
        if visual_dict is None and req.run_visual_if_missing and find_libreoffice() is not None:
            preview_dir = Path(f_rec.original_path).parent / "preview"
            try:
                vrep = compare_documents_visually(
                    original_docx=f_rec.original_path,
                    encoded_docx=f_rec.encoded_path,
                    out_dir=str(preview_dir),
                    engine=req.engine,
                )
                visual_dict = vrep.model_dump()
                f_rec.last_visual_report = visual_dict
                f_rec.preview_dir = str(preview_dir)
            except Exception:
                pass

        # 7. Assemble & write HTML + JSON reports
        report_payload: Dict[str, Any] = {
            "session_id": session_id,
            "file_id": f_rec.file_id,
            "document_name": f_rec.filename,
            "preset": encode_cfg.preset.value,
            "seed": seed,
            "visual": visual_dict,
            "structural": structural_report,
            "parsers": parsers_summary,
            "similarity": similarity,
            "tokens": tokens,
            "normalization": normalization,
            "robustness": robustness,
            "recovery_matrix": recovery_matrix,
            "substitution_map": (f_rec.last_encode_result or {}).get("substitution_map", {}),
            "viewer_compatibility_matrix": VIEWER_COMPATIBILITY_MATRIX,
            "honest_limitations": HONEST_LIMITATIONS,
        }

        report_dir = Path(f_rec.original_path).parent / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(f_rec.filename).stem
        html_path = generate_html_report(report_payload, str(report_dir / f"{stem}_report.html"))
        json_path = generate_json_report(report_payload, str(report_dir / f"{stem}_report.json"))

        f_rec.report_html_path = html_path
        f_rec.report_json_path = json_path
        f_rec.last_test_report = report_payload

        return {
            **report_payload,
            "downloads": _build_download_urls(session_id, f_rec.file_id, has_reports=True),
        }

    # ------------------------------------------------------------------
    # POST /api/sessions/{session_id}/llm-test
    # ------------------------------------------------------------------
    @application.post("/api/sessions/{session_id}/llm-test")
    def llm_test_session(session_id: str, request: LLMTestRequest) -> Dict[str, Any]:
        if not request.opt_in:
            raise HTTPException(
                status_code=400,
                detail="LLM extraction test is strictly opt-in. Set opt_in=true and supply an API key to proceed.",
            )
        if not request.api_key or not request.api_key.strip():
            raise HTTPException(status_code=400, detail="An API key is required for the opt-in LLM test.")

        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, request.file_id)
        if not f_rec.encoded_path or not Path(f_rec.encoded_path).is_file():
            raise HTTPException(status_code=400, detail="File must be encoded before running the LLM test.")

        orig_text = extract_plain_text(f_rec.original_path)
        enc_text = extract_plain_text(f_rec.encoded_path)

        cfg = LLMTestConfig(
            opt_in=True,
            provider=request.provider,
            api_key=request.api_key,
            model=request.model,
            question_number=request.question_number,
        )
        res = run_llm_extraction_test(orig_text, enc_text, cfg)
        return {
            "session_id": session_id,
            "file_id": f_rec.file_id,
            "llm_result": res.to_dict(),
        }

    # ------------------------------------------------------------------
    # GET /api/sessions/{session_id}/download/{file_id}/{kind}
    # ------------------------------------------------------------------
    @application.get("/api/sessions/{session_id}/download/{file_id}/{kind}")
    def download_artifact(session_id: str, file_id: str, kind: str) -> FileResponse:
        session = manager.get_session(session_id)
        f_rec = manager.get_file(session, file_id)
        stem = Path(f_rec.filename).stem
        ext = Path(f_rec.filename).suffix or ".docx"
        kind_norm = kind.lower().strip()

        if kind_norm == "encoded":
            if not f_rec.encoded_path or not Path(f_rec.encoded_path).is_file():
                raise HTTPException(status_code=404, detail="Encoded file not available yet.")
            return FileResponse(
                f_rec.encoded_path,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                filename=Path(f_rec.encoded_path).name,
            )
        if kind_norm == "encoded_pdf":
            if not f_rec.encoded_pdf_path or not Path(f_rec.encoded_pdf_path).is_file():
                raise HTTPException(status_code=404, detail="Encoded PDF not available (requires Word or LibreOffice).")
            return FileResponse(
                f_rec.encoded_pdf_path,
                media_type="application/pdf",
                filename=Path(f_rec.encoded_pdf_path).name,
            )
        if kind_norm == "key":
            if not f_rec.key_path or not Path(f_rec.key_path).is_file():
                raise HTTPException(status_code=404, detail="Key file not available yet.")
            return FileResponse(
                f_rec.key_path,
                media_type="application/json",
                filename=Path(f_rec.key_path).name,
            )
        if kind_norm == "accessible":
            if not Path(f_rec.original_path).is_file():
                raise HTTPException(status_code=404, detail="Original accessible file not found.")
            return FileResponse(
                f_rec.original_path,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                filename=f"{stem}_accessible{ext}",
            )
        if kind_norm == "report_html":
            if not f_rec.report_html_path or not Path(f_rec.report_html_path).is_file():
                raise HTTPException(status_code=404, detail="HTML test report not generated yet.")
            return FileResponse(
                f_rec.report_html_path,
                media_type="text/html",
                filename=f"{stem}_report.html",
            )
        if kind_norm == "report_json":
            if not f_rec.report_json_path or not Path(f_rec.report_json_path).is_file():
                raise HTTPException(status_code=404, detail="JSON test report not generated yet.")
            return FileResponse(
                f_rec.report_json_path,
                media_type="application/json",
                filename=f"{stem}_report.json",
            )

        raise HTTPException(
            status_code=400,
            detail="Invalid download kind. Expected one of: encoded, key, accessible, report_html, report_json.",
        )

    # ------------------------------------------------------------------
    # POST /api/decode & GET /api/decode/{restore_id}
    # ------------------------------------------------------------------
    @application.post("/api/decode")
    async def decode_endpoint(
        encoded_file: UploadFile = File(...),
        key_file: UploadFile = File(...),
    ) -> Dict[str, Any]:
        restore_id = uuid.uuid4().hex[:16]
        work_dir = manager.root_dir / f"decode_{restore_id}"
        work_dir.mkdir(parents=True, exist_ok=True)

        safe_enc_name = _sanitize_filename(encoded_file.filename)
        stem = Path(safe_enc_name).stem.removesuffix("_encoded")
        ext = Path(safe_enc_name).suffix or ".docx"

        enc_path = work_dir / f"input_{safe_enc_name}"
        key_path = work_dir / "input.key.json"
        restored_path = work_dir / f"{stem}_restored{ext}"

        enc_path.write_bytes(await encoded_file.read())
        key_path.write_bytes(await key_file.read())

        try:
            result = decode_docx(
                encoded_path=str(enc_path),
                key_path=str(key_path),
                output_path=str(restored_path),
            )
        except Exception as exc:
            shutil.rmtree(work_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail=f"Decoding failed: {exc}") from exc

        manager.decoded_artifacts[restore_id] = {
            "dir": str(work_dir),
            "path": str(restored_path),
            "filename": f"{stem}_restored{ext}",
            "created_at": dt.datetime.now(dt.timezone.utc).timestamp(),
        }

        return {
            "restore_id": restore_id,
            "decode_result": result.model_dump(),
            "verified_hash_match": result.verified_hash_match,
            "download_url": f"/api/decode/{restore_id}",
        }

    @application.get("/api/decode/{restore_id}")
    def download_restored(restore_id: str) -> FileResponse:
        info = manager.decoded_artifacts.get(restore_id)
        if not info or not Path(info["path"]).is_file():
            raise HTTPException(status_code=404, detail="Restored file not found or expired.")
        return FileResponse(
            info["path"],
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=info["filename"],
        )

    return application


app = create_app()
