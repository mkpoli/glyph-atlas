"""Tests for placing headwords along the columns of a half-leaf read as one tape."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from glyph_atlas import longkan, tape
from glyph_atlas.schema import Box
from glyph_atlas.tape import Slot

HEAD, ROW, HEIGHT = 140.0, 80.0, 2000.0


def printed(slots, per_column=HEIGHT, drop=(), extra=()):
    """A page's candidates where each slot stands where its length says, columns `per_column` high."""
    place, out = 0.0, []
    for k, slot in enumerate(slots):
        if k not in drop:
            out.append((place, int(place // per_column), Box(x=0, y=int(place % per_column), w=130, h=130)))
        place += HEAD + np.ceil(slot.gloss / 2) * ROW
    out += [(p, 0, Box(x=0, y=0, w=130, h=130)) for p in extra]
    return SimpleNamespace(candidates=sorted(out, key=lambda c: c[0]))


def alike(slots, page, right):
    """Similarities high for each slot's own box (`right`: {slot: box}) and low for the rest."""
    out = np.full((len(slots), len(page.candidates)), 0.2)
    for k, j in right.items():
        out[k, j] = 0.9
    return out


SLOTS = [Slot(c, g, n) for n, (c, g) in enumerate([("一", 6), ("二", 10), ("三", 4), ("四", 8), ("五", 12), ("六", 2)], 1)]


def test_a_page_is_paired_in_order_by_the_text_alone():
    page = printed(SLOTS)
    pairs, cost = tape.solve(SLOTS, page, np.full((6, 6), np.nan), HEAD, ROW)
    assert pairs == {k: k for k in range(6)}
    assert cost == pytest.approx(0, abs=0.1)


def test_a_missing_headword_is_passed_over_and_a_false_box_left_alone():
    page = printed(SLOTS, drop=(2,), extra=(640.0,))
    pairs, _ = tape.solve(SLOTS, page, np.full((6, 6), np.nan), HEAD, ROW)
    assert 2 not in pairs and len(pairs) >= 4
    assert page.candidates.index(next(c for c in page.candidates if c[0] == 640.0)) not in pairs.values()


def test_shape_anchors_hold_the_order_where_places_do_not():
    page = printed(SLOTS)
    page.candidates = [(p + 180 * (k >= 3), c, b) for k, (p, c, b) in enumerate(page.candidates)]
    right = alike(SLOTS, page, {k: k for k in range(6)})
    assert tape.solve(SLOTS, page, right, HEAD, ROW)[0] == {k: k for k in range(6)}
    chance = tape.posterior(SLOTS, page, right, HEAD, ROW)
    assert np.diag(chance).min() > 0.9
    assert (chance.sum(1) <= 1.0 + 1e-6).all(), "a slot's pairs sum to at most one"


def test_a_pair_the_page_leaves_open_has_no_high_probability():
    slots = [Slot("一", 4, 1), Slot("二", 4, 2)]
    page = SimpleNamespace(candidates=[(0.0, 0, Box(x=0, y=0, w=1, h=1)), (220.0, 0, Box(x=0, y=220, w=1, h=1)), (225.0, 0, Box(x=0, y=225, w=1, h=1))])
    chance = tape.posterior(slots, page, np.full((2, 3), np.nan), 140.0, 40.0)
    assert chance[1].max() < 0.9


def test_a_half_leafs_columns_and_split_headwords_come_out():
    """Ten columns of gloss in two half-columns, a headword across one column as two boxes side by side."""
    boxes, pitch = [], 90
    for column in range(10):
        left = 300 + column * 2 * pitch
        for row in range(6, 25):
            for part in range(2):
                boxes.append(Box(x=left + part * pitch - 35, y=row * 82, w=70, h=76))
        boxes += [Box(x=left - 40 - 0, y=40, w=75, h=130), Box(x=left + 45, y=45, w=75, h=125)]
    for column in (1, 4, 7):
        boxes.append(Box(x=300 + column * 2 * pitch - 22, y=300, w=140, h=140))
    page = tape.half(boxes, 80, 95)
    assert page is not None and page.pitch == pytest.approx(pitch, abs=1) and len(page.columns) == 10
    whole = [b for _, _, b in page.candidates if b.y < 60]
    assert whole and all(b.w > 1.2 * pitch for b in whole), "the two parts are one box"


def test_a_crop_is_taken_to_its_columns_ink():
    image = Image.new("L", (400, 400), 245)
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 140, 240, 260), fill=10)  # the glyph
    page = SimpleNamespace(candidates=[(0.0, 0, Box(x=170, y=150, w=40, h=100))], pitch=90.0, middle=lambda c, y: 195.0)
    (_, _, box), = tape.recut(image, page)
    assert (box.x, box.y, box.w, box.h) == (150, 140, 91, 121)


def test_recut_does_not_collapse_box_into_narrow_sliver():
    """A faint glyph or vertical border line with only a few inked columns keeps its original box width."""
    image = Image.new("L", (400, 400), 245)
    draw = ImageDraw.Draw(image)
    # Only a 4px-wide vertical line inside an 80x90 candidate box (would collapse to 4px without guard).
    draw.rectangle((193, 140, 196, 250), fill=10)
    orig = Box(x=155, y=150, w=80, h=90)
    page = SimpleNamespace(candidates=[(0.0, 0, orig)], pitch=90.0, middle=lambda c, y: 195.0)
    (_, _, box), = tape.recut(image, page)
    assert box == orig


def test_the_tables_fields_are_the_headwords_printed():
    entry = lambda field: longkan.Entry(1, field, "", "1", "金", "平聲", 9)
    assert longkan.fields(entry("鋝鉾鍒")) == ["鋝", "鉾", "鍒"]
    assert longkan.fields(entry("鈗俗鈂")) == ["鈗", "鈂"]
    assert longkan.fields(entry("俗")) == ["俗"], "a note is a headword where it is the whole field"
    assert longkan.fields(entry("")) == [None]
    assert longkan.fields(entry("⿰金属")) == ["⿰金属"]
    assert longkan.length("音容。〻，大鍾也。二。") == 7


def test_a_section_or_a_tone_takes_a_place_of_its_own():
    rows = [longkan.Entry(1, "鈂", "音容也。", "1", "金", "平聲", 9), longkan.Entry(2, "鋼", "", "1", "金", "上聲", 9), longkan.Entry(3, "人", "", "1", "人", "上聲", 9)]
    assert [(s.char, s.entry) for s in longkan.slots(rows)] == [("鈂", 1), (None, -1), ("鋼", 2), (None, -1), ("人", 3)]


def test_a_page_with_nothing_placed_has_no_certain_pair():
    slots = [Slot("一", 0, 1)]
    page = SimpleNamespace(candidates=[(0.0, 0, Box(x=0, y=0, w=1, h=1))])
    assert tape.posterior(slots, page, np.full((1, 1), np.nan), 140.0, 40.0)[0, 0] == pytest.approx(1 / (1 + np.exp(-1)))


def test_a_column_with_few_boxes_keeps_its_length_on_the_tape():
    boxes, pitch = [], 90
    for column in range(10):
        left = 300 + column * 2 * pitch
        rows = range(6, 25) if column != 5 else range(6, 7)
        boxes += [Box(x=left + part * pitch - 35, y=row * 82, w=70, h=76) for row in rows for part in range(2)]
        boxes.append(Box(x=left - 20, y=300, w=140, h=140))
    page = tape.half(boxes, 80, 95)
    heights = {c: place for place, c, _ in page.candidates}
    assert max(page.columns) - min(page.columns) == 9
    assert heights[page.columns[-1]] > 8 * (page.bottom - page.top) * 0.9, "the last column's headword is nine columns along"


def test_headwords_that_would_overlap_are_divided_at_the_blank_between_them():
    image = Image.new("L", (400, 600), 245)
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 100, 240, 190), fill=10)
    draw.rectangle((150, 205, 240, 300), fill=10)  # the next headword, 14 px below
    page = SimpleNamespace(candidates=[(0.0, 0, Box(x=160, y=110, w=60, h=110)), (100.0, 0, Box(x=160, y=200, w=60, h=90))],
                           pitch=90.0, middle=lambda c, y: 195.0)
    (_, _, upper), (_, _, lower) = tape.recut(image, page)
    assert upper.y + upper.h <= lower.y, "they no longer overlap"
    assert upper.y + upper.h <= 205 and lower.y >= 191
    other = [(0.0, 0, Box(x=160, y=110, w=60, h=50)), (9.0, 1, Box(x=160, y=130, w=60, h=50))]
    assert tape.apart(other, np.zeros((600, 400), bool), page) == other, "different columns are left alone"


def test_a_part_of_a_headword_is_dropped_and_not_cut_off_from_it():
    page = SimpleNamespace(pitch=90.0, middle=lambda c, y: 195.0)
    whole = (0.0, 0, Box(x=150, y=100, w=90, h=180))
    part = (90.0, 0, Box(x=150, y=190, w=90, h=90))
    other = (400.0, 1, Box(x=150, y=190, w=90, h=90))
    assert tape.apart([whole, part, other], np.zeros((600, 400), bool), page) == [whole, other]


def test_a_crop_is_unrivalled_when_its_label_leads_the_page():
    slots = [Slot("甲", 2, 1), Slot(None, 4, -1), Slot("乙", 2, 2), Slot("丙", 2, 3), Slot("甲", 2, 4)]
    column = np.array([[0.58], [np.nan], [0.40], [0.45], [0.58]])
    assert tape.unrivalled(slots, column, 0, 0, 0.1, 4) is True
    # A neighbour's label within the lead rivals it.
    column[2, 0] = 0.52
    assert not tape.unrivalled(slots, column, 0, 0, 0.1, 4)


def test_a_far_headword_likelier_than_the_label_rivals_it():
    slots = [Slot(c, 2, n) for n, c in enumerate("甲乙丙丁戊己", 1)]
    column = np.array([[0.58], [0.40], [0.40], [0.40], [0.40], [0.61]])
    assert not tape.unrivalled(slots, column, 0, 0, 0.1, 2)
    column[5, 0] = 0.55
    assert tape.unrivalled(slots, column, 0, 0, 0.1, 2)


def test_a_crop_with_no_drawn_rival_is_not_unrivalled():
    slots = [Slot("甲", 2, 1), Slot("乙", 2, 2)]
    assert not tape.unrivalled(slots, np.array([[0.6], [np.nan]]), 0, 0, 0.1, 4)
    assert not tape.unrivalled(slots, np.array([[np.nan], [0.3]]), 0, 0, 0.1, 4)


def test_a_blank_headword_keeps_its_place_in_the_distance():
    slots = [Slot("甲", 2, 1), Slot(None, 2, 2), Slot("乙", 2, 3), Slot("丙", 2, 4), Slot("丁", 2, 5), Slot("戊", 2, 6)]
    column = np.array([[0.60], [np.nan], [0.30], [0.30], [0.30], [0.55]])
    assert tape.unrivalled(slots, column, 0, 0, 0.1, 4)


def test_unmated_off_center_gloss_box_is_not_promoted_to_headword():
    """A single tall box sitting inside one gloss sub-column is not a headword; a centered narrow one is."""
    boxes, pitch = [], 90
    for column in range(6):
        left = 300 + column * 2 * pitch
        for row in range(6, 22):
            for part in range(2):
                boxes.append(Box(x=left + part * pitch - 35, y=row * 82, w=70, h=76))
    # Wide anchor headwords so `half` locks onto the column midline (at `left + pitch/2`).
    for column in (0, 2, 4):
        mid = 300 + column * 2 * pitch + pitch // 2
        boxes.append(Box(x=mid - 70, y=100, w=140, h=140))
    # Off-center tall narrow gloss box in column 1 right sub-column (offset ≈ +0.5): must be ignored.
    col1_mid = 300 + 1 * 2 * pitch + pitch // 2
    boxes.append(Box(x=col1_mid + 10, y=260, w=70, h=125))
    # Centered tall narrow headword in column 3 (offset ≈ 0.0): must be kept.
    col3_mid = 300 + 3 * 2 * pitch + pitch // 2
    boxes.append(Box(x=col3_mid - 35, y=260, w=70, h=125))
    page = tape.half(boxes, 80, 95)
    assert page is not None
    at_260 = [b for _, _, b in page.candidates if 240 <= b.y <= 280]
    assert len(at_260) == 1
    assert abs((at_260[0].x + at_260[0].w / 2) - col3_mid) < 15


def test_recover_gaps_finds_missed_headword_between_anchors():
    """A missed headword standing between two aligned anchors is recovered by table-guided local search."""
    image = Image.new("L", (400, 900), 245)
    draw = ImageDraw.Draw(image)
    # Three headwords in column 0 (midline x=200, pitch=50): top (y=100), middle missed (y=360), bottom (y=620)
    draw.rectangle((155, 100, 245, 190), fill=15)
    draw.rectangle((155, 360, 245, 450), fill=15)
    draw.rectangle((155, 620, 245, 710), fill=15)

    cands = [
        (100.0, 0, Box(x=155, y=100, w=90, h=90)),
        (620.0, 0, Box(x=155, y=620, w=90, h=90)),
    ]
    page = tape.Half(
        strength=0.9, pitch=50.0, tilt=0.0, gloss=50.0, top=0.0, bottom=850.0,
        columns=[0], middle=lambda c, y: 200.0, candidates=cands,
    )
    slots = [Slot("甲", 4, 1), Slot("乙", 4, 2), Slot("丙", 4, 3)]
    pairs = {0: 0, 2: 1}
    anchors = lambda ch: np.array([1.0, 0.0], dtype=np.float32) if ch == "乙" else np.array([0.0, 1.0], dtype=np.float32)

    def features(crop: Image.Image) -> np.ndarray:
        arr = np.asarray(crop.convert("L"), float)
        ink_ratio = float((arr < 128).mean())
        return np.array([1.0, 0.0], dtype=np.float32) if ink_ratio > 0.3 else np.array([0.0, 1.0], dtype=np.float32)

    recovered = tape.recover_gaps(image, page, slots, pairs, anchors, features, head=90.0, row=85.0)
    assert len(recovered) == 1
    _, col, box = recovered[0]
    assert col == 0
    assert 350 <= box.y <= 370 and 80 <= box.h <= 100 and 80 <= box.w <= 100
