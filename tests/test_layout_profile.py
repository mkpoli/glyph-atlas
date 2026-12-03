import pytest

from glyph_atlas.layout_profile import consensus_page_boxes, cutter_profile, prefix_of, profile_for


def test_profile_for_routes_sources() -> None:
    assert prefix_of("jiyun-song:1") == "jiyun-song"
    assert profile_for("ecang-heishuicheng:inv-207") == "plates"
    assert profile_for("jiyun-song:1") == "framed"
    assert profile_for("longkan-koten:1") == "framed"
    assert profile_for("guangyun-jusong:2") == "framed"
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
