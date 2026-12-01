# Protocol: how these detectors get tested

This is the operational document. It says what is measured, in what order, with what
controls, and what result would change the conclusion. If a run does not follow it, the
run is an anecdote.

Everything below assumes the real scanner is a **black box with a coarse output**:
an integer percentage, a suppression rule below its threshold, and a set of integrity
flags whose behaviour depends on the account's configuration. A black box with a coarse
output cannot be reverse-engineered by scoring documents and squinting at numbers. It can
only be *certified*, which is a different statistical object, and it can be *predicted*,
which requires labels.

---

## 0. Definitions

| term | meaning |
|---|---|
| **artifact** | the exact file submitted: PDF or DOCX. Identified by its sha256, always. |
| **variant** | an encoding configuration (cipher style, intensity, targeting, seed). |
| **pass** | the scanner surfaced no AI percentage and no integrity flag for that artifact. |
| **fail** | a percentage at or above the account's threshold, or any integrity flag. |
| **label** | the observed pass/fail for one artifact, plus the raw percentage and flags. |
| **ground truth** | only what the scanner returned. Never a proxy score, never an opinion. |

A pass rate is a property of *(variant, account, scanner version)* — all three, because
the same artifact demonstrably behaves differently on different accounts.

---

## 1. The six hypotheses, in the order they must be tested

Testing them out of order is the mistake the earlier attempt made.

| # | hypothesis | design | gate to continue |
|---|---|---|---|
| H1 | *the proxies can detect anything at all* | labelled corpus, human vs machine, per-detector AUC | ≥ 1 detector with AUC CI excluding 0.5 after Holm, in ≥ 2 families |
| H2 | *the encoding measurably changes what a proxy sees, inside a document* | paired clean/variant per document, exact signed-rank | a paired effect with an interval, or an explicit "no effect detected" |
| H3 | *the variant's pass rate exceeds the target on the real scanner* | repeated real scans, beta-binomial stop | posterior P(rate > target) ≥ 0.95 |
| H4 | *the fused score predicts the real percentage* | ≥ 15 labelled artifacts, isotonic fit | Spearman ≥ 0.5 and a usable prediction band |
| H5 | *the battery can predict the scanner’s own paragraph mask* | leave-one-document-out mimic, fold-centred logits | out-of-fold AUC ≥ 0.75 with CI low > 0.5 |
| H6 | *one variant beats another before any scan* | integrity gate, then risk, then Pareto frontier | a single point on the frontier worth 29 scans |

H1 failing means **stop**: no downstream number means anything, and the honest output is
"the proxies are powerless here". H2 failing means the encoding does not do what the
theory says, which is a finding, not a setback. H3 is the only one that produces a claim
about passing. H4 is optional and only makes future runs cheaper.

---

## 2. Experiment 0 — instrument validation (H1)

**Material.** 200 human paragraphs and 200 machine paragraphs, same domain and length
band as the manuscripts. Human: the author's own earlier drafts and the reference
manuscripts. Machine: the model's raw output on comparable prompts, unedited.

**Why 200/200.** At that size the AUC interval half-width is about 0.09, so a detector
with true AUC 0.75 is distinguishable from chance and a detector with 0.55 is not. With
40/40 the intervals overlap and the exercise is decorative.

**Run.**

```bash
python run_pipeline.py validate --corpus corpus.jsonl --battery light --min-words 40
```

**Read.** `instruments.json`: per detector, AUC with a 95 % interval, TPR at 5 % false
positives, Holm-adjusted p, and a verdict. Usable detectors are the only ones that may
vote in S3.

**Two traps this stage is designed to catch.**

1. *A detector that flags everything.* High AUC with a high false-positive rate on human
   text is useless, because the scanner suppresses percentages below its threshold —
   a proxy that fires at 40 % on clean human prose is mis-calibrated relative to the
   thing it is standing in for. That is why the operating point at 5 % FPR is reported
   next to the AUC, not instead of it.
2. *Three detectors that are one detector.* If the pairwise Spearman between deltas has a
   mean above 0.9, the battery has one effective member and fusion adds nothing. S3 prints
   `agreement.redundant` for exactly this reason.

---

## 3. Experiment 1 — paired sensitivity (H2)

**Material.** N documents. For each: the clean source and its encoded variant, same
content, one variable changed.

**Design.** Within-document differencing: `delta = score(variant) - score(clean)`,
oriented so positive always means "more machine-like". Between-document variance is
removed by construction rather than by a covariate.

**Sizing.** Smallest detectable *d_z* is `(z_{0.975} + z_{0.8}) / sqrt(N)`, so N = 20
detects 0.63 and N = 60 detects 0.36. **Twenty documents is a pilot.** Twenty documents
is enough to rank two variants; it is not enough to certify anything, and the report says
so in the same sentence in which it prints the number.

**What must hold before the numbers are read.** S0 conformance PASS for every variant:
no foreign scripts, no invisible characters, no replacement glyphs, ASCII share ≥ 0.98,
word count within 5 %, word-length profile KS distance ≤ 0.15. A variant that fails any of
these is a broken file, and its scores are meaningless however good they look.

**Control group built into the battery.** The cipher is a letter substitution, so
`burstiness`, `mattr` and `repetition` must be *unchanged* by it. If they move, something
other than the cipher changed the text — a real finding about the pipeline. This is an
assertion in the test suite, not a hope.

---

## 4. Experiment 2 — certification on the real scanner (H3)

This is the only stage that touches the real scanner, and it is expensive, so it has the
tightest protocol.

### 4.1 The artifact chain

1. The Word file is the editable master. The supervisor exports the PDF himself.
2. Before submission, run `python -m blindeyes.cli finalize-pdf <exported.pdf>` on the
   export. Exported PDFs carry the alias family name in `BaseFont` and in the embedded
   font's name table; this rewrites both to the installed family and empties the metadata.
   Without it the file announces the encoding in its own font table.
3. Hash the **final PDF** — not the DOCX, not an intermediate: `sha256sum artifact.pdf`.
4. Submit, record, and keep the PDF immutable afterwards. If it must be re-exported, it is
   a new artifact with a new hash.

### 4.2 Controls, one per session

| control | purpose | how |
|---|---|---|
| **clean baseline** | what the scanner says about an unencoded document on this account | submit one clean paper, expect a low percentage and no flags |
| **known-bad** | detect an account whose configuration fires integrity flags | submit the archived homoglyph document; if it does *not* flag, this account cannot produce integrity evidence |
| **repeat** | estimate scanner noise | submit the same artifact twice, a session apart, and compare |

The repeat control matters more than it looks: if the same artifact yields 18 % and 24 %,
then a single scan is not a measurement and the certification budget doubles.

### 4.3 Blinding and ordering

- Variant identity is replaced by its artifact hash in the ledger's working copy; whoever
  submits does not know which variant is which.
- One artifact per submission. Never two variants in one session on one account.
- Order is randomised, not alternated: alternation leaks the pattern to anyone watching
  the account history, and the scanner's own state may drift across a session.
- Never submit the same text twice on the same account in the same session — that is a
  similarity signal, which is a different flag from the one being measured.

### 4.4 Recording

One line per scan, appended and hash-chained; editing a past line breaks the chain and
`verify()` says so.

```bash
python run_pipeline.py scan \
  --variant blind_eagle_targeted \
  --account acct_A \
  --sha <sha256 of the submitted PDF> \
  --ai-percent 34 \            # omit entirely when the scanner shows a suppressed value
  --flags replaced_characters  # comma separated, empty for none
```

`--account` is a pseudonym for a *configuration*, not a person. It exists because the same
19.7 k Cyrillic characters were flagged on one account and silent on two others: without
the account label those three observations average into a fiction.

### 4.5 Stopping rule

Beta-binomial posterior with a Jeffreys prior over the pass rate, updated per scan:

- **certified** when P(rate > target | data) ≥ 0.95;
- **rejected** when P(rate > floor | data) ≤ 0.05, where floor is the lowest rate worth
  having (default 20 %);
- **continue** otherwise.

For a 90 % claim that is 29 consecutive passes. With one failure allowed, 46 scans. The
rule is printed by `python run_pipeline.py plan`.

Report the posterior mean *and* its interval. A bare "it passed" is not a result; "29/29,
lower bound 0.90" is.

---

## 5. Experiment 3 — calibration (H4)

Once ≥ 15 artifacts have real percentages (and both outcomes are represented), fit the
monotone map from fused score to scanner percentage:

```bash
python run_pipeline.py fuse --labels labels.csv --percent percent.csv
```

Isotonic regression, because the relationship is monotone by construction and there is no
basis for assuming its shape. Output: knots, residual SD, the score corresponding to the
threshold, and Spearman. After that, every new artifact gets a predicted percentage with a
± interval instead of a scan — and the interval is only honest for artifacts that resemble
the calibration set.

---

## 6. Experiment 4 — the mimic and the ranking loop (H5, H6)

H1–H4 measure. This section is the only part of the protocol that *chooses* something, and it
is where a project like this usually fools itself, so the guards are explicit.

### 6.1 H5 — can the battery predict the scanner's own mask?

Fit a leave-one-document-out model from paragraph scores to the scanner's paragraph mask:

```bash
python run_pipeline.py surrogate --corpus corpus.jsonl --battery sota
```

The verdict decides the strategy, not the mood:

| out-of-fold AUC | verdict | consequence |
|---|---|---|
| ≥ 0.75, CI low > 0.5 | `mimic-usable` | variants may be ranked offline |
| 0.60 – 0.75 | `mimic-weak` | use it only to reject bad variants |
| < 0.60 | `mimic-useless` | stop tuning; only scans carry information |

Two corrections are mandatory, because both failures look like success:

- **Fold intercept shift.** Class prevalence differs between documents, so out-of-fold
  probabilities from different folds are not on a common scale. Each fold's logits are
  re-centred on the grand mean before pooling. Without this, a mimic that separates perfectly
  reports 0.56. `auc_fold_mean` (per-document AUCs, only for documents holding both classes)
  is printed beside `auc_oof`; a gap above 0.1 means the mimic is unstable and may not rank.
- **Extrapolation.** A mimic asked about text unlike its training text answers 0 or 1. Any
  document with more than half its paragraphs saturated gets `extrapolation_warning`, and
  `redteam` refuses to present its share as a ranking signal. The usual cause is fitting on
  paragraphs and scoring whole documents.

### 6.2 H6 — which variant earns the next scan?

```bash
python run_pipeline.py redteam --scores variant_scores.csv --grid grid.csv
```

`grid.csv` carries what the scores cannot: `variant,doc,conformance,readable_share,decode_ok,real_percent`.

Ranking rules, in order:

1. **Integrity gate.** `conformance != PASS` → rejected outright, whatever the score. Flags
   are binary and account-dependent; no number compensates for one.
2. **Risk.** Among survivors, lower expected flagged share ranks first.
3. **Frontier.** The Pareto set of (expected flagged share, readable share) is the only
   honest menu: the point that maximises readability at an acceptable share is the one to
   defend, and the one to spend scans on.
4. **Decode failure.** A variant that cannot be decoded back to the original is a dead end
   even if it ranks first.

Then spend scans on one point of the frontier, and use the stopping rule in §4.5. Ranking is
not evidence; it is only how you avoid spending scans on variants that were never plausible.

---

## 7. Threats to validity, named

| threat | effect | mitigation |
|---|---|---|
| scanner version or model update | the same artifact changes verdict | record the date; re-baseline the clean control every session |
| account configuration | integrity flags fire on one account, not another | account label in every record; `account_matrix()` |
| template drift | the encoding changes as the DOCX is edited | re-encode from the clean master; conformance gate |
| PDF export path | alias font name and metadata leak the encoding | `finalize-pdf` before hashing and submitting |
| prose confound | the scan reacts to words, not to the encoding | the clean baseline control separates the two |
| selection on results | variants that pass get rescanned, failures get dropped | fixed number of scans per variant, decided before the first submission |
| our own tuning | the battery gets fitted to whatever passed | weights fitted out-of-fold; labels never reused for both fitting and scoring |

---

## 8. Failure playbooks

**An integrity flag appears.** Stop the session. The cause is provenance, not prose: check
`provenance_risk`, `encoding_anomaly` and the S0 report for that artifact. A flag means the
artifact is out of scope for the current variant; the fix is at the encoder, not at the
submission.

**A percentage appears above the threshold.** Note which paragraph ranges are highlighted.
If the scan reacts to prose, the paired design should show it: a variant whose lexical
deltas are zero and whose percentage still moved means the scanner is reading something
the battery cannot see. That is a battery gap, not a cipher failure, and the next step is
another detector family, not more tuning of the same one.

**The battery says nothing is usable.** Run `detectors` to see what is missing, install the
tier that is absent, and re-run H1. Do not skip to H2 with an unvalidated battery; that is
how AUC 0.45 happened the first time.

**The ledger chain fails to verify.** The ground truth has been edited. Restore from the
copy that verifies, and treat every scan added after the break as unrecorded.
