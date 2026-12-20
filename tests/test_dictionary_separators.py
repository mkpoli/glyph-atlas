"""Separator proposals are reversible, even when a ring overlaps a prior gloss box."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")

from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.dictionary_separators import propose
from glyph_atlas.schema import Box


def candidate(kind, x, y, w, h):
    return Candidate(Box(x=x, y=y, w=w, h=h), 0.9, (0, 0), kind)


def sheet(shape="ellipse", radius=8, width=2):
    image = Image.new("RGB", (160, 180), "wheat")
    pen = ImageDraw.Draw(image)
    if shape:
        bounds = (80 - radius, 50 - radius, 80 + radius, 50 + radius)
        getattr(pen, shape)(bounds, outline="black", width=width)
    pen.line((47, 72, 113, 72), fill="black", width=5)
    pen.line((80, 66, 80, 140), fill="black", width=6)
    return image, [candidate("headword", 40, 65, 80, 77), candidate("gloss", 56, 27, 48, 40)]


def test_ring_recovers_the_far_side_across_a_lane_boundary():
    page, cuts = sheet()
    cuts[1] = candidate("gloss", 40, 27, 39, 40)
    (mark,) = propose(page, cuts)
    assert (mark.headword, mark.gloss) == (0, 1)
    assert mark.box.x <= 72 and mark.box.y <= 42
    assert mark.box.x + mark.box.w > 88 and mark.box.y + mark.box.h > 58
    assert cuts[1].box.w == 39 and cuts[1].kind == "gloss"


@pytest.mark.parametrize("radius", [5, 7, 9])
@pytest.mark.parametrize("width", [2, 3])
def test_square_enclosure_is_not_a_separator(radius, width):
    assert not propose(*sheet("rectangle", radius, width))


@pytest.mark.parametrize("y", [27, 29, 39, 42, 45])
def test_keep_numeral_at_crop_edge_or_touching_circle(y):
    page, cuts = sheet()
    ImageDraw.Draw(page).line((59, y, 99, y), fill="black", width=2)
    assert not propose(page, cuts)


@pytest.mark.parametrize(
    ("line", "shade"),
    [((72, 32, 88, 32), 0), ((59, 32, 99, 32), 180), ((68, 34, 86, 29), 35)],
)
def test_protect_short_faint_or_sloping_numerals(line, shade):
    page, cuts = sheet()
    ImageDraw.Draw(page).line(line, fill=(shade,) * 3, width=2)
    assert not propose(page, cuts)


def test_follow_clipped_horizontal_stroke_across_lane_boundary():
    page, cuts = sheet()
    cuts[1] = candidate("gloss", 40, 27, 39, 40)
    ImageDraw.Draw(page).line((67, 32, 96, 32), fill="black", width=2)
    assert not propose(page, cuts)


@pytest.mark.parametrize("strokes", [[(64, 45, 94, 40)], [(59, 42, 77, 42), (80, 42, 99, 42)]])
def test_broken_or_sloping_stroke_touching_a_ring(strokes):
    page, cuts = sheet()
    for stroke in strokes:
        ImageDraw.Draw(page).line(stroke, fill="black", width=2)
    assert not propose(page, cuts)


def test_rule_next_to_numeral_does_not_swallow_it_when_bridging_gaps():
    page, cuts = sheet()
    draw = ImageDraw.Draw(page)
    draw.line((56, 0, 56, 179), fill="black", width=2)
    draw.line((60, 32, 92, 32), fill="black", width=2)
    assert not propose(page, cuts)


def test_separate_numeral_does_not_hide_a_ring():
    page, cuts = sheet()
    cuts[1] = candidate("gloss", 69, 39, 22, 22)
    cuts.append(candidate("gloss", 58, 26, 44, 12))
    ImageDraw.Draw(page).line((59, 32, 99, 32), fill="black", width=2)
    (mark,) = propose(page, cuts)
    assert mark.gloss == 1 and mark.box.y > 33


def test_tapered_enclosure():
    page, cuts = sheet(None)
    ImageDraw.Draw(page).line([(72, 42), (88, 42), (86, 58), (74, 58), (72, 42)], fill="black", width=2)
    assert not propose(page, cuts)


@pytest.mark.parametrize("width", [34, 40, 120, 229, 230])
def test_headword_scale(width):
    page, cuts = sheet()
    scale = width / 80
    scaled = [
        candidate(c.kind, *(round(value * scale) for value in (c.box.x, c.box.y, c.box.w, c.box.h)))
        for c in cuts
    ]
    result = propose(page.resize((round(page.width * scale), round(page.height * scale))), scaled)
    assert bool(result) == (34 < width < 230)


def test_require_empty_center_and_clear_surroundings():
    assert not propose(*sheet(None))
    for rect in [(76, 46, 84, 54), (60, 34, 69, 59)]:
        page, cuts = sheet()
        ImageDraw.Draw(page).rectangle(rect, fill="black")
        assert not propose(page, cuts)


def test_only_match_one_gloss_to_one_headword():
    page, cuts = sheet()
    assert not propose(page, [])
    assert not propose(page, cuts[1:])
    assert not propose(page, cuts[:1])
    for extra in cuts:
        assert not propose(page, [*cuts, extra])
    assert not propose(page, [cuts[0], candidate("weak", 56, 27, 48, 40)])
    assert not propose(page, [candidate("headword", 90, 65, 60, 77), cuts[1]])
    assert not propose(page, [candidate("headword", 65, 65, 30, 77), cuts[1]])


def test_scan_limits():
    page, cuts = sheet()
    assert not propose(page, [candidate("headword", 0, 0, 80, 80), candidate("gloss", 0, 0, 1, 1)])
    for invalid in [candidate("gloss", -1, 0, 5, 5), candidate("headword", 0, 0, 0, 8)]:
        with pytest.raises(ValueError, match="outside"):
            propose(page, [*cuts, invalid])


def test_separators_only_restores_both_role_and_bounds(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from refine_dictionary import run

    page, _ = sheet()
    image = tmp_path / "scan.png"
    page.save(image)
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    folder = tmp_path / digest[:2]
    folder.mkdir()
    image.rename(folder / f"{digest}.png")
    cuts = [
        {"id": "a", "role": "headword", "box": [40, 65, 120, 142]},
        {"id": "b", "role": "gloss", "box": [56, 27, 104, 67]},
        {"id": "c", "role": "heading", "box": [4, 10, 30, 40]},
        {"id": "d", "role": "unknown", "box": [6, 30, 22, 53]},
        {"id": "e", "role": "mark", "box": [2, 1, 5, 4]},
    ]
    scan = {"edition": "example", "page": "one", "width": 160, "height": 180, "sha256": digest, "cuts": cuts}
    source, target = tmp_path / "input.jsonl", tmp_path / "result"
    source.write_text(json.dumps(scan))
    run(source, tmp_path, target, separators_only=True)
    assert json.loads((target / "unflagged.jsonl").read_text()) == scan == json.loads(source.read_text())
    audit = json.loads((target / "review.jsonl").read_text())
    assert (audit["headword"], audit["id"], audit["flags"]) == ("a", "b", ["separator"])
    assert audit["was"] == cuts[1]["box"] and audit["box"] != audit["was"]
    assert (audit["role"], audit["proposed_role"]) == ("gloss", "mark")
    cuts[1].update(role="mark", box=audit["box"])
    assert json.loads((target / "predictions.jsonl").read_text()) == scan

    # A second observation must not produce a second copy of a known separator.
    cuts.append({"id": "repeat", "role": "gloss", "box": [56, 27, 104, 67]})
    source.write_text(json.dumps(scan))
    again = tmp_path / "again"
    run(source, tmp_path, again, separators_only=True)
    assert not (again / "review.jsonl").read_bytes()
    assert json.loads((again / "predictions.jsonl").read_text()) == scan


@pytest.mark.parametrize("line", [(60, 27, 99, 27), (67, 42, 96, 42), (67, 44, 96, 40)])
def test_numeral_protruding_past_top_or_side_of_crop(line):
    page, cuts = sheet()
    cuts[1] = candidate("gloss", 40, 27, 39, 40)
    ImageDraw.Draw(page).line(line, fill="black", width=3)
    assert not propose(page, cuts)


@pytest.mark.parametrize("shade", [0, 180])
def test_sparse_gloss_next_to_ring_in_adjacent_lane(shade):
    page, cuts = sheet()
    cuts[1] = candidate("gloss", 40, 27, 39, 40)
    ImageDraw.Draw(page).line((56, 30, 56, 62), fill=(shade,) * 3, width=2)
    assert not propose(page, cuts)
