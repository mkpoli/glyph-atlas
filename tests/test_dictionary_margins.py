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


def test_last_cell_without_a_character():
    """Empty cells with ink pushed in from their neighbors, and faint or worn 一."""
    strip = FIXTURE.with_name("dictionary-spare-cell")
    row = 0
    with Image.open(strip.with_suffix(".png")) as image:
        for case in json.loads(strip.with_suffix(".json").read_text()):
            x, y, r, b = case["rect"]
            tile = image.crop((0, row, r - x, row + b - y))
            row += tile.height
            cuts = [
                {"box": [l - x, t - y, u - x, v - y], "role": role, "review": None, "joint_score": score}
                for (l, t, u, v), role, score in case["cuts"]
            ]
            review_margins(cuts, case["pitch"], tile, None)
            assert [c["review"] for c in cuts] == [case["review"]] + [None] * (len(cuts) - 1), (
                case["page"],
                case["proposal"],
            )
        assert row == image.height


@pytest.mark.parametrize(
    "glyph", ["一", "joined 一", "二", "丨", "left 丨", "十", "丶", "black 丶", "side 丶", None]
)
@pytest.mark.parametrize("grain, noise", [(0, 0), (1, 0), (2, 0), (3, 0), (0, 1), (0, 1.5), (0, 2)])
def test_faint_stroke_at_end_of_gloss_column(glyph, grain, noise):
    if glyph == "丶" and noise == 2:
        pytest.skip("a dot this faint is lost in the grain")
    pixels = np.full((180, 180), 220, dtype=np.uint8)
    pixels[::2] -= grain
    pixels[1::2] += grain
    # Scanned paper varies at random, with a standard deviation of one to two levels.
    pixels = (pixels + np.random.default_rng(0).normal(0, noise, pixels.shape)).round().astype(np.uint8)
    image = Image.fromarray(pixels)
    pen = ImageDraw.Draw(image)
    pen.rectangle((100, 76, 128, 92), fill=40)
    pen.line((28, 0, 28, 179), fill=60)
    if glyph in ("一", "十"):
        pen.line((42, 88, 78, 88), fill=212)
    if glyph == "joined 一":
        pen.line((33, 0, 33, 179), fill=60)
        pen.line((33, 88, 78, 88), fill=205)
    if glyph == "二":
        for y in (78, 102):
            pen.line((45, y, 75, y), fill=212)
    if glyph in ("丨", "十"):
        pen.line((60, 72, 60, 108), fill=212)
    if glyph == "left 丨":
        pen.line((42, 78, 42, 102), fill=205)
    if glyph in ("丶", "black 丶"):
        pen.rectangle((57, 86, 60, 90), fill=208 if glyph == "丶" else 0)
    if glyph == "side 丶":
        pen.rectangle((42, 86, 46, 90), fill=0)
    cuts = [cut([30, 60, 90, 120]), cut([90, 60, 150, 120])]
    review_margins(cuts, 60, image, None)
    assert cuts[0]["review"] == (None if glyph else "blank")


@pytest.mark.parametrize("mode", ["1", "L", "RGB"])
@pytest.mark.parametrize("ink", [0, 210])
@pytest.mark.parametrize("beside", ["rule", "stem above", None])
def test_side_dot_or_broken_rule(beside, ink, mode):
    if mode == "1" and ink:
        pytest.skip("bilevel scans have no pale ink")
    pixels = np.full((180, 180), 255, dtype=np.uint8)
    pixels[76:93, 100:129] = ink
    pixels[86:91, 42:46] = ink
    if beside == "rule":
        for y in range(2, 180, 12):
            pixels[y : y + 9, 42:46] = ink
    if beside == "stem above":
        pixels[10:50, 42:46] = ink
    cuts = [cut([30, 60, 90, 120]), cut([90, 60, 150, 120])]
    review_margins(cuts, 60, Image.fromarray(pixels).convert(mode), None)
    assert cuts[0]["review"] == ("blank" if beside == "rule" else None)


@pytest.mark.parametrize("mode", ["1", "L", "RGB"])
@pytest.mark.parametrize("stroke", [True, False])
def test_flat_stroke_under_the_box_above(stroke, mode):
    pixels = np.full((180, 180), 255, dtype=np.uint8)
    pixels[76:93, 100:129] = 0
    pixels[40:76, 60] = 0  # The foot of the character above reaches the stroke.
    if stroke:
        pixels[75, 42:79] = 0
    cuts = [cut([30, 60, 90, 120]), cut([90, 60, 150, 120]), dict(cut([30, 20, 90, 80]), joint_score=0.9)]
    review_margins(cuts, 60, Image.fromarray(pixels).convert(mode), None)
    assert [c["review"] for c in cuts] == [None if stroke else "blank", None, None]


@pytest.mark.parametrize("empty", [0, 1])
def test_zero_width_cut(empty):
    pixels = np.full((180, 180), 220, dtype=np.uint8)
    pixels[76:93, 100:129] = 40
    boxes = [[30, 60, 90, 120], [90, 60, 150, 120]]
    boxes[empty] = [[60, 60, 60, 120], [120, 60, 120, 120]][empty]
    cuts = [cut(box) for box in boxes]
    review_margins(cuts, 60, Image.fromarray(pixels), None)
    assert [c["review"] for c in cuts] == [None, None]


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


@pytest.mark.parametrize(
    "hazard",
    [
        None,
        "missing vote",
        "ambiguous",
        "headword vote",
        "weak vote",
        "weak entry",
        "no rail",
        "unboxed ink",
        "second numeral",
        "offset",
        "no numeral",
        "intervening gloss",
        "one lane",
        "circle",
    ],
)
def test_shaoxing_0038_uncircled_rhyme_number(hazard):
    # 三鍾, scan origin (2140, 770). Only 三 changes role.
    with Image.open(FIXTURE.with_name("dictionary-rhyme-top.png")) as strip:
        page = Image.new("L", (340, 1500), 255)
        page.paste(strip.crop((0, 0, 340, 620)))
    number = dict(cut([77, 87, 282, 263], "headword"), view="page", joint_score=0.426)
    head = dict(cut([68, 251, 280, 436], "headword"), view="page", joint_score=0.802)
    vote = dict(cut([83, 88, 275, 260], "gloss", "overlap"), view="leaf", joint_score=0.606)
    alternate = dict(cut([71, 89, 275, 261], "gloss", "overlap"), view="page", joint_score=0.382)
    cuts = [head, cut([164, 445, 286, 593]), number, cut([58, 438, 177, 591]), vote, alternate]
    if hazard == "missing vote":
        cuts.remove(vote)
    if hazard == "ambiguous":
        cuts.append(dict(vote, role="headword"))
    if hazard == "headword vote":
        vote["role"] = "headword"
    if hazard == "weak vote":
        vote["joint_score"] = 0.51
    if hazard == "weak entry":
        head["joint_score"] = 0.44
    if hazard == "no rail":
        page.paste(255, (0, 0, 340, 72))
    if hazard == "unboxed ink":
        ImageDraw.Draw(page).line((104, 255, 157, 255), fill=0, width=5)
    if hazard == "second numeral":
        page.paste(page.crop(number["box"]).resize((212, 185)), head["box"])
    if hazard == "offset":
        vote["box"] = [112, 88, 304, 260]
    if hazard == "no numeral":
        page.paste(page.crop(head["box"]).resize((205, 176)), number["box"])
    if hazard == "intervening gloss":
        cuts.append(cut([76, 219, 183, 310]))
    if hazard == "one lane":
        cuts.pop(1)
    if hazard == "circle":
        pen = ImageDraw.Draw(page)
        pen.rectangle((135, 22, 222, 95), fill=255)
        pen.ellipse((156, 35, 202, 81), outline=0, width=6)
    expected = [dict(c) for c in cuts]
    if hazard is None:
        expected[2].update(role="heading", detected_role="headword")
    review_page_roles(cuts, 116.84, page)
    assert cuts == expected


def test_siku_0321_three_is_a_dictionary_entry():
    # 三 immediately followed by its own two lanes of commentary.
    with Image.open(FIXTURE.with_name("dictionary-rhyme-top.png")) as strip:
        page = Image.new("L", (340, 1200), 255)
        page.paste(strip.crop((0, 620, 340, 1000)))
    cuts = [cut([79, 90, 238, 245], "headword"), cut([157, 253, 263, 359]), cut([59, 260, 149, 360])]
    expected = [dict(c) for c in cuts]
    review_page_roles(cuts, 93, page)
    assert cuts == expected


@pytest.mark.parametrize("numeral", "一二三四五")
def test_lone_crop_vote_cannot_demote_a_numeral_entry(numeral):
    # Stress the same geometry as 三鍾 with a stronger crop vote but no
    # competing page gloss. The second headword still has paired glosses.
    with Image.open(FIXTURE.with_name("dictionary-rhyme-top.png")) as strip:
        page = Image.new("L", (340, 1500), 255)
        page.paste(strip.crop((0, 0, 340, 620)))
    box = [77, 87, 282, 263]
    if numeral in "一二":
        page.paste(180, (77, 87, 282, 205 if numeral == "一" else 170))
    if numeral in "四五":
        source = FIXTURE.with_name("dictionary-rhyme-numerals")
        index = 0 if numeral == "四" else 4
        cells = json.loads(source.with_suffix(".json").read_text())[index][3]
        with Image.open(source.with_suffix(".png")) as strip:
            glyph = strip.crop((370 * index, 0, 370 * (index + 1), strip.height)).crop(cells[0][0])
            page.paste(glyph.resize((205, 176)).crop((0, 0, 205, 158)), box[:2])
    cuts = [
        dict(cut(box, "headword"), view="page"),
        dict(cut([68, 251, 280, 436], "headword"), view="page", joint_score=0.8),
        cut([164, 445, 286, 593]),
        cut([58, 438, 177, 591]),
        dict(cut(box, "gloss", "overlap"), view="leaf", joint_score=0.72),
    ]
    expected = [dict(c) for c in cuts]
    review_page_roles(cuts, 116.84, page)
    assert cuts == expected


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


@pytest.mark.parametrize(
    "evidence", ["match", "shift", "one view", "ambiguous", "weak", "too tall", "circled"]
)
def test_siku_0407_rhyme_name_between_number_and_annotation(evidence):
    # Left strip begins at source x=220. 九 and 獨 have only low-confidence readings.
    cuts = [
        cut([158, 687, 286, 813], "heading"),
        cut([152, 814, 304, 924], "headword", "low_confidence"),
        cut([168, 925, 302, 1053], "headword"),
        cut([215, 1062, 316, 1167], "gloss", "low_confidence"),
        cut([219, 1172, 316, 1270], "heading"),
        cut([157, 921, 300, 1052], "heading", "overlap"),
    ]
    for i in (1, 3):
        cuts[i].update(view="page", score=0.68)
    votes = [
        dict(cut([152, 813, 302, 923], "gloss", "low_confidence"), view="leaf", score=0.79),
        dict(cut([215, 1058, 316, 1165], "gloss", "low_confidence"), view="leaf", score=0.68),
    ]
    if evidence == "shift":
        votes[0]["box"] = [166, 813, 316, 923]
    if evidence == "one view":
        votes.pop(0)
    if evidence == "ambiguous":
        votes.append(dict(votes[0]))
    if evidence == "weak":
        votes[0]["score"] = 0.42
    if evidence == "too tall":
        votes[0]["box"] = cuts[1]["box"] = [152, 747, 302, 990]
    cuts.extend(votes)
    expected = [dict(c) for c in cuts]
    expected[2].update(role="heading", detected_role="headword")
    for i in [1, 3] if evidence == "match" else [3]:
        expected[i].update(
            role="heading", detected_role=cuts[i]["role"], review=None, previous_review="low_confidence"
        )
    with Image.open(FIXTURE.with_name("dictionary-siku-0407.png")) as page:
        if evidence == "circled":
            pen = ImageDraw.Draw(page)
            pen.rectangle((202, 787, 254, 833), fill=255)
            pen.ellipse((211, 793, 245, 827), outline=0, width=5)
            expected = [dict(c) for c in cuts]
        review_page_roles(cuts, 88.7, page)
    assert cuts == expected


@pytest.mark.parametrize(
    "hazard",
    [
        None,
        "unruled",
        "body",
        "paired",
        "no numeral",
        "blank numeral",
        "工",
        "大",
        "田",
        "口",
        "人",
        "入",
        "unboxed gloss",
        "no indent",
        "ring",
        "earlier ring",
    ],
)
def test_isolated_rhyme_title_requires_a_number_and_annotation(hazard):
    page = Image.new("L", (400, 1200), 255)
    pen = ImageDraw.Draw(page)
    if hazard != "unruled":
        for x in (155, 245):
            pen.line((x, 100, x, 1100), fill=0, width=2)
    cuts = [
        cut([168, 240, 232, 292]),
        cut([164, 295, 236, 355], "headword"),
        cut([195, 358, 239, 402]),
        cut([195, 405, 239, 449]),
    ]
    pen.line((176, 266, 224, 266), fill=0, width=4)
    if hazard == "blank numeral":
        pen.rectangle((168, 240, 232, 292), fill=255)
    if hazard == "no numeral":
        pen.rectangle((176, 244, 224, 287), fill=20)
    if hazard == "工":
        pen.line((177, 248, 223, 248), fill=0, width=3)
        pen.line((200, 248, 200, 285), fill=0, width=3)
    if hazard == "大":
        pen.line([(200, 245), (198, 268), (177, 284)], fill=0, width=3)
        pen.line((200, 268, 221, 285), fill=0, width=3)
    if hazard in ("田", "口", "人", "入"):
        pen.rectangle((168, 240, 232, 292), fill=255)
        if hazard in ("田", "口"):
            pen.rectangle((176, 249, 224, 282), outline=0, width=5)
            if hazard == "田":
                pen.line((200, 250, 200, 280), fill=0, width=4)
                pen.line((176, 265, 224, 265), fill=0, width=4)
        else:
            pen.line([(197, 247), (201, 261), (224, 284)], fill=0, width=5)
            pen.line([(201, 261), (190, 276), (175, 284)], fill=0, width=4)
            if hazard == "入":
                pen.line((186, 246, 197, 247), fill=0, width=4)
    if hazard == "unboxed gloss":
        pen.rectangle((173, 365, 191, 398), outline=20, width=3)
    if hazard == "earlier ring":
        cuts[0]["role"] = "headword"
        pen.ellipse((192, 223, 208, 239), outline=0, width=3)
    if hazard == "ring":
        pen.ellipse((192, 278, 208, 294), outline=0, width=3)
    if hazard == "body":
        pen.rectangle((180, 525, 220, 565), fill=20)
    if hazard == "paired":
        cuts.append(cut([158, 358, 201, 402]))
    if hazard == "no indent":
        cuts[-1]["box"] = [178, 405, 222, 449]
    expected = [dict(c) for c in cuts]
    if hazard is None:
        for c in expected:
            c.update(role="heading", detected_role=c["role"])
    elif hazard == "ring":
        # The numeral belongs to the title above a genuine circled entry.
        expected[0].update(role="heading", detected_role="gloss")
    review_page_roles(cuts, 40, page)
    assert cuts == expected


@pytest.mark.parametrize(
    ("page", "pitch", "cuts"),
    [
        # 七歌, source strip starts at x=1270.
        (
            "0228",
            91.68,
            [
                cut([98, 653, 234, 763]),
                cut([93, 757, 268, 905], "headword"),
                cut([178, 907, 265, 1000]),
                cut([179, 1009, 269, 1107]),
                cut([174, 1128, 269, 1227]),
            ],
        ),
        # 七尾, source strip starts at x=648.
        (
            "0369",
            90.68,
            [
                cut([102, 726, 235, 842], "headword"),
                cut([97, 847, 263, 992], "headword"),
                cut([163, 1015, 274, 1133]),
                cut([166, 1134, 272, 1248]),
            ],
        ),
    ],
)
def test_siku_seventh_rhyme(page, pitch, cuts):
    expected = [dict(c, role="heading", detected_role=c["role"]) for c in cuts]
    with Image.open(FIXTURE.with_name(f"dictionary-siku-{page}.png")) as image:
        review_page_roles(cuts, pitch, image)
    assert cuts == expected


@pytest.mark.parametrize("variant", ["intact", "flat", "diagonal", "detached", "short", "branched"])
def test_seven_requires_a_rising_bar_and_attached_foot(variant):
    page = Image.new("L", (400, 1200), 255)
    pen = ImageDraw.Draw(page)
    for x in (155, 245):
        pen.line((x, 100, x, 1100), fill=0, width=2)
    cuts = [
        cut([164, 240, 236, 312], "headword"),
        cut([164, 315, 236, 375], "headword"),
        cut([195, 378, 239, 422]),
        cut([195, 425, 239, 469]),
    ]
    glyph = Image.new("L", (48, 48), 255)
    pen = ImageDraw.Draw(glyph)
    pen.line((24, 7, 24, 38), fill=0, width=3)
    pen.line((18 if variant == "short" else 6, 18 if variant == "flat" else 28, 41, 18), fill=0, width=3)
    pen.line(
        (28 if variant == "detached" else 24, 31 if variant == "diagonal" else 38, 36, 38), fill=0, width=3
    )
    if variant == "branched":
        pen.line((13, 9, 24, 15), fill=0, width=3)
    page.paste(glyph.resize((72, 72)), (164, 240))
    expected = [dict(c) for c in cuts]
    if variant == "intact":
        for c in expected:
            c.update(role="heading", detected_role=c["role"])
    review_page_roles(cuts, 40, page)
    assert cuts == expected


@pytest.mark.parametrize(
    "index, case",
    list(enumerate(json.loads(FIXTURE.with_name("dictionary-rhyme-numerals.json").read_text()))),
)
def test_siku_rhyme_numerals(index, case):
    # Strips use the same left-to-right order as the source page manifest.
    key, pitch, height, cells = case
    left = 370 * index
    cuts = [cut(box, role) for box, role in cells]
    expected = [
        dict(c, role="heading", detected_role=c["role"]) if c["role"] != "heading" else c.copy() for c in cuts
    ]
    if key == "0689":
        # The two 五 surround a missing 十. Only the page proposal should return.
        number = dict(cut([110, 827, 236, 937], "gloss", "low_confidence"), view="page", score=0.75)
        vote = dict(cut([108, 826, 236, 938], "gloss", "low_confidence"), view="leaf", score=0.77)
        cuts.extend([number, vote])
        expected.extend(
            [
                dict(
                    number,
                    role="heading",
                    detected_role="gloss",
                    previous_review="low_confidence",
                    review=None,
                ),
                vote.copy(),
            ]
        )
    with Image.open(FIXTURE.with_name("dictionary-rhyme-numerals.png")) as strip:
        review_page_roles(cuts, pitch, strip.crop((left, 0, left + 370, height)))
    assert cuts == expected, key


@pytest.mark.parametrize(
    "index, case",
    list(enumerate(json.loads(FIXTURE.with_name("dictionary-rhyme-ending.json").read_text()))),
)
@pytest.mark.parametrize(
    "evidence",
    [
        "match",
        "one view",
        "ambiguous",
        "shift",
        "weak",
        "other role",
        "other review",
        "active neighbor",
        "overlap neighbor",
        "two weak views",
        "wrong ending",
        "wrong prefix",
        "left lane",
        "separator",
    ],
)
def test_siku_terminal_yong(index, case, evidence):
    key, pitch, height, cells, box, score, second_box, second_score = case
    left = 370 * index
    with Image.open(FIXTURE.with_name("dictionary-rhyme-ending.png")) as strip:
        page = strip.crop((left, 0, left + 370, height))
    column = [cut(bounds, role) for bounds, role in cells]
    primary = dict(cut(box, "gloss", "low_confidence"), view="page", score=score)
    second = dict(cut(second_box, "gloss", "low_confidence"), view="leaf", score=second_score)
    votes = [primary, second]
    if evidence == "one view":
        votes.pop()
    if evidence == "ambiguous":
        votes.append(second.copy())
    if evidence == "shift":
        second["box"] = [v + 18 if i % 2 == 0 else v for i, v in enumerate(second_box)]
    if evidence == "weak":
        primary["score"] = 0.3
    if evidence == "other role":
        second["role"] = "headword"
    if evidence == "other review":
        primary["review"] = "overlap"
    if evidence == "active neighbor":
        # A neighboring column can overlap 用 without entering the title's center search.
        votes.append(cut([v + 64 if i % 2 == 0 else v for i, v in enumerate(box)], "headword"))
    if evidence == "overlap neighbor":
        votes.append(cut(box.copy(), "headword", "overlap"))
    if evidence == "two weak views":
        primary["score"] = second["score"] = 0.6
    last = column[-1]["box"]
    if evidence in ("wrong ending", "wrong prefix"):
        source, target = (last, box) if evidence == "wrong ending" else (box, last)
        page.paste(page.crop(source).resize((target[2] - target[0], target[3] - target[1])), target)
    if evidence == "left lane":
        ImageDraw.Draw(page).rectangle((125, box[1] + 15, 157, box[3] - 15), fill=0)
    if evidence == "separator":
        x, y = (box[0] + box[2]) // 2, box[1] - 5
        pen = ImageDraw.Draw(page)
        pen.rectangle((x - 24, y - 24, x + 24, y + 24), fill=255)
        pen.ellipse((x - 16, y - 16, x + 16, y + 16), outline=0, width=5)
    expected = [
        dict(c, role="heading", detected_role=c["role"]) if c["role"] != "heading" else c.copy()
        for c in column
    ]
    expected.extend(c.copy() for c in votes)
    if evidence == "match":
        expected[len(column)].update(
            role="heading", detected_role="gloss", review=None, previous_review="low_confidence"
        )
    cuts = column + votes
    review_page_roles(cuts, pitch, page)
    assert cuts == expected, key
