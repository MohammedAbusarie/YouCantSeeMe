"""Explain a change in predicted flag risk: which detector moved the logit, and by how much.

Given two scores.csv files (the same paragraphs scored in two encodings) and the
surrogate used to predict, this decomposes the difference in log-odds into per
detector contributions:

    delta_logit_j = w_j * (x_j(B) - x_j(A)) / scale_j

Pure python, no models: it only reads numbers that were already produced. If the
answer is "perplexity moved and perplexity is the inverted signal", that is the
difference between a real improvement and a measurement artefact.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from typing import Dict, List, Optional, Tuple


def _para_key(row_id: str, ordinal: int) -> str:
    """Paragraph identity across two scans.

    Ids embed the document name (``clean_master_0005`` vs ``blind_eagle_targeted_0005``),
    so the shared part is the paragraph index the scan emitted, not the whole id.
    """
    m = re.search(r"(\d+)$", row_id or "")
    return f"p{int(m.group(1)):06d}" if m else f"ord{ordinal:06d}"


def read_scores(path: str) -> Dict[Tuple[str, str], float]:
    out: Dict[Tuple[str, str], float] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for ordinal, row in enumerate(csv.DictReader(fh)):
            raw = (row.get("value") or "").strip()
            if raw in ("", "nan", "None"):
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            key = _para_key(row.get("id", ""), ordinal)
            out[(key, row["detector"])] = value
    return out


def main(argv: List[str]) -> int:
    if len(argv) < 3:
        print("usage: explain_shift.py scores_A.csv scores_B.csv [surrogate.json]", file=sys.stderr)
        return 2
    a_path, b_path = argv[1], argv[2]
    sur_path = argv[3] if len(argv) > 3 else None

    a = read_scores(a_path)
    b = read_scores(b_path)
    shared = sorted({k[0] for k in a} & {k[0] for k in b})
    dets = sorted({k[1] for k in a} | {k[1] for k in b})
    print(f"paragraphs in A: {len({k[0] for k in a})}, in B: {len({k[0] for k in b})}, shared: {len(shared)}")

    weights: Dict[str, float] = {}
    scales: Dict[str, float] = {}
    if sur_path:
        sur = json.load(open(sur_path, encoding="utf-8"))
        weights = sur.get("weights", {})
        scales = dict(zip(sur.get("detectors", []), sur.get("scales", [])))
        print(f"surrogate: {sur.get('verdict')} | auc {sur.get('auc_oof', float('nan')):.3f}")

    rows = []
    for det in dets:
        pairs = [(a[(p, det)], b[(p, det)]) for p in shared if (p, det) in a and (p, det) in b]
        if not pairs:
            continue
        mean_a = sum(x for x, _ in pairs) / len(pairs)
        mean_b = sum(y for _, y in pairs) / len(pairs)
        delta = mean_b - mean_a
        scale = scales.get(det) or 1.0
        w = weights.get(det, 0.0)
        contribution = w * delta / scale
        rel = (delta / mean_a) if mean_a else float("nan")
        rows.append((det, len(pairs), mean_a, mean_b, delta, rel, w, contribution))

    print()
    print(f"{'detector':<18}{'n':>5}{'mean A':>12}{'mean B':>12}{'delta':>11}{'rel':>9}{'weight':>9}{'dlogit':>9}")
    for det, n, ma, mb, d, rel, w, c in sorted(rows, key=lambda r: -abs(r[7])):
        print(f"{det:<18}{n:>5}{ma:>12.4g}{mb:>12.4g}{d:>+11.4g}{rel:>+9.1%}{w:>+9.3f}{c:>+9.3f}")

    total = sum(r[7] for r in rows)
    print()
    print(f"sum of contributions to the logit change: {total:+.3f}")
    print(
        "positive dlogit = more likely flagged in B. A contribution that dwarfs the others is\n"
        "the one that 'explains' the difference -- check whether that detector is one the\n"
        "evidence says actually tracks the scanner."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
