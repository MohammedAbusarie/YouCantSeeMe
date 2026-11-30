# Proxy vs Turnitin — first results from the cluster

**Question.** Turnitin prints one AI percentage per document. Can a local proxy
(perplexity / burstiness / a stylistic rubric) tell us *which paragraphs* it will flag?

**Setup.** Everything runs on the HPC cluster, isolated under
`/nfs/slurm/zag012/HPC/tmp/turnitin_proxy/` (own venv, own HF cache, bundle uploaded from
`experiments/turnitin_proxy/bundle`). No model runs on the workstation.

**Labels.** 622 paragraphs of the manuscript; a paragraph counts as flagged when its 4-gram
overlap with the paid report's highlighted regions is ≥ 5 grams or ≥ 15 %. That yields 36
flagged paragraphs (the body paragraphs Turnitin painted). The same paragraph index carries
the same label in the transformed builds, so the three documents are directly comparable.

## Result 1 — the stylistic rubric does **not** track Turnitin

AUC against the paragraph mask (0.5 = chance, 1.0 = perfect agreement), 110 paragraphs per
document with ≥ 30 words:

| document | flagged | rubric | burstiness (σ) | lexical | structural |
|---|---|---|---|---|---|
| clean | 31 | **0.452** | 0.561 | 0.449 | 0.427 |
| homoglyph build | 31 | **0.563** | 0.547 | 0.572 | 0.498 |
| cipher build | 31 | 0.382 | 0.561 | 0.388 | 0.427 |
| pooled | 93 | **0.458** | 0.544 | — | — |

Read it plainly: a NoteGPT-style dimension score is **at or below chance** at predicting
which paragraphs Turnitin colours. Burstiness (sentence-length σ) is barely above chance.
This is the honest answer to "can we imitate the scorer with a rubric?" — no.

The cipher row is included only to show the obvious: once the text layer is substituted, no
text proxy has anything to say (AUC collapses), which is exactly why Turnitin's number drops
on that artifact.

## Result 2 — infrastructure notes

* The shared environment `/nfs/slurm/zag012/venv` has a **broken torch** on the login node
  (`ModuleNotFoundError: torch._utils`), so nothing can reuse it.
* `python3 -m venv` fails without `ensurepip`; the workaround used here is
  `python3 -m venv --without-pip` + `get-pip.py`, then
  `pip install torch --index-url https://download.pytorch.org/whl/cpu`.
* Gutenberg was unreachable from the cluster (HTTP 503), so the n-gram sanity model could not
  be trained; that run is invalid and is not reported.

## Still running

`gpt2` perplexity per paragraph (same corpus, same labels) — the torch CPU wheel is still
downloading at the time of writing. When it lands:

```bash
cd /nfs/slurm/zag012/HPC/tmp/turnitin_proxy
bash run.sh          # writes bundle/results_gpt2.csv and prints AUC per document
```

Expected reading: `ppl` AUC tells us whether a real language model ranks Turnitin's flagged
paragraphs higher than the rest. Prior work says supervised detectors and perplexity proxies
agree weakly, so an AUC in the 0.5–0.65 band is the realistic outcome — which is the argument
for calibrating against real scans rather than trusting any single proxy.

## What this means for the pipeline

1. **No local proxy is a stand-in for Turnitin.** Not the rubric, not burstiness. Use them to
   find machine-sounding prose, never to predict the number.
2. **The number only comes from a scan** — so the cheapest strategy is to spend scans on
   *candidate variants* of the same document and record every (document, %, flags) triple.
   With ~15–20 such triples a calibrated mapping becomes possible; with four it does not.
3. **The artefact layer is binary, not statistical.** Whether a file carries mixed-script or
   invisible characters is a fact we can check offline (`preflight`), and it is the part that
   reliably produces an integrity flag. Keep it at zero and the remaining uncertainty is only
   the classifier's opinion of the prose.
