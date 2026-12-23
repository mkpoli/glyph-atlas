"""Refine dictionary audit labels into a reversible, scan-keyed JSONL sidecar.

Run with python -m models.dictionary.page_types audit.csv staged/ pages.jsonl
--decisions decisions.json. Each audit row supplies page, source_sha256, proposals
(count), page_type and seal. Optional companion names the non-entry text on a
mixed scan. An optional regions column contains visually checked JSON rectangles.
Coordinates are half-open source pixels, ordered from physical left to right.
"""

import argparse
import csv
import gzip
import json
import math
from collections import Counter
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

ENTRY = "entry"
CONTENTS = "contents"
PROSE = "opening or closing prose"
MIXED = "front matter with entries"
UNCERTAIN = "uncertain transition"
COVERS = {"cover", "facsimile cover", "calibration cover"}
LEAVES = COVERS | {
    ENTRY,
    CONTENTS,
    PROSE,
    "title or imprint",
    "ruled or title leaf",
    "endpaper or blank",
    "seal leaf",
    "other",
}


def _layout(kind, width, height, regions=None):
    """An unresolved mix has no usable boundary. Never imply a midpoint."""
    if kind not in LEAVES | {MIXED, "mixed", UNCERTAIN}:
        raise ValueError(f"Unknown page type: {kind}")
    if regions is None or (regions == [] and kind not in LEAVES):
        regions = [] if kind not in LEAVES else [{"page_type": kind, "box": [0, 0, width, height]}]
    else:
        edge = 0
        kinds = set()
        for region in regions:
            left, top, right, bottom = region["box"]
            if (
                not all(type(i) is int for i in region["box"])
                or left != edge
                or right <= left
                or top != 0
                or bottom != height
                or region["page_type"] not in LEAVES
            ):
                raise ValueError("Invalid region partition")
            edge = right
            kinds.add(region["page_type"])
        expected = MIXED if ENTRY in kinds else "mixed"
        if edge != width or len(kinds) < 2 or kind != expected:
            raise ValueError("Regions do not match the full spread")
    return {"page_type": kind, "regions": regions}


def _contents_grid(active, width):
    # A single vertical title and the patch labels on a calibration chart can
    # both generate many headings. Require a broad, heading-dominated list.
    headings = [p["box"] for p in active if p["role"] == "heading"]
    bands = Counter((left + right) * 2 // width for left, _, right, _ in headings)
    return (
        len(headings) >= 48
        and len(headings) >= 0.75 * len(active)
        and sum(count >= 8 for count in bands.values()) >= 3
    )


def _split(active, pitch, companion):
    """Find a column break separating narrow glosses from the other text.

    Give each population equal total weight so a dense entry leaf cannot
    overwhelm a short table of contents. Test both reading directions.
    """
    votes = Counter()
    for p in active:
        left, _, right, _ = p["box"]
        center = (left + right) // 2
        if p["role"] == "gloss" and right - left <= 1.3 * pitch:
            votes[center, ENTRY] += 1
        elif (companion == CONTENTS and p["role"] == "heading") or (
            companion == PROSE and p["role"] == "gloss" and right - left >= 1.35 * pitch
        ):
            votes[center, companion] += 1

    totals = Counter()
    for (_, kind), count in votes.items():
        totals[kind] += count
    if totals[ENTRY] < 20 or totals[companion] < 12:
        return None

    # Each event x describes possible dividers in (x, next_event].
    # Padded detections can overlap at the edges. A boundary must avoid
    # the central 60% of every active character, including headwords.
    blocked = Counter()
    for p in active:
        left, _, right, _ = p["box"]
        inset = (right - left) // 5
        if right - left <= 1:
            continue
        blocked[left + inset] += 1
        blocked[right - inset - 1] -= 1

    seen = Counter()
    best = None
    centers = sorted({x for x, _ in votes} | blocked.keys())
    crossings = 0
    for x, following in pairwise(centers):
        for kind in totals:
            seen[kind] += votes[x, kind]
        crossings += blocked[x]
        if crossings:
            continue
        body = seen[ENTRY] / totals[ENTRY]
        other = seen[companion] / totals[companion]
        # Prefer wider gaps on ties. Weak or interleaved signals stay open.
        candidate = (abs(body - other), following - x, (x + following + 1) // 2, body > other)
        if best is None or candidate > best:
            best = candidate
    if not best or best[0] < 0.70:
        return None
    _, _, boundary, entries_left = best
    return (ENTRY, boundary, companion) if entries_left else (companion, boundary, ENTRY)


def _automatic(scan, proposals, audit):
    width, height = scan["width"], scan["height"]
    kind = audit["page_type"]
    if audit.get("regions"):
        regions = json.loads(audit["regions"])
        if not isinstance(regions, list):
            raise ValueError("Expected an array of audit regions")
        return _layout(kind, width, height, regions)
    if kind in {"not flagged", "entry candidate"}:
        kind = ENTRY
    if kind in {"cover", "facsimile cover", MIXED, UNCERTAIN}:
        active = [
            p for p in proposals if p["review"] is None and p["role"] in {"heading", "gloss", "headword"}
        ]
        for p in active:
            x, y, right, bottom = p["box"]
            if not (0 <= x < right <= width and 0 <= y < bottom <= height):
                raise ValueError(f"Out-of-bounds proposal on {scan['page']}")
        if kind in {"cover", "facsimile cover"} and _contents_grid(active, width):
            kind = CONTENTS
        # An untyped transition could be two kinds of front matter, or an
        # appendix with no dictionary entries. Geometry alone cannot say.
        if kind == MIXED or (kind == UNCERTAIN and audit.get("companion")):
            pitch = scan["pitch"]
            if type(pitch) not in (int, float) or not math.isfinite(pitch) or pitch <= 0:
                raise ValueError("Invalid gloss pitch")
            companion = audit.get("companion")
            if not companion:
                wide_glosses = sum(
                    p["role"] == "gloss" and p["box"][2] - p["box"][0] >= 1.35 * pitch for p in active
                )
                companion = (
                    PROSE
                    if wide_glosses >= 24 and wide_glosses > sum(p["role"] == "heading" for p in active)
                    else CONTENTS
                )
            if companion not in {PROSE, CONTENTS}:
                raise ValueError(f"Unknown companion: {companion}")
            split = _split(active, pitch, companion)
            if split:
                left, x, right = split
                return _layout(
                    MIXED,
                    width,
                    height,
                    [
                        {"page_type": left, "box": [0, 0, x, height]},
                        {"page_type": right, "box": [x, 0, width, height]},
                    ],
                )
    return _layout(kind, width, height)


def classify(staged, audit, decision=None):
    """Keep the audit, automatic result and exact human answer independently recoverable."""
    scan, proposals = staged["scan"], staged["proposals"]
    page, digest = scan["page"], scan["sha256"]
    if page != audit["page"] or digest != audit["source_sha256"] or len(proposals) != int(audit["proposals"]):
        raise ValueError(f"Stale audit for {page}")
    if any(type(d) is not int or d <= 0 for d in (scan["width"], scan["height"])):
        raise ValueError(f"Invalid scan dimensions for {page}")
    automatic = _automatic(scan, proposals, audit)
    effective = automatic
    inferred = automatic["page_type"] != audit["page_type"] or len(automatic["regions"]) > 1
    source = "classifier" if inferred and not audit.get("regions") else "audit"
    seal = audit["seal"]
    if decision is not None:
        if decision["id"] != page or decision["source_sha256"] != digest:
            raise ValueError(f"Stale decision for {page}")
        seal = decision["seal"]
        if decision.get("regions") is not None or decision["page_type"] != automatic["page_type"]:
            source = "decision"
            effective = _layout(
                decision["page_type"], scan["width"], scan["height"], deepcopy(decision.get("regions"))
            )
    return {
        "page": page,
        "source_sha256": digest,
        "proposals": len(proposals),
        "audit_page_type": audit["page_type"],
        "original_page_type": audit.get("original_page_type") or audit["page_type"],
        "audit_seal": audit["seal"],
        "layout_source": source,
        "automatic": deepcopy(automatic),
        "decision": deepcopy(decision),
        "seal": seal,
        **effective,
        "needs_review": not effective["regions"],
    }


def build(audit_path: Path, directory: Path, output: Path, decisions: dict):
    """Validate the entire run before creating an output. Refuse to replace any input."""
    records = {}
    with audit_path.open(encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            page = row["page"]
            if page in records or not page or page == ".." or Path(page).name != page:
                raise ValueError(f"Invalid or duplicate page: {page}")
            with gzip.open(directory / f"{page}.json.gz", "rt", encoding="utf8") as handle:
                records[page] = classify(json.load(handle), row, decisions.get(page))
    if not records:
        raise ValueError("Empty audit")
    if decisions.keys() - records.keys():
        raise ValueError("Decisions outside audit")
    lines = [json.dumps(record, ensure_ascii=False, allow_nan=False) for record in records.values()]
    with output.open("x", encoding="utf8") as stream:
        stream.writelines(line + "\n" for line in lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("staged", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    answers = json.loads(args.decisions.read_text(encoding="utf8"))["decisions"] if args.decisions else {}
    build(args.audit, args.staged, args.output, answers)
