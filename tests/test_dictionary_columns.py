"""Original-pixel evidence for dictionary headings, margins and cut edges."""

import pytest
from PIL import Image, ImageDraw, ImageOps

pytest.importorskip("cv2")
from models.dictionary.columns import extend_strokes, recover_tips, review_columns


def cut(x, y, w=38, h=40, role="headword"):
    return {"box": [x, y, x + w, y + h], "role": role, "review": None}


def leaf():
    image = Image.new("L", (480, 640), 255)
    pen = ImageDraw.Draw(image)
    pen.line((70, 60, 70, 560), fill=0, width=2)
    pen.polygon([(54, 218), (70, 218), (70, 237), (54, 226)], fill=0)
    for y in range(80, 540, 25):
        pen.rectangle((78, y, 92, y + 10), fill=0)
    return image


@pytest.mark.parametrize("mirror", [True, False])
def test_printed_fold_and_initial_title_have_distinct_roles(mirror):
    image = leaf()
    cuts = [
        cut(51, 112, 16, 20, "gloss"),
        cut(180, 90),
        cut(180, 135),
        cut(175, 178, 20, 20, "gloss"),
        cut(180, 224),
    ]
    if mirror:
        image = ImageOps.mirror(image)
        for c in cuts:
            l, t, r, b = c["box"]
            c["box"] = [480 - r, t, 480 - l, b]
    boxes = [c["box"] for c in cuts]
    review_columns(cuts, 20, image)
    assert [c["review"] for c in cuts] == ["banxin", None, None, None, None]
    assert [c["box"] for c in cuts] == boxes
    assert [c["role"] for c in cuts] == ["banxin", "heading", "heading", "gloss", "headword"]
    assert [c["detected_role"] for c in cuts[:3]] == ["gloss", "headword", "headword"]


def test_stacked_characters_need_fold_or_numeric_evidence():
    cuts = [cut(80, y) for y in (80, 125, 170)]
    review_columns(cuts, 20, Image.new("L", (480, 640), 255))
    assert not any(c["review"] for c in cuts)


def test_number_at_column_start_only():
    im = Image.new("L", (480, 640), 255)
    d = ImageDraw.Draw(im)
    for x in [120, 240]:
        d.line((x + 20, 80, x + 20, 118), fill=0, width=2)
        d.line((x + 2, 98, x + 36, 98), fill=0, width=2)
    cuts = [
        cut(120, 80, role="gloss"),
        cut(120, 123),
        cut(240, 80, role="gloss"),
        cut(240, 123),
        cut(240, 42, 18, 21, "gloss"),
    ]
    review_columns(cuts, 20, im)
    assert not any(c["review"] for c in cuts)
    assert [c["role"] for c in cuts] == ["heading", "headword", "gloss", "headword", "gloss"]


def test_extension_stops_before_next_stroke_and_retains_detector_box():
    im = Image.new("L", (300, 360), 255)
    pen = ImageDraw.Draw(im)
    pen.line((91, 81, 91, 154), fill=0, width=4)
    pen.line((90, 158, 90, 241), fill=0, width=4)
    a = cut(40, 50, 100, 100, "gloss")
    extend_strokes([a], 100, im)
    assert a["box"] == [40, 50, 140, 155]
    assert a["detected_box"] == [40, 50, 140, 150]
    a = cut(40, 50, 100, 100, "gloss")
    extend_strokes([a, cut(46, 141, 100, 100)], 100, im)
    assert a["box"] == [40, 50, 140, 150]


@pytest.mark.parametrize("role", ["mark", "banxin"])
def test_growth_respects_separate_material(role):
    im = Image.new("L", (300, 360), 255)
    ImageDraw.Draw(im).line((91, 81, 91, 154), fill=0, width=4)
    c = cut(40, 50, 100, 100, "gloss")
    marker = dict(cut(89, 150, 5, 6, role), review="non_body")
    extend_strokes([c, marker], 100, im)
    assert c["box"] == [40, 50, 140, 150]


def test_rule_without_wedge_and_mixed_body_column():
    im = leaf()
    cuts = [cut(180, 80), cut(180, 125), cut(180, 170, role="gloss")]
    review_columns(cuts, 20, im)
    assert [c["role"] for c in cuts] == ["headword", "headword", "gloss"]
    pen = ImageDraw.Draw(im)
    pen.rectangle((45, 60, 74, 560), fill=255)
    pen.line((70, 60, 70, 560), fill=0, width=8)
    c = cut(51, 112, 16, 20, "gloss")
    review_columns([c], 20, im)
    assert c["role"] == "gloss"


def test_active_heading_blocks_another_title_below():
    cuts = [cut(180, 80, role="heading"), cut(180, 125), cut(180, 170)]
    review_columns(cuts, 20, leaf())
    assert [c["role"] for c in cuts] == ["heading", "headword", "headword"]


@pytest.mark.parametrize("role", ["headword", "gloss"])
def test_recover_only_connected_tip_beside_existing_overlap(role):
    im = Image.new("L", (120, 120), 255)
    pen = ImageDraw.Draw(im)
    pen.line((42, 52, 81, 52), fill=0, width=3)
    pen.line((40, 82, 77, 82), fill=0, width=2)
    original = dict(cut(30, 30, 50, 50, role), detected_box=[31, 30, 80, 80])
    target = original.copy()
    adjacent = cut(24, 76, 54, 40)
    review = dict(target, review="overlap")
    cuts = [target, adjacent, review]
    recover_tips(cuts, 50, im)
    assert cuts == [
        dict(original, box=[30, 30, 82, 80]),
        cut(24, 76, 54, 40),
        dict(original, review="overlap"),
    ]


@pytest.mark.parametrize(
    "hazard", ["ruling", "ring", "deep_ring", "corner", "red", "mark", "banxin", "heading", "shared"]
)
def test_veto_ambiguous_tips(hazard):
    im = Image.new("RGB", (120, 120), "white")
    pen = ImageDraw.Draw(im)
    target = cut(30, 30, 50, 50)
    cuts = [target]
    if hazard == "deep_ring":
        pen.ellipse((60, 60, 81, 81), outline="black", width=3)
    elif hazard == "ring":
        pen.ellipse((49, 28, 59, 38), outline="black", width=2)
    else:
        pen.line((42, 52, 81, 52), fill="black", width=3)
        if hazard == "ruling":
            pen.line((81, 10, 81, 90), fill="black")
        elif hazard == "corner":
            pen.line((49, 55, 49, 81), fill="black")
            pen.point((81, 81), fill="black")
        elif hazard == "red":
            pen.line((80, 51, 81, 53), fill=(130, 10, 10))
        elif hazard == "shared":
            cuts.append(cut(18, 36, 40, 40, "gloss"))
        else:
            marker = cut(80, 51, 3, 3, hazard)
            if hazard != "heading":
                marker["review"] = "non_body"
            cuts.append(marker)
    recover_tips(cuts, 50, im)
    assert target == cut(30, 30, 50, 50)


def test_broken_ruling_joined_to_outer_stroke():
    image = Image.new("L", (120, 120), 255)
    pen = ImageDraw.Draw(image)
    pen.line((40, 55, 78, 55), fill=0, width=3)
    pen.line((78, 41, 78, 82), fill=0, width=2)
    target = cut(30, 30, 50, 50)
    recover_tips([target], 50, image)
    assert target == cut(30, 30, 50, 50)


@pytest.mark.parametrize("shape", ["touching", "above", "square", "beside", "gloss", "two_edges"])
def test_top_tip_at_separator(shape):
    # 澤存堂 4:34 #862. The lower arc touches the central stroke, so the
    # connected component reaches well into the headword.
    image = Image.new("L", (160, 160), 255)
    pen = ImageDraw.Draw(image)
    target = cut(40, 50, 80, 80, "gloss" if shape == "gloss" else "headword")
    original = target.copy()
    if shape == "above":
        pen.ellipse((72, 22, 88, 38), outline=0, width=3)
        pen.line((80, 46, 80, 112), fill=0, width=3)
    else:
        draw = pen.rectangle if shape == "square" else pen.ellipse
        draw((72, 46, 88, 62), outline=0, width=3)
        pen.line((80, 62, 80, 112), fill=0, width=3)
    if shape == "beside":
        pen.line((63, 46, 63, 112), fill=0, width=3)
    if shape == "two_edges":
        pen.line((80, 86, 122, 86), fill=0, width=3)
    recover_tips([target], 50, image)
    if shape == "touching":
        assert target == original
    else:
        box = [40, 50, 123, 130] if shape == "two_edges" else [40, 46, 120, 130]
        assert target == dict(original, box=box, detected_box=original["box"])


@pytest.mark.parametrize("shape", ["stem", "thick", "large", "marked"])
def test_separator_cap_evidence(shape):
    image = Image.new("L", (160, 160), 255)
    pen = ImageDraw.Draw(image)
    target = cut(40, 50, 80, 80)
    original = target.copy()
    cuts = [target]
    if shape in ("stem", "thick"):
        pen.ellipse((73, 50, 87, 64), outline=0, width=2)
        pen.line((80, 49, 80, 50), fill=0, width=5 if shape == "thick" else 3)
        pen.line((80, 64, 80, 112), fill=0, width=3)
    elif shape == "large":
        pen.ellipse((68, 49, 92, 73), outline=0, width=3)
        pen.line((80, 73, 80, 112), fill=0, width=3)
    else:
        pen.ellipse((72, 46, 88, 62), outline=0, width=3)
        pen.line((80, 62, 80, 112), fill=0, width=3)
        pen.line((80, 86, 122, 86), fill=0, width=3)
        cuts.append(dict(cut(79, 46, 3, 3, "mark"), review="non_body"))
    recover_tips(cuts, 50, image)
    if shape == "large":
        assert target == original
    else:
        box = [40, 50, 123, 130] if shape == "marked" else [40, 49, 120, 130]
        assert target == dict(original, box=box, detected_box=original["box"])
