"""Build the remote evaluation bundle: beval package + corpus + runner.

Run locally only for text assembly (no models, no GPU). Everything compute-related
executes on the HPC cluster.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import zipfile

from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = os.path.join(HERE, "bundle")
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def q(tag: str) -> str:
    return f"{{{W}}}{tag}"


def paragraphs(path: str) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    out = []
    for p in root.iter(q("p")):
        text = "".join(x.text or "" for x in p.iter(q("t")))
        if text.strip():
            out.append(text)
    return out


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def four_grams(text: str) -> set[tuple[str, ...]]:
    toks = tokens(text)
    return {tuple(toks[i : i + 4]) for i in range(len(toks) - 3)}


def main() -> None:
    shutil.rmtree(BUNDLE, ignore_errors=True)
    os.makedirs(os.path.join(BUNDLE, "beval"), exist_ok=True)

    open(os.path.join(BUNDLE, "beval", "__init__.py"), "w").write("")

    open(os.path.join(BUNDLE, "beval", "normalization.py"), "w", encoding="utf-8").write(
        '''"""Minimal confusable/invisible normalisation for the evaluation bundle."""
from __future__ import annotations
import unicodedata

_PRESERVED = set("\\n\\r\\t")
_EXPLICIT = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF}


def is_default_ignorable(ch: str) -> bool:
    if ch in _PRESERVED:
        return False
    if ord(ch) in _EXPLICIT:
        return True
    return unicodedata.category(ch) in ("Cf", "Cc")


def strip_default_ignorables(text: str) -> str:
    return "".join(ch for ch in text if not is_default_ignorable(ch))


def confusable_skeleton(text: str) -> str:
    if not text:
        return ""
    out = []
    for ch in unicodedata.normalize("NFD", text):
        if ord(ch) < 128:
            out.append(ch)
            continue
        nfkc = unicodedata.normalize("NFKC", ch)
        out.append(nfkc)
    return unicodedata.normalize("NFKC", "".join(out))
'''
    )

    scoring_src = open(
        os.path.join(REPO, "backend", "blindeyes", "scoring.py"), encoding="utf-8"
    ).read()
    scoring_src = scoring_src.replace(
        "from .metrics.normalization import confusable_skeleton, strip_default_ignorables",
        "from .normalization import confusable_skeleton, strip_default_ignorables",
    )
    open(os.path.join(BUNDLE, "beval", "scoring.py"), "w", encoding="utf-8").write(scoring_src)

    # --- reference: the paragraphs Turnitin painted (from the paid report)
    import sys

    sys.path.insert(0, os.path.join(REPO, "backend"))
    from blindeyes.ooxml.highlight_targeter import extract_pdf_highlights

    report = os.path.join(
        os.path.expanduser("~"),
        "Downloads",
        "paper_a_v5_humanized_opus_turnitin.pdf",
    )
    hl = extract_pdf_highlights(report, color_mode="blue")
    flagged_grams: set[tuple[str, ...]] = set()
    for phrase in hl.phrases:
        flagged_grams |= four_grams(phrase)

    documents = {
        "clean": os.path.join(REPO, "Word Files", "paper_a_v5_humanized_opus.docx"),
        "homoglyph": os.path.join(
            REPO,
            "Word Files",
            "Multi-Branch Visibility-Guided Distillation for Occluded Person Re-Identification_finaldraft.docx",
        ),
        "cipher": os.path.join(REPO, "output_blind_eagle", "paper_a_blind_eagle_targeted.docx"),
    }

    # 1) decide which paragraphs the report flagged, on the clean manuscript
    clean_paras = paragraphs(documents["clean"])
    clean_flags: Dict[int, float] = {}
    for idx, text in enumerate(clean_paras):
        grams = four_grams(text)
        shared = len(grams & flagged_grams)
        overlap = shared / len(grams) if grams else 0.0
        clean_flags[idx] = overlap if (shared >= 5 or overlap >= 0.15) else 0.0

    # 2) the same paragraph index carries the same label in every build of the document
    corpus = []
    for name, path in documents.items():
        if not os.path.exists(path):
            continue
        for idx, text in enumerate(paragraphs(path)):
            overlap = clean_flags.get(idx, 0.0)
            corpus.append(
                {
                    "doc": name,
                    "index": idx,
                    "text": text,
                    "turnitin_flag": 1 if overlap > 0 else 0,
                    "turnitin_overlap": round(overlap, 3),
                }
            )

    with open(os.path.join(BUNDLE, "corpus.json"), "w", encoding="utf-8") as fh:
        json.dump(corpus, fh, ensure_ascii=False)

    n = len(corpus)
    flagged = sum(r["turnitin_flag"] for r in corpus)
    print(f"corpus: {n} paragraphs, {flagged} flagged by Turnitin highlights")
    for name in documents:
        sub = [r for r in corpus if r["doc"] == name]
        if sub:
            print(f"  {name:10s} {len(sub):4d} paragraphs, {sum(r['turnitin_flag'] for r in sub):3d} flagged")
    print("bundle:", BUNDLE)


if __name__ == '__main__':
    main()

