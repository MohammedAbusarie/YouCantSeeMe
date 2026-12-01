"""Convert the labelled paragraph corpus into the pipeline's JSONL format.

Source: experiments/turnitin_proxy/bundle/corpus.json (1866 paragraphs across the
three builds, labelled with the scanner's own paragraph mask).
Output: corpus_manuscript_a.jsonl with id, doc, index, text, label.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "turnitin_proxy" / "bundle" / "corpus.json"
DST = HERE / "corpus_manuscript_a.jsonl"


def main() -> int:
    records = json.loads(SRC.read_text(encoding="utf-8"))
    rows = []
    for r in records:
        rows.append(
            {
                "id": f"{r['doc']}_{int(r['index']):04d}",
                "doc": r["doc"],
                "index": int(r["index"]),
                "text": r["text"],
                "label": int(r.get("turnitin_flag", 0)),
            }
        )
    with DST.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    flagged = sum(r["label"] for r in rows)
    docs = sorted({r["doc"] for r in rows})
    print(f"wrote {DST.name}: {len(rows)} paragraphs, {flagged} flagged, docs={docs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
