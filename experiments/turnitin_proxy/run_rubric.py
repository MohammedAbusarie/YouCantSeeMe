"""Rubric-only pass: no torch, no model. Computes the cipher-free score + burstiness
for every paragraph and reports AUC against the Turnitin paragraph mask."""
from __future__ import annotations
import argparse, csv, json, re, statistics
from typing import Dict, List, Sequence
from beval.scoring import score_text


def auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    pairs = sorted(zip(scores, labels), key=lambda kv: kv[0])
    n_pos = sum(labels); n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    rank_sum = 0.0; i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        rank_sum += sum(avg for k in range(i, j + 1) if pairs[k][1] == 1)
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def sigma(text: str) -> float:
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    lens = [len(re.findall(r"[A-Za-z][A-Za-z'-]*", s)) for s in sents]
    lens = [n for n in lens if n]
    return statistics.pstdev(lens) if len(lens) > 1 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus.json")
    ap.add_argument("--out", default="results_rubric.csv")
    ap.add_argument("--min-words", type=int, default=30)
    args = ap.parse_args()
    corpus = json.load(open(args.corpus, encoding="utf-8"))
    rows: List[Dict[str, object]] = []
    for rec in corpus:
        if len(rec["text"].split()) < args.min_words:
            continue
        rep = score_text(rec["text"])
        row = {"doc": rec["doc"], "index": rec["index"], "words": len(rec["text"].split()),
               "turnitin": rec["turnitin_flag"], "rubric": rep.composite, "sigma": sigma(rec["text"])}
        for k, v in rep.dimensions.items():
            row["dim_" + k] = v
        rows.append(row)
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(f"{'document':<12}{'n':>6}{'flag':>6}{'rubric':>9}{'sigma':>8}{'lexical':>9}{'struct':>8}")
    for doc in sorted({r["doc"] for r in rows}):
        sub = [r for r in rows if r["doc"] == doc]
        lab = [int(r["turnitin"]) for r in sub]
        print(f"{doc:<12}{len(sub):>6}{sum(lab):>6}"
              f"{auc([r['rubric'] for r in sub], lab):>9.3f}"
              f"{auc([r['sigma'] for r in sub], lab):>8.3f}"
              f"{auc([r['dim_lexical'] for r in sub], lab):>9.3f}"
              f"{auc([r['dim_structural'] for r in sub], lab):>8.3f}")
    lab = [int(r["turnitin"]) for r in rows]
    print(f"\npooled n={len(rows)} flagged={sum(lab)} rubric_auc={auc([r['rubric'] for r in rows], lab):.3f} "
          f"sigma_auc={auc([r['sigma'] for r in rows], lab):.3f}")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
