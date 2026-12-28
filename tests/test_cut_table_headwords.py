"""Tests for how the dictionary cutter keeps its half-leaves and boxes, and for 龍龕手鏡's rules of doubt."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from glyph_atlas import longkan
from glyph_atlas.schema import Box


@pytest.fixture(scope="module")
def cut():
    spec = importlib.util.spec_from_file_location("cut_table_headwords", Path(__file__).parents[1] / "scripts" / "cut_table_headwords.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_box_keeps_every_pixel_it_touches(cut):
    assert cut.native(Box(x=100, y=60, w=101, h=80), 2) == Box(x=50, y=30, w=51, h=40)
    assert cut.native(Box(x=101, y=61, w=2, h=2), 2) == Box(x=50, y=30, w=2, h=2)


def test_the_half_leaves_kept_run_in_the_books_order(cut):
    found = [(0, 9, True), (1, 10, True), (2, 40, True), (3, 11, True), (4, 12, False), (5, 13, True)]
    assert cut.ordered(found) == {0, 1, 3, 5}, "a page far out of order is left out, and one not borne out is none"
    assert cut.ordered([]) == set()
    assert cut.ordered([(0, 9, True), (1, 9, True)]) in ({0}, {1}), "two half-leaves do not show one table page"


def test_a_headword_the_table_makes_doubtful_is_named():
    def entry(row, field, note=""):
        return longkan.Entry(row, field, "", "1", "車", "去聲", 1, note)

    pages = {1: [entry(1, "轎"), entry(2, "𨏥"), entry(3, "𨏥"), entry(5, "軌"), entry(6, "菕菕"), entry(9, "軌"),
                 entry(12, "惘", "①〔Kimi〕字頭原空，據參考本《龍龕手鏡》補「惘」。"), entry(15, "鏒", "①〔Kimi〕「令」為孤立"),
                 entry(18, "鈞", "①〔Kimi〕「决」當作「決」，據參考本該字頭引文正作「決」改。②〔Kimi〕注文疑誤，待核。")]}
    assert longkan.unsettled(pages) == {(2, 0), (3, 0), (6, 0), (6, 1), (12, 0)}, "a repeat within two rows or one field, and a filled headword"


def test_a_headword_without_its_sections_radical_is_named():
    def entry(row, field, section):
        return longkan.Entry(row, field, "", "1", section, "去聲", 1)

    rows = [(1, "呻"), (5, "唷"), (9, "聴"), (13, "彊𠼢"), (17, "咩"), (21, "哞")]
    grass = [(40, "荃"), (44, "荷"), (48, "葉"), (52, "姜")]
    pages = {1: [entry(row, field, "口") for row, field in rows] + [entry(30, "菕", "雜"), entry(34, "坳", "雜")] + [entry(row, field, "草") for row, field in grass]}
    assert longkan.unsettled(pages) == {(9, 0), (13, 0), (52, 0)}, "聴 and 彊 hold no 口; 雜 names no radical; 草 is written 艹, which 姜 lacks"


def test_a_neighbour_alone_can_be_left_to_the_run_test():
    def entry(row, field, note=""):
        return longkan.Entry(row, field, "", "1", "車", "去聲", 1, note)

    pages = {1: [entry(2, "𨏥"), entry(3, "𨏥"), entry(6, "菕菕"), entry(12, "惘", "①〔Kimi〕字頭原空，據參考本《龍龕手鏡》補「惘」。")]}
    assert longkan.unsettled(pages, neighbours=False) == {(12, 0)}, "only the filled headword stays named"


def test_a_run_of_one_character_joins_headwords_within_two_rows_of_the_last():
    def entry(row, field):
        return longkan.Entry(row, field, "", "1", "金", "入聲", 1)

    pages = {1: [entry(3, "鉀"), entry(5, "鉀"), entry(7, "鉀")], 2: [entry(10, "鉀"), entry(20, "鐵鐵"), entry(30, "鈞")]}
    kin = longkan.kin(pages)
    assert kin[(3, 0)] == {(5, 0), (7, 0)} and kin[(7, 0)] == {(3, 0), (5, 0)}, "a chain is one run"
    assert (10, 0) not in kin, "three rows after the last is another run, here of one"
    assert kin[(20, 0)] == {(20, 1)}, "one field written twice is a run"
    assert (30, 0) not in kin


def test_the_crop_that_alone_looks_like_its_character_leads_its_run():
    kin = {(1, 0): {(2, 0), (3, 0)}, (2, 0): {(1, 0), (3, 0)}, (3, 0): {(1, 0), (2, 0)}}
    alike = {(1, 0): 0.9, (2, 0): 0.7, (3, 0): 0.6}
    assert longkan.leads((1, 0), kin, alike, 0.7, 0.15)
    assert not longkan.leads((2, 0), kin, alike, 0.7, 0.15), "behind another crop of its run"
    assert not longkan.leads((1, 0), kin, {(1, 0): 0.9, (2, 0): 0.8}, 0.7, 0.15), "ahead by less than the lead"
    assert not longkan.leads((1, 0), kin, {(1, 0): 0.68, (3, 0): 0.4}, 0.7, 0.15), "too little like its character"
    assert not longkan.leads((1, 0), kin, {(1, 0): 0.95}, 0.7, 0.15), "no other crop of its run to set it against"
    assert not longkan.leads((4, 0), kin, {(4, 0): 0.95}, 0.7, 0.15), "no run"


def test_longkan_song_vol2_uses_qing_manuscript_override(cut):
    import yaml

    source = yaml.safe_load((Path(__file__).parents[1] / "data" / "sources" / "longkan-shoujing.yaml").read_text("utf-8"))
    by_id = {c["id"]: c for c in source["copies"]}

    vol1 = cut.document_of(source, by_id["song"], "1")
    vol2 = cut.document_of(source, by_id["song"], "2")
    koten2 = cut.document_of(source, by_id["koten"], "2")

    assert vol1.id == "longkan-song:1"
    assert vol1.production == "printed/woodblock"
    assert "宋刻本" in vol1.title

    assert vol2.id == "longkan-song:2"
    assert vol2.production == "handwritten"
    assert "清汲古閣鈔補本" in vol2.title
    assert "宋刻本" not in vol2.title
    assert "00354" in vol2.image_rights.attribution
    assert any(d.kind == "copying" and d.start == 1644 and d.end == 1911 for d in vol2.dating)

    # Separate 1934 reprint must stay unaffected.
    assert koten2.id == "longkan-koten:2"
    assert koten2.production == "printed/woodblock"
    assert "續古逸叢書影印" in koten2.title


def test_ordered_prefers_lowest_cost_on_duplicate_table_page(cut):
    # Two consecutive leaves matching table page 42 (duplicated scan leaf): keep the lower-cost match.
    found = [
        (0, 41, True, 0.12),
        (1, 42, True, 0.35),
        (2, 42, True, 0.08),
        (3, 43, True, 0.15),
    ]
    assert cut.ordered(found) == {0, 2, 3}


def test_expected_centre_handles_single_half_leaf_and_spreads(cut):
    # Portrait single-half-leaf scans advance by +1 per leaf.
    assert cut.expected_centre(34, "single", None) == (34, 34)
    assert cut.expected_centre(35, "single", (34, 34)) == (35, 35)
    # After a duplicated leaf (leaf 501 skipped, leaf 502 matches table page 501), next leaf expects 502.
    assert cut.expected_centre(503, "single", (502, 501)) == (503, 502)
    # Two-half-leaf spreads advance by +2 per scan page.
    assert cut.expected_centre(18, "right", None) == (36, 33)
    assert cut.expected_centre(18, "left", (36, 33)) == (37, 34)


def test_leaves_loads_local_images_in_sorted_order(cut, tmp_path, monkeypatch):
    from PIL import Image

    img_dir = tmp_path / "nlc"
    img_dir.mkdir()
    for name in ("v01-0002.jpg", "v01-0001.jpg", "notes.txt"):
        if name.endswith(".jpg"):
            Image.new("RGB", (20, 30), (255, 255, 255)).save(img_dir / name)
        else:
            (img_dir / name).write_text("ignore", encoding="utf-8")

    monkeypatch.setattr(cut.images, "path_for", lambda url: img_dir / "v01-0001.jpg")
    copy = {"id": "jin-nlc", "kind": "local-images", "url_prefix": "https://guji.nlc.cn/local/11540"}
    got = [(leaf, url, canvas, img.size) for leaf, url, canvas, img in cut.leaves(copy, None, None, images_dir=img_dir)]
    assert got == [
        (1, "https://guji.nlc.cn/local/11540/v01-0001.jpg", None, (20, 30)),
        (2, "https://guji.nlc.cn/local/11540/v01-0002.jpg", None, (20, 30)),
    ]


def test_supplement_missing_pages_aligns_by_table_page_and_entry_id(cut, tmp_path):
    import yaml

    from glyph_atlas import tables
    from glyph_atlas.schema import Classification, Line, Page, ReviewState, Script, Unit, UnitRole

    source = yaml.safe_load((Path(__file__).parents[1] / "data" / "sources" / "xinxiu-yupian.yaml").read_text("utf-8"))
    copy_nlc = next(c for c in source["copies"] if c["id"] == "jin-nlc")

    # Fallback dataset (ZHSY000526 / yupian-jin) has table pages 45 (present in NLC) and 46 (missing in NLC).
    fb_dir = tmp_path / "yupian-jin"
    fb_dir.mkdir()
    fb_pages = [
        Page(id="yupian-jin:24", document_id="yupian-jin:1", seq=23, image="https://example.test/zhsy#page=24",
             width=1600, height=1400, image_kind="flat-reproduction"),
    ]
    fb_lines = [
        Line(id="yp-jin:1035-0", page_id="yupian-jin:24", seq=0, vertical=True, box=Box(x=700, y=200, w=50, h=55),
             text_raw="神", text="神", match_method="tape", match_confidence=0.95,
             meta={"source": "xinxiu-yupian", "row": 1035, "table_page": 45, "leaf": 24, "side": "right"}),
        Line(id="yp-jin:1037-0", page_id="yupian-jin:24", seq=1, vertical=True, box=Box(x=710, y=1200, w=55, h=55),
             text_raw="祖", text="祖", match_method="tape", match_confidence=0.96,
             meta={"source": "xinxiu-yupian", "row": 1037, "table_page": 46, "leaf": 24, "side": "left"}),
    ]
    fb_units = [
        Unit(id="yp-jin:1035-0:0", document_id="yupian-jin:1", page_id="yupian-jin:24", line_id="yp-jin:1035-0", seq=0,
             box=Box(x=700, y=200, w=50, h=55), role=UnitRole.HEADWORD, text_source="神", unicode="U+795E",
             classification=Classification.IDENTIFIED, script=Script.HAN, method="detect-align",
             review=ReviewState.MACHINE, upstream={"source": "xinxiu-yupian", "entry_id": "1035", "copy": "jin"}, meta={}),
        Unit(id="yp-jin:1037-0:0", document_id="yupian-jin:1", page_id="yupian-jin:24", line_id="yp-jin:1037-0", seq=0,
             box=Box(x=710, y=1200, w=55, h=55), role=UnitRole.HEADWORD, text_source="祖", unicode="U+7956",
             classification=Classification.IDENTIFIED, script=Script.HAN, method="detect-align",
             review=ReviewState.MACHINE, upstream={"source": "xinxiu-yupian", "entry_id": "1037", "copy": "jin"}, meta={}),
    ]
    tables.write(fb_dir / "pages.parquet", fb_pages, Page)
    tables.write(fb_dir / "lines.parquet", fb_lines, Line)
    tables.write(fb_dir / "units.parquet", fb_units, Unit)

    # Primary NLC copy already matched table page 45 on NLC leaf 47 (shifted page number!), and is missing table page 46.
    entries = {
        45: [longkan.Entry(1035, "神", "", "1", "示", "", 45, "")],
        46: [longkan.Entry(1037, "祖", "", "1", "示", "", 46, "")],
    }
    documents = {"1": cut.document_of(source, copy_nlc, "1")}
    pages = {
        47: Page(id="yupian-jin-nlc:47", document_id="yupian-jin-nlc:1", seq=46, image="https://guji.nlc.cn/local/11540/v01-0047.jpg",
                 width=2840, height=4615, image_kind="flat-reproduction"),
    }
    lines = [
        Line(id="yp-jin-nlc:1035-0", page_id="yupian-jin-nlc:47", seq=0, vertical=True, box=Box(x=1800, y=1030, w=160, h=140),
             text_raw="神", text="神", match_method="tape", match_confidence=0.94,
             meta={"source": "xinxiu-yupian", "row": 1035, "table_page": 45, "leaf": 47, "side": "single"}),
    ]
    units = [
        Unit(id="yp-jin-nlc:1035-0:0", document_id="yupian-jin-nlc:1", page_id="yupian-jin-nlc:47", line_id="yp-jin-nlc:1035-0", seq=0,
             box=Box(x=1800, y=1030, w=160, h=140), role=UnitRole.HEADWORD, text_source="神", unicode="U+795E",
             classification=Classification.IDENTIFIED, script=Script.HAN, method="detect-align",
             review=ReviewState.MACHINE, upstream={"source": "xinxiu-yupian", "entry_id": "1035", "copy": "jin-nlc"}, meta={}),
    ]

    supp_pages, supp_units, supp_rows = cut.supplement_missing_pages(
        source, copy_nlc, entries, documents, pages, lines, units, matched_table_pages={45}, fallback_dir=fb_dir,
    )
    assert supp_pages == 1
    assert supp_units == 1
    assert supp_rows == [{"table_page": 46, "supplied_from": "yupian-jin", "fallback_page_id": "yupian-jin:24", "kept": 1}]
    assert "supp-46" in pages
    assert pages["supp-46"].image == "https://example.test/zhsy#page=24"
    assert pages["supp-46"].meta["supplied_from"] == "yupian-jin"
    assert [u.text_source for u in units] == ["神", "祖"]
    assert units[-1].id == "yp-jin-nlc:1037-0:0"
    assert units[-1].meta["supplied_from"] == "yupian-jin"


def test_xinxiu_yupian_jin_nlc_pitch_covers_measured_grid():
    import yaml

    source = yaml.safe_load((Path(__file__).parents[1] / "data" / "sources" / "xinxiu-yupian.yaml").read_text("utf-8"))
    nlc = next(c for c in source["copies"] if c["id"] == "jin-nlc")
    lo, hi = nlc["pitch"]
    assert lo <= 86 and hi >= 88, "NLC 11540 half-column pitch measures 86-88 px across all 12 fascicles"


def test_longkan_cnts_is_the_complete_song_facsimile():
    import yaml

    source = yaml.safe_load((Path(__file__).parents[1] / "data" / "sources" / "longkan-shoujing.yaml").read_text("utf-8"))
    by_id = {c["id"]: c for c in source["copies"]}
    # File 3 holds volumes 3 and 4, so no volume is left out of the table; only the Koryŏ copy lacks volume 2.
    assert "volumes" not in by_id["cnts"]
    assert by_id["cnts"]["edition"] == by_id["koten"]["edition"] == "续古逸"
    assert by_id["goryeo"]["volumes"] == ["1", "3", "4"]


def test_the_longkan_table_is_read_with_its_corrected_headwords(tmp_path):
    from glyph_atlas import longkan

    table, head = tmp_path / "t.csv", "字头,注文,部首,卷序,四声,校勘记,续古逸\n"
    rows = [f"{'趡' if row in (14641, 14642) else ''},,走,卷二,上聲,,259" for row in range(1, 14643)]
    table.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
    read = {entry.row: entry.field for entry in longkan.read(table, "续古逸")[259]}
    assert (read[14641], read[14642]) == ("趡", "趭")
    # A table that no longer gives the wrong headword keeps its own.
    table.write_text(head + "\n".join([*rows[:-1], "趨,,走,卷二,上聲,,259"]) + "\n", encoding="utf-8")
    assert {entry.row: entry.field for entry in longkan.read(table, "续古逸")[259]}[14642] == "趨"
