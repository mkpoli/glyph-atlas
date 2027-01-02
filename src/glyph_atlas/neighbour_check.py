"""Compare a table placement with nearby labels before accepting the column."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Hashable, Iterable, Mapping
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .registry import ROOT
from .schema import Box
from .tape import Anchors

CJK = (
    Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
    ROOT / "cache/fonts/PlangothicP1-Regular.ttf",
    ROOT / "cache/fonts/PlangothicP2-Regular.ttf",
)
TANGUT = Path("/usr/share/fonts/truetype/noto/NotoSerifTangut-Regular.ttf")


def _contrast(im: Image.Image) -> np.ndarray:
    """Local contrast discounts paper colour and the broad shadows of a halftone."""
    smooth = im.filter(ImageFilter.GaussianBlur(0.85))
    return np.asarray(smooth, dtype=np.float32) - np.asarray(smooth.filter(ImageFilter.BoxBlur(4)))


def _templates(im: Image.Image) -> np.ndarray:
    ink = ImageOps.invert(im)
    tight = ink.crop(ink.getbbox())
    views = []
    for w, h in ((28, 28), (24, 26), (30, 24), (26, 30), (31, 31)):
        canvas = Image.new("L", (32, 32))
        canvas.paste(tight.resize((w, h)), ((32 - w) // 2, (32 - h) // 2))
        views.append(_contrast(canvas))
    a = np.stack(views)
    return a / np.maximum(1, np.linalg.norm(a, axis=(1, 2), keepdims=True))


class ShapeReader:
    def __init__(self, fonts: Iterable[Path]):
        available = [str(p) for p in fonts if p.is_file()]
        if not available:
            warnings.warn("No Tangut reference font. Column shifts cannot be checked.", stacklevel=2)
        self.anchor = Anchors(available, _templates, size=88)

    def scores(self, image: Image.Image, labels: Iterable[str | None]) -> dict[str, float]:
        crop = ImageOps.autocontrast(image.convert("L").resize((32, 32)), cutoff=1)
        field = _contrast(ImageOps.expand(ImageOps.invert(crop), 6))
        tiles = np.lib.stride_tricks.sliding_window_view(field, (32, 32))[::2, ::2]
        tiles = tiles / np.maximum(1, np.linalg.norm(tiles, axis=(2, 3), keepdims=True))
        return {
            c: float(np.einsum("xyij,kij->xyk", tiles, ref).max())
            for c in dict.fromkeys(labels)
            if c and (ref := self.anchor(c)) is not None
        }


def column_shift(rows: Iterable[tuple[str, Mapping[str, str | None], Mapping[str, float]]]) -> dict | None:
    """Weak Tangut matches need several heads supporting the same displacement.

    Average the paired differences, including negative votes. Missing references
    and repeated labels provide no evidence in either direction.
    """
    gains = {}
    for assigned, neighbours, scores in rows:
        for direction, other in neighbours.items():
            if other and assigned != other and assigned in scores and other in scores:
                gains.setdefault(direction, []).append(scores[other] - scores[assigned])
    votes = [
        (sum(v) / len(v), d, len(v))
        for d, v in gains.items()
        if len(v) >= 2 and sum(g > 0 for g in v) * 2 >= len(v)
    ]
    if votes:
        mean, direction, count = max(votes)
        if mean >= 0.02:
            return {"direction": direction, "gain": round(mean, 4), "comparisons": count}
    return None


def conflict(
    assigned: str,
    alternatives: Mapping[int, str],
    scores: Mapping[str, float],
    *,
    sparse: bool,
    fallback: set[str] | frozenset[str] = frozenset(),
) -> dict | None:
    """A high absolute match and a lead over the proposed character are both required."""
    if assigned not in scores:
        return None
    hits = []
    for step, text in alternatives.items():
        if text not in scores or text == assigned:
            continue
        # A Guangyun gap can span several missed heads. Require stronger evidence
        # for those more distant alternatives and for the short HDIC cells.
        floor, margin = (0.36, 0.24) if sparse else (0.50, 0.30)
        if abs(step) > 1:
            floor, margin = 0.55, 0.42
        # Composed shapes may differ substantially from the printed allograph.
        if assigned in fallback or text in fallback:
            floor, margin = 0.73, 0.45
        if scores[text] > max(floor, scores[assigned] + margin):
            hits.append((scores[text], step, text))
    if hits:
        score, step, text = max(hits)
        return {
            "expected": assigned,
            "alternative": text,
            "offset": step,
            "score": round(score, 4),
            "expected_score": round(scores[assigned], 4),
        }
    return None


Entry = tuple[str, Hashable, str]


def table_order(entries: Iterable[Entry], *, sparse: bool) -> dict[str, tuple[str, dict[int, str]]]:
    """Neighbours in the complete transcription, including heads with no detected box."""
    table = list(entries)
    result = {}
    for i, (key, column, text) in enumerate(table):
        adjacent = {}
        for step in (-1, 1, -2, 2, -3, 3, -4, 4) if sparse else (-1, 1):
            if 0 <= i + step < len(table):
                _, other, label = table[i + step]
                if abs(step) == 1 or other == column:
                    adjacent[step] = label
        result[key] = (text, adjacent)
    return result


class HanReader:
    def __init__(
        self,
        entries: Iterable[Entry],
        features: Callable[[Image.Image], np.ndarray | None],
        *,
        sparse: bool,
        references: Path | None = None,
    ):
        self.sparse = sparse
        self.table = table_order(entries, sparse=sparse)
        self.features = features
        available = [str(p) for p in CJK if p.is_file()]
        if not available and references is None:
            warnings.warn("No Han reference fonts. Neighbour checks have no references.", stacklevel=2)
        self.fonts = [Path(p).name for p in available]
        self.anchor = Anchors(available, features)
        self.references = references
        self.cache = {}
        self.fallback = set()
        self.unchecked = 0

    def report(self) -> dict:
        return {
            "fonts": self.fonts,
            "fallback_shapes": len(self.fallback),
            "unchecked": self.unchecked,
        }

    def reference(self, text: str) -> np.ndarray | None:
        from .structures import encoded_for_ids

        if text in {"〓", "ー", "？", "?"}:
            return None
        if text and text not in self.cache:
            ref = self.anchor(text if len(text) == 1 else encoded_for_ids(text))
            if ref is None and self.references:
                path = self.references / (sha256(text.encode()).hexdigest() + ".png")
                if path.is_file():
                    with Image.open(path) as im:
                        ref = self.features(im.convert("L"))
                        self.fallback.add(text)
            self.cache[text] = ref
        return self.cache.get(text)

    def check(self, image: Image.Image, placements: Iterable[tuple[str, Hashable, Box]]) -> dict:
        """Return the strongest witness per column, without changing any pairing."""
        holds = {}
        for key, column, box in placements:
            text, near = self.table[key]
            crop = image.crop((box.x, box.y, box.x + box.w, box.y + box.h))
            v = self.features(crop)
            if v is None:
                raise ValueError("Neighbour checks need a classifier with visual features")
            scores = {c: float(v @ a) for c in (text, *near.values()) if (a := self.reference(c)) is not None}
            if text not in scores or len(scores) < 2:
                self.unchecked += 1
                continue
            hit = conflict(text, near, scores, sparse=self.sparse, fallback=self.fallback)
            if hit and (column not in holds or hit["score"] > holds[column]["score"]):
                holds[column] = dict(hit, source_id=key)
        return holds
