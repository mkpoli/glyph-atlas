"""Curated lossless IDS component folds (`data/vocab/ids-folds.tsv`).

Maps exact, unambiguous IDS subtrees to the single encoded CJK ideograph that writes the identical
visual component inside a larger IDS (e.g. `⿰口口` -> `吅`, so `⿱⿰口口命` -> `⿱吅命`), or to the one
description kept where two group the same parts differently (`⿱艹⿱歮糸` -> `⿱蕋糸`).
A top-level IDS is never replaced by a character, and subtrees whose children carry variation selectors
do not match.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

TABLE = Path(__file__).resolve().parents[2] / "data" / "vocab" / "ids-folds.tsv"


@cache
def table() -> dict[str, str]:
    """Each curated lossless subtree with the encoded component or the description it folds into."""
    folds: dict[str, str] = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("sequence\t"):
            continue
        sequence, component, *_ = line.split("\t")
        if sequence in folds:
            raise ValueError(f"Duplicate IDS fold sequence: {sequence}")
        if not component:
            raise ValueError(f"IDS fold {sequence} has no target")
        folds[sequence] = component
    return folds
