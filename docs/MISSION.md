# Mission

## The question

A document has two lives. On screen it is a page: glyphs, spacing, line breaks, figures. In a
machine it is a character stream produced by an extractor, then normalised, tokenised and scored.
Those two lives are rarely identical, and almost nobody checks.

Blind Eyes exists to make the gap measurable, reproducible and reversible.

## Research scope

1. **Fidelity measurement.** Given a transform, how much of the rendered page is preserved?
   We quantify it — structural XML diff plus 150 dpi raster comparison with per-page SSIM — instead
   of trusting a visual glance.
2. **Extraction characterisation.** What does each common pipeline actually return for the same
   file? `testing/parsers.py` covers python-docx, docx2txt, PyMuPDF, pdfminer, LibreOffice and
   Word exports; `metrics/cleaners.py` applies thirteen normalisation chains plus chained
   combinations and reports recovery rates per chain.
3. **Font engineering.** TrueType/OpenType tables are data. We rewrite `cmap` subtables, compile
   `GSUB` ligature rules, package `.odttf` obfuscated fonts inside OOXML, and verify that outlines,
   advance widths, side bearings and kerning are untouched by comparing glyph IDs against the base
   font. This is standard type-technology work with a measurement harness around it.
4. **Document forensics.** `preflight.py` describes any PDF the way an analysis service would see
   it: which scripts appear, how many invisible characters exist, how much of the text survives as
   recognisable vocabulary, and how much 5-gram overlap it has with a reference. Useful for
   auditing conversions, archives and accessibility pipelines.
5. **Reproducible corpora.** `testing/corpus.py` generates eleven documents that stress the parts of
   OOXML that break in the wild: tables, headers/footers, footnotes, multi-column justification,
   text boxes and images, OMML equations, code blocks, mixed Arabic/English, font-heavy runs, a
   20+ page document, and an open-font document for Layer E.

## Design principles

* **Reversible by construction.** Every mutation is recorded in a key file (text nodes, run
  properties, embedded font parts, part backups). `decode` restores the original hash.
* **Measure, don't assert.** A transform that cannot be verified against the original does not ship.
* **Offline and local.** No accounts, no uploads, no telemetry. The single opt-in network path (an
  LLM-based readability metric) is disabled by default and requires an explicit key.
* **Composable layers.** A–E are independent pure functions with their own tests, so a study can
  isolate one variable at a time.
* **Honest reporting.** Reports state what was and was not preserved. Where a technique has a known
  cost (copy-paste behaviour, small-caps layout, font availability), the cost is documented next to
  the benefit.

## Out of scope

* The project does not assert authorship of any document; it is a measurement and typesetting
  toolkit. Editorial and academic-integrity decisions belong to people and their institutions.
* No content is fetched, generated or rewritten from third-party sources.
* No attempt is made to defeat, spoof or interact with any external service. All verification paths
  run locally against files you already have.

## Who it is for

Type designers and font engineers checking metric preservation; accessibility and archival engineers
auditing extraction pipelines; researchers who need a reproducible corpus for document-processing
benchmarks; and anyone who has ever asked "the PDF looks fine — but what does the computer think it
says?"
