"""Blind Eyes - a document-fidelity and text-extraction research toolkit.

Blind Eyes studies one question: *when a page looks right, does the machine reading it
agree?*  It ships non-destructive, fully reversible transforms for OOXML documents, a
font-engineering layer that alters how glyphs are mapped inside an embedded typeface, and
a measurement suite that reports exactly what common text-extraction, clean-up and
tokenisation pipelines see afterwards.

The project exists for typography, accessibility and document-forensics research:

* measuring rendering fidelity (SSIM / structural diffs) of transformed documents,
* characterising how PDF/DOCX extraction pipelines normalise text,
* studying font embedding, cmap rewriting and OpenType feature compilation,
* producing reproducible corpora for extraction-robustness benchmarks.

Every transform is reversible with its ``.key.json``; nothing leaves the machine it runs on.
See ``docs/MISSION.md`` for scope and the research questions behind each module.
"""

__version__ = "1.0.0"
