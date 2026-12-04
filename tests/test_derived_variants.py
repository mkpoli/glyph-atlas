"""The `derived-ids` tier: forms up to two component substitutions make of a character."""

import json

from glyph_atlas import refs, structures


def test_a_form_no_character_has_is_derived_as_its_sequence_with_its_evidence():
    # 寰 is ⿱宀睘, and 宀↔宂 is attested (㝓 and 䆟, …): ⿱宂睘 is a form no character has.
    derived = {row["char"]: row for row in refs.derived_variants("寰")}
    row = derived["⿱宂睘"]
    assert (row["encoded"], row["code_point"]) == (False, None)
    sub, = row["routes"][0]
    assert (sub["was"], sub["became"]) == ("宀", "宂")
    assert ("㝓", "䆟") in {(p["a"], p["b"]) for p in sub["pairs"]}
    assert row["sources"]


def test_derived_sequences_and_structures_normalise_babelstone_parts_to_identifiers():
    # BabelStone `{n}` in structure labels, IDS sequences, substitutes, and derived forms is spelt with
    # `&X-NNNNN;`, while ordinary encoded subtrees (such as `⿱龴疋` in `疑`) stay as encoded characters.
    assert refs.ids_of("島")["sequences"] == ["⿹&X-00047;山"]
    assert refs.ids_of("島")["structure"]["label"] == "⿹&X-00047;山"
    assert "&X-00047;" in {row["char"] for row in refs.substitutes("鳥")}
    assert all("{" not in row["char"] for row in refs.substitutes("鳥"))
    assert "&X-00053;" in {row["char"] for row in refs.substitutes("&X-00047;")}
    groups = refs.structure_groups("島岛")["items"]
    assert [group["label"] for group in groups] == ["⿹&X-00047;山", "⿹&X-00053;山"]
    rows = refs.derived_variants("疑", limit=None)
    unencoded = [row for row in rows if not row["encoded"]]
    assert all("{" not in row["char"] and "{" not in row["ids"] for row in unencoded)


def test_a_pair_a_source_states_is_left_to_the_attested_tiers():
    assert "𮟃" not in {row["char"] for row in refs.derived_variants("還", limit=None)}


def test_two_unified_ideographs_are_never_derived_from_each_other():
    # 也↔它 is attested (蛇 and 虵, …), but 馳 and 駝 are two characters.
    assert "駝" not in {row["char"] for row in refs.derived_variants("馳", limit=None)}
    rows = refs.derived_variants("還", limit=None)
    assert "遝" not in {row["char"] for row in rows}


def test_a_card_lists_at_most_the_shown_rows_and_sequences():
    rows = refs.derived_variants("還")
    assert len(rows) <= refs.DERIVED_SHOWN
    assert sum(not row["encoded"] for row in rows) <= refs.DERIVED_IDS_SHOWN



def test_the_exported_row_is_the_characters_own_list_in_order():
    # A derivation is not symmetric: 𪞱 derives 壳, and 壳 does not derive 𪞱.
    for char in ("壳", "㟄", "妳", "寰"):
        listed = refs.derived_variants(char)
        key, forms = refs.derived_row(char)
        assert key == char
        assert json.loads(forms) == [[e["char"], [[[s["was"], s["became"]] for s in route] for route in e["routes"]]]
                                     for e in listed]


def test_the_owners_form_of_yi_is_derived_by_two_substitutions():
    # 疑 is ⿰𠤕⿱龴疋 and 𠤕 is ⿱匕矢: 矢→失 inside 𠤕 and 龴→コ beside it.
    forms = {form.form: form for form in refs.derived_forms("疑", limit=None)}
    form = forms["⿰⿱匕失⿱コ疋"]
    assert (form.ids, form.encoded, form.substitutions) == ("⿰⿱匕失⿱コ疋", False, (("矢", "失"), ("龴", "コ")))
    row = next(row for row in refs.derived_variants("疑", limit=None) if row["char"] == "⿰⿱匕失⿱コ疋")
    assert "mkpoli-2026-10-04" in row["sources"] and "tier" not in row


def test_a_stated_substitution_is_a_row_like_any_other_with_its_statement_as_a_pair():
    row = refs.component_variants()[("失", "矢")]
    assert {"a": "失", "b": "矢", "sources": ["mkpoli-2026-10-04"]} in row["pairs"]
    assert ("迭", "𨒔") in {(p["a"], p["b"]) for p in row["pairs"]}
    assert refs.component_variants()[("コ", "龴")]["pairs"] == [{"a": "コ", "b": "龴", "sources": ["mkpoli-2026-10-04"]}]
    assert refs.component_variant_sources()["mkpoli-2026-10-04"].startswith("mkpoli (Glyph Atlas maintainer), instruction of 2026-10-04")


def test_a_whole_character_swap_is_no_sequence_of_its_own():
    # 䍃 is itself a component the table swaps; its rows spelled out are not forms of it.
    assert not [row for row in refs.derived_variants("䍃", limit=None) if not row["encoded"]
                and any(sub["was"] == "䍃" for route in row["routes"] for sub in route)]


def test_the_ids_editor_starts_from_the_characters_description_with_each_components_substitutes():
    found = refs.ids_of("疑")
    assert found["sequences"] == ["⿰𠤕⿱龴疋"]
    assert {"char": "コ", "count": 1} in found["substitutes"]["龴"]
    assert refs.ids_of("𠤕")["sequences"] == ["⿱匕矢"]
    assert found["structure"] == {"id": structures.for_character("疑").id, "label": "⿰𠤕⿱龴疋"}
    assert refs.ids_of("あ")["structure"] is None
    assert "失" in {row["char"] for row in refs.substitutes("矢")}


def test_a_part_names_no_description_of_its_own():
    """辶 is only ever a part (込 is ⿺辶入), and the editor cannot split it into anything."""
    assert refs.ids_sequences("辶") == []


def test_a_regional_shape_is_a_spelling_of_its_characters_structure():
    """臭's J shape ⿱自大 stands under 臭's ⿱自犬, and names 𦤀, which encodes it again."""
    found = refs.ids_of("臭")
    assert found["shapes"] == [{"text": "⿱自犬", "regions": "GHTKPV"}, {"text": "⿱自大", "regions": "J", "chars": ["𦤀"]}]
    assert found["structure"]["label"] == "⿱自犬"


def test_a_characters_regional_shapes_are_its_descriptions_that_name_different_regions():
    assert refs.ids_of("所")["shapes"] == [{"text": "⿰戶斤", "regions": "GHTKPV"}, {"text": "⿰戸斤", "regions": "J"}]
    assert refs.regional_shapes("主") == [], "⿱亠土 (X) analyses the shape every region writes as ⿱丶王"
    assert refs.regional_shapes("亼") == [], "⿱人一 (Z) is a plausible form, no source's glyph"
    assert refs.regional_shapes("𠁍") == [], "⿱不⿻兰大 (UCS2003) is an old code-chart glyph"
    assert refs.regional_shapes("关") == [{"text": "⿱丷天", "regions": "GJ"}, {"text": "⿱八天", "regions": "TP"}], \
        "a bracketed letter is a virtual form, no source"
    assert refs.regional_shapes("疑") == []


def test_a_shape_spelt_for_one_region_as_the_others_already_draw_it_is_no_shape_of_its_own():
    # K's own 勺 is ⿹勹一, so K's 酌 spells out the ⿹勹丶 every other region's 勺 is.
    assert refs.regional_shapes("酌") == []
    assert refs.regional_shapes("約") == [{"text": "⿰糹勺", "regions": "GHTV"}, {"text": "⿰糸⿹勹丶", "regions": "JKP"}], "K's 勺 is ⿹勹一, so ⿰糸勺 does not hold in K"
    assert refs.regional_shapes("挽") == [], "J's own 免 is another shape; its 挽 has the others' 免"
    assert {"text": "⿰糸者", "regions": "KP"} in refs.regional_shapes("緖"), "⿰糸者 is 緒 in J, and no spelling holds in J and K"


def test_a_shape_whose_part_differs_between_its_own_regions_is_kept():
    # K draws 勺 as ⿹勹一 and G as ⿹勹丶, so ⿰火勺 is compared with neither.
    assert [shape["text"] for shape in refs.regional_shapes("灼")] == ["⿰火勺", "⿰火⿹勹一"]
    assert len(refs.regional_shapes("𩍁")) == 2, "艹 differs between G and T, and has no shape in P"
    assert [shape["text"] for shape in refs.regional_shapes("臭")] == ["⿱自犬", "⿱自大"]
    assert [shape["text"] for shape in refs.regional_shapes("逸")] == ["⿺辶兔", "⿺辶免", "⿺辶⿷免丶"]
