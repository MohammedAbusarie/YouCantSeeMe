# Glossary

**Base font** — the real typeface a variant face is built from (`times.ttf`, `Carlito-Regular.ttf`…).
Its outlines, metrics and features are copied unchanged.

**Machine view** — the text a parser extracts from a document, as opposed to what a reader sees.
Blind Eyes always reports both.

**Variant face** — an embedded font whose `cmap` (and optionally `GSUB`) is rewritten so that stored
characters resolve to different glyphs. The rendered page is unchanged; the extracted character
stream is not.

**Substitution record** (formerly "answer key") — the audit trail of every digit, word or character
substitution: location, original value, stored value. It is what makes the transform reversible and
what a study compares against.

**Key file** (`*.key.json`) — the complete, replayable record of a transform: per text node, per run
property, per embedded font, per modified part. `decode` needs nothing else.

**Layer A** — bidi reordering experiments (embedding/override characters, isolates, LRM guards).

**Layer B** — padding with default-ignorable / variation-selector codepoints under a token budget.
Tests whether a pipeline keeps or strips invisible characters.

**Layer C** — glyph-equivalence variants: characters from another block that the *same font* maps to
an identical outline with identical metrics, so layout cannot shift. Selected only after verifying
`cmap`, `glyf` and `hmtx`.

**Layer D** — an embedded variant face driven by a seeded character substitution map. The page is
unchanged; copy/paste and extraction return the stored stream.

**Layer E** — substitution inside one embedded face: **E1** digits, **E2** whole-word swaps through
compiled `GSUB` ligatures, **E3** a seeded cipher restricted to explicitly marked words.

**Blind Eagle profile** (`blind_eagle`, `blind_eagle_targeted`) — the native-typeface study
profile: a variant face is built from the document's own font, substitution stays inside ASCII, and
no Unicode-plane technique is used. The `_targeted` variant applies it only to regions taken from a
highlighted PDF report, with `scope.target_expand_chars` of margin around each region.

**Preset** — a named configuration of the layers and their intensities (`light`, `balanced`,
`maximum`, `search_proof`, `visual_exact`, `visual_exact_targeted`, `pdf_variant`, `custom`).

**Preserve font identity** — build the variant face from the document's own typeface instead of
substituting an open-licensed look-alike, so the document keeps its original typography.

**`finalize-pdf`** — the CLI step that normalises a PDF exported from a transformed `.docx`:
rewrites exporter-internal font names to the real typeface, clears producer/metadata, and prints the
extraction profile. Exports made on another machine carry `___WRD_EMBED_SUB_<n>` names until this
runs.

**Cipher style (`ocr` / `random`)** — `ocr` confines every substitution to an OCR-confusion class
(vowels→vowels, ascenders→ascenders, `c`/`s`/`z`, `n`/`m`/`r`, `v`/`w`/`x`) and leaves
`cipher_substitution_rate` of the alphabet untouched, so extracted text reads like a bad scan;
`random` uses a full derangement. Both are bijective, so the rendered page never changes.

**Rubric score** — the four-dimension stylometric score from `scoring.py` (lexical 35 %,
structural 25 %, specificity 25 %, integrity 15 %). Prose is measured on a confusable-repaired copy;
integrity is measured on the file exactly as received. Bands: <40 human-leaning, 40–59 inconclusive,
60–79 substantial machine signals, ≥80 machine-like.

**Extraction profile** — the report produced by `preflight.analyse_pdf()`: script composition,
invisible character count, machine-readable share per 250-word window, and 5-gram overlap with a
reference document.

**Machine-readable share** — the proportion of words that a text analyser can still parse as
recognisable vocabulary. A study object in its own right: it says how much of a document survives
digitisation.

**Recovery rate** — for a given normalisation chain, the share of the original text a cleaner
restores from a transformed document. Reported per chain and across layer combinations in the
recovery matrix.

**SSIM** — structural similarity between two rasterised pages; the fidelity metric used for
rendering verification (1.0 = identical).

**`.odttf`** — the obfuscated font container used inside OOXML packages (ECMA-376 §14.2.1). Blind
Eyes writes it correctly so Word and LibreOffice both load embedded faces.
