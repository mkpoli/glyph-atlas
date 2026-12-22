"""Guangyun and Jiyun scan excerpts from the frozen v2.5 proposals."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")
from models.dictionary.margins import review_margins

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
