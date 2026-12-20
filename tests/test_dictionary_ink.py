"""Ink refinement works on original scan pixels and preserves every input candidate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")

from glyph_atlas.dictionary_ink import propose
from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.schema import Box


def candidate(x=24, y=24, w=56, h=56, kind="gloss"):
    return Candidate(Box(x=x, y=y, w=w, h=h), 0.54, (10, 20), kind)


def sheet():
    page = Image.new("RGB", (100, 100), "wheat")
    return page, ImageDraw.Draw(page)


def test_recover_stroke_without_reaching_adjacent_column_or_rule():
    page, draw = sheet()
    draw.line((54, 34, 54, 69), fill="black", width=4)
    draw.line((31, 50, 85, 50), fill="black", width=3)
    draw.rectangle((88, 22, 96, 78), fill="black")
    draw.line((20, 0, 20, 99), fill="black", width=2)
    original = candidate()
    (result,) = propose(page, [original])
    assert result.original is original
    assert original.box.w == 56
    assert 86 <= result.box.x + result.box.w <= 88
    assert result.box.x > 20


@pytest.mark.parametrize("kind", ["weak", "seam", "nested", "overlap"])
def test_unresolved_candidates_stay_intact(kind):
    page, draw = sheet()
    draw.rectangle((30, 30, 78, 81), fill="black")
    pending = candidate(kind=kind)
    result = propose(page, [candidate(), pending])
    assert [r.original for r in result] == [candidate(), pending]
    assert result[1].box == pending.box
    assert propose(page, [pending])[0].box == pending.box
    assert propose(page, []) == []


def test_keep_blank_and_narrow_candidates_for_review():
    page, _ = sheet()
    source = [candidate(), candidate(w=1)]
    result = propose(page, source)
    assert [p.box for p in result] == [item.box for item in source]
    assert all("unclear" in p.flags for p in result)


def test_touching_stroke_is_flagged_without_expanding_into_neighbor():
    page, draw = sheet()
    draw.line((55, 40, 55, 94), fill="black", width=4)
    item = candidate()
    (result,) = propose(page, [item])
    assert "touching" in result.flags
    assert result.box == item.box


@pytest.mark.parametrize("kind", ["headword", "gloss"])
@pytest.mark.parametrize("sides", ["left", "right", "both"])
def test_optional_trim_only_excludes_the_rule(kind, sides):
    page, draw = sheet()
    draw.line((34, 45, 71, 45), fill="black", width=3)
    draw.line((53, 32, 53, 72), fill="black", width=3)
    if sides != "right":
        draw.rectangle((26, 0, 28, 99), fill="black")
    if sides != "left":
        draw.rectangle((77, 0, 78, 99), fill="black")
    item = candidate(kind=kind)
    (result,) = propose(page, [item], trim_rules=True)
    assert result.original is item
    assert propose(page, [item])[0].box == item.box
    assert result.flags == {"rule"}
    left = 29 if sides != "right" else 24
    right = 77 if sides != "left" else 80
    assert result.box == Box(x=left, y=24, w=right - left, h=56)


@pytest.mark.parametrize(
    "case", ["touch", "stub", "edge", "short", "wide", "no-glyph", "ambiguous", "unknown"]
)
def test_rule_trim_requires_a_clear_gap_and_separate_glyph(case):
    page, draw = sheet()
    if case != "no-glyph":
        draw.rectangle((42, 37, 62, 66), fill="black")
    draw.rectangle((26, 16 if case == "stub" else 0, 33 if case == "wide" else 28, 99), fill="black")
    if case == "touch":
        draw.line((27, 52, 51, 52), fill="black", width=3)
    if case == "ambiguous":
        draw.point((24, 48), fill="black")
    item = candidate(
        y=0 if case == "edge" else 24,
        h=22 if case == "short" else 56,
        kind="weak" if case == "unknown" else "headword",
    )
    (result,) = propose(page, [item], trim_rules=True)
    assert "rule" not in result.flags


def test_rule_trim_is_flagged_and_unflagged_output_retains_every_box(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from refine_dictionary import run

    page, draw = sheet()
    draw.rectangle((26, 0, 28, 99), fill="black")
    draw.rectangle((42, 37, 62, 66), fill="black")
    path = tmp_path / "rule.png"
    page.save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = tmp_path / digest[:2]
    folder.mkdir()
    path.rename(folder / f"{digest}.png")
    cuts = [
        {"id": role, "role": role, "box": [24, 24, 80, 80]}
        for role in ("headword", "heading", "unknown", "mark")
    ]
    scan = {"page": "one", "edition": "book", "sha256": digest, "width": 100, "height": 100, "cuts": cuts}
    source = tmp_path / "input.jsonl"
    source.write_text(json.dumps(scan))
    out = tmp_path / "out"
    run(source, tmp_path, out, trim_rules=True)
    assert json.loads((out / "unflagged.jsonl").read_text()) == scan
    record = json.loads((out / "review.jsonl").read_text())
    assert record["id"] == "headword" and record["flags"] == ["rule"]
    assert record["was"] == cuts[0]["box"]
    assert record["box"] == [29, 24, 80, 80]
    cuts[0]["box"] = record["box"]
    assert json.loads((out / "predictions.jsonl").read_text()) == scan


def test_rule_endpoints_can_fall_within_the_scan():
    page = Image.new("RGB", (100, 200), "wheat")
    draw = ImageDraw.Draw(page)
    draw.rectangle((26, 10, 28, 110), fill="black")
    draw.rectangle((42, 37, 62, 66), fill="black")
    item = candidate()
    (base,) = propose(page, [item])
    (result,) = propose(page, [item], trim_rules=True)
    assert result.box == Box(x=29, y=24, w=51, h=56)
    assert result.flags == base.flags | {"rule"}


@pytest.mark.parametrize("rule", [False, True])
def test_dense_gloss_distinguishes_a_long_rule_from_a_headword_stroke(rule):
    page = Image.new("RGB", (150, 220), "wheat")
    draw = ImageDraw.Draw(page)
    draw.rectangle((36, 48, 48, 60), fill="black")
    draw.rectangle((29, 10, 31, 190) if rule else (29, 31, 30, 77), fill="black")
    small = candidate(x=28, y=42, w=24, h=24)
    large = candidate(x=70, y=20, kind="headword")
    result = propose(page, [small, large], trim_rules=True)[0]
    assert ("rule" in result.flags) is rule
    assert result.box.x == (32 if rule else 28)


def test_rule_trim_preserves_narrow_glyph_at_opposite_edge():
    page, draw = sheet()
    draw.rectangle((26, 0, 28, 99), fill="black")
    draw.rectangle((72, 37, 75, 66), fill="black")
    (result,) = propose(page, [candidate()], trim_rules=True)
    assert result.box.x == 29
    assert result.box.x + result.box.w >= 76


def test_circle_and_rule_keep_both_review_reasons():
    page, draw = sheet()
    draw.rectangle((26, 0, 28, 99), fill="black")
    draw.ellipse((45, 16, 59, 30), outline="black", width=2)
    draw.line((34, 40, 70, 40), fill="black", width=4)
    (result,) = propose(page, [candidate(kind="headword")], trim_rules=True)
    assert result.flags == {"circle", "rule"}
    assert result.box.x == 29 and result.box.y > 30


def test_stroke_margin_cannot_grow_onto_a_rule():
    page, draw = sheet()
    draw.rectangle((26, 0, 28, 99), fill="black")
    draw.line((29, 45, 72, 45), fill="black", width=3)
    (result,) = propose(page, [candidate(x=29, w=51)], trim_rules=True)
    assert result.box.x == 29
    assert "rule" in result.flags


def test_separated_circle_preserves_the_original_for_review():
    page, draw = sheet()
    draw.ellipse((45, 16, 59, 30), outline="black", width=2)
    draw.line((34, 40, 70, 40), fill="black", width=4)
    draw.line((52, 40, 52, 70), fill="black", width=4)
    head, body = propose(page, [candidate(kind="headword"), candidate()])
    assert "circle" in head.flags
    assert 30 < head.box.y < 39
    assert head.original.box.y == 24
    assert body.box.y <= 24


def test_never_trim_a_circle_across_other_ink():
    page, draw = sheet()
    draw.ellipse((45, 16, 59, 30), outline="black", width=2)
    draw.line((36, 25, 36, 70), fill="black", width=4)
    (head,) = propose(page, [candidate(kind="headword")])
    assert "touching" in head.flags
    assert head.box.y <= 24


def test_original_scan_edges():
    page, draw = sheet()
    draw.line((12, 12, 12, 0), fill="black", width=3)
    (result,) = propose(page, [candidate(x=0, y=0)])
    assert result.box.x == result.box.y == 0
    assert "touching" in result.flags
    with pytest.raises(ValueError, match="outside"):
        propose(page, [candidate(x=-1)])


def test_prediction_round_trip_preserves_ids_marks_and_empty_scans(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from refine_dictionary import run

    def make_scan(name, color, cuts):
        path = tmp_path / f"{name}.png"
        Image.new("RGB", (100, 100), color).save(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        folder = tmp_path / digest[:2]
        folder.mkdir(exist_ok=True)
        path.rename(folder / f"{digest}.png")
        return {"page": name, "edition": "book", "sha256": digest, "width": 100, "height": 100, "cuts": cuts}

    cuts = [
        {"id": role, "role": role, "box": [10, 10, 30, 30]}
        for role in ["headword", "mark", "heading", "unknown"]
    ]
    scans = [make_scan("blank", "white", cuts), make_scan("empty", "gray", [])]
    source = tmp_path / "input.jsonl"
    source.write_text("".join(json.dumps(s) + "\n" for s in scans))
    output = tmp_path / "result"
    run(source, tmp_path, output)
    assert list(map(json.loads, (output / "predictions.jsonl").read_text().splitlines())) == scans
    record = json.loads((output / "review.jsonl").read_text())
    assert record["id"] == "headword" and record["flags"] == ["unclear"]
    with pytest.raises(FileExistsError):
        run(source, tmp_path, output)
    digest = scans[0]["sha256"]
    (tmp_path / digest[:2] / f"{digest}.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        run(source, tmp_path, tmp_path / "mismatch")
    assert not (tmp_path / "mismatch").exists()


def test_enclosed_ring_and_square_component():
    for square in (False, True):
        page, draw = sheet()
        draw.line((34, 40, 70, 40), fill="black", width=4)
        draw.line((52, 40, 52, 70), fill="black", width=4)
        mark = draw.rectangle if square else draw.ellipse
        mark((45, 16, 59, 30), outline="black", width=2)
        (head,) = propose(page, [candidate(y=14, h=62, kind="headword")])
        assert ("circle" in head.flags) is not square
        assert head.box.y <= 14 if square else 30 < head.box.y < 40


def test_top_dot_is_a_stroke():
    page, draw = sheet()
    draw.line((36, 42, 70, 42), fill="black", width=4)
    draw.line((49, 22, 54, 32), fill="black", width=4)
    (head,) = propose(page, [candidate(kind="headword")])
    assert head.box.y <= 22
    assert "circle" not in head.flags


@pytest.mark.parametrize("height", [7, 52])
def test_long_stroke_above_dense_small_text(height):
    page, draw = sheet()
    draw.rectangle((28, 26, 83, 28), fill="black")
    items = [candidate(h=height, kind="headword")]
    items.extend(candidate(x=i, y=80, w=14, h=14) for i in (12, 30, 48, 66))
    head = propose(page, items)[0]
    assert head.box.x + head.box.w >= 84


def test_do_not_claim_neighbor_ink():
    page, draw = sheet()
    draw.rectangle((35, 35, 85, 37), fill="black")
    items = [candidate(), candidate(x=79, y=26, w=18, h=20)]
    first = propose(page, items)[0]
    assert first.box.x + first.box.w <= 80
    assert "neighbor" in first.flags


def test_flagged_trim_requires_review_and_heading_stays_protected(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from refine_dictionary import run

    page, draw = sheet()
    draw.ellipse((45, 16, 59, 30), outline="black", width=2)
    draw.line((34, 40, 70, 40), fill="black", width=4)
    draw.rectangle((35, 83, 85, 85), fill="black")
    path = tmp_path / "test.png"
    page.save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = tmp_path / digest[:2]
    folder.mkdir()
    path.rename(folder / f"{digest}.png")
    cuts = [
        {"id": "a", "role": "headword", "box": [24, 14, 80, 72]},
        {"id": "b", "role": "gloss", "box": [24, 76, 80, 99]},
        {"id": "c", "role": "heading", "box": [79, 76, 97, 99]},
    ]
    scan = {"page": "one", "edition": "book", "sha256": digest, "width": 100, "height": 100, "cuts": cuts}
    source = tmp_path / "input.jsonl"
    source.write_text(json.dumps(scan))
    out = tmp_path / "out"
    run(source, tmp_path, out)
    assert json.loads((out / "unflagged.jsonl").read_text()) == scan
    changed = json.loads((out / "predictions.jsonl").read_text())["cuts"]
    assert changed[0]["box"][1] > 30
    assert changed[1:] == cuts[1:]
    assert [json.loads(row)["flags"] for row in (out / "review.jsonl").read_text().splitlines()] == [
        ["circle"],
        ["neighbor"],
    ]


@pytest.mark.parametrize("y", [14, 21, 29])
def test_ring_joined_to_upper_frame_cannot_pull_headword_up(y):
    page, draw = sheet()
    draw.ellipse((45, 14, 59, 28), outline="black", width=2)
    draw.line((37, 14, 68, 14), fill="black", width=2)
    draw.line((36, 39, 68, 39), fill="black", width=4)
    draw.line((56, 27, 56, 40), fill="black", width=3)
    draw.line((50, 40, 50, 67), fill="black", width=3)
    original = candidate(y=y, h=77 - y, kind="headword")
    (head,) = propose(page, [original])
    assert "touching" in head.flags
    assert head.box.y == original.box.y
    assert head.original is original


@pytest.mark.parametrize("stroke_top", [17, 22])
def test_unresolved_ring_allows_a_stroke_beside_it_but_no_extra_margin(stroke_top):
    page, draw = sheet()
    draw.ellipse((45, 15, 59, 29), outline="black", width=2)
    draw.line((34, stroke_top, 34, 48), fill="black", width=3)
    draw.line((32, 41, 71, 41), fill="black", width=4)
    draw.line((49, 41, 49, 67), fill="black", width=4)
    original = candidate(y=21, h=56, kind="headword")
    (head,) = propose(page, [original])
    assert head.box.y == min(stroke_top, original.box.y)
    assert "touching" in head.flags
    assert "circle" not in head.flags


def test_connected_square_is_part_of_the_headword():
    page, draw = sheet()
    draw.rectangle((45, 19, 59, 31), outline="black", width=2)
    draw.line((52, 30, 52, 65), fill="black", width=3)
    draw.line((33, 46, 70, 46), fill="black", width=3)
    (head,) = propose(page, [candidate(y=21, h=56, kind="headword")])
    assert head.box.y <= 19
    assert not head.flags


def test_joined_frame_cannot_widen_the_headword():
    page, draw = sheet()
    draw.ellipse((45, 14, 59, 28), outline="black", width=2)
    draw.line((20, 14, 83, 14), fill="black", width=2)
    draw.line((56, 27, 56, 60), fill="black", width=4)
    draw.line((29, 39, 73, 39), fill="black", width=4)
    item = candidate(y=14, h=63, kind="headword")
    (head,) = propose(page, [item])
    assert head.box == item.box
    assert "touching" in head.flags


def test_multiple_round_holes_do_not_pick_a_separator_by_contour_order():
    page, draw = sheet()
    for x in (36, 55):
        draw.ellipse((x, 15, x + 12, 27), outline="black", width=2)
    draw.line((33, 43, 70, 43), fill="black", width=3)
    item = candidate(y=18, h=56, kind="headword")
    (head,) = propose(page, [item])
    assert head.box == item.box
    assert head.flags == {"touching"}


def test_clear_gap_above_stroke_keeps_margin_with_or_without_a_ring():
    page, draw = sheet()
    draw.line((36, 23, 70, 23), fill="black", width=4)
    draw.line((52, 23, 52, 71), fill="black", width=4)
    item = candidate(kind="headword")
    (before,) = propose(page, [item])
    draw.ellipse((45, 6, 59, 18), outline="black", width=2)
    (after,) = propose(page, [item])
    assert after == before
