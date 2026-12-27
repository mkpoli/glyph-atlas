"""異寫字: one character written with the same components, arranged or drawn in another way."""

import pytest

from glyph_atlas import refs, structures

LISTED = {frozenset((edge["a"], edge["b"])): edge for edge in refs.yixie_edges()}


@pytest.mark.parametrize("pair", ["嶋島", "嶌島", "㠀島", "㠀嶋", "嶌嶋", "峯峰", "羣群", "畧略", "裡裏", "够夠", "鄰隣"])
def test_the_same_components_in_other_places_are_a_yixie_pair(pair):
    assert structures.same_parts(*pair) and structures.same_parts(*reversed(pair))
    assert LISTED[frozenset(pair)]["detail"] == "place"


def test_the_same_components_drawn_otherwise_are_a_yixie_pair():
    assert {LISTED[frozenset(pair)]["relation"] for pair in ("煑煮", "曻昇", "桝枡")} == {"yixie"}


@pytest.mark.parametrize("pair", ["乘乗", "亂乱", "誥詰", "逑述", "抂狂", "體体"])
def test_other_components_are_not(pair):
    assert not structures.same_parts(*pair) and frozenset(pair) not in LISTED


def test_a_simplified_component_is_not_a_drawing_of_the_full_one():
    assert structures.same_parts("鏷", "镤") and not structures.same_parts("鏷", "镤", traditional=True)
    assert frozenset("鏷镤") not in LISTED


def test_two_characters_of_the_same_parts_are_a_pair_only_where_a_source_relates_them():
    assert structures.same_parts("呆", "杏") and frozenset("呆杏") not in LISTED


def test_a_yixie_edge_names_a_stated_pair_and_widens_nothing():
    stated = {frozenset((edge["a"], edge["b"])) for edge in refs.variant_edges() if edge["written"]}
    assert set(LISTED) <= stated
    assert not any(edge["written"] or edge["widens"] for edge in LISTED.values())
    assert refs.SAME_PARTS in refs.variant_sources()


@pytest.mark.parametrize("pair", ["嶋島", "嶌島", "誥詰", "逑述"])
def test_no_source_is_said_to_call_a_register_pair_shinjitai(pair):
    assert not [edge for edge in refs.variant_edges() if {edge["a"], edge["b"]} == set(pair) and edge["relation"] == "shinjitai"]


def test_a_judged_register_pair_is_a_variant_that_joins_nothing_by_itself():
    judged = {frozenset((edge["a"], edge["b"])) for edge in refs.register_itai_edges()}
    register = {frozenset((e["a"], e["b"])) for e in refs.variant_edges() if e["source"] == "mj-shrink-map"}
    assert judged and judged <= register and not judged & refs.register_only()
    assert not any(e["written"] or e["widens"] for e in refs.register_itai_edges())
    assert refs.REGISTER_READING in refs.variant_sources()


def test_the_two_writings_of_one_character_are_one_group():
    assert {refs.grapheme(refs.to_code_point(char)) for char in "嶋嶌㠀島"} == {"U+5CF6"}


def test_a_pair_only_the_register_relates_is_written_for_nothing_and_joins_nothing():
    edges = {frozenset((e["a"], e["b"])): e for e in refs.variant_edges() if e["relation"] == "register"}
    assert set(edges) == refs.register_only()
    assert not any(e["written"] or e["widens"] for e in edges.values())
    assert not any(refs.widens(e for e in refs.variant_edges() if {e["a"], e["b"]} == set(pair)) for pair in edges)
    assert not [e for e in refs.variant_edges() if e["relation"] == "reduction" and frozenset((e["a"], e["b"])) in edges]
    for a, b in refs.register_only():
        assert refs.grapheme(refs.to_code_point(a)) != refs.grapheme(refs.to_code_point(b)), a + b


def test_a_disputed_register_pair_keeps_its_source_and_is_two_graphemes():
    rows = refs._read_tsv(refs.REGISTER_DISPUTED_TSV)
    assert len(rows) == 15 and not {frozenset((row["a"], row["b"])) for row in rows} & refs.register_only()
    against = {frozenset((e["a"], e["b"])): e for e in refs.register_disputed_edges()}
    assert set(against) == {frozenset(pair) for pair in ("剌刺", "埸場", "攵文", "昜易", "橾操", "鉃鉄", "甪角", "槑某", "皀香", "赿越")}
    assert not any(e["written"] or e["widens"] for e in against.values())
    assert {e["a"] + e["b"] for e in refs.register_quoted_edges()} == {"槑某", "皀香", "甪角"}
    for row in rows:
        assert refs.widens(e for e in refs.variant_edges_of(row["a"]) if row["b"] in (e["a"], e["b"])) == (not row["against"]), row
        stated = [e for e in refs.variant_edges_of(row["a"]) if {e["a"], e["b"]} == {row["a"], row["b"]}]
        assert any(e["relation"] in ("variant", "equivalent") for e in stated), row
        assert refs.grapheme(refs.to_code_point(row["a"])) != refs.grapheme(refs.to_code_point(row["b"])), row
    # The limits the table's head states: a pair joined elsewhere, one related through a third character, 新字体.
    pairs = {frozenset((row["a"], row["b"])) for row in rows}
    assert not pairs & {frozenset(pair) for pair in ("溙湊", "𪙁齟", "迏達", "芸藝", "欠缺")}
    assert refs.grapheme("U+69D1") == "U+69D1"  # 槑 is a grapheme of its own, beside 梅 as beside 某


def test_no_pair_only_the_register_files_together_is_a_writing_of_one_character():
    assert not set(LISTED) & refs.register_only(), "粊 粃 have the same parts and are two characters"


def test_parting_a_register_pair_leaves_each_character_with_its_own_forms():
    def one(pair):
        return len({refs.grapheme(refs.to_code_point(char)) for char in pair}) == 1
    assert all(map(one, ("舎舍", "梔栀", "慟恸", "豊豐", "灃沣", "妘𡞩", "嶴㠗")))
    assert not any(map(one, ("啥舍", "梔桅", "慟恫", "灃豐", "鄖𡞩", "槑某", "奥㠗")))
