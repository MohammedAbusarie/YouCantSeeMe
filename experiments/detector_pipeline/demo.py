"""Generate a small synthetic demo corpus and pairs, then run the whole CLI chain.

Run from the pipeline package directory:

    python demo.py            # writes runs/_demo and prints the report path

Used to sanity-check the command line wiring end to end on a machine with no model
installed (battery "free" is pure Python). Not part of the test suite; the test
suite has its own fixtures.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import run_pipeline  # noqa: E402

HUMAN = [
    "We reran the calibration four times and the third run disagreed with the second by two points.",
    "Nobody in the group could explain the gap, so we kept the more conservative estimate.",
    "The tripod was loose for half the afternoon, which is probably the whole story.",
    "Two reviewers asked for the same ablation and neither asked for the experiment that would settle it.",
    "So we added the ablation, it cost three weeks, and the conclusion did not move at all.",
    "In hindsight the honest thing was to say the dataset cannot answer the question.",
    "The second site used a different lens, so the comparison is weaker than the paper admits.",
    "I still do not know why the first run was better, and the manuscript now says so plainly.",
]
MACHINE = [
    "The proposed method demonstrates significant improvements over existing approaches in this setting.",
    "Furthermore, the ablation study provides valuable insights into the contribution of each component.",
    "Overall, the results demonstrate the potential of the proposed approach for real world applications.",
    "Moreover, the framework can be easily extended to other domains with minimal modifications required.",
]


def rot(text: str, k: int = 7) -> str:
    out = []
    for c in text:
        if "a" <= c <= "z":
            out.append(chr((ord(c) - 97 + k) % 26 + 97))
        elif "A" <= c <= "Z":
            out.append(chr((ord(c) - 65 + k) % 26 + 65))
        else:
            out.append(c)
    return "".join(out)


def main() -> int:
    root = HERE / "runs" / "_demo"
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)

    # six documents, each mixing unflagged paragraphs with a couple of flagged ones --
    # the shape a real manuscript has, and the only shape in which leave-one-document-out
    # can evaluate anything
    corpus = []
    for d in range(6):
        for i, text in enumerate(HUMAN[:6]):
            corpus.append({"id": f"d{d}h{i:02d}", "doc": f"paper_{d}", "index": i, "text": text, "label": 0})
        for i, text in enumerate(MACHINE[:2]):
            corpus.append({"id": f"d{d}m{i:02d}", "doc": f"paper_{d}", "index": 10 + i, "text": text, "label": 1})
    (root / "corpus.jsonl").write_text("\n".join(json.dumps(r) for r in corpus) + "\n", encoding="utf-8")

    pairs = []
    for i in range(10):
        # documents differ from each other, so deltas are not degenerate; and they are
        # long enough that every detector in the free battery has coverage
        body = HUMAN[i % 4:] + HUMAN[:i % 4] + MACHINE[: (i % 3)]
        clean = " ".join(body * 2) + f" Variation {i} was kept short on purpose for the demo run."
        (docs / f"d{i:02d}_clean.txt").write_text(clean, encoding="utf-8")
        variant = rot(clean)
        if i < 5:
            variant = variant.replace("o", "\u043e", 40)  # a poisoned variant, must fail S0
        (docs / f"d{i:02d}_variant.txt").write_text(variant, encoding="utf-8")
        pairs.append(f"d{i:02d},docs/d{i:02d}_clean.txt,docs/d{i:02d}_variant.txt")
    (root / "pairs.csv").write_text("doc,clean,variant\n" + "\n".join(pairs) + "\n", encoding="utf-8")

    labels = {f"d{i:02d}": (1 if i < 5 else 0) for i in range(10)}
    (root / "labels.csv").write_text("doc,label\n" + "\n".join(f"{k},{v}" for k, v in labels.items()) + "\n", encoding="utf-8")
    percent = {f"d{i:02d}": (41.0 if i < 5 else 9.0) for i in range(10)}
    (root / "percent.csv").write_text("doc,real_percent\n" + "\n".join(f"{k},{v:g}" for k, v in percent.items()) + "\n", encoding="utf-8")

    base = ["--root", str(root)]
    first = [
        base + ["validate", "--corpus", str(root / "corpus.jsonl"), "--battery", "free", "--run", "v1", "--min-words", "4"],
        base + ["paired", "--pairs", str(root / "pairs.csv"), "--battery", "free", "--run", "v1", "--min-words", "4"],
        base + ["fuse", "--run", "v1", "--labels", str(root / "labels.csv"), "--percent", str(root / "percent.csv"), "--battery", "free"],
        base + ["surrogate", "--from-scores", str(root / "v1" / "scores.csv"), "--run", "v1"],
    ]

    def build_variant_scores() -> None:
        """Turn the paired run into variant-level paragraph scores + an artifact grid."""
        import csv as _csv

        paired_csv = root / "v1" / "paired_scores.csv"
        if not paired_csv.exists():
            return
        with paired_csv.open(newline="", encoding="utf-8") as fh:
            rows = list(_csv.DictReader(fh))
        with (root / "variant_scores.csv").open("w", newline="", encoding="utf-8") as fh:
            w = _csv.DictWriter(fh, fieldnames=["variant", "doc", "id", "detector", "value"])
            w.writeheader()
            for r in rows:
                w.writerow(
                    {
                        "variant": "clean" if r["kind"] == "clean" else "cipher_ocr",
                        "doc": r["doc"],
                        "id": f"{r['doc']}_all",
                        "detector": r["detector"],
                        "value": r["value"],
                    }
                )
        docs = sorted({r["doc"] for r in rows})
        (root / "grid.csv").write_text(
            "variant,doc,conformance,readable_share,decode_ok,real_percent\n"
            + "\n".join(f"clean,{d},PASS,1.00,True,27" for d in docs)
            + "\n"
            + "\n".join(f"cipher_ocr,{d},PASS,0.35,True," for d in docs)
            + "\n",
            encoding="utf-8",
        )

    second = [
        base + ["redteam", "--scores", str(root / "variant_scores.csv"), "--grid", str(root / "grid.csv"), "--run", "v1"],
        base + ["report", "--run", "v1"],
    ]

    for step in first:
        print("\n$ run_pipeline.py " + " ".join(step[2:]))
        code = run_pipeline.main(step)
        print(f"  exit {code}")
        if code not in (0, 2):
            return code
    build_variant_scores()
    for step in second:
        print("\n$ run_pipeline.py " + " ".join(step[2:]))
        code = run_pipeline.main(step)
        print(f"  exit {code}")
        if code not in (0, 2):
            return code
    print(f"\nreport: {root / 'v1' / 'REPORT.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
