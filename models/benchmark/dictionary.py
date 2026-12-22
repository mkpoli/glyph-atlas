"""Score whole dictionary scans against independent, exhaustive character annotations.

Run `python models/benchmark/dictionary.py references.jsonl predictions.jsonl`.
Each line is one Scan with a globally unique page ID, including scans with no cuts. Boxes are integer xyxy coordinates
on the original scan, with right and bottom exclusive. The reference box is the tight
extent of the character's visible ink. Leave column rules and surrounding whitespace out.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

TARGETS = ("headword", "gloss")
Identifier = Annotated[str, Field(min_length=1)]


class Cut(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Identifier
    role: Literal["headword", "gloss", "heading", "other_text", "banxin", "mark", "unknown"]
    box: tuple[int, int, int, int]


class Scan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    edition: Identifier
    page: Identifier
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    width: PositiveInt
    height: PositiveInt
    cuts: list[Cut]

    @model_validator(mode="after")
    def check_boxes(self) -> Self:
        seen = set()
        for cut in self.cuts:
            x, y, right, bottom = cut.box
            if not (0 <= x < right <= self.width and 0 <= y < bottom <= self.height):
                raise ValueError(f"{self.page} invalid box {cut.id}")
            if cut.id in seen:
                raise ValueError(f"{self.page} duplicate cut id {cut.id}")
            seen.add(cut.id)
        return self


def read_scans(path: Path) -> dict[str, Scan]:
    pages = {}
    hashes = set()
    with path.open(encoding="utf-8") as file:
        for line in file:
            scan = Scan.model_validate_json(line)
            if scan.page in pages or scan.sha256 in hashes:
                raise ValueError(f"{path} repeats a scan at {scan.page}")
            pages[scan.page] = scan
            hashes.add(scan.sha256)
    if not pages:
        raise ValueError(f"{path} has no scans")
    return pages


def overlap(box: tuple[int, ...], targets: np.ndarray) -> np.ndarray:
    """Fraction of each reference ink rectangle inside this crop."""
    shared = np.minimum(box[2:], targets[:, 2:]) - np.maximum(box[:2], targets[:, :2])
    return shared.clip(min=0).prod(axis=1) / (targets[:, 2:] - targets[:, :2]).prod(axis=1)


def complementary(pieces: list[tuple[int, ...]]) -> bool:
    """At least two distinct fragments, each contributing area the other lacks."""
    for (x, y, r, b), (a, t, u, v) in combinations(set(pieces), 2):
        common = max(0, min(r, u) - max(x, a)) * max(0, min(b, v) - max(y, t))
        if common < 0.5 * min((r - x) * (b - y), (u - a) * (v - t)):
            return True
    return False


def plane_path(folder: Path, scan: Scan) -> Path:
    """Bind a pixel array to the scan and the exact ordered IDs, roles and boxes."""
    key = hashlib.sha256(scan.model_dump_json().encode()).hexdigest()
    return folder / f"{key}.npy"


def load_alpha(alpha: Path, prediction: Scan) -> dict[str, np.ndarray]:
    """Read visibility in crop order without requiring a reference trace."""
    masks = {}
    data = np.load(plane_path(alpha, prediction), allow_pickle=False)
    if data.dtype != np.uint8 or data.ndim != 1:
        raise ValueError(f"expected flat uint8 alpha for {prediction.page}")
    offset = 0
    for cut in prediction.cuts:
        x, y, r, b = cut.box
        end = offset + (b - y) * (r - x)
        if end > data.size:
            raise ValueError(f"missing alpha for {prediction.page} cut {cut.id}")
        masks[cut.id] = data[offset:end].reshape(b - y, r - x)
        offset = end
    if offset != data.size:
        raise ValueError(f"unused alpha for {prediction.page}")
    return masks


@dataclass
class Ink:
    owners: np.ndarray
    alpha: dict[str, np.ndarray]

    @classmethod
    def load(cls, reference: Scan, prediction: Scan, ink: Path, alpha: Path | None) -> Ink:
        owners = np.load(plane_path(ink, reference), allow_pickle=False)
        if (
            owners.shape != (reference.height, reference.width)
            or owners.dtype.kind not in "iu"
            or owners.min() < 0
            or owners.max() > len(reference.cuts)
        ):
            raise ValueError(f"invalid ownership map for {reference.page}")
        # Each reference must have at least one pixel on each of its four tight edges.
        # Counting all labelled pixels also catches stray ink outside its rectangle.
        sizes = np.bincount(owners.ravel().astype(np.intp, copy=False), minlength=len(reference.cuts) + 1)
        for i, cut in enumerate(reference.cuts, 1):
            x, y, r, b = cut.box
            own = owners[y:b, x:r] == i
            if own.sum() != sizes[i] or not all(a.any() for a in (own[0], own[-1], own[:, 0], own[:, -1])):
                raise ValueError(f"ink extent differs for {reference.page} cut {cut.id}")
        masks = load_alpha(alpha, prediction) if alpha is not None else {}
        return cls(owners, masks)

    def loss(self, cut: Cut, index: int) -> tuple[int, int]:
        """Count dimmed target pixels and visible foreign pixels inside a complete box."""
        x, y, r, b = cut.box
        tile = self.owners[y:b, x:r]
        own = tile == index + 1
        foreign = (tile != 0) & ~own
        if not self.alpha:
            return 0, int(foreign.sum())
        visibility = self.alpha[cut.id]
        return int((own & (visibility < 255)).sum()), int((foreign & (visibility > 0)).sum())


def score_scan(
    reference: Scan, prediction: Scan, *, ink: Ink | None = None
) -> tuple[Counter, dict[str, list[str]]]:
    """One complete cut with the right role can earn credit once per reference character.

    A crop covering half of a second character counts as a merge. Limit each side to
    twice the longer ink dimension to reject page-sized cuts around isolated characters
    while accommodating narrow characters such as 一. Diagnostic IDs refer to predictions
    except for omitted, possible_split and other_role, which use reference IDs.
    """
    if reference.model_dump(exclude={"cuts"}) != prediction.model_dump(exclude={"cuts"}):
        raise ValueError(f"scan identity or dimensions differ for {reference.page}")
    truth = reference.cuts
    if any(c.role == "unknown" for c in truth):
        raise ValueError(f"unresolved reference role on {reference.page}")
    bounds = np.array([c.box for c in truth], dtype=np.int64).reshape(-1, 4)
    counts = Counter()
    diagnostics = defaultdict(list)
    for c in truth:
        counts[f"{c.role}.reference"] += 1
    matches = defaultdict(list)
    partial = defaultdict(list)
    other_roles = set()
    touched = set()
    for cut in prediction.cuts:
        counts[f"{cut.role}.predicted"] += 1
        fractions = overlap(cut.box, bounds)
        if cut.role not in TARGETS:
            other_roles.update(np.flatnonzero(fractions == 1))
            continue
        hits = np.flatnonzero(fractions >= 0.5)
        touched.update(hits)
        if len(hits) > 1:
            # A small mark can lie inside the whitespace of a larger character.
            exact = [j for j in hits if truth[j].box == cut.box]
            if len(exact) != 1:
                diagnostics["merge"].append(cut.id)
                continue
            index = exact[0]
        elif not len(hits) and not np.any(fractions):
            diagnostics["extra"].append(cut.id)
            continue
        else:
            index = int(np.argmax(fractions))
        target = truth[index]
        if target.role not in TARGETS:
            diagnostics[f"{target.role}_as_{cut.role}"].append(cut.id)
            continue
        if fractions[index] < 1:
            diagnostics["clipped"].append(cut.id)
            x, y, r, b = cut.box
            a, t, u, v = target.box
            partial[index].append((max(x, a), max(y, t), min(r, u), min(b, v)))
            continue
        x, y, r, b = cut.box
        a, t, u, v = target.box
        if max(r - x, b - y) > 2 * max(u - a, v - t):
            diagnostics["oversized"].append(cut.id)
        elif target.role != cut.role:
            diagnostics["wrong_role"].append(cut.id)
        elif ink is None and index in matches:
            diagnostics["duplicate"].append(cut.id)
        else:
            matches[index].append(cut)
    for index, candidates in matches.items():
        role = truth[index].role
        counts[f"{role}.correct"] += 1
        if ink is not None:
            # Keep one credit even when the better of two cuts appears last.
            losses = {c.id: ink.loss(c, index) for c in candidates}
            candidates.sort(key=lambda c: (*losses[c.id], c.id))
            winner = candidates[0]
            hidden, foreign = losses[winner.id]
            counts["hidden_pixels"] += hidden
            counts["foreign_pixels"] += foreign
            if hidden:
                diagnostics["hidden_ink"].append(winner.id)
            else:
                counts[f"{role}.complete"] += 1
                if not foreign:
                    counts[f"{role}.isolated"] += 1
            if foreign:
                diagnostics["foreign_ink"].append(winner.id)
        for duplicate in candidates[1:]:
            diagnostics["duplicate"].append(duplicate.id)
    for i, target in enumerate(truth):
        if target.role in TARGETS and i not in matches:
            if i in other_roles and i not in touched:
                diagnostics["other_role"].append(target.id)
            elif complementary(partial[i]):
                diagnostics["possible_split"].append(target.id)
            elif i not in touched and not partial[i]:
                diagnostics["omitted"].append(target.id)
    return counts, dict(diagnostics)


def report(counts: Counter, credit: str = "correct") -> dict:
    result = {}
    for role in TARGETS:
        correct = counts[f"{role}.{credit}"]
        predicted = counts[f"{role}.predicted"]
        expected = counts[f"{role}.reference"]
        result[role] = {
            "correct": correct,
            "predicted": predicted,
            "reference": expected,
            "precision": correct / predicted if predicted else None,
            "recall": correct / expected if expected else None,
        }
    return result


def benchmark(
    references: Path,
    predictions: Path,
    *,
    ink: Path | None = None,
    alpha: Path | None = None,
    opaque: bool = False,
) -> dict:
    if (ink is not None) != (alpha is not None or opaque) or (alpha is not None and opaque):
        raise ValueError("pixel scoring requires --ink with exactly one of --alpha or --opaque")

    def metrics(counts: Counter) -> dict:
        result = {"roles": report(counts)}
        if ink is not None:
            result.update(
                complete=report(counts, "complete"),
                isolated=report(counts, "isolated"),
                hidden_pixels=counts["hidden_pixels"],
                foreign_pixels=counts["foreign_pixels"],
            )
        return result

    truth, found = read_scans(references), read_scans(predictions)
    if truth.keys() != found.keys():
        raise ValueError(f"scan sets differ at {sorted(truth.keys() ^ found.keys())}")
    totals = defaultdict(Counter)
    errors = defaultdict(Counter)
    pages = {}
    for page, ref in truth.items():
        pixels = Ink.load(ref, found[page], ink, alpha) if ink is not None else None
        counts, issues = score_scan(ref, found[page], ink=pixels)
        pages[page] = {"edition": ref.edition, **metrics(counts), "issues": issues}
        totals[ref.edition].update(counts)
        errors[ref.edition].update({kind: len(ids) for kind, ids in issues.items()})
    editions = {k: {**metrics(v), "issues": errors[k]} for k, v in totals.items()}
    return {"editions": editions, "pages": pages}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--ink", type=Path, help="directory of reference pixel ownership maps")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--alpha", type=Path, help="directory of flattened per-crop alpha arrays")
    mode.add_argument("--opaque", action="store_true", help="all predicted rectangles are fully opaque")
    args = parser.parse_args()
    print(json.dumps(benchmark(**vars(args)), ensure_ascii=False, indent=2))
