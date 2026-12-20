"""Curated lossless IDS component folds (`data/vocab/ids-folds.tsv`).

Maps exact, unambiguous IDS subtrees to the single encoded CJK ideograph that writes the identical
visual component inside a larger IDS (e.g. `⿰口口` -> `吅`, so `⿱⿰口口命` -> `⿱吅命`).
The top-level IDS itself is never replaced, and subtrees whose children carry variation selectors
do not match.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

TABLE = Path(__file__).resolve().parents[2] / "data" / "vocab" / "ids-folds.tsv"


@cache
def table() -> dict[str, str]:
    """Each curated lossless subtree with the single encoded component it folds into."""
    folds: dict[str, str] = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("sequence\t"):
            continue
        sequence, component, *_ = line.split("\t")
        if sequence in folds:
            raise ValueError(f"Duplicate IDS fold sequence: {sequence}")
        if len(component) != 1:
            raise ValueError(f"IDS fold target for {sequence} must be one character, got {component!r}")
        folds[sequence] = component
    return folds
