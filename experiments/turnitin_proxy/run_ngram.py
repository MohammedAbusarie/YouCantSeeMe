"""N-gram surprisal proxy (no torch): trigram LM trained on a public English corpus,
scored per paragraph, AUC against the Turnitin paragraph mask."""
from __future__ import annotations
import argparse, csv, json, math, re, statistics, urllib.request
from collections import Counter, defaultdict
from typing import Dict, List, Sequence

CORPUS_URL = "https://www.gutenberg.org/files/2701/2701-0.txt"  # Moby-Dick


def tok(text: str) -> List[str]:
    return re.findall(r"[a-z]+", text.lower())


def auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    pairs = sorted(zip(scores, labels), key=lambda kv: kv[0])
    n_pos = sum(labels); n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0: return float("nan")
    rank_sum = 0.0; i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]: j += 1
        avg = (i + j) / 2.0 + 1.0
        rank_sum += sum(avg for k in range(i, j + 1) if pairs[k][1] == 1)
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def build(remote: bool = True) -> Dict:
    text = ""
    for url in (CORPUS_URL, "https://www.gutenberg.org/files/1342/1342-0.txt"):
        try:
            text += urllib.request.urlopen(url, timeout=60).read().decode("utf-8", "ignore")[:3_000_000]
        except Exception as exc:
            print("corpus fetch failed:", url, exc)
    toks = tok(text)
    print("training tokens:", len(toks))
    uni, bi, tri = Counter(toks), Counter(), defaultdict(Counter)
    for i in range(len(toks) - 2):
        a, b, c = toks[i], toks[i + 1], toks[i + 2]
        bi[(a, b)] += 1
        tri[(a, b)][c] += 1
    return {"uni": uni, "bi": bi, "tri": tri, "V": len(uni) + 1, "N": max(1, len(toks))}


def surprisal(tokens: List[str], lm: Dict) -> float:
    V, N = lm["V"], lm["N"]
    tot = 0.0
    for i in range(len(tokens)):
        if i >= 2:
            ctx = (tokens[i - 1], tokens[i - 2])
            num = lm["tri"].get(ctx, {}).get(tokens[i], 0)
            den = lm["bi"].get(ctx, 0)
            p = (num + 0.4) / (den + 0.4 * V) if den else (lm["uni"].get(tokens[i], 0) + 0.4) / (N + 0.4 * V)
        elif i == 1:
            p = (lm["uni"].get(tokens[i], 0) + 0.4) / (N + 0.4 * V)
        else:
            p = (lm["uni"].get(tokens[i], 0) + 0.4) / (N + 0.4 * V)
        tot += -math.log(max(p, 1e-12))
    return tot / max(1, len(tokens))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus.json")
    ap.add_argument("--out", default="results_ngram.csv")
    ap.add_argument("--min-words", type=int, default=30)
    args = ap.parse_args()
    lm = build()
    rows: List[Dict[str, object]] = []
    corpus = json.load(open(args.corpus, encoding="utf-8"))
    for rec in corpus:
        words = rec["text"].split()
        if len(words) < args.min_words: continue
        rows.append({"doc": rec["doc"], "index": rec["index"], "words": len(words),
                     "turnitin": rec["turnitin_flag"],
                     "surprisal": surprisal(tok(rec["text"]), lm)})
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(f"{'document':<12}{'n':>6}{'flag':>6}{'surprisal_auc':>15}")
    for doc in sorted({r["doc"] for r in rows}):
        sub = [r for r in rows if r["doc"] == doc]; lab = [int(r["turnitin"]) for r in sub]
        print(f"{doc:<12}{len(sub):>6}{sum(lab):>6}{auc([r['surprisal'] for r in sub], lab):>15.3f}")
    lab = [int(r["turnitin"]) for r in rows]
    print(f"\npooled n={len(rows)} flagged={sum(lab)} surprisal_auc={auc([r['surprisal'] for r in rows], lab):.3f}")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
