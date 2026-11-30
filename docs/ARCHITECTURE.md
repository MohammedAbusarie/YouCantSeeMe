# Architecture

```
                 ┌──────────────────────────────────────────────────────────┐
  paper.docx ───▶│ processor.encode_docx()                                  │
                 │  · read zip, index w:t / m:t / runs / styles             │
                 │  · optional font-identity switch (theme, styles, runs)    │
                 │  · per run: layer A..E transforms (segments → text)       │
                 │  · per run: noProof, rPr snapshot, font assignment        │
                 │  · poison-free names: variant faces built at finalize()   │
                 └───────────────┬──────────────────────────┬───────────────┘
                                 │                          │
                    .key.json ◀──┘                          └──▶ transformed.docx
              (text nodes, rPr, fonts, part backups)                 │
                                                                     ├──▶ visual_diff (Word/LO → PDF → SSIM)
                                                                     ├──▶ structural diff (XML, allow_added_fonts)
                                                                     ├──▶ parsers (7) + cleaners (13) → recovery %
                                                                     └──▶ postprocess (font identity, metadata) → .pdf
                                                                     └──▶ preflight (extraction profile)
```

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | Pydantic models for every knob; eight presets (`light`, `balanced`, `maximum`, `search_proof`, `visual_exact`, `visual_exact_targeted`, `pdf_variant`, `custom`). |
| `ooxml/processor.py` | The pipeline: zip I/O, XML walking, style resolution, per-run transforms, key-file construction, `decode_docx`. |
| `ooxml/keyfile.py` | Complete, replayable record of every mutation (per text node, per run, per embedded font, per part). |
| `ooxml/highlight_targeter.py` | Reads highlighted regions from a mirrored PDF (vector fills or annotations) and turns them into paragraph/sentence targets, with optional character-level expansion. |
| `layers/layer_a.py` | Bidi reordering experiments (RLO/LRO, isolates, LRM guards). |
| `layers/layer_b.py` | Default-ignorable/variation-selector padding with a token budget. |
| `layers/layer_c.py` | Glyph-equivalence variants chosen only when the font's `cmap`, `glyf` outlines and `hmtx` metrics match exactly. |
| `layers/layer_d.py` | Seeded character substitution map plus the plan for an embedded variant face. |
| `layers/layer_e.py` | E1 digit substitution, E2 GSUB word swaps, E3 marked-word cipher, plus the substitution record. |
| `fonts/inspector.py` | Reads a font's binary tables (`cmap`, `hmtx`, `glyf`, ligature/kerning pairs) and answers "is this substitution metric-exact?" |
| `fonts/embedder.py` | Builds variant faces: cmap remapping, `GSUB` merge (never replaces the base font's features), `fsType` normalisation, `.odttf` packaging and `fontTable.xml` wiring. |
| `fonts/confusables.py` | Unicode confusable tables used by Layer C selection. |
| `testing/visual_diff.py` | Renders both documents (Word COM or LibreOffice), rasterises at 150 dpi, computes per-page SSIM and diff images. |
| `testing/structural.py` | OOXML-level comparison that tolerates added fonts when asked, but flags content drift. |
| `testing/parsers.py` | Seven extraction paths for the same document. |
| `testing/corpus.py` | Generates the eleven-document regression corpus. |
| `metrics/cleaners.py` | Thirteen normalisation chains plus chained combinations; recovery-rate matrix. |
| `metrics/similarity.py`, `metrics/tokens.py`, `metrics/normalization.py` | Similarity (Winnowing/MinHash/Levenshtein/CER), tokenisation metrics, normalisation resistance. |
| `preflight.py` | Extraction profile of a finished PDF: scripts, invisibles, machine-readable share, n-gram overlap. |
| `postprocess.py` | PDF font identity normalisation (`retitle_pdf_fonts`) and metadata scrubbing. |
| `api/app.py` | FastAPI service: sessions, presets, encode/decode, preview, tests. |
| `frontend/` | React studio: upload, layer controls, rendering preview, metrics dashboard. |

## The font layer in detail

A variant face is a **copy of a real font file** with three deliberate changes:

1. `cmap` subtables are rewritten so a *stored* character resolves to the glyph of the *original*
   character. Outlines, advance widths, side bearings and kerning tables are untouched, so line
   breaking is bit-identical to the base font.
2. Optionally, `GSUB` ligature lookups are compiled and **merged into** the base font's existing
   `GSUB` (its `liga`, `calt`, `ccmp`, Arabic lookups survive) to swap whole words at shaping time.
3. `OS/2.fsType` is set to installable and the packaged file is embedded as an `.odttf` part with a
   `w:fontTable` entry, referenced from runs through `w:rFonts`.

Because the face is embedded, the file is self-contained: a machine without the base font renders it
correctly. `fonts/embedder.py` records the base identity, so `retitle_pdf_fonts()` can keep the PDF's
font records faithful to the original typeface.

## Verification contract

A transform is only considered done when all of these pass:

1. `validate_structural_integrity(original, transformed)` — no content drift, no broken XML.
2. `compare_documents_visually(..., ssim_threshold=…)` — page count identical, per-page SSIM above
   threshold.
3. `decode_docx()` → original SHA-256, text identity.
4. `analyse_pdf()` — the extraction profile is the one the study intended (scripts, invisibles,
   machine-readable share).

Tests live in `backend/tests/` and cover round-trip, layers, metrics, structural validation, PDF
extraction and the API surface.
