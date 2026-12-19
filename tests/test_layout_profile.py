import pytest

from glyph_atlas.layout_profile import consensus_page_boxes, cutter_profile, prefix_of, profile_for


def test_profile_for_routes_sources() -> None:
    assert prefix_of("jiyun-song:1") == "jiyun-song"
    assert profile_for("ecang-heishuicheng:inv-207") == "plates"
    assert profile_for("jiyun-song:1") == "framed"
    assert profile_for("longkan-koten:1") == "framed"
    assert profile_for("guangyun-jusong:2") == "framed"
    assert profile_for("ganlu-zishu-ndl:1") == "framed"
    assert profile_for("hl:abc:1") == "auto"
    assert profile_for("ws:def:2") == "auto"
    assert cutter_profile("framed") == "auto"
    assert cutter_profile("plates") == "plates"
    assert cutter_profile("full-frame") == "full-frame"


def test_consensus_page_boxes_snaps_inward_outlier() -> None:
    gc_schema = pytest.importorskip("glyph_cutter.schema")
    Box, PageLayout = gc_schema.Box, gc_schema.PageLayout

    # Five normal pages with consistent 5% margins + one asymmetric spread outlier clipped at x=500.
    normal = Box(50.0, 50.0, 900.0, 600.0)
    outlier = Box(500.0, 50.0, 450.0, 600.0)
    layouts = {
        f"book:{i}": PageLayout(page_size=(1000, 700), page_box=normal, inner_areas=(normal,))
        for i in range(5)
    }
    layouts["book:5"] = PageLayout(page_size=(1000, 700), page_box=outlier, inner_areas=(outlier,))

    snapped = consensus_page_boxes(layouts)
    assert snapped["book:0"].page_box == normal
    assert snapped["book:5"].page_box.x == pytest.approx(50.0)
    assert snapped["book:5"].page_box.x2 == pytest.approx(950.0)


def test_stream_headwords_gutter_split_and_layout_filter() -> None:
    import sys
    from pathlib import Path

    from PIL import Image

    gc_schema = pytest.importorskip("glyph_cutter.schema")
    scripts_dir = str(Path(__file__).resolve().parents[1] / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import cut_radical_headwords as crh
    import cut_stream_headwords as csh
    import cut_table_headwords as cth

    from glyph_atlas.layout_profile import filter_boxes_by_layout, gutter_split_x
    from glyph_atlas.schema import Box as AtlasBox

    # Off-center gutter at x=420 on a 1000x700 spread: a box at x=440..480 belongs on the right half.
    img = Image.new("RGB", (1000, 700), (240, 235, 220))
    boxes = [AtlasBox(x=200, y=200, w=40, h=40), AtlasBox(x=440, y=200, w=40, h=40), AtlasBox(x=700, y=200, w=40, h=40)]
    for mod in (crh, csh, cth):
        by_side = dict(mod.halves(img, boxes, gutter_x=420.0))
        assert len(by_side["right"]) == 2
        assert len(by_side["left"]) == 1

    # Layout filter drops boxes outside kyokaku inner area when >= min_keep remain.
    inner = gc_schema.Box(100.0, 100.0, 800.0, 500.0)
    gutter = gc_schema.Box(415.0, 0.0, 10.0, 700.0)
    pl = gc_schema.PageLayout(
        page_size=(1000, 700), page_box=inner, inner_areas=(inner,), gutter_box=gutter, is_spread=True, has_border=True
    )
    assert gutter_split_x(pl, 1000, enlarge=1) == pytest.approx(420.0)
    many_inside = [AtlasBox(x=200 + 30 * i, y=200, w=24, h=24) for i in range(12)]
    outside = AtlasBox(x=10, y=10, w=24, h=24)
    in_gutter = AtlasBox(x=415, y=300, w=10, h=90)
    kept = filter_boxes_by_layout([*many_inside, outside, in_gutter], pl, enlarge=1)
    assert len(kept) == 12
    assert outside not in kept
    assert in_gutter not in kept

    # Even without borders, gutter boxes are dropped by both filter_on_page and filter_boxes_by_layout.
    from glyph_atlas.layout_profile import filter_on_page

    pl_unframed = gc_schema.PageLayout(
        page_size=(1000, 700), page_box=inner, inner_areas=(), gutter_box=gutter, is_spread=True, has_border=False
    )
    assert in_gutter not in filter_on_page([*many_inside, in_gutter], pl_unframed)
    assert in_gutter not in filter_boxes_by_layout([*many_inside, in_gutter], pl_unframed)


def test_filter_on_page_and_character_proposals() -> None:
    from PIL import Image, ImageDraw

    gc_schema = pytest.importorskip("glyph_cutter.schema")
    from glyph_atlas import character_proposals
    from glyph_atlas.layout_profile import filter_on_page
    from glyph_atlas.schema import Box as AtlasBox

    # Page leaf occupies x=120..880, y=80..620 on a dark scanner bed.
    img = Image.new("RGB", (1000, 700), (18, 18, 18))
    ImageDraw.Draw(img).rectangle([120, 80, 880, 620], fill=(238, 232, 218))

    on_page = AtlasBox(x=300, y=200, w=40, h=40)
    off_page = AtlasBox(x=10, y=10, w=40, h=40)
    pl = gc_schema.PageLayout(
        page_size=(1000, 700),
        page_box=gc_schema.Box(120.0, 80.0, 760.0, 540.0),
        inner_areas=(gc_schema.Box(120.0, 80.0, 760.0, 540.0),),
    )
    assert filter_on_page([on_page, off_page], pl) == [on_page]

    class _FakeDetector:
        def boxes(self, _im):
            return [(on_page, 0.95), (off_page, 0.90)]

    props = character_proposals.propose(img, _FakeDetector(), layout=True)
    assert len(props) == 1
    assert (props[0].x, props[0].y) == (300, 200)

    from glyph_atlas.align import Detection as AlignDetection
    from glyph_atlas.layout_profile import filter_page_detections

    dets = [AlignDetection(box=on_page, score=0.95), AlignDetection(box=off_page, score=0.90)]
    kept_dets = filter_page_detections(img, dets, "eap140:1-1:1")
    assert len(kept_dets) == 1
    assert kept_dets[0].box == on_page


def test_find_paper_sheet_box_excludes_rulers_call_strips_and_color_charts() -> None:
    from PIL import Image, ImageDraw

    from glyph_atlas.layout_profile import find_paper_sheet_box

    # 1. NDL-style neutral-gray photography table with warm paper sheet + bottom white ruler & label strip
    ndl = Image.new("RGB", (1000, 800), (150, 150, 150))
    dr = ImageDraw.Draw(ndl)
    # Black letterbox sidebars on left/right
    dr.rectangle([0, 0, 70, 800], fill=(5, 5, 5))
    dr.rectangle([930, 0, 1000, 800], fill=(5, 5, 5))
    # Warm yellowed book paper sheet at x=140..860, y=90..620
    dr.rectangle([140, 90, 860, 620], fill=(224, 212, 185))
    # Detached white ruler + call-number strip below on gray table (y=680..770)
    dr.rectangle([100, 680, 900, 730], fill=(235, 236, 238))
    dr.rectangle([180, 740, 600, 780], fill=(240, 240, 240))
    box = find_paper_sheet_box(ndl)
    assert box is not None
    x1, y1, x2, y2 = box
    assert 120 <= x1 <= 165
    assert 70 <= y1 <= 115
    assert 835 <= x2 <= 880
    assert 595 <= y2 <= 645  # ruler (y>=680) and call strip (y>=740) excluded

    # 2. Dark cutting mat with dark-blue book cover + white bottom ruler + top color bar
    mat = Image.new("RGB", (1000, 700), (22, 22, 24))
    dr2 = ImageDraw.Draw(mat)
    # Dark-blue book cover at x=350..650, y=100..560
    dr2.rectangle([350, 100, 650, 560], fill=(68, 86, 108))
    # White ruler along bottom edge
    dr2.rectangle([20, 635, 980, 690], fill=(235, 235, 235))
    # Color bar along top edge
    dr2.rectangle([280, 10, 720, 45], fill=(210, 180, 60))
    box2 = find_paper_sheet_box(mat)
    assert box2 is not None
    assert 330 <= box2[0] <= 370
    assert 80 <= box2[1] <= 120
    assert 630 <= box2[2] <= 670
    assert 540 <= box2[3] <= 580

    # 3. Full-frame white paper scan (no table surround) -> returns None
    full_white = Image.new("RGB", (1000, 700), (242, 240, 235))
    assert find_paper_sheet_box(full_white) is None

    # 4. Grayscale scan on neutral gray border -> returns None (never clips grayscale paper)
    gray_scan = Image.new("RGB", (1000, 700), (150, 150, 150))
    ImageDraw.Draw(gray_scan).rectangle([120, 80, 880, 620], fill=(175, 175, 175))
    assert find_paper_sheet_box(gray_scan) is None
