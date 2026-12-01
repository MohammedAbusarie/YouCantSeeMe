"""Extract the text layer of the Word files into one-paragraph-per-line .txt.

The detectors only ever see extracted text, so shipping the extracted text (a few
hundred KB) to the cluster is equivalent to shipping a 14 MB docx -- and it keeps
the upload small and the paragraph boundaries explicit.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from pipeline import textio  # noqa: E402

REPO = HERE.parents[1]
TARGETS = {
    "clean_master": REPO / "output_blind_eagle" / "paper_a_clean_for_editing.docx",
    "blind_eagle_targeted": REPO / "output_blind_eagle" / "paper_a_blind_eagle_targeted.docx",
    "finaldraft": REPO / "Word Files" / "Multi-Branch Visibility-Guided Distillation for Occluded Person Re-Identification_finaldraft.docx",
    "humanized_opus": REPO / "Word Files" / "paper_a_v5_humanized_opus.docx",
}
OUT = HERE / "corpus"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, path in TARGETS.items():
        if not path.exists():
            print(f"missing: {path}")
            continue
        paras = textio.document_paragraphs(path)
        words = sum(textio.word_count(p) for p in paras)
        dst = OUT / f"{name}.txt"
        dst.write_text("\n".join(paras) + "\n", encoding="utf-8", newline="\n")
        long_paras = sum(1 for p in paras if textio.word_count(p) >= 25)
        print(f"{name:<22} {len(paras):>4} paragraphs  {words:>6} words  "
              f"{long_paras:>4} with >= 25 words  -> {dst.name} ({dst.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
