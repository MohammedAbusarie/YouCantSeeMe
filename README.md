# Blind Eyes

**A local-first toolkit for studying document fidelity: how a page looks versus what a machine reads.**

Blind Eyes takes a `.docx`, applies a transform you choose, and answers two questions with
measurements instead of opinions:

1. **Does the page still look identical?** — structural diff, 150 dpi rasterisation, per-page SSIM.
2. **What does a text pipeline now receive?** — extraction through seven parsers, thirteen
   normalisation chains, tokenisers, and a similarity/readability profile.

Every transform is **reversible**: a transformed file plus its `.key.json` restores the original
byte for byte. Nothing leaves the machine it runs on — no network calls, no accounts, no telemetry.

```bash
cd backend
# 1) transform (profile "blind_eagle_targeted" needs a highlighted report PDF)
python -m blindeyes encode paper.docx -o paper.transformed.docx --key paper.key.json \
    --preset blind_eagle_targeted --target-pdf report.pdf

# 2) when the transformed .docx is exported to PDF elsewhere (Word, LibreOffice),
#    normalise that export in one step: font records, metadata, extraction profile
python -m blindeyes finalize-pdf paper.pdf --reference-pdf paper.original.pdf
python -m blindeyes decode paper.transformed.docx --key paper.key.json -o paper.restored.docx
python -m blindeyes test   paper.transformed.docx --original paper.docx
```

---

## Why this exists

Text extraction is lossy, inconsistent and almost never verified. A document can render perfectly in
Word and still hand a downstream system a different character stream — through font substitution,
cmap remapping, Unicode normalisation, ligature shaping or a converter that simply drops glyphs.
Blind Eyes makes those differences **visible and reproducible**:

* **Typesetting / fidelity research** — quantify how much of a layout survives a font-level change
  (line breaking, kerning, hyphenation, page breaks) with SSIM and structural diffs.
* **Accessibility & archival work** — find places where a page's rendered text and its extractable
  text disagree, which is exactly what breaks screen readers, search and long-term preservation.
* **Extraction robustness benchmarks** — a reproducible corpus of 11 documents (tables, headers,
  footnotes, multi-column, text boxes, OMML equations, code blocks, RTL text, 20+ pages) and a
  measurement harness that reports what each parser and cleaner chain actually recovers.
* **Font engineering** — cmap rewriting, `.odttf` packaging, OpenType `GSUB` compilation, metric and
  outline verification, all with round-trip tests.
* **Document forensics** — a profile of the signals an analysis pipeline looks at (script
  consistency, invisible characters, machine-readable share, n-gram overlap), so a document's
  machine view can be described precisely instead of guessed.

## What it does

| Capability | Module |
|---|---|
| OOXML surgery that preserves binary media, `rPr` child order, tables, headers/footers, footnotes, text boxes, OMML and alt-text | `backend/blindeyes/ooxml/processor.py` |
| Reversible key file (per text node, per run property, per embedded font) | `ooxml/keyfile.py` |
| Layer A — bidi reordering experiments | `layers/layer_a.py` |
| Layer B — default-ignorable / variation-selector padding | `layers/layer_b.py` |
| Layer C — glyph-equivalence variants verified against the font's own `cmap`/`glyf`/`hmtx` | `layers/layer_c.py`, `fonts/inspector.py` |
| Layer D — embedded variant face: seeded substitution inside the font's cmap | `layers/layer_d.py`, `fonts/embedder.py` |
| **`blind_eagle` / `blind_eagle_targeted` profile** — Layer D built from the document's own typeface, ASCII-only, optionally restricted to highlighted regions of a report PDF | `config.py` presets |
| Layer E — digit substitution, GSUB word swaps, targeted cipher, all in one embedded face | `layers/layer_e.py` |
| Rendering verification (Word or LibreOffice → PDF → raster → SSIM) | `testing/visual_diff.py` |
| Extraction harness (7 parsers, 13 cleaner chains, token metrics, similarity) | `testing/parsers.py`, `metrics/` |
| Extraction profile of any PDF (scripts, invisibles, machine-readable share, n-gram overlap) | `preflight.py` |
| Rubric scorer: lexical / structural / specificity / integrity, per paragraph, no model and no network | `scoring.py` |
| PDF post-processing: font identity normalisation, metadata scrubbing | `postprocess.py` |
| FastAPI service + React studio | `api/app.py`, `frontend/` |

Every layer is opt-in, every layer is measured, and nothing is applied silently.

## Install

```bash
# backend
cd backend
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -e .

# frontend
cd ../frontend
npm install
npm run dev
```

Docker: `docker compose up --build` (backend on `:8000`, studio on `:5173`).

## Repository layout

```
backend/
  blindeyes/
    config.py          presets and per-layer configuration
    ooxml/             docx reader/writer, key file, highlight targeter
    layers/            transforms A-E (pure functions, independently testable)
    fonts/             font inspection, cmap/GSUB engineering, .odttf embedding
    metrics/           cleaners, similarity, token and normalisation metrics
    testing/           corpus generator, parsers, structural + visual verification
    preflight.py       extraction profile of a PDF
    postprocess.py     PDF font identity and metadata
    api/               FastAPI service
  tests/               46 tests: round-trip, metrics, structural, rendering
frontend/              React + Vite studio
corpus_docs/           generated 11-document regression corpus
docs/                  mission, architecture, glossary
```

## Guarantees

* **Reversible** — `decode` restores text, run properties and original font tables; the key file is
  a complete record, not a hint.
* **Local** — no outbound requests in any code path except the opt-in, off-by-default LLM metric.
* **Deterministic** — seeded RNG; the same seed and config reproduce the same output.
* **Measured** — every transform ships with a verification path (SSIM, structural diff, extraction
  report), so results are evidence, not claims.

## Status

Backend `blindeyes` 1.0.0 · 46 tests passing · Python 3.11+ · MIT-style research use.
See [`docs/MISSION.md`](docs/MISSION.md) for scope, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
for the pipeline, and [`docs/GLOSSARY.md`](docs/GLOSSARY.md) for terminology.

## Detector reliability pipeline

[`experiments/detector_pipeline/`](experiments/detector_pipeline/README.md) is the measurement rig.
It does not claim a document passes a scanner; it quantifies how much a run can prove. It validates
every proxy detector against labelled text before letting it vote, measures the encoding's effect
inside each document (paired, not pooled), fuses out-of-fold, and records real scans in a
hash-chained ledger with a beta-binomial stopping rule.

```bash
cd experiments/detector_pipeline
python run_pipeline.py selftest     # ~2 s, no model, no corpus, prints "all_pass": true
python run_pipeline.py power        # how many scans a 90 % claim actually needs
python -m pytest tests -q           # 120 tests, ~3 s
```

Read the [README](experiments/detector_pipeline/README.md) first, then the
[protocol](experiments/detector_pipeline/docs/PROTOCOL.md).
