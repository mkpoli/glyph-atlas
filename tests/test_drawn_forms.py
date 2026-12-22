"""Drawn forms: the table, the names it gives, and the files built from it."""

from __future__ import annotations

import importlib.util
import io
import re
from pathlib import Path

import pytest

from glyph_atlas import drawn_forms, form_clusters, forms, refs, representation

ROOT = Path(__file__).resolve().parents[1]
RU, FANG, HOOK = "\U000f0000", "\U000f0001", "\U000f0002"
TOKI_TRAD, TOKI_SIMP = "\U000f0003", "\U000f0004"
HOU_FORMS = ("\U000f0005", "\U000f0006", "\U000f0007", "\U000f0008")


def _build():
    spec = importlib.util.spec_from_file_location("build_drawn_forms", ROOT / "scripts" / "build_drawn_forms.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


def test_the_table_names_each_form_its_grapheme_and_its_drawing():
    table = drawn_forms.table()
    assert (table.namespace, table.version) == ("glyph-atlas", "1")
    assert [form.code_point for form in drawn_forms.written_for("事")] == ["U+F0000", "U+F0001", "U+F0002"]
    assert [form.code_point for form in drawn_forms.written_for("時")] == ["U+F0003", "U+F0004"]
    assert [form.code_point for form in drawn_forms.written_for("候")] == ["U+F0005", "U+F0006", "U+F0007", "U+F0008"]
    assert [form.code_point for form in drawn_forms.written_for("御")] == ["U+F0009", "U+F000A", "U+F000B", "U+F000C", "U+F000D"]
    assert [form.code_point for form in drawn_forms.written_for("申")] == ["U+F000E", "U+F000F"]
    assert [form.code_point for form in drawn_forms.written_for("被")] == ["U+F0010", "U+F0011", "U+F0012"]
    assert [form.code_point for form in drawn_forms.written_for("様")] == ["U+F0013", "U+F0014"]
    assert [form.code_point for form in drawn_forms.written_for("儀")] == ["U+F0015", "U+F0016", "U+F0017"]
    assert [form.code_point for form in drawn_forms.written_for("目")] == ["U+F0018"]
    assert drawn_forms.written_for("也") == []
    assert drawn_forms.drawn(RU).written_for == "事" and drawn_forms.drawn(TOKI_TRAD).written_for == "時" and drawn_forms.drawn("\U000f0100") is None
    for form in table.forms.values():
        assert drawn_forms.AREA[0] <= ord(form.char) <= drawn_forms.AREA[1]
        # One filled path in the em the fonts are built on, in each style.
        for style in drawn_forms.STYLES:
            assert re.fullmatch(r'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">\n  <path d="[MCZ0-9, -]+"/>\n</svg>\n',
                                form.drawing(style).read_text(encoding="utf-8"))


def test_a_drawn_form_is_a_private_use_representation_in_the_tables_namespace():
    # apps/cloudflare/src/representation.test.ts holds the same values.
    typed = representation.typed(RU)
    assert typed == representation.Representation("pua", RU, "glyph-atlas", "1")
    assert (typed.id, representation.anchored_form(typed)) == ("rp:2f0d058ce9a2c8ddbfd1a3d61533d290", "fm:9b7ed9e8487cec8865fe33b08841f13b")
    with pytest.raises(ValueError, match="names nothing without the namespace"):
        representation.typed("\U000f0100")


def test_a_drawn_form_is_a_character_of_the_family_it_writes():
    info = refs.grapheme_info("U+4E8B")
    assert [member["code_point"] for member in info["members"]][-4:] == ["U+F0000", "U+F0001", "U+F0002", "U+3D8B7"]
    row = refs.character("U+F0000")
    assert (row.char, row.grapheme, str(row.script), row.name) == (RU, "U+4E8B", "han", None)
    assert refs.grapheme_info("U+F0000")["code_point"] == "U+4E8B"
    toki_members = [member["code_point"] for member in refs.grapheme_info("U+6642")["members"]]
    assert "U+F0003" in toki_members and "U+F0004" in toki_members
    assert refs.grapheme_info("U+F0003")["code_point"] == "U+6642" and refs.grapheme_info("U+F0004")["code_point"] == "U+6642"
    hou_members = [member["code_point"] for member in refs.grapheme_info("U+5019")["members"]]
    for cp in ("U+F0005", "U+F0006", "U+F0007", "U+F0008"):
        assert cp in hou_members and refs.grapheme_info(cp)["code_point"] == "U+5019"
    go_members = [member["code_point"] for member in refs.grapheme_info("U+5FA1")["members"]]
    for cp in ("U+F0009", "U+F000A", "U+F000B", "U+F000C", "U+F000D"):
        assert cp in go_members and refs.grapheme_info(cp)["code_point"] == "U+5FA1"
    for head, members in (("U+7533", ("U+F000E", "U+F000F")), ("U+88AB", ("U+F0010", "U+F0011", "U+F0012")),
                          ("U+69D8", ("U+F0013", "U+F0014")), ("U+5100", ("U+F0015", "U+F0016", "U+F0017")),
                          ("U+76EE", ("U+F0018",))):
        family_members = [member["code_point"] for member in refs.grapheme_info(head)["members"]]
        for cp in members:
            assert cp in family_members and refs.grapheme_info(cp)["code_point"] == head
    # No other family holds one.
    assert all(ord(member["char"]) < 0xF0000 for member in refs.grapheme_info("U+4E5F")["members"])


def test_a_drawn_form_is_filed_as_the_grapheme_it_writes_is():
    spec = importlib.util.spec_from_file_location("cloudflare_schema", ROOT / "scripts" / "cloudflare_schema.py")
    schema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schema)
    assert [schema.category_of(label) for label in (RU, "事", "\U000f0100")] == ["kanji", "kanji", "other"]
    # A kanji with other characters keeps its family in a clustering, its drawn forms among them.
    family = form_clusters.family_of("U+4E8B")
    assert [member["code_point"] for member in family["members"]][-3:] == ["U+F0000", "U+F0001", "U+F0002"] and family["relation"] != "kanji-variants"
    family = form_clusters.family_of("U+69D8")
    assert [member["code_point"] for member in family["members"]][-2:] == ["U+F0013", "U+F0014"] and family["relation"] != "kanji-variants"
    family = form_clusters.family_of("U+5100")
    assert [member["code_point"] for member in family["members"]][-3:] == ["U+F0015", "U+F0016", "U+F0017"] and family["relation"] != "kanji-variants"
    family = form_clusters.family_of("U+76EE")
    assert [member["code_point"] for member in family["members"]][-1:] == ["U+F0018"] and family["relation"] != "kanji-variants"


def test_a_clustering_made_before_the_table_still_offers_the_familys_drawn_forms(monkeypatch):
    monkeypatch.setattr(forms, "family_members", lambda family: {"U+4E8B": ["事", "亊"], "U+5100": ["儀"]}.get(family, ["也"]))
    assert forms.drawn_members("U+4E8B") == [RU, FANG, HOOK]
    assert forms.drawn_members("U+5100") == ["\U000f0015", "\U000f0016", "\U000f0017"]
    assert forms.drawn_members("U+4E5F") == []
    # One made after it publishes them itself.
    monkeypatch.setattr(forms, "family_members", lambda family: ["事", "亊", RU, FANG, HOOK])
    assert forms.drawn_members("U+4E8B") == []


def _outlines(data: bytes) -> dict[int, list]:
    """Each mapped code point's outline, as the pen calls that draw it."""
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.ttLib import TTFont

    font = TTFont(io.BytesIO(data))
    glyphs, drawn = font.getGlyphSet(), {}
    for code, name in font.getBestCmap().items():
        pen = RecordingPen()
        glyphs[name].draw(pen)
        drawn[code] = pen.value
    return drawn


def test_the_fonts_the_stylesheet_and_the_workers_table_are_those_of_the_table():
    build = _build()
    assert build.MODULE.read_text(encoding="utf-8") == build.module()
    names = {}
    for style in drawn_forms.STYLES:
        fonts = sorted(build.OUT.glob(f"drawn-{style}-*.woff2"))
        assert len(fonts) == 1
        names[style] = fonts[0].name
        # The font maps each form's code point and nothing else, to the drawing as it stands. The
        # outlines are compared, since the compressed bytes depend on the libraries that wrote them.
        stored = _outlines(fonts[0].read_bytes())
        assert sorted(stored) == sorted(ord(char) for char in drawn_forms.table().forms)
        assert stored == _outlines(build.font(style))
        assert all(len(outline) > 20 for outline in stored.values())
    assert len(list(build.OUT.glob("*.woff2"))) == len(drawn_forms.STYLES)
    assert build.CSS.read_text(encoding="utf-8") == build.css(names)
    # The two cuts differ.
    assert _outlines(build.font("sans")) != _outlines(build.font("serif"))


def test_the_stylesheet_covers_every_table_code_point_range():
    build = _build()
    assert build.ranges([ord(char) for char in drawn_forms.table().forms]) == "U+F0000-F0018"
    assert build.ranges([0xF0000, 0xF0001, 0xF0003]) == "U+F0000-F0001, U+F0003"
    assert build.CSS.read_text(encoding="utf-8").count("unicode-range: U+F0000-F0018;") == 2


def test_every_form_has_its_own_outline_inside_the_font_box():
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.pens.recordingPen import replayRecording

    build = _build()
    outlines = {style: _outlines(build.font(style)) for style in drawn_forms.STYLES}
    for code, outline in outlines["sans"].items():
        assert outline != outlines["serif"][code]
        for style in drawn_forms.STYLES:
            bounds = BoundsPen(None)
            replayRecording(outlines[style][code], bounds)
            assert bounds.bounds is not None
            x0, y0, x1, y1 = bounds.bounds
            assert 0 <= x0 <= x1 <= 1000 and -120 <= y0 <= y1 <= 880


@pytest.mark.parametrize("style", drawn_forms.STYLES)
def test_looped_shi_matches_its_neighbors_stroke_width(style):
    from fontTools.pens.areaPen import AreaPen
    from fontTools.pens.perimeterPen import PerimeterPen
    from fontTools.pens.recordingPen import replayRecording

    outlines = _outlines(_build().font(style))

    def stroke_width(char):
        area, perimeter = AreaPen(), PerimeterPen()
        replayRecording(outlines[ord(char)], area)
        replayRecording(outlines[ord(char)], perimeter)
        return 2 * abs(area.value) / perimeter.value

    target = (stroke_width(FANG) + stroke_width(HOOK)) / 2
    # Allow a font unit for rounding when sampling and compiling the contours.
    assert stroke_width(RU) == pytest.approx(target, abs=1)
