import gzip
import json
import re
from pathlib import Path

from glyph_atlas import custom_parts, han_components, representation, ucv_forms


def texts(char: str) -> dict[str, str]:
    return {form["text"]: form["ucv"] for form in ucv_forms.ucv_forms(char)}


def test_a_unified_shape_is_written_at_any_depth():
    # 儻 is ⿰亻黨 and 黨 is ⿱𫩠黑: UCV 184 writes 黑 as 黒 two components down.
    assert texts("儻")["⿰亻⿱𫩠黒"] == "184"
    assert texts("嫼") == {"⿰女黒": "184"}
    assert {"text": "⿰黒攵", "ucv": "184", "was": "黑", "became": "黒"} in ucv_forms.ucv_forms("𪐫")


def test_a_component_keeps_the_regional_shape_its_own_description_gives():
    # 墨 is ⿱黑土 and in J ⿱黒土, so 嚜 is offered 墨 with 黒, spelt out.
    assert texts("嚜")["⿰口⿱黒土"] == "184"
    assert texts("墨") == {}


def test_two_shapes_differing_in_one_part_give_that_part_in_its_frame():
    assert ("184", "{68}", "里") in {row[:3] for row in ucv_forms.part_rows()}
    # 𭴬 is ⿱里火: 火 is 灬 written in full, so the top of 黑 stands for 里.
    assert ucv_forms.ucv_forms("𭴬") == ({"text": "⿱&X-00067;火", "ucv": "184", "was": "里", "became": "&X-00067;"},)
    assert texts("㸃")["⿱⿰里占灬"] == "184"


def test_a_shape_beside_the_frame_is_left_alone():
    # 里 in 理 stands in no ⿱⬚灬 frame.
    assert texts("理") == {}
    assert texts("野") == {}


def test_a_level_2_entry_holds_only_in_the_characters_it_lists():
    # UCV 186 unifies 東 and 柬 in 練 (and 欄, 煉, whose J shapes already write 東); 棟 and 楝 are
    # encoded apart.
    assert texts("練").get("⿰糹東") == "186"
    assert "186" not in texts("棟").values()
    assert "186" not in texts("凍").values()


def test_a_form_already_among_the_shapes_or_another_characters_is_left_out():
    # 練 is ⿰糸東 in J; 欄 with 東 is ⿰木䦨, which is 𣟬 and 欄's own J shape.
    assert "⿰糸東" not in texts("練")
    assert "186" not in texts("欄").values()
    assert all(form["text"] != "⿰木東" for form in ucv_forms.ucv_forms("楝"))


def test_an_entry_stays_out_of_a_component_that_is_one_of_its_shapes():
    # UCV 239 unifies 大 and 犬 in 臭; 犬 is ⿺大丶, and its 大 is no 犬.
    assert texts("臭") == {}


def test_an_entry_stays_out_of_a_character_it_lists_as_encoded_apart():
    # UCV 149 lists 召 and 𠮥 (⿱⺈口) apart, and UCV 98 歃 and 㰱.
    assert "149" not in texts("召").values()
    assert "98" not in texts("歃").values() and "98" not in texts("㰱").values()


def test_a_form_is_offered_once_however_its_parts_are_grouped_or_spelt():
    # 契 is ⿱⿰⿻三丨刀大 in H and T; ⿻彡丨 is 丯, and 害's ⿱⿱宀丯口 is ⿳宀丯口.
    assert texts("契")["⿱⿰丯刀大"] == "5"
    assert "⿱⿰⿻彡丨刀大" not in texts("契")
    assert texts("害")["⿳宀丯口"] == "5"
    assert texts("害")["⿳宀主口"] == "201"
    # Whole-character UCV 4a forms keep 害 whole; UCV 4 part-only forms (missing 口) are excluded.
    assert texts("害")["&GW-twedu-a01025-011;"] == "4a"
    assert "⿱宀丯" not in texts("害")


def test_ids_input_glyphwiki_forms_are_served():
    # Whole-character unencoded UCV variants (UCV 441 for 鬼) are served as standalone references.
    assert texts("鬼")["&GW-twedu-a04683-023;"] == "441"
    assert texts("鬼")["&GW-koseki-517760;"] == "441"
    assert texts("鬼")["⿱甶儿"] == "441"
    # Component-level GlyphWiki references (UCV 46 for 糸/糹 in 練) compose inside descriptions.
    assert texts("練")["⿰&GW-u7cf8-g;柬"] == "46"
    # Standalone encoded characters are never emitted as UCV forms (且 ≠ 旦, 丸 ≠ 九).
    assert texts("且") == {}
    assert "九" not in texts("丸")


def test_every_ids_input_form_names_a_drawn_part_and_unifiable_entry():
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "data/vocab/han-component-ucv-forms.json").read_text(encoding="utf-8"))
    with gzip.open(root / "apps/review/src/lib/hostOutlines.json.gz", "rt", encoding="utf-8") as source:
        outlines = json.load(source)
    rows = {row[0]: row for row in han_components.read_rows("han-component-ucv.tsv")}
    assert data["source"]["project"] == "ids-input"
    assert data["source"]["commit"] == "a0eab3e814a8018ddfb41d1df767b4cea673ea4a"
    for entry, forms in data["entries"].items():
        assert len(forms) == len(set(forms)), entry
        assert rows[entry][1] == "unifiable", (entry, rows[entry][1])
        for text in forms:
            for reference in re.findall(r"&GW-[^;]+;", text):
                assert reference in outlines["records"], (entry, text, reference)
            assert custom_parts.unknown(text) == [], (entry, text, custom_parts.unknown(text))
            representation.typed(text)


def test_a_ucv_glyph_reference_is_a_form():
    # The ids-input forms can be one named shape, not only a description with operators.
    assert representation.typed("&GW-twedu-a04683-023;").scheme == "ids"
    assert representation.typed("⿰&GW-u7cf8-g;柬").scheme == "ids"
