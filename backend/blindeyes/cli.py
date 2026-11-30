"""Typer CLI for Blind Eyes (`blindeyes`).

Commands:
  - ``blindeyes encode``: Encode a `.docx`/`.docm` document non-destructively.
  - ``blindeyes decode``: Restore an encoded `.docx` using its `.key.json`.
  - ``blindeyes test``: Run visual diff, structural check, multi-parser, and Section 8b robustness suite.
  - ``blindeyes corpus``: Generate the 11-document regression corpus.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from rich.console import Console
from rich.table import Table
import typer

from blindeyes import __version__
from blindeyes.config import (
    DEFAULT_CS_WORD_SWAPS,
    PresetName,
    get_output_suffix,
    get_preset_config,
)
from blindeyes.metrics.cleaners import run_robustness_cleaner_suite
from blindeyes.metrics.normalization import compute_normalization_resistance
from blindeyes.metrics.similarity import compute_similarity_metrics
from blindeyes.metrics.tokens import compute_token_metrics
from blindeyes.ooxml.highlight_targeter import (
    compute_highlight_coverage,
    extract_pdf_highlights,
)
from blindeyes.ooxml.processor import (
    decode_docx,
    encode_docx,
    extract_plain_text,
)
from blindeyes.testing.corpus import generate_corpus
from blindeyes.testing.parsers import extract_all_docx
from blindeyes.testing.report import (
    HONEST_LIMITATIONS,
    VIEWER_COMPATIBILITY_MATRIX,
    generate_html_report,
    generate_json_report,
)
from blindeyes.testing.structural import validate_structural_integrity
from blindeyes.postprocess import retitle_pdf_fonts, scrub_pdf_metadata
from blindeyes.scoring import score_paragraphs, score_text
from blindeyes.preflight import analyse_pdf, format_report
from blindeyes.testing.visual_diff import (
    compare_documents_visually,
    find_libreoffice,
    is_word_available,
    render_docx_to_pdf,
)

app = typer.Typer(
    name="blindeyes",
    help="Blind Eyes — document-fidelity and text-extraction research toolkit for .docx files.",
    no_args_is_help=True,
)
console = Console()


def _parse_preset(name: str) -> PresetName:
    try:
        return PresetName(name.lower().strip())
    except ValueError as exc:
        valid = ", ".join(p.value for p in PresetName)
        raise typer.BadParameter(f"Unknown preset '{name}'. Valid choices: {valid}") from exc


@app.command("score")
def score(
    path: Path = typer.Argument(..., exists=True, readable=True, help=".docx or .pdf to score."),
    top: int = typer.Option(10, "--top", help="How many hot paragraphs to list."),
    gate: Optional[float] = typer.Option(None, "--gate", help="Absolute paragraph threshold; default is document mean + 8."),
) -> None:
    """Score prose and provenance with the local rubric (no cipher, no model, no network).

    Reports four dimensions - lexical, structural, specificity, integrity - and lists the
    paragraphs that read most machine-made, so rewriting can be targeted instead of guessed.
    """
    from blindeyes.scoring import score_paragraphs as _hot

    suffix = path.suffix.lower()
    if suffix in (".docx", ".docm"):
        import docx

        document = docx.Document(str(path))
        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
    elif suffix == ".pdf":
        import pymupdf as fitz

        with fitz.open(str(path)) as pdf:
            paragraphs = [b[4] for page in pdf for b in page.get_text("blocks") if b[4].strip()]
    else:
        raise typer.BadParameter("Only .docx/.docm/.pdf can be scored.")

    report = score_text("\n".join(paragraphs))
    table = Table(title=f"Blind Eyes score — {path.name}")
    table.add_column("dimension")
    table.add_column("0-100 (higher = more machine-like)", justify="right")
    for name, value in report.dimensions.items():
        table.add_row(name, f"{value:.1f}")
    table.add_row("composite", f"{report.composite:.1f}", style="bold")
    table.add_row("band", report.band)
    console.print(table)
    if report.evidence:
        console.print("[dim]evidence: " + "; ".join(report.evidence) + "[/dim]")

    hot = _hot(paragraphs, gate=gate, top_n=top)
    if hot:
        console.print(f"\n[bold]Hottest paragraphs[/bold] ({len(hot)} shown)")
        for idx, r in hot:
            console.print(f"  p{idx:03d}  {r.composite:5.1f}  {paragraphs[idx][:90]}")


@app.command("finalize-pdf")
def finalize_pdf(
    pdf: Path = typer.Argument(..., exists=True, readable=True, help="PDF exported from the transformed .docx."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Where to write the normalised PDF. Defaults to in-place."),
    family: str = typer.Option("Times New Roman", "--family", help="Typeface the font records should report."),
    ps_name: str = typer.Option("TimesNewRomanPSMT", "--ps-name", help="PostScript name to report."),
    reference_pdf: Optional[Path] = typer.Option(None, "--reference-pdf", help="Untouched PDF of the same document, for the extraction profile."),
) -> None:
    """Normalise an exported PDF: font records, metadata, then report its extraction profile.

    Run this on the PDF your supervisor/Word produced from the transformed .docx.  Word stamps
    exporter-internal font names (``___WRD_EMBED_SUB_45``) and its own ``Producer`` string on any
    export; this rewrites both so the file reports the real typeface and no generator history, then
    prints what a text-analysis pipeline will see.
    """
    target = str(output) if output else str(pdf)
    renamed = retitle_pdf_fonts(str(pdf), target, family=family, ps_name=ps_name)
    meta = scrub_pdf_metadata(target)
    console.print(f"[green]Font records rewritten:[/green] {len(renamed)}")
    console.print(f"[green]Metadata cleared:[/green] {', '.join(meta) if meta else 'already clean'}")
    report = analyse_pdf(target, reference_pdf=str(reference_pdf) if reference_pdf else None)
    console.print(format_report(report))


@app.command()
def version() -> None:
    """Print Blind Eyes version and rendering engine availability."""
    console.print(f"[bold]Blind Eyes[/bold] v{__version__}")
    console.print(f"  LibreOffice: {'[green]available[/green]' if find_libreoffice() else '[yellow]not found[/yellow]'}")
    console.print(f"  MS Word COM: {'[green]available[/green]' if is_word_available() else '[yellow]not available[/yellow]'}")


@app.command()
def encode(
    input_docx: Path = typer.Argument(..., exists=True, readable=True, help="Path to source .docx/.docm file."),
    output: Optional[Path] = typer.Option(
        None,
        "-o",
        "--output",
        help="Destination path for encoded .docx (never overwrites input). Auto-named by mode if omitted.",
    ),
    preset: str = typer.Option(
        "balanced",
        "--preset",
        help="Preset: blind_eagle, blind_eagle_targeted, light, balanced, maximum, search_proof, visual_exact, visual_exact_targeted, pdf_variant.",
    ),
    seed: Optional[int] = typer.Option(None, "--seed", help="Deterministic RNG seed."),
    key: Optional[Path] = typer.Option(None, "--key", help="Optional path to write reversible .key.json."),
    target_pdf: Optional[Path] = typer.Option(None, "--target-pdf", exists=True, readable=True, help="Mirrored highlighted PDF to target only highlighted areas."),
    target_color: str = typer.Option("blue", "--target-color", help="Highlight color to extract from --target-pdf (blue, yellow, green, pink, any)."),
    export_pdf: bool = typer.Option(False, "--export-pdf", help="Also render and save a .pdf copy alongside the encoded .docx."),
    layer_a: Optional[bool] = typer.Option(None, "--layer-a/--no-layer-a", help="Override Layer A (Bidi reordering)."),
    layer_b: Optional[bool] = typer.Option(None, "--layer-b/--no-layer-b", help="Override Layer B (Token bloat)."),
    layer_c: Optional[bool] = typer.Option(None, "--layer-c/--no-layer-c", help="Override Layer C (Homoglyphs + ZW)."),
    layer_e: bool = typer.Option(False, "--layer-e", help="Enable Layer E (Embedded font value substitution)."),
    e1: bool = typer.Option(True, "--e1/--no-e1", help="Enable E1 number substitution when Layer E is active."),
    e2: bool = typer.Option(False, "--e2", help="Enable E2 whole-word swaps using default CS pairs when Layer E is active."),
    open_font: bool = typer.Option(False, "--open-font", help="Switch proprietary fonts (Calibri/Cambria/Times/Arial) to open-licensed metric equivalents instead of keeping the manuscript's own typeface."),
    layer_d: bool = typer.Option(False, "--layer-d", help="Enable Layer D (non_extractable cipher in a clone of the manuscript's own font)."),
    keep_font_name: bool = typer.Option(False, "--keep-font-name", help="Never alias the variant face (keeps e.g. 'Times New Roman' as the embedded family name; only safe if that font is not installed)."),
) -> None:
    """Encode a .docx/.docm document file without modifying the original."""
    cfg = get_preset_config(_parse_preset(preset), seed=seed)
    if cfg.preset == PresetName.VISUAL_EXACT_TARGETED and target_pdf is None:
        console.print("[red]Error:[/red] Preset 'visual_exact_targeted' requires --target-pdf <path>.")
        raise typer.Exit(code=2)

    if layer_a is not None:
        cfg.layer_a.enabled = layer_a
    if layer_b is not None:
        cfg.layer_b.enabled = layer_b
    if layer_c is not None:
        cfg.layer_c.enabled = layer_c
    if layer_e:
        cfg.layer_e.enabled = True
        cfg.layer_e.e1_number_substitution = e1
        cfg.layer_e.e2_word_swaps = e2
        if e2 and not cfg.layer_e.e2_approved_swaps:
            cfg.layer_e.e2_approved_swaps = list(DEFAULT_CS_WORD_SWAPS)
    if open_font:
        cfg.layer_e.switch_to_open_font = True
        cfg.layer_e.preserve_font_identity = False
    if keep_font_name:
        cfg.layer_e.keep_original_family_name = True
    if layer_d:
        cfg.layer_d.enabled = True

    hl_res = None
    if target_pdf is not None:
        hl_res = extract_pdf_highlights(str(target_pdf), color_mode=target_color)
        cfg.scope.target_phrases = hl_res.phrases
        cfg.scope.target_only_highlighted = True

    if output is None:
        suffix = get_output_suffix(cfg)
        output = input_docx.with_name(f"{input_docx.stem}{suffix}{input_docx.suffix}")

    if input_docx.resolve() == output.resolve():
        console.print("[red]Error:[/red] Output path must be different from input path (never overwrite original).")
        raise typer.Exit(code=2)

    if key is None and cfg.preset in (PresetName.VISUAL_EXACT, PresetName.VISUAL_EXACT_TARGETED):
        key = output.with_name(f"{output.stem}.key.json")

    key_str = str(key) if key is not None else None
    result = encode_docx(str(input_docx), str(output), cfg, key_path=key_str)

    exported_pdf_path: Optional[str] = None
    if export_pdf or cfg.preset in (PresetName.VISUAL_EXACT, PresetName.VISUAL_EXACT_TARGETED):
        pdf_engine = "word" if is_word_available() else "auto"
        exported_pdf_path = render_docx_to_pdf(str(output), str(output.parent), engine=pdf_engine)

    cov_res = None
    if hl_res is not None:
        cov_res = compute_highlight_coverage(hl_res, str(input_docx), str(output))

    orig_text = extract_plain_text(str(input_docx))
    enc_text = extract_plain_text(str(output))
    sim = compute_similarity_metrics(orig_text, enc_text)
    tok = compute_token_metrics(orig_text, enc_text)

    table = Table(title="Blind Eyes Transform Summary")
    table.add_column("Metric", style="bold")
    table.add_column("Value")
    table.add_row("Input", str(input_docx))
    table.add_row("Output", str(output))
    if exported_pdf_path:
        table.add_row("Output PDF", exported_pdf_path)
    if result.key_path:
        table.add_row("Key File", result.key_path)
    table.add_row("Preset / Seed", f"{cfg.preset.value} / {result.seed}")
    table.add_row("Paragraphs / Runs Modified", f"{result.paragraphs_processed} / {result.runs_modified}")
    if result.targeted_mode:
        table.add_row("Targeted Paragraphs", f"{result.target_paragraphs_matched} matched / {result.target_paragraphs_skipped} skipped")
    if cov_res is not None:
        table.add_row("Highlight Coverage", f"{cov_res.coverage_percent:.1f}% ({cov_res.words_modified_in_encoded}/{cov_res.words_matched_in_original} matched words)")
    table.add_row("Char Expansion", f"{result.original_char_count} -> {result.encoded_char_count} ({result.expansion_ratio:.2f}x)")
    table.add_row("Token Bloat (cl100k / o200k)", f"{tok['cl100k_bloat']:.2f}x / {tok['o200k_bloat']:.2f}x")
    table.add_row("Raw Word Recovery", f"{sim['word_recovery_rate'] * 100:.1f}%")
    if result.embedded_fonts:
        table.add_row("Embedded Fonts", ", ".join(result.embedded_fonts))
    console.print(table)

    if result.warnings:
        console.print("[yellow]Warnings:[/yellow]")
        for w in result.warnings:
            console.print(f"  - {w}")


@app.command()
def decode(
    encoded_docx: Path = typer.Argument(..., exists=True, readable=True, help="Path to encoded .docx file."),
    key: Path = typer.Option(..., "--key", exists=True, readable=True, help="Path to .key.json file."),
    output: Path = typer.Option(..., "-o", "--output", help="Destination path for restored .docx file."),
) -> None:
    """Restore an encoded .docx file using its KeyFile."""
    res = decode_docx(str(encoded_docx), str(key), str(output))
    status = "[green]VERIFIED[/green]" if res.verified_hash_match else "[yellow]HASH MISMATCH[/yellow]"
    console.print(f"Restored: [bold]{res.output_path}[/bold] ({status})")
    console.print(f"  Restored text nodes: {res.restored_text_nodes}")
    console.print(f"  Restored rPr nodes:  {res.restored_rpr_nodes}")
    if res.removed_embedded_fonts:
        console.print(f"  Removed embedded fonts: {', '.join(res.removed_embedded_fonts)}")
    for w in res.warnings:
        console.print(f"  [yellow]Warning:[/yellow] {w}")


@app.command()
def test(
    input_docx: Path = typer.Argument(..., exists=True, readable=True, help="Path to source .docx file to test."),
    preset: str = typer.Option("balanced", "--preset", help="Preset: light, balanced, maximum, search_proof."),
    out_dir: Path = typer.Option(Path("report_out"), "--out-dir", help="Output directory for encoded docx, diffs, and reports."),
    engine: str = typer.Option("libreoffice", "--engine", help="Visual-diff rendering engine: libreoffice or word."),
    recovery_matrix: bool = typer.Option(False, "--leak-matrix", help="Compute cleaner x layer-combination recovery matrix (A, B, C, A+C, A+B+C)."),
    seed: int = typer.Option(42, "--seed", help="Deterministic RNG seed."),
) -> None:
    """Encode INPUT.docx and run full visual, structural, parser, and Section 8b robustness tests."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = get_preset_config(_parse_preset(preset), seed=seed)

    stem = input_docx.stem
    enc_docx = out_dir / f"{stem}_encoded.docx"
    key_json = out_dir / f"{stem}_encoded.key.json"

    console.print(f"[bold]1/5 Encoding[/bold] {input_docx.name} with preset '{cfg.preset.value}' (seed={seed})...")
    enc_res = encode_docx(str(input_docx), str(enc_docx), cfg, key_path=str(key_json))

    console.print("[bold]2/5 Structural OOXML validation...[/bold]")
    allow_fonts = bool(cfg.layer_d.enabled or cfg.layer_e.enabled or enc_res.embedded_fonts)
    structural = validate_structural_integrity(str(input_docx), str(enc_docx), allow_added_fonts=allow_fonts)

    console.print(f"[bold]3/5 Visual-diff verification ({engine})...[/bold]")
    visual_dict: Optional[Dict[str, Any]] = None
    try:
        visual = compare_documents_visually(
            original_docx=str(input_docx),
            encoded_docx=str(enc_docx),
            out_dir=str(out_dir / "visual_diff"),
            engine=engine,
        )
        visual_dict = visual.model_dump()
    except Exception as exc:
        console.print(f"  [yellow]Visual diff skipped/failed:[/yellow] {exc}")

    console.print("[bold]4/5 Multi-parser, similarity, tokens, normalization & Section 8b cleaners...[/bold]")
    orig_text = extract_plain_text(str(input_docx))
    enc_text = extract_plain_text(str(enc_docx))
    similarity = compute_similarity_metrics(orig_text, enc_text)
    tokens = compute_token_metrics(orig_text, enc_text)
    normalization = compute_normalization_resistance(orig_text, enc_text)

    raw_parsers = extract_all_docx(str(enc_docx))
    parsers_summary: Dict[str, Any] = {}
    for pname, ptext in raw_parsers.items():
        if ptext is None:
            parsers_summary[pname] = {"available": False, "word_recovery_rate": None, "exact_match_rate": None, "char_count": None}
        else:
            psim = compute_similarity_metrics(orig_text, ptext)
            parsers_summary[pname] = {
                "available": True,
                "word_recovery_rate": psim["word_recovery_rate"],
                "exact_match_rate": psim["exact_match_rate"],
                "char_count": len(ptext),
            }

    robustness = run_robustness_cleaner_suite(
        original=orig_text,
        encoded=enc_text,
        encoded_docx_path=str(enc_docx),
    ).to_dict()

    matrix_data: Optional[Dict[str, Any]] = None
    if recovery_matrix:
        console.print("[bold]    Building recovery matrix across A, B, C, A+C, A+B+C...[/bold]")
        from blindeyes.api.app import _compute_recovery_matrix_for_file

        matrix_data = _compute_recovery_matrix_for_file(str(input_docx), cfg, seed)

    console.print("[bold]5/5 Generating HTML & JSON reports...[/bold]")
    report_payload: Dict[str, Any] = {
        "document_name": input_docx.name,
        "preset": cfg.preset.value,
        "seed": seed,
        "visual": visual_dict,
        "structural": structural.model_dump(),
        "parsers": parsers_summary,
        "similarity": similarity,
        "tokens": tokens,
        "normalization": normalization,
        "robustness": robustness,
        "recovery_matrix": matrix_data,
        "substitution_map": enc_res.substitution_map,
        "viewer_compatibility_matrix": VIEWER_COMPATIBILITY_MATRIX,
        "honest_limitations": HONEST_LIMITATIONS,
    }

    html_out = generate_html_report(report_payload, str(out_dir / f"{stem}_report.html"))
    json_out = generate_json_report(report_payload, str(out_dir / f"{stem}_report.json"))

    summary = Table(title="Blind Eyes Test Results")
    summary.add_column("Check", style="bold")
    summary.add_column("Status")
    summary.add_column("Details")
    summary.add_row(
        "Structural OOXML",
        "[green]PASS[/green]" if structural.passed else "[red]FAIL[/red]",
        f"{structural.checked_parts_count} XML parts, {structural.binary_assets_verified} binary assets",
    )
    if visual_dict:
        summary.add_row(
            "Visual Fidelity",
            "[green]PASS[/green]" if visual_dict["passed"] else "[red]FAIL[/red]",
            f"min SSIM={visual_dict['min_ssim']:.6f}, pages={visual_dict['original_page_count']}",
        )
    summary.add_row(
        "Section 8b Strong Preset",
        "[green]PASS[/green]" if robustness["strong_preset_passed"] else "[yellow]REVIEW[/yellow]",
        f"max recovery={robustness['max_evaluated_recovery_pct']:.1f}% (worst={robustness['worst_cleaner_id']})",
    )
    summary.add_row("HTML Report", "[cyan]WRITTEN[/cyan]", html_out)
    summary.add_row("JSON Report", "[cyan]WRITTEN[/cyan]", json_out)
    console.print(summary)


@app.command()
def corpus(
    out_dir: Path = typer.Option(Path("corpus_docs"), "--out-dir", help="Destination directory for the 11-document regression corpus."),
) -> None:
    """Generate the 11-document Blind Eyes regression corpus."""
    files = generate_corpus(str(out_dir), overwrite=True)
    console.print(f"[green]Generated {len(files)} regression corpus documents in[/green] {out_dir.resolve()}:")
    for f in files:
        console.print(f"  - {f.name} ({f.stat().st_size:,} bytes)")


if __name__ == "__main__":
    app()
