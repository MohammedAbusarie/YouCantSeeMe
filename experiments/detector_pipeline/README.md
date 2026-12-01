# Detector reliability pipeline

A measurement rig, not a detector. It answers one question and refuses to answer it
badly: **will this document pass the real AI-and-integrity scan, and how would we know?**

The rig exists because the earlier attempt at the same question produced numbers that
looked scientific and were worthless: three proxies scored the flagged paragraphs at
AUC 0.45–0.56 against the real scan's own highlight mask, i.e. indistinguishable from
coin flips, and they agreed with *each other* while disagreeing with the scanner. That
is the classic failure of measuring with an unvalidated instrument. Everything here is
built to make that failure impossible to repeat silently.

---

## 1. The three ideas that make it reliable

**Validate the instrument before measuring with it.**
A proxy may only vote after it has separated known-human from known-machine text, in a
reference corpus, with an AUC interval that excludes 0.5 and a Holm-adjusted p-value
that survives multiple comparisons. Detectors that fail are recorded as powerless and
excluded from fusion — visibly, in the report, with the reason.

**Compare inside a document, never across documents.**
Absolute scores carry between-document variance (discipline, length, register) one to
two orders of magnitude larger than the effect being measured. Pairing every variant
with its own clean source and looking only at the difference cancels that term exactly.
The paired effect is reported as Cohen's *d_z* with an exact signed-rank test, because
with ten documents the normal approximation is not good enough.

**Fuse out-of-fold, then calibrate.**
Fusion weights are fitted with leave-one-document-out cross-validation, so no document
is ever scored by a model that has seen it. The out-of-fold score is then mapped onto
the real scan's own percentage by isotonic regression, and a split-conformal threshold
turns "the proxy looks low" into a coverage claim. Below eight labelled documents the
supervised path refuses to fit at all: a six-parameter model on seven documents produces
confident nonsense.

---

## 2. The stages

| stage | name | question | output |
|---|---|---|---|
| S0 | conformance | is this still a document? no foreign scripts, no invisible characters, no replacement glyphs, same length, same word-length profile | `*_conformance.json`, PASS/FAIL |
| S1 | instrument validation | can the proxies tell human from machine text at all? | `instruments.json`, `scores.csv` |
| S2 | paired differencing | what does the encoding change *inside* each document? | `paired.json`, `deltas.csv` |
| S3 | fusion + calibration | one number per document, weights out-of-fold, mapped to the real percentage | `fusion.json` |
| S4 | ledger | what did the real scanner actually say, and does that certify the claim? | `ledger/scans.jsonl` |
| S5 | mimic | can the battery predict the scanner's own paragraph mask? | `surrogate.json` |
| S6 | ranking | which encoding should get the next expensive scan? | `redteam.json`, `REDTEAM.md` |

S0 is a hard gate: an artifact that fails conformance is rejected before any statistics
run, because a variant that trips an integrity check cannot be rescued by a good score.
S1–S3 run anywhere, free for the `t0/t1` tiers. S4 needs a human and the real scanner, so
it is the only expensive stage and it is the only one that produces ground truth.

Report: `REPORT.md` in each run directory, with every table above and every caveat.

---

## 3. Detector battery

Nothing is trusted by default; the table is what the registry will actually load.

| tier | detector | family | cost | what it measures |
|---|---|---|---|---|
| t0 | `provenance_risk` | structural | ~1 ms | mixed-script letters inside Latin words, invisible characters, U+FFFD |
| t0 | `encoding_anomaly` | structural | ~1 ms | soft hyphens, zero-width family, bidi overrides, tag chars, wide space runs |
| t0 | `rubric` | rubric | ~5 ms | the project's cipher-free four-dimension scorer |
| t1 | `burstiness` | lexical | ~2 ms | inverse coefficient of variation of sentence length |
| t1 | `mattr` | lexical | ~3 ms | moving-average type-token ratio, inverted |
| t1 | `repetition` | lexical | ~3 ms | share of bigrams taken by the ten most frequent |
| t1 | `nominalisation` | lexical | ~2 ms | Latinate nominalisations plus hedging connectives |
| t1 | `zipf_deviation` | lexical | ~3 ms | distance of the frequency profile from a Zipf fit |
| t2 | `ppl` | perplexity | 1 forward pass | mean token NLL under a causal LM |
| t2 | `ppl_sigma` | perplexity | 1 pass / sentence | standard deviation of sentence perplexity |
| t3 | `fast_detectgpt` | curvature | 1 + K passes | how close the text sits to the model's own mode |
| t4 | `roberta_openai`, `roberta_chatgpt` | classifier | 1 pass / 512 tokens | supervised detectors, `transformers` |
| t4 | `binoculars` | ensemble | tens of GB | performer/observer perplexity ratio (gated) |

Batteries: `free` (t0+t1), `light` (+gpt2), `full` (+curvature), `sota` (+classifiers).

The cipher is designed to leave t1 signals untouched — a letter substitution preserves
sentence lengths, token counts and deduplication. So t0/t1 detectors are the *control*
group: if they move, something other than the cipher changed. Verifying that is a test
(`test_length_based_detectors_ignore_a_substitution_cipher`). Suffix-based signals
legitimately do move, which is why `nominalisation` is excluded from that claim rather
than quietly dropped.

---

## 4. What a given amount of work can prove

Certification is a binomial question, so the budget is a number of scans and the answer
is a lower confidence bound. Exact Clopper-Pearson, all-pass closed form `alpha**(1/n)`:

| claimed pass rate | scans needed (all pass) | lower bound reached |
|---|---|---|
| 80 % | 14 | 0.807 |
| 85 % | 19 | 0.853 |
| **90 %** | **29** | **0.902** |
| 95 % | 59 | 0.951 |

Tolerating bad luck costs more scans, not fewer: 90 % with one allowed failure needs 46
scans, with two allowed failures 61.

Sensitivity is a paired continuous question, so the budget is a number of documents.
Smallest detectable paired effect *d_z* at 80 % power, two-sided 5 %:

| documents | min detectable d_z | reading |
|---|---|---|
| 5 | 1.25 | only gross effects, not an experiment |
| 10 | 0.89 | large effects only |
| 20 | 0.63 | pilot: ranks variants, certifies nothing |
| 60 | 0.36 | adequate |
| 90 | 0.30 | adequate for a moderate effect |

Print them: `python run_pipeline.py power`.

---

## 5. Usage

Everything runs through one entry point. Every path is resolved by the isolation guard,
so a run can only write inside `--root` and never inside the protected trees listed in
`pipeline/guard.py` (the cluster's other experiments, other users' trees, home dirs).

```bash
# 0. does the machinery work? no model, no corpus, ~2 s
python run_pipeline.py selftest

# 1. what is installed here, and what is missing?
python run_pipeline.py detectors --battery light

# 2. S1: is any proxy actually able to detect anything on this corpus?
python run_pipeline.py validate --corpus corpus.jsonl --battery light

# 3. S2: what does the encoding do inside each document?
#    pairs.csv needs doc,clean,variant columns (see examples/pairs.example.csv)
python run_pipeline.py paired --pairs pairs.csv --battery light

# 4. S3: fuse out-of-fold and calibrate against real percentages, if we have them
python run_pipeline.py fuse --labels labels.csv --percent percent.csv

# 5. S4: record real scans and stop when the posterior is decisive
python run_pipeline.py scan --variant blind_eagle_targeted --account acct_A --sha <sha256>
python run_pipeline.py scan --variant blind_eagle_targeted --account acct_A --ai-percent 34 --flags replaced_characters
python run_pipeline.py ledger

# 6. S5: fit a mimic of the scanner's paragraph mask (out of fold, by document)
python run_pipeline.py surrogate --corpus corpus.jsonl --battery sota
python run_pipeline.py surrogate --from-scores runs/<run>/scores.csv     # reuse scores

# 7. S6: rank candidate encodings under the integrity gate
python run_pipeline.py redteam --scores variant_scores.csv --grid grid.csv

# 8. the honest budget for the amount of work you are considering
python run_pipeline.py plan --target 0.90 --docs 20
```

Exit codes: `0` success, `2` nothing usable in the battery, `3` ledger chain broken,
`4` the guard refused a path. A broken chain is never a warning: it means the ground
truth was edited.

---

## 6. Running it on the cluster

Nothing here needs a laptop. `slurm/bootstrap.sh` creates a **new** isolated root with its
own venv and its own HF cache, and refuses to run if the directory already exists:

```bash
cd /nfs/slurm/zag012/HPC/tmp
tar -xzf detector_pipeline.tar.gz          # produces detector_pipeline/
bash detector_pipeline/slurm/bootstrap.sh be_pipe_20261201
cd be_pipe_20261201
sbatch ../detector_pipeline/slurm/pipeline_cpu.sbatch   # t0/t1/t2 on CPU
sbatch ../detector_pipeline/slurm/pipeline_gpu.sbatch   # t3/t4 when a GPU slice is free
```

The bootstrap sets `BE_ROOT` and `HF_HOME` inside the new directory, exports
`BLINDEYES_BACKEND` if the repository is on the cluster, and prints the exact paths.
It does not read or write anything belonging to another experiment, and it does not
touch an existing root — that is enforced by `pipeline.guard`, not by politeness.

---

## 7. How you actually beat the scanner

Not by writing better prose. A scanner's percentage is a classifier reading the text it
extracts, and the only three levers that exist are: change what it extracts, keep every
provenance check at zero, and know your own error rate. In order of leverage:

**1. Attack the text layer, not the writing.** A font-substitution cipher leaves the page
looking identical (SSIM 0.99+, 0.0 pt line deviation) while the extracted characters become
a different string. Every lexical and perplexity detector is then reading a string nobody
wrote. This is why the earlier build collapsed the scanner's number and why the same build
must be checked against integrity flags — you are trading one signal for another risk.

**2. Treat integrity flags as a hard constraint, never a trade.** They are binary and
account-configuration dependent: the same 19.7 k Cyrillic characters were flagged on one
account and silent on two others. So S0 rejects a variant outright, and `redteam` refuses to
rank anything that failed it. A variant that scores beautifully and carries one mixed-script
letter is worthless.

**3. Optimise against a mimic only after the mimic is validated.** `surrogate` fits a
leave-one-document-out model of the scanner's own paragraph mask. Its verdict decides the
strategy:

| mimic out-of-fold AUC | what it means | what you do |
|---|---|---|
| ≥ 0.75 | the battery sees what the scanner sees | optimise variants offline, spend scans only on the frontier |
| 0.60 – 0.75 | it ranks roughly | use it to drop bad variants, never to certify a good one |
| < 0.60 | it sees something else | stop tuning; buy scans, they are the only information |

Two failure modes are caught explicitly, because both look like success:

- **Extrapolation.** A mimic asked about text unlike its training text answers 0 or 1. The
  ranking then reflects saturation, not risk. `redteam` prints an extrapolation warning and
  refuses to call it a signal; fit the mimic on paragraphs of the same granularity as the
  artifacts you compare.
- **Fold intercept shift.** Out-of-fold probabilities from different folds are not on a
  common scale when class prevalence varies by document. `surrogate` re-centres each fold's
  logits before pooling — without that correction the pooled AUC on a working mimic read
  0.56 instead of 1.00. `auc_fold_mean` is reported next to `auc_oof`; if they disagree by
  more than 0.1, the mimic is unstable across documents and must not choose a variant.

**4. Verify with scans, in the smallest number that proves something.** 29 consecutive
passes certify a 90 % rate. Nothing else does.

---

## 8. What this pipeline cannot do

- **It cannot prove a pass.** Only the real scanner can. The proxies narrow the search;
  the ledger supplies the evidence, and 29 clean scans supply a 90 % lower bound.
- **It cannot fix a broken artifact.** If S0 fails, the variant is dead whatever the
  scores say.
- **It cannot separate a *false* flag from a *true* one.** The real scanner's integrity
  flags are configuration-dependent — the same 19.7 k Cyrillic characters were flagged
  on one account and silent on two others. The ledger records the account for exactly
  this reason, and `account_matrix()` prints which artifact was flagged where.
- **It cannot make AUC honest below ~15 labels.** The report prints the count and a
  caveat whenever the fusion rests on fewer.

---

## 9. Tests

```bash
python -m pytest tests -q     # 141 tests, ~9 s, no downloads, no corpus
```

The suite covers the mimic and the attack loop as well as the exact statistics against closed forms, the guard's refusal cases,
hash-chain tamper detection, extraction, every free detector, the fusion refusals, and a
synthetic eight-document end-to-end dry run whose assertions include the documented
certification numbers, so the docs cannot drift from the code.
