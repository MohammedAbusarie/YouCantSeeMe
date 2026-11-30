"""Detector-reliability pipeline for the Blind Eyes project.

The package answers one question with defensible statistics: *is this artifact
likely to pass a real AI-and-integrity detector, and how would we know?*

Layers, cheap to expensive:

``stats``     exact binomial/beta/rank machinery, standard library only
``guard``     the isolation contract: nothing is written outside the run root
``manifest``  hash-chained provenance for proxy runs and for real scans
``textio``    dependency-light extraction (docx via zipfile) plus hashing
``detectors`` the battery, from 1 ms lexical counters to GPU classifiers
``fusion``    instrument validation, paired differencing, out-of-fold fusion
``power``     what a given number of documents or scans can actually prove
``stages``    the S0..S4 pipeline and its markdown report
"""

from __future__ import annotations

__all__ = [
    "fusion",
    "guard",
    "manifest",
    "power",
    "stages",
    "stats",
    "textio",
]

__version__ = "1.0.0"
