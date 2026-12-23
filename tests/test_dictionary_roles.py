"""Cross-role decisions use page coordinates and never remove proposals."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")
from models.dictionary.roles import resolve_roles


def cut(role, box, score=0.8, review=None):
    return {"role": role, "box": box, "joint_score": score, "review": review}


def row():
    return [
        cut("headword", [20, 20, 100, 75], 0.43),
        cut("gloss", [21, 20, 62, 71], 0.68),
        cut("gloss", [57, 23, 98, 73]),
    ]


def ink(cuts):
    page = Image.new("L", (160, 180), 225)
    for c in cuts:
        if c["role"] == "headword":
            x, y, r, b = c["box"]
            ImageDraw.Draw(page).line((x + 7, y + 7, x + 7, b - 7), fill=20)
        if c["role"] == "gloss":
            x, y, r, b = c["box"]
            ImageDraw.Draw(page).rectangle((x + 7, y + 7, r - 7, b - 7), fill=20)
    return page


def test_two_glosses_outvote_covering_headword():
    cuts = row()
    original = [dict(c) for c in cuts]
    resolve_roles(cuts, 42, ink(cuts))
    assert cuts == [dict(original[0], review="overlap"), *original[1:]]


@pytest.mark.parametrize(
    ("index", "outer", "left", "right", "scores"),
    [
        (
            403,
            [1020, 1963, 1263, 2132],
            [1029, 1972, 1145, 2116],
            [1134, 1971, 1253, 2133],
            (0.563, 0.731, 0.569),
        ),
        (414, [331, 2937, 543, 3095], [336, 2941, 438, 3090], [435, 2942, 545, 3088], (0.422, 0.542, 0.487)),
    ],
)
def test_shaoxing_0038_overlapping_headwords(index, outer, left, right, scores):
    # Two grayscale strips from 紹興本0038. Keep the source coordinates and joint scores.
    x, y = (1010, 1953) if index == 403 else (321, 2927 - 185)

    def local(box):
        return [box[0] - x, box[1] - y, box[2] - x, box[3] - y]

    cuts = [
        cut("headword", local(outer), scores[0]),
        cut("gloss", local(left), scores[1]),
        cut("gloss", local(right), scores[2]),
    ]
    expected = [dict(c) for c in cuts]
    expected[0]["review"] = "overlap"
    with Image.open(Path(__file__).parent / "fixtures/dictionary-shaoxing-0038.png") as page:
        resolve_roles(cuts, 116.84, page)
    assert cuts == expected


@pytest.mark.parametrize(
    ("pitch", "boxes", "scores"),
    [
        # 鉅宋・內閣文庫119 #1163. Uneven paper connects the two masks.
        (
            57.49,
            [
                [16, 52, 136, 136],
                [23, 57, 86, 132],
                [69, 57, 129, 132],
                [24, 59, 83, 131],
                [71, 57, 130, 135],
            ],
            [0.314, 0.709, 0.719, 0.600, 0.692],
        ),
        # 廣韻・宋刊本3:26 #576. Only the leaf scores both glosses above the whole.
        (
            130.60,
            [
                [16, 270, 250, 450],
                [8, 279, 131, 445],
                [122, 280, 243, 443],
                [14, 280, 134, 440],
                [125, 279, 244, 439],
            ],
            [0.683, 0.549, 0.789, 0.687, 0.736],
        ),
    ],
)
def test_tongshang_pair_confirmed_in_both_views(pitch, boxes, scores):
    cuts = [
        dict(
            cut("gloss" if i else "headword", box, score, "overlap" if i >= 3 else None),
            view="leaf" if i >= 3 else "page",
            body_score=0.99,
        )
        for i, (box, score) in enumerate(zip(boxes, scores, strict=True))
    ]
    expected = [dict(c) for c in cuts]
    expected[0]["review"] = "overlap"
    with Image.open(Path(__file__).parent / "fixtures/dictionary-tongshang.png") as page:
        resolve_roles(cuts, pitch, page, views=[cuts[3:]])
    assert cuts == expected


@pytest.mark.parametrize(
    "pitch,boxes,scores",
    [
        # 集韻・天一閣271 #934 and 鉅宋・內閣文庫119 #1256. In both scans
        # the paper between the glyphs bends around projecting strokes.
        (
            65.42,
            [
                [12, 10, 139, 97],
                [16, 15, 79, 92],
                [72, 15, 136, 94],
                [16, 16, 79, 91],
                [69, 16, 137, 95],
                [16, 11, 141, 99],
            ],
            [0.480, 0.831, 0.619, 0.868, 0.762, 0.555],
        ),
        (
            57.49,
            [
                [12, 120, 123, 196],
                [8, 123, 69, 194],
                [60, 122, 120, 193],
                [9, 122, 71, 194],
                [62, 119, 120, 193],
                [15, 118, 125, 196],
            ],
            [0.274, 0.636, 0.727, 0.695, 0.692, 0.466],
        ),
    ],
)
@pytest.mark.parametrize("hazard", [None, "strong whole", "strong page", "split views", "bridge", "tie"])
def test_glosses_on_uneven_paper(pitch, boxes, scores, hazard):
    cuts = [
        dict(
            cut("headword" if i in (0, 5) else "gloss", box, score, "overlap" if i >= 3 else None),
            view="leaf" if i >= 3 else "page",
            body_score=0.99,
        )
        for i, (box, score) in enumerate(zip(boxes, scores, strict=True))
    ]
    if hazard == "strong whole":
        cuts[-1]["joint_score"] = 0.65
    if hazard == "strong page":
        cuts[0]["joint_score"] = 0.60
    if hazard == "tie":
        cuts[2]["joint_score"] = cuts[0]["joint_score"]
    views = [cuts[3:4], cuts[4:]] if hazard == "split views" else [cuts[3:]]
    expected = [dict(c) for c in cuts]
    if hazard is None:
        expected[0]["review"] = "overlap"
    with Image.open(Path(__file__).parent / "fixtures/dictionary-gloss-gap.png") as page:
        if hazard == "bridge":
            l, t, r, b = boxes[0]
            ImageDraw.Draw(page).line((l + 20, (t + b) // 2, r - 20, (t + b) // 2), fill=30)
        resolve_roles(cuts, pitch, page, views=views)
    assert cuts == expected


@pytest.mark.parametrize(
    "hazard",
    [
        None,
        "no ring",
        "ring above both",
        "square",
        "touching",
        "bridge",
        "faint",
        "no entry",
        "two entries",
        "weak entry",
        "strong whole",
        "another vote",
        "split views",
        "weak mate",
        "third",
    ],
)
def test_tianyige_11_glosses_above_separator(hazard):
    # 集韻・天一閣11 at (2610, 1880). The extra box #1013 covers 女 and 字
    # and extends over the separator belonging to the next entry 龍.
    with Image.open(Path(__file__).parent / "fixtures/dictionary-tianyige-11.png") as scan:
        page = scan.copy()
    wide = dict(cut("headword", [35, 58, 163, 164], 0.414), view="page")
    left = dict(cut("gloss", [38, 60, 103, 147], 0.576), view="page")
    right = dict(cut("gloss", [95, 59, 158, 133], 0.649), view="page")
    entry = dict(cut("headword", [37, 158, 159, 275], 0.69), view="page")
    leaf = [
        dict(cut("gloss", [37, 61, 103, 150], 0.706, "overlap"), view="leaf", body_score=1),
        dict(cut("gloss", [95, 58, 158, 131], 0.793, "overlap"), view="leaf", body_score=1),
        dict(cut("gloss", [61, 119, 135, 167], 0.411, "low_confidence"), view="leaf", body_score=0.97),
    ]
    pen = ImageDraw.Draw(page)
    if hazard == "ring above both":
        page.paste(page.crop((79, 122, 119, 162)), (79, 18))
    if hazard in ("no ring", "square"):
        pen.rectangle((82, 125, 116, 158), fill=215)
    if hazard == "square":
        pen.rectangle((86, 129, 112, 155), outline=60, width=3)
    if hazard == "touching":
        pen.line((99, 115, 99, 130), fill=50, width=2)
    if hazard in ("bridge", "faint"):
        pen.line((63, 100, 136, 100), fill=50 if hazard == "bridge" else 175, width=2)
    if hazard == "no entry":
        entry["review"] = "overlap"
    if hazard == "weak entry":
        entry["joint_score"] = 0.45
    if hazard == "strong whole":
        wide["joint_score"] = 0.61
        left["joint_score"] = 0.70
    if hazard == "another vote":
        leaf.append(dict(wide, view="leaf", review="overlap", joint_score=0.75))
    if hazard == "weak mate":
        right["joint_score"] = 0.40
    views = [leaf[:1], leaf[1:]] if hazard == "split views" else [leaf]
    cuts = [entry, right, wide, left, *leaf]
    if hazard == "two entries":
        cuts.append(dict(entry, box=[36, 160, 158, 270]))
    if hazard == "third":
        cuts.append(cut("gloss", [76, 90, 122, 145]))
    expected = [dict(c) for c in cuts]
    if hazard is None:
        expected[2]["review"] = "overlap"
    resolve_roles(cuts, 66.966, page, views=views)
    assert cuts == expected


def disputed_pair():
    head, left, right = [dict(c, view="page") for c in row()]
    head["joint_score"] = 0.70
    votes = [
        dict(c, view="reduced", review="overlap", joint_score=0.81, body_score=0.99) for c in (left, right)
    ]
    return [head, left, right], votes


def assert_headword_preserved(primary, votes, page):
    cuts = primary + votes
    expected = [dict(c) for c in cuts]
    resolve_roles(cuts, 42, page, views=[votes])
    assert cuts == expected


@pytest.mark.parametrize("conflict", ["one vote", "same half", "shifted", "tie", "weak body", "missing body"])
def test_secondary_view_must_confirm_each_gloss(conflict):
    primary, votes = disputed_pair()
    if conflict == "one vote":
        votes.pop()
    elif conflict == "same half":
        votes[1] = dict(votes[0])
    elif conflict == "shifted":
        votes[1]["box"] = [64, 23, 105, 73]
    elif conflict == "tie":
        votes[1]["joint_score"] = primary[0]["joint_score"]
    elif conflict == "weak body":
        votes[1]["body_score"] = 0.7
    else:
        votes[1].pop("body_score")
    assert_headword_preserved(primary, votes, ink(primary))


@pytest.mark.parametrize("review", ["overlap", "seam", "low_confidence"])
def test_full_width_vote_protects_original_detection(review):
    primary, votes = disputed_pair()
    primary[0]["detected_box"] = [23, 20, 97, 75]
    votes.append(dict(primary[0], view="reduced", review=review, box=[27, 20, 93, 75]))
    assert_headword_preserved(primary, votes, ink(primary))


@pytest.mark.parametrize("shade", [20, 205])
def test_connected_wide_glyph_survives_two_views(shade):
    primary, votes = disputed_pair()
    primary[0]["joint_score"] = 0.32
    page = ink(primary)
    ImageDraw.Draw(page).line((32, 46, 84, 46), fill=shade)
    assert_headword_preserved(primary, votes, page)


@pytest.mark.parametrize("break_width", [1, 2])
def test_small_break_in_horizontal_stroke_keeps_wide_headword(break_width):
    primary, votes = disputed_pair()
    primary[0]["joint_score"] = 0.46
    page = ink(primary)
    pen = ImageDraw.Draw(page)
    # The shadow joins the strokes in the detector's faint-ink mask.
    pen.rectangle((32, 39, 84, 53), fill=200)
    pen.line((32, 46, 84, 46), fill=20)
    pen.line((60, 46, 59 + break_width, 46), fill=200)
    assert_headword_preserved(primary, votes, page)


def test_faint_bridge_on_shaded_paper_keeps_headword():
    primary, votes = disputed_pair()
    primary[0]["joint_score"] = 0.46
    page = ink(primary)
    pen = ImageDraw.Draw(page)
    pen.rectangle((57, 20, 63, 74), fill=200)
    pen.line((32, 46, 84, 46), fill=180)
    assert_headword_preserved(primary, votes, page)


@pytest.mark.parametrize("reason", ["tied score", "inactive mate"])
def test_single_wide_headword_needs_two_stronger_active_glosses(reason):
    head, left, right = row()
    head["joint_score"] = 0.56
    if reason == "tied score":
        right["joint_score"] = head["joint_score"]
    else:
        left["review"] = "overlap"
    cuts = [head, left, right]
    expected = [dict(c) for c in cuts]
    resolve_roles(cuts, 42, ink(cuts))
    assert cuts == expected


@pytest.mark.parametrize("count", [3, 6])
def test_side_by_side_glosses_cover_one_weak_headword(count):
    head = cut("headword", [10, 20, 10 + 40 * count, 75], 0.46)
    parts = [cut("gloss", [x, 21, x + 40, 74], 0.49) for x in reversed(range(10, 10 + 40 * count, 40))]
    cuts = [head, *parts]
    page = Image.new("L", (40 * count + 20, 100), 225)
    for part in parts:
        x, y, r, b = part["box"]
        ImageDraw.Draw(page).rectangle((x + 5, y + 5, r - 5, b - 5), fill=20)
    resolve_roles(cuts, 42, page)
    assert [c["review"] for c in cuts] == ["overlap"] + [None] * count


def test_kuraishi_4_55_separator_protects_whole_headword():
    # Both parts of 釤 outscore the whole glyph. The circle starts an entry.
    cuts = [
        cut("headword", [24, 30, 86, 76], 0.471),
        cut("gloss", [25, 33, 59, 73], 0.748),
        cut("gloss", [54, 39, 85, 76], 0.596),
    ]
    with Image.open(Path(__file__).parent / "fixtures/dictionary-kuraishi-4-55.png") as page:
        resolve_roles(cuts, 30.496, page)
    assert cuts[0]["review"] is None


def test_neighbor_clipped_by_the_top_of_the_wide_box():
    cuts = row()
    page = ink(cuts)
    ImageDraw.Draw(page).rectangle((42, 13, 80, 22), fill=0)
    resolve_roles(cuts, 42, page)
    assert cuts[0]["review"] == "overlap"


def test_weaker_middle_gloss_leaves_row_ambiguous():
    cuts = [
        cut("headword", [0, 0, 120, 60], 0.50),
        cut("gloss", [0, 0, 46, 60], 0.51),
        cut("gloss", [46, 0, 74, 60], 0.45),
        cut("gloss", [74, 0, 120, 60], 0.51),
    ]
    resolve_roles(cuts, 40, ink(cuts))
    assert cuts[0]["review"] is None


def test_multiple_views_of_overlapping_parts_cannot_inflate_coverage():
    cuts = [cut("headword", [0, 0, 102, 60], 0.45)]
    cuts.extend(cut("gloss", box) for box in ([0, 19, 52, 41], [40, 1, 62, 59], [50, 19, 102, 41]))
    resolve_roles(cuts, 40, ink(cuts))
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("touches_neighbor", [False, True])
def test_thin_bridge_above_one_gloss_protects_whole_headword(touches_neighbor):
    cuts = row()
    page = ink(cuts)
    if touches_neighbor:
        ImageDraw.Draw(page).line((60, 10, 60, 22), fill=0)
    ImageDraw.Draw(page).line([(32, 35), (32, 22), (84, 22), (84, 35)], fill=0)
    resolve_roles(cuts, 42, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("reason", ["weak", "overlap", "crossing", "same_side", "offset", "third"])
def test_ambiguous_pair_keeps_whole_headword(reason):
    cuts = row()
    left = cuts[1]
    if reason == "weak":
        left["joint_score"] = 0.39
    if reason == "overlap":
        left["review"] = "overlap"
    if reason == "same_side":
        left["box"] = [45, 20, 85, 73]
    if reason == "offset":
        left["box"] = [20, 37, 63, 91]
    if reason == "third":
        cuts.append(dict(left))
    page = ink(cuts)
    if reason == "crossing":
        ImageDraw.Draw(page).line((32, 46, 84, 46), fill=0, width=3)
    resolve_roles(cuts, 42, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize(
    ("name", "outer", "left", "right", "scores", "pitch"),
    [
        ("衄", [0, 0, 91, 60], [2, 2, 53, 59], [41, 6, 88, 56], (0.562, 0.555, 0.429), 42.5),
        ("磊", [0, 0, 90, 96], [0, 46, 45, 96], [45, 46, 90, 96], (0.41, 0.9, 0.9), 45),
        ("內閣文庫170", [0, 0, 104, 109], [2, 61, 57, 111], [51, 59, 108, 112], (0.598, 0.628, 0.403), 57.49),
    ],
)
def test_whole_headwords(name, outer, left, right, scores, pitch):
    cuts = [cut("headword", outer, scores[0]), cut("gloss", left, scores[1]), cut("gloss", right, scores[2])]
    resolve_roles(cuts, pitch, ink(cuts))
    assert cuts[0]["review"] is None, name


def spread():
    fold = np.zeros((10, 40))
    fold[:5, 17:20] = 0.98
    fold[5:, 20:23] = 0.98
    return {"frame": 1 - fold, "banxin": fold, "line": [0.4, 0.6], "spread": 0.98, "support": 0.97}


def test_fold_uses_seam_at_glyph_height_and_preserves_marks():
    cuts = [cut(role, [65, 18, 83, 38]) for role in ["headword", "gloss", "heading", "mark"]]
    cuts[-1]["review"] = "separator"
    cuts.extend([cut("headword", [65, 140, 83, 160]), cut("headword", [76, 140, 96, 160])])
    resolve_roles(cuts, 20, ink(cuts), spread())
    assert [c["role"] for c in cuts] == ["banxin"] * 3 + ["mark", "headword", "banxin"]
    assert [c["detected_role"] for c in cuts[:3]] == ["headword", "gloss", "heading"]
    assert [c["review"] for c in cuts] == ["banxin"] * 3 + ["separator", None, "banxin"]


@pytest.mark.parametrize("key", ["spread", "support", "banxin", "frame", "distant"])
def test_fold_requires_consistent_evidence(key):
    layout = spread()
    if key == "banxin":
        del layout[key]
    elif key == "frame":
        layout[key] = np.ones((10, 40))
    elif key == "distant":
        layout["line"] = [0.75, 0.75]
    else:
        layout[key] = 0.1
    cuts = [cut("headword", [65, 18, 83, 38])]
    resolve_roles(cuts, 20, ink(cuts), layout)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("stroke", [None, 0, 198, 214])
@pytest.mark.parametrize("y", [23, 40])
def test_short_column_protects_even_a_faint_single_stroke(stroke, y):
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    if stroke is not None:
        ImageDraw.Draw(page).line((27, y, 54, y), fill=stroke)
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] == ("blank" if stroke is None else None)
    assert all(c["review"] is None for c in cuts[1:])


def test_faint_bridge_and_tall_components_protect_headword():
    cuts = row()
    page = ink(cuts)
    ImageDraw.Draw(page).line((32, 46, 84, 46), fill=198, width=2)
    resolve_roles(cuts, 42, page)
    assert cuts[0]["review"] is None
    resolve_roles(cuts, 29, ink(cuts))
    assert cuts[0]["review"] is None


def test_weak_seam_and_missing_mask_do_not_change_roles():
    for change in ({"banxin": None}, {"frame": np.zeros((10, 40))}):
        cuts = row()
        resolve_roles(cuts, 42, ink(cuts), spread() | change)
        assert cuts[0]["review"] == "overlap"


def test_reviewed_fold_keeps_its_previous_reason():
    cuts = [cut("gloss", [65, 18, 83, 38], review="seam")]
    resolve_roles(cuts, 20, ink(cuts), spread())
    assert cuts[0]["previous_review"] == "seam"
    assert cuts[0]["role"] == "banxin"


def test_vertical_stroke_touching_crop_boundary_is_not_blank():
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    ImageDraw.Draw(page).line((22, 20, 22, 59), fill=20)
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("role", ["heading", "other_text"])
def test_vertical_fold_distinguishes_title_from_nearby_text(role):
    layout = spread()
    layout["line"] = [0.5, 0.5]
    layout["banxin"][:, 17:24] = 1
    layout["frame"][:, 17:24] = 0
    layout["frame"][5:, 20] = 1
    cuts = [
        cut(role, [70, 20, 90, 40]),
        cut(role, [82, 20, 102, 40]),
        cut(role, [70, 120, 90, 140]),
    ]
    resolve_roles(cuts, 20, ink(cuts), layout)
    assert cuts[0]["role"] == cuts[0]["review"] == "banxin"
    assert cuts[0]["detected_role"] == role
    assert all(c["role"] == role and c["review"] is None for c in cuts[1:])


@pytest.mark.parametrize(
    ("scan", "size", "score", "lines"),
    [
        ("澤存堂5:28", (58, 53), 0.532, [(7, -45, 7, 46), (7, 49, 7, 95), (23, 0, 46, 0), (46, 49, 50, 52)]),
        ("澤存堂4:36", (52, 44), 0.766, [(5, -40, 5, 24), (5, 27, 5, 84), (17, 0, 21, 0)]),
        (
            "四庫原本88",
            (101, 85),
            0.527,
            [
                (9, 64, 92, 64),
                (110, 64, 170, 64),
                (42, -80, 42, -12),
                (42, 11, 42, 16),
                (42, 20, 42, 30),
                (46, 47, 46, 50),
            ],
        ),
    ],
)
def test_interrupted_rulings_preserve_the_proposal(scan, size, score, lines):
    # Measured crop geometry with schematic strokes and adjacent page context.
    w, h = size
    page = Image.new("L", (3 * w, 3 * h), 145)
    for x, y, r, b in lines:
        ImageDraw.Draw(page).line((x + w, y + h, r + w, b + h), fill=40, width=2)
    gloss = cut("gloss", [w, h, 2 * w, 2 * h], score)
    cuts = [dict(gloss)]
    resolve_roles(cuts, h, page)
    assert cuts == [dict(gloss, review="blank")], scan


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("edge", [0, 39])
@pytest.mark.parametrize("character", [None, "一", "二", "丨", "十"])
def test_frame_review_protects_core_strokes(vertical, edge, character):
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    pen = ImageDraw.Draw(page)
    side = 20 + edge
    pen.line((side, 20, side, 59) if vertical else (20, side, 59, side), fill=20)
    if character in ("一", "十"):
        pen.line((20, 40, 59, 40), fill=214)
    if character == "二":
        for y in (30, 50):
            pen.line((27, y, 54, y), fill=214)
    if character in ("丨", "十"):
        pen.line((40, 20, 40, 59), fill=214)
    resolve_roles(cuts, 40, page)
    assert [c["review"] for c in cuts] == ["blank" if character is None else None, None, None]


def test_clipped_neighbor_tip_without_ruling():
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    ImageDraw.Draw(page).rectangle((24, 17, 46, 22), fill=20)
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] == "blank"


@pytest.mark.parametrize("vertical", [False, True])
def test_inset_single_stroke_without_continuation_stays_active(vertical):
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    pen.line((45, 40, 45, 79) if vertical else (40, 45, 79, 45), fill=20)
    cuts = [cut("gloss", [40, 40, 80, 80])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("y, end", [(23, 20), (56, 59)])
def test_rim_stroke_with_a_hook_is_not_a_neighbor_tip(y, end):
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    ImageDraw.Draw(page).line([(27, end), (27, y), (54, y)], fill=20)
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("dotted", [False, True])
def test_partial_edge_stroke_and_external_specks_stay_active(vertical, dotted):
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    if dotted:
        pen.line((40, 45, 79, 45), fill=20)
        for x in range(1, 32, 2):
            pen.point((x, 45), fill=20)
    else:
        pen.line((44, 40, 75, 40), fill=20)
    cuts = [cut("gloss", [40, 40, 80, 80], 0.95)]
    resolve_roles(cuts, 40, page.transpose(Image.Transpose.TRANSPOSE) if vertical else page)
    assert cuts[0]["review"] is None


def test_broken_horizontal_rim_stroke_is_not_a_blank_slot():
    cuts = [
        cut("gloss", [20, 20, 60, 60], 0.49),
        cut("gloss", [60, 20, 100, 60]),
        cut("headword", [20, 60, 100, 126]),
    ]
    page = ink(cuts[1:])
    for x in range(22, 58, 9):
        ImageDraw.Draw(page).line((x, 22, x + 6, 22), fill=20)
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


def test_isolated_dot_beside_a_rule_stays_active():
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    pen.line((40, 40, 79, 40), fill=20)
    pen.rectangle((55, 42, 65, 45), fill=20)
    cuts = [cut("gloss", [40, 40, 80, 80])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("broken", [False, True])
def test_siku_581_double_outer_border(broken):
    # On 581 the thin rule resumes below a break, and the heavy rule ends at the tear.
    page = Image.new("L", (258, 282), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((103, 0, 109, 281), fill=0)
    pen.rectangle((124, 0, 144, 281), fill=0)
    if broken:
        pen.rectangle((101, 94, 109, 105), fill=255)
        pen.rectangle((100, 171, 110, 201), fill=255)
        pen.rectangle((120, 180, 150, 281), fill=255)
    gloss = cut("gloss", [86, 94, 172, 188], 0.657)
    cuts = [dict(gloss)]
    resolve_roles(cuts, 91.12, page)
    assert cuts == [dict(gloss, review="blank")]


@pytest.mark.parametrize("stroke", [False, True])
def test_zecuntang_1_28_rule_straddles_core(stroke):
    page = Image.new("L", (165, 141), 149)
    pen = ImageDraw.Draw(page)
    pen.rectangle((63, 0, 64, 140), fill=99)
    pen.line((63, 59, 64, 61), fill=149, width=3)
    pen.rectangle((55, 73, 58, 81), fill=40)
    pen.rectangle((88, 46, 90, 50), fill=40)
    pen.point((67, 54), fill=130)
    pen.line((76, 70, 76, 71), fill=140)
    if stroke:
        pen.line((72, 67, 102, 67), fill=139)
    gloss = cut("gloss", [55, 47, 110, 94], 0.57)
    cuts = [dict(gloss)]
    resolve_roles(cuts, 45.18, page)
    assert cuts == [dict(gloss, review=None if stroke else "blank")]


@pytest.mark.parametrize("crossbar", [False, True])
def test_parallel_strokes_need_external_support_and_clear_gap(crossbar):
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    end = 119 if crossbar else 79
    for x in (51, 69):
        pen.line((x, 0, x, end), fill=0, width=4)
    if crossbar:
        pen.line((51, 60, 69, 60), fill=210)
    cuts = [cut("gloss", [40, 40, 80, 80])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


def test_dense_halves_of_a_glyph_are_not_a_double_border():
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    for x in (42, 61):
        pen.line((x, 0, x, 119), fill=20, width=2)
        pen.rectangle((x, 43, x + 15, 76), outline=20, width=4)
        pen.line((x, 59, x + 15, 59), fill=20, width=4)
    cuts = [cut("gloss", [40, 40, 80, 80])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("case", ["speck", "stroke", "offset"])
def test_double_border_requires_aligned_ink(case):
    page = Image.new("L", (240, 240), 230)
    pen = ImageDraw.Draw(page)
    pen.line((94, 0, 94, 239), fill=10, width=3)
    pen.rectangle((124, 80, 132, 159), fill=10)
    if case == "offset":
        pen.line((124, 0, 124, 79), fill=10)
        pen.line((132, 160, 132, 239), fill=10)
    else:
        pen.rectangle((124, 0, 132, 239), fill=10)
    if case == "stroke":
        pen.line((122, 113, 122, 122), fill=10)
    pen.point((83, 81), fill=220)
    cuts = [cut("gloss", [80, 80, 160, 160])]
    resolve_roles(cuts, 80, page)
    assert cuts[0]["review"] == ("blank" if case == "speck" else None)


@pytest.mark.parametrize(
    ("scan", "size", "paper", "band", "score"),
    [
        ("集韻宋刻本70 (752,1230)", (51, 43), 245, (2, 4), 0.4525),
        ("集韻天一閣223 (609,2097)", (76, 82), 215, (8, 12), 0.4816),
    ],
)
def test_jiyun_empty_cells(scan, size, paper, band, score):
    # Measured ruling positions within the box. The scan skews across three rows.
    w, h = size
    page = Image.new("L", (3 * w, 3 * h), paper)
    pen = ImageDraw.Draw(page)
    x0, x1 = band
    pen.rectangle((w + x0, h, w + x1, h + int(h * 0.68)), fill=paper - 38)
    pen.line((w + (x0 + x1) // 2, h, w + (x0 + x1) // 2, 2 * h - 1), fill=20)
    pen.rectangle((w + x0, 0, w + x1 - 2, h - 1), fill=20)
    pen.rectangle((w + x0 + 2, 2 * h, w + x1, 3 * h - 1), fill=20)
    pen.rectangle((w + 16, h, w + 18, h + 3), fill=30)
    gloss = cut("gloss", [w, h, 2 * w, 2 * h], score)
    cuts = [dict(gloss)]
    resolve_roles(cuts, h, page)
    assert cuts == [dict(gloss, review="blank")], scan


@pytest.mark.parametrize("role", ["gloss", "headword"])
@pytest.mark.parametrize("rule", [None, 30, 216])
@pytest.mark.parametrize("glyph", [None, "一", "二", "丨", "十", "丶"])
def test_high_confidence_body_ink(role, rule, glyph):
    page = Image.new("L", (120, 120), 225)
    pen = ImageDraw.Draw(page)
    pen.rectangle((85, 45, 110, 75), fill=20)
    if rule is not None:
        pen.rectangle((46, 0, 47, 119), fill=rule)
    pen.point((78, 41), fill=20)
    if glyph in ("一", "十"):
        pen.line((45, 60, 74, 60), fill=215)
    if glyph == "二":
        for y in (53, 67):
            pen.line((49, y, 70, y), fill=215)
    if glyph in ("丨", "十"):
        pen.line((60, 40, 60, 79), fill=215)
    if glyph == "丶":
        pen.rectangle((57, 55, 59, 57), fill=215)
    original = cut(role, [40, 40, 80, 80], 0.90)
    cuts = [dict(original)]
    resolve_roles(cuts, 40, page)
    assert cuts == [dict(original, review=None if glyph else "blank")]


def test_low_contrast_paper_distinguishes_faint_dot_from_noise():
    page = Image.new("L", (180, 120), 88)
    pen = ImageDraw.Draw(page)
    pen.rectangle((145, 40, 170, 80), fill=50)
    pen.point((40, 60), fill=20)
    pen.rectangle((106, 58, 108, 60), fill=83)
    cuts = [cut("gloss", [10, 30, 70, 90], 0.90), cut("headword", [80, 30, 140, 90], 0.90)]
    resolve_roles(cuts, 60, page)
    assert [c["review"] for c in cuts] == ["blank", None]


def test_existing_review_and_non_body_roles_are_untouched():
    box = [25, 25, 65, 65]
    cuts = [cut(role, box) for role in ("mark", "banxin", "heading")]
    cuts.append(cut("gloss", box, review="overlap"))
    before = [dict(c) for c in cuts]
    resolve_roles(cuts, 40, Image.new("L", (100, 100), 230))
    assert cuts == before


def test_faint_dot_beside_a_column_rule_in_a_short_column():
    cuts = [
        cut("gloss", [20, 20, 80, 80], 0.48),
        cut("gloss", [80, 20, 140, 80]),
        cut("headword", [20, 80, 140, 165]),
    ]
    page = ink(cuts[1:])
    pen = ImageDraw.Draw(page)
    pen.line((28, 0, 28, 179), fill=25)
    pen.rectangle((50, 45, 52, 47), fill=215)
    resolve_roles(cuts, 60, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("case", ["narrow dot", "rim dot", "faint line", "shade"])
def test_sparse_strokes_survive_all_blank_checks(case):
    page = Image.new("L", (180, 180), 225)
    pen = ImageDraw.Draw(page)
    pen.rectangle((145, 40, 170, 80), fill=20)
    if case == "narrow dot":
        pen.line((65, 0, 65, 179), fill=20)
        pen.rectangle((88, 88, 89, 91), fill=215)
    elif case == "rim dot":
        pen.rectangle((63, 88, 65, 90), fill=20)
    elif case == "faint line":
        pen.line((75, 90, 104, 90), fill=218)
    else:
        pen.rectangle((60, 60, 119, 119), fill=110)
    cuts = [cut("headword", [60, 60, 120, 120], 0.90)]
    resolve_roles(cuts, 60, page)
    assert cuts[0]["review"] == ("blank" if case == "shade" else None)


def test_small_piece_of_broken_ruling_is_not_an_independent_dot():
    page = Image.new("L", (180, 180), 225)
    pen = ImageDraw.Draw(page)
    pen.rectangle((67, 0, 68, 179), fill=20)
    for y in (77, 85):
        pen.rectangle((67, y, 68, y + 3), fill=225)
    cuts = [cut("gloss", [60, 60, 120, 120], 0.90)]
    resolve_roles(cuts, 60, page)
    assert cuts[0]["review"] == "blank"


@pytest.mark.parametrize("case", ["slanted dot", "thin dot", "broken line", "rim stem", "heavy ink", "tight"])
def test_sparse_or_tightly_cropped_character(case):
    page = Image.new("L", (180, 180), 225)
    pen = ImageDraw.Draw(page)
    pen.rectangle((145, 40, 170, 80), fill=20)
    box = [60, 60, 120, 120]
    if case in ("slanted dot", "thin dot"):
        pen.line((65, 0, 65, 179), fill=20)
        pen.line((88, 88, 92 if case == "slanted dot" else 88, 92), fill=215)
    elif case == "broken line":
        for x in range(74, 103, 4):
            pen.line((x, 90, x + 1, 90), fill=20)
    elif case == "rim stem":
        for start, end in [(0, 59), (70, 110), (120, 179)]:
            pen.line((64, start, 64, end), fill=20)
    elif case == "heavy ink":
        pen.rectangle((62, 62, 118, 118), outline=105, width=12)
    else:
        box = [40, 39, 51, 43]
        pen.rectangle((40, 40, 50, 43), fill=150)
    cuts = [cut("gloss", box, 0.90)]
    resolve_roles(cuts, 60, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("top", [True, False])
def test_terminal_column_rule_with_neighbor_tip(top):
    page = Image.new("L", (150, 150), 225)
    pen = ImageDraw.Draw(page)
    pen.rectangle((54, 0 if top else 50, 55, 99 if top else 149), fill=20)
    pen.rectangle((65, 45, 88, 53), fill=30)
    cuts = [cut("gloss", [50, 50, 100, 100], 0.90)]
    resolve_roles(cuts, 50, page)
    assert cuts[0]["review"] == "blank"


def test_siku_0407_detached_rule_keeps_its_proposal():
    # Source x=1836..2235 translated to x=400..799. Both ends stop inside the box.
    gloss = cut("gloss", [458, 1961, 560, 2070], 0.508)
    cuts = [dict(gloss)]
    with Image.open(Path(__file__).parent / "fixtures/dictionary-siku-0407.png") as image:
        resolve_roles(cuts, 88.7, image)
    assert cuts == [dict(gloss, review="blank")]


@pytest.mark.parametrize("glyph", [None, "一", "丨", "十", "卜", "川", "丶"])
def test_dashed_rule_needs_clear_paper_around_it(glyph):
    page = Image.new("L", (320, 280), 235)
    pen = ImageDraw.Draw(page)
    for y in range(0, 280, 40):
        pen.rectangle((158, y + 5, 160, y + 32), fill=20)
    if glyph in ("一", "十"):
        pen.line((144, 138, 175, 138), fill=225)
    if glyph in ("丨", "川"):
        pen.line((168, 126, 168, 153), fill=215)
    if glyph == "川":
        pen.line((148, 125, 146, 154), fill=20)
    if glyph == "卜":
        pen.line((160, 137, 172, 145), fill=210)
    if glyph == "丶":
        pen.rectangle((169, 134, 171, 136), fill=210)
    cuts = [cut("gloss", [140, 120, 180, 160])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] == (None if glyph else "blank")


@pytest.mark.parametrize("neighbors", ["none", "aligned stems", "thin crosses", "one side", "offset"])
def test_standalone_vertical_stroke_is_not_a_rule(neighbors):
    page = Image.new("L", (320, 280), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((158, 124, 160, 154), fill=20)
    if neighbors in ("aligned stems", "thin crosses"):
        for y in (40, 80, 160, 200):
            pen.rectangle((158, y + 5, 160, y + 32), fill=20)
            bar = 16 if neighbors == "aligned stems" else 1
            pen.rectangle((146, y + 8, 174, y + 8 + bar), fill=20)
    if neighbors in ("one side", "offset"):
        pen.rectangle((158, 0, 160, 110), fill=20)
    if neighbors == "offset":
        pen.rectangle((163, 165, 165, 275), fill=20)
    cuts = [cut("gloss", [140, 120, 180, 160])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] is None


@pytest.mark.parametrize("margin", ["clear", "text"])
def test_torn_outer_rule_requires_open_margin(margin):
    page = Image.new("L", (260, 280), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((78, 124, 80, 154), fill=20)
    pen.rectangle((78, 175, 80, 270), fill=20)
    if margin == "text":
        pen.line((20, 130, 50, 130), fill=20)
    cuts = [cut("gloss", [60, 120, 100, 160])]
    resolve_roles(cuts, 40, page)
    assert cuts[0]["review"] == ("blank" if margin == "clear" else None)


def test_broken_horizontal_frame_routed_to_blank_review():
    page = Image.new("L", (400, 320), 255)
    pen = ImageDraw.Draw(page)
    # Broken double-line bottom page frame across the width, with open blank margin below y=210
    for x in range(20, 380, 18):
        pen.rectangle((x, 182, x + 11, 185), fill=20)
    pen.rectangle((20, 198, 380, 202), fill=20)
    # Low-confidence box straddling the broken bottom frame -> routed to blank review
    frame_cut = cut("gloss", [160, 150, 220, 208], score=0.45)
    # Real '一' glyph sitting inside the column above the frame (no collinear rail at its row) -> kept active
    pen.rectangle((172, 118, 208, 124), fill=20)
    glyph_cut = cut("gloss", [160, 90, 220, 148], score=0.45)
    resolve_roles([frame_cut, glyph_cut], 60, page)
    assert frame_cut["review"] == "blank"
    assert glyph_cut["review"] is None


def test_horizontal_frame_rule_preserves_yi_er_flanked_by_neighbors():
    page = Image.new("L", (400, 320), 255)
    pen = ImageDraw.Draw(page)
    # Top frame rail at y=98..102 with open blank margin above y=95
    pen.rectangle((20, 98, 380, 102), fill=20)
    # Real '一' glyph sitting inside the top row below the frame (y=100..158)
    pen.rectangle((172, 126, 208, 130), fill=20)
    # Flanking neighbor characters on left and right columns
    for nx in (80, 120, 240, 290):
        pen.rectangle((nx, 108, nx + 24, 152), outline=20, width=3)
        pen.line((nx + 12, 108, nx + 12, 152), fill=20, width=2)
    yi_cut = cut("gloss", [160, 100, 220, 158], score=0.45)
    resolve_roles([yi_cut], 60, page)
    assert yi_cut["review"] is None
