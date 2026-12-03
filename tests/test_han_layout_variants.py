"""Tests for component-anchored layout alternations (異構字 / IDS tree rotations)."""

from glyph_atlas import han_component_variants as hcv
from glyph_atlas import han_layout_variants as hlv
from glyph_atlas import refs


def test_rewrites_produce_anchored_bottom_span_and_axis_rotations():
    desc = hcv.Descriptions({
        "僬": ["⿰亻焦"],
        "焦": ["⿱隹灬"],
        "峰": ["⿰山夆"],
        "秋": ["⿰禾火"],
    })
    # 僬 expands to ⿰亻⿱隹灬, and bottom_span_r on 灬 produces ⿱⿰亻隹灬.
    found = [
        (rule, anchor, was, became, hcv.text(tree))
        for ex in hlv.expand_once(desc, desc.own["僬"][0])
        for rule, anchor, was, became, tree in hlv.rewrites(ex, frozenset({("bottom_span_r", "灬")}))
    ]
    assert found == [("bottom_span_r", "灬", "⿰⬚⿱⬚灬", "⿱⿰⬚⬚灬", "⿱⿰亻隹灬")]

    # Anchor gating excludes unrelated anchors.
    assert list(hlv.rewrites(desc.own["峰"][0], frozenset({("lr_to_tb", "木")}))) == []
    assert [hcv.text(t) for *_, t in hlv.rewrites(desc.own["峰"][0], frozenset({("lr_to_tb", "山")}))] == ["⿱山夆"]
    assert [hcv.text(t) for *_, t in hlv.rewrites(desc.own["秋"][0], frozenset({("flip_lr", "禾")}))] == ["⿰火禾"]


def test_attest_and_agreeing_filter_anchored_layout_rules():
    desc = hcv.Descriptions({
        "憔": ["⿰忄焦"], "𭵼": ["⿱⿰忄隹灬"],
        "樵": ["⿰木焦"], "𬋈": ["⿱⿰木隹灬"],
        "礁": ["⿰石焦"], "𭶗": ["⿱⿰石隹灬"],
        "焦": ["⿱隹灬"],
        "呆": ["⿱口木"], "杏": ["⿱木口"],
    })
    pairs = [
        ("憔", "𭵼", ["unihan"]),
        ("樵", "𬋈", ["unihan"]),
        ("礁", "𭶗", ["unihan"]),
    ]
    attested, predicted = hlv.attest(desc, pairs)
    kept = hlv.agreeing(attested, predicted, {(a, b) for a, b, _ in pairs})
    assert [(item.rule, item.anchor, item.agreed, item.predicted) for item in kept] == [
        ("bottom_span_r", "灬", 3, 3),
    ]


def test_jiao_derives_unencoded_bottom_span_form():
    # 僬 is ⿰亻焦 (焦 is ⿱隹灬); bottom_span_r anchored on 灬 derives ⿱⿰亻隹灬,
    # whose ⿰亻隹 collapses to 倠 in Descriptions.whole -> ⿱倠灬.
    derived = {row["char"]: row for row in refs.derived_variants("僬", limit=None)}
    row = derived["⿱倠灬"]
    assert (row["encoded"], row["code_point"]) == (False, None)
    step, = row["routes"][0]
    assert (step["was"], step["became"]) == ("⿰⬚⿱⬚灬", "⿱⿰⬚⬚灬")
    assert ("樵", "𬋈") in {(p["a"], p["b"]) for p in step["pairs"]}


def test_mo_pair_attests_bottom_span_left_for_four_dots():
    key = refs._substitution(*hlv.templates("bottom_span_l", "灬"))
    row = refs.layout_variants()[key]
    assert (row["rule"], row["anchor"]) == ("bottom_span_l", "灬")
    assert ("默", "黙") in {(p["a"], p["b"]) for p in row["pairs"]}


def test_disjoint_regional_trees_do_not_attest_when_common_region_exists():
    desc = hcv.Descriptions({
        "甲": ["⿰山木(G)", "⿰火土(J)"], "乙": ["⿱山木(J)"],
        "丙": ["⿰山水(G)", "⿰火金(J)"], "丁": ["⿱山水(J)"],
        "戊": ["⿰山口(G)", "⿰火石(J)"], "己": ["⿱山口(J)"],
    })
    pairs = [("甲", "乙", ["test"]), ("丙", "丁", ["test"]), ("戊", "己", ["test"])]
    attested, predicted = hlv.attest(desc, pairs)
    assert hlv.agreeing(attested, predicted, {(a, b) for a, b, _ in pairs}) == []


def test_second_step_substitution_sees_normalized_layout_subtree():
    # 埾 (⿱⿰耳又土) rotates via bottom_span_r(土) to ⿰耳⿱又土 -> normalized ⿰耳圣,
    # allowing a second-step substitution on 圣 (e.g. 圣→聖).
    desc = hcv.Descriptions({"埾": ["⿱⿰耳又土"], "圣": ["⿱又土"], "聖": ["⿱𦔻壬"]})
    maker = hcv.Maker(desc, {"圣": {"聖"}}, {}, steps=2, layouts=[("bottom_span_r", "土")])
    derived = {hcv.text(tree) for _, tree, _ in maker.whole("埾")}
    assert "⿰耳聖" in derived
