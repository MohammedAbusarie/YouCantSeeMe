"""Does a perplexity/burstiness proxy flag the same paragraphs Turnitin flags?

Runs on the cluster. For every paragraph it records:

* ``ppl``      - perplexity under a causal LM (mean token NLL, max 1024 tokens)
* ``sigma``    - sentence-length standard deviation (burstiness)
* ``rubric``   - the cipher-free four-dimension score from ``beval.scoring``
* ``turnitin`` - 1 when the paragraph falls inside the report's highlighted regions

Then it reports the AUC of each signal against that mask: 0.5 = chance, 1.0 = flags
exactly what Turnitin flagged.

    python run_proxy.py --corpus corpus.json --model gpt2 --out results.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from typing import Dict, List, Sequence

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from beval.scoring import score_text


def auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    """Rank-based AUC (Mann-Whitney U); 0.5 = chance."""
    pairs = sorted(zip(scores, labels), key=lambda kv: kv[0])
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    rank_sum = 0.0
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            if pairs[k][1] == 1:
                rank_sum += avg_rank
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def sentence_sigma(text: str) -> float:
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    lengths = [len(re.findall(r"[A-Za-z][A-Za-z'-]*", s)) for s in sentences]
    lengths = [n for n in lengths if n]
    if len(lengths) < 2:
        return 0.0
    return statistics.pstdev(lengths)


def perplexity(model, tokenizer, text: str, max_tokens: int = 1024) -> float:
    enc = tokenizer(text, return_tensors="pt", truncation=True, max_length=max_tokens)
    ids = enc["input_ids"].to(model.device)
    if ids.shape[1] < 8:
        return float("nan")
    with torch.no_grad():
        out = model(ids, labels=ids)
    return float(math.exp(min(20.0, out.loss.item())))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus.json")
    ap.add_argument("--model", default="gpt2")
    ap.add_argument("--out", default="results.csv")
    ap.add_argument("--min-words", type=int, default=25)
    ap.add_argument("--docs", default="", help="comma separated subset, e.g. clean")
    args = ap.parse_args()

    with open(args.corpus, encoding="utf-8") as fh:
        corpus = json.load(fh)
    wanted = {d.strip() for d in args.docs.split(",") if d.strip()}
    if wanted:
        corpus = [r for r in corpus if r["doc"] in wanted]

    print(f"loading {args.model} ...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForCausalLM.from_pretrained(args.model)
    model.eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    print(f"device: {device} | paragraphs: {len(corpus)}", flush=True)

    rows: List[Dict[str, object]] = []
    for i, rec in enumerate(corpus):
        words = len(rec["text"].split())
        if words < args.min_words:
            continue
        report = score_text(rec["text"])
        row = {
            "doc": rec["doc"],
            "index": rec["index"],
            "words": words,
            "turnitin": rec["turnitin_flag"],
            "overlap": rec["turnitin_overlap"],
            "ppl": perplexity(model, tokenizer, rec["text"]),
            "sigma": sentence_sigma(rec["text"]),
            "rubric": report.composite,
        }
        for dim, value in report.dimensions.items():
            row[f"dim_{dim}"] = value
        rows.append(row)
        if (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(corpus)}", flush=True)

    if not rows:
        print("no paragraph long enough")
        return

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print("\n=== AUC vs the Turnitin paragraph mask (0.5 = chance) ===")
    print(f"{'document':<12}{'n':>6}{'flag':>6}{'ppl':>8}{'1/ppl':>8}{'sigma':>8}{'rubric':>8}")
    for doc in sorted({r["doc"] for r in rows}):
        sub = [r for r in rows if r["doc"] == doc]
        labels = [int(r["turnitin"]) for r in sub]
        print(
            f"{doc:<12}{len(sub):>6}{sum(labels):>6}"
            f"{auc([r['ppl'] for r in sub], labels):>8.3f}"
            f"{auc([-r['ppl'] for r in sub], labels):>8.3f}"
            f"{auc([r['sigma'] for r in sub], labels):>8.3f}"
            f"{auc([r['rubric'] for r in sub], labels):>8.3f}"
        )
    labels = [int(r["turnitin"]) for r in rows]
    print(
        f"\npooled: n={len(rows)} flagged={sum(labels)} "
        f"ppl_auc={auc([r['ppl'] for r in rows], labels):.3f} "
        f"sigma_auc={auc([r['sigma'] for r in rows], labels):.3f} "
        f"rubric_auc={auc([r['rubric'] for r in rows], labels):.3f}"
    )
    print("wrote", args.out)


if __name__ == "__main__":
    main()
