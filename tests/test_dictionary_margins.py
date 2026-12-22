"""Guangyun and Jiyun scan excerpts from the frozen v2.5 proposals."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")
from models.dictionary.margins import review_margins, review_page_roles

FIXTURE = Path(__file__).parent / "fixtures" / "dictionary-margins"


def cut(box, role="gloss", review=None):
    return {"box": box, "role": role, "review": review, "joint_score": 0.45}


def test_source_crops():
    # The strip stacks source rectangles in manifest order. Coordinates are
    # original scan pixels. Only the marginal notes require the color channels.
    with Image.open(FIXTURE.with_suffix(".png")) as strip:
        row = 0
        for page, proposal, pitch, role, expected, rect, boxes in json.loads(
            FIXTURE.with_suffix(".json").read_text()
        ):
            x, y, r, b = rect
            tile = strip.crop((0, row, r - x, row + b - y))
            row += tile.height
            cuts = [cut([l - x, t - y, u - x, v - y], role) for l, t, u, v in boxes]
            layout = None
            if expected == "other_text":
                frame = np.zeros((8, 8))
                frame[7] = 1
                layout = {"frame": frame}
            before = [c.copy() for c in cuts]
            review_margins(cuts, pitch, tile, layout)
            if expected == "blank":
                before[0]["review"] = "blank"
            elif expected in ("other_text", "mark"):
                before[0].update(role=expected, detected_role=role, review="non_body")
            else:
                assert expected == "active"
            assert cuts == before, (page, proposal)
        assert row == strip.height


@pytest.mark.parametrize("glyph", ["一", "二", "丨", "十", "丶", None])
@pytest.mark.parametrize("grain", [0, 1])
def test_faint_stroke_at_end_of_gloss_column(glyph, grain):
    pixels = np.full((180, 180), 220, dtype=np.uint8)
    pixels[::2] -= grain
    pixels[1::2] += grain
    image = Image.fromarray(pixels)
    pen = ImageDraw.Draw(image)
    pen.rectangle((100, 76, 128, 92), fill=40)
    pen.line((28, 0, 28, 179), fill=60)
    if glyph in ("一", "十"):
        pen.line((42, 88, 78, 88), fill=212)
    if glyph == "二":
        for y in (78, 102):
            pen.line((45, y, 75, y), fill=212)
    if glyph in ("丨", "十"):
        pen.line((60, 72, 60, 108), fill=212)
    if glyph == "丶":
        pen.rectangle((57, 86, 60, 90), fill=208)
    cuts = [cut([30, 60, 90, 120]), cut([90, 60, 150, 120])]
    review_margins(cuts, 60, image, None)
    assert cuts[0]["review"] == (None if glyph else "blank")


@pytest.mark.parametrize("stroke", [True, False])
def test_faint_ink_beside_continuous_border(stroke):
    image = Image.new("L", (200, 240), 240)
    pen = ImageDraw.Draw(image)
    pen.rectangle((8, 0, 27, 239), fill=0)
    if stroke:
        pen.line((38, 120, 74, 120), fill=180)
    cuts = [cut([0, 80, 80, 160])]
    review_margins(cuts, 80, image, None)
    assert cuts[0]["role"] == ("gloss" if stroke else "mark")


@pytest.mark.parametrize("kind", ["outside", "enclosed", "inside", "black", "overlap", "no frame"])
def test_marginalia_require_exterior_red_ink(kind):
    image = Image.new("RGB", (120, 120), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((46, 46, 52, 75), fill=(170, 45, 40))
    if kind == "black":
        pen.rectangle((56, 46, 72, 75), fill="black")
    frame = np.zeros((5, 5))
    frame[::4, 2] = frame[2, ::4] = 1
    if kind in ("inside", "enclosed"):
        frame[:] = 1
        frame[2, 2] = kind == "inside"
    c = cut([40, 40, 80, 80], "headword", "overlap" if kind == "overlap" else None)
    original = dict(c)
    review_margins([c], 40, image, None if kind == "no frame" else {"frame": frame})
    if kind in ("outside", "overlap"):
        original.update(role="other_text", detected_role="headword", review=original["review"] or "non_body")
        assert c["review"] == ("overlap" if kind == "overlap" else "non_body")
    assert c == original


def test_grain_and_external_ink_do_not_hide_a_vertical_stroke():
    pixels = np.full((150, 150), 239, dtype=np.uint8)
    pixels[1::2] = 241
    pixels[30:50, 35] = 230
    pixels[65:81, 35] = 222
    pixels[60:90, 88:110] = 50
    cuts = [cut([25, 50, 75, 100]), cut([75, 50, 125, 100])]
    review_margins(cuts, 50, Image.fromarray(pixels), None)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("box, value", [((16, 45, 28, 45), 252), ((15, 38, 25, 48), 160)])
def test_outer_rule_protects_a_separate_faint_component(box, value):
    page = Image.new("L", (90, 90), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((0, 0, 6, 89), fill=0)
    pen.rectangle(box, fill=value)
    c = cut([0, 30, 30, 60])
    review_margins([c], 30, page, None)
    assert c["review"] is None


def test_lone_heading_fragment_and_gap_in_frame():
    image = Image.new("RGB", (200, 200), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((40, 10, 49, 11), fill="black")
    pen.rectangle((110, 105, 120, 140), fill=(140, 80, 60))
    cuts = [cut([0, 0, 100, 100], "heading"), cut([100, 100, 150, 150])]
    original = [dict(c) for c in cuts]
    frame = np.ones((10, 10))
    frame[4:8, 4:8] = 0
    frame[:4, 6] = 0
    review_margins(cuts, 50, image, {"frame": frame})
    assert cuts == original


def test_warm_paper_does_not_turn_dark_type_into_a_red_note():
    page = Image.new("RGB", (120, 120), (180, 140, 100))
    ImageDraw.Draw(page).line((42, 50, 74, 50), fill=(130, 90, 50), width=3)
    c = cut([40, 40, 80, 80])
    frame = np.zeros((12, 12))
    frame[9:] = 1
    review_margins([c], 40, page, {"frame": frame})
    assert c == cut([40, 40, 80, 80])


def test_vertical_stroke_in_narrow_gap_beside_frame():
    image = Image.new("L", (40, 120), 255)
    pen = ImageDraw.Draw(image)
    pen.rectangle((26, 0, 33, 119), fill=0)
    pen.line((38, 50, 38, 69), fill=240)
    c = cut([0, 40, 40, 80])
    review_margins([c], 40, image, None)
    assert c == cut([0, 40, 40, 80])


def test_compact_ink_beside_outer_rail():
    image = Image.new("L", (120, 120), 250)
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 7, 119), fill=0)
    pen.rectangle((20, 50, 25, 55), fill=0)
    c = cut([0, 40, 40, 80])
    review_margins([c], 40, image, None)
    assert c == cut([0, 40, 40, 80])


def test_rhyme_numbers_above_first_headword():
    # Source coordinates and original proposal indices. The two negative
    # controls are a half-column gloss run and a circle under the top rule.
    sections = FIXTURE.with_name("dictionary-sections")
    with Image.open(sections.with_suffix(".png")) as strip:
        row = 0
        for page, ids, pitch, rect, proposals, is_title in json.loads(
            sections.with_suffix(".json").read_text()
        ):
            x, y, r, b = rect
            tile = strip.crop((0, row, r - x, row + b - y))
            row += tile.height
            image = Image.new("L", (tile.width, tile.height * 3), 255)
            image.paste(tile)
            cuts = [cut([l - x, t - y, u - x, v - y], role) for role, (l, t, u, v) in proposals]
            expected = [c.copy() for c in cuts]
            if is_title:
                for c in expected[:-1]:
                    if c["role"] != "heading":
                        c.update(detected_role=c["role"], role="heading")
            review_page_roles(cuts, pitch, image)
            assert cuts == expected, (page, ids)
        assert row == strip.height


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("evidence", ["fold", "shadow", "flat", "headword", "uniform", "short", "live"])
def test_fish_tail_beside_an_outer_column(mirror, evidence):
    image = Image.new("L", (480, 760), 230)
    pen = ImageDraw.Draw(image)
    if evidence != "flat":
        pen.rectangle((0, 0, 59, 759), fill=128)
        if evidence != "uniform":
            pen.rectangle((0, 0, 46, 759), fill=48)
        if evidence == "live":
            pen.rectangle((41, 575, 59, 665), fill=128)
            for y in (614, 624):
                pen.line((44, y, 56, y), fill=0, width=2)
    if evidence != "shadow":
        pen.polygon([(44, 240), (59, 240), (59, 253)], fill=0)
    cuts = [cut([x, y, x + 20, y + 20]) for x in (60, 80, 380) for y in range(140, 640, 20)]
    if evidence == "short":
        cuts = [c for c in cuts if c["box"][1] < 540]
    edge = cut([41, 234, 61, 254])
    lower = cut([40, 610, 60, 630])
    if evidence == "headword":
        lower.update(role="headword", joint_score=0.9)
    cuts.extend([edge, lower, dict(edge, review="overlap")])
    if mirror:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        for c in cuts:
            x, y, r, b = c["box"]
            c["box"] = [480 - r, y, 480 - x, b]
    expected = [c.copy() for c in cuts]
    if evidence in ("fold", "short", "live"):
        for c in expected[-3 : -1 if evidence == "fold" else -2]:
            c.update(detected_role="gloss", role="banxin", review="banxin")
    review_page_roles(cuts, 20, image)
    assert cuts == expected


def test_red_note_at_soft_frame_boundary():
    image = Image.new("RGB", (200, 200), "white")
    pen = ImageDraw.Draw(image)
    frame = np.ones((10, 10))
    frame[7] = 0.6
    frame[8:] = 0
    for y in (70, 150):
        pen.line((40, y, 60, y), fill=(170, 45, 40), width=6)
    cuts = [cut([30, y, 70, y + 40]) for y in (50, 130)]
    review_margins(cuts, 40, image, {"frame": frame})
    assert cuts[0] == cut([30, 50, 70, 90])
    assert cuts[1] == dict(
        cut([30, 130, 70, 170]), role="other_text", detected_role="gloss", review="non_body"
    )


@pytest.mark.parametrize("hazard", ["no ring", "lone ring", "paired gloss", "earlier head", "ruling"])
def test_circled_entry_needs_a_separate_title(hazard):
    image = Image.new("L", (220, 600), 255)
    pen = ImageDraw.Draw(image)
    cuts = [cut([70, 100, 150, 162]), cut([70, 159, 150, 240], "headword")]
    if hazard != "no ring":
        pen.ellipse((102, 143, 118, 159), outline=0, width=3)
    if hazard != "lone ring":
        pen.line((84, 120, 135, 120), fill=0, width=4)
    if hazard == "ruling":
        pen.line((40, 120, 180, 120), fill=0, width=4)
    if hazard == "paired gloss":
        cuts.append(cut([110, 100, 150, 145]))
    if hazard == "earlier head":
        cuts.append(cut([70, 15, 150, 95], "headword"))
    expected = [c.copy() for c in cuts]
    review_page_roles(cuts, 50, image)
    assert cuts == expected


def test_zecuntang_4_044_left_edge():
    # Left strip from source x=315..589. Proposal indices 876, 878 and
    # 871 are quiz boxes active:852, active:853 and active:850 respectively.
    source = FIXTURE.with_name("dictionary-4-044")
    proposals = json.loads(source.with_suffix(".json").read_text())
    cuts = [cut([x - 315, y, r - 315, b], role) for _, role, (x, y, r, b) in proposals]
    expected = [c.copy() for c in cuts]
    for (index, _, _), c in zip(proposals, expected, strict=True):
        if index in (876, 878, 871):
            c.update(role="banxin", review="banxin", detected_role="gloss")
    with Image.open(source.with_suffix(".png")) as image:
        review_page_roles(cuts, 45.177036202831495, image)
    assert cuts == expected
    assert sum(c["role"] == "banxin" for c in cuts) == 3
