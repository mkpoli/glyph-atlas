"""Unit tests for open-vocabulary IDS bipartite dictionary alignment and gloss correspondence."""

from __future__ import annotations

import numpy as np

from glyph_atlas.dictionary_align import (
    align_gloss_best_order,
    align_gloss_sequence,
    align_leading_gloss,
    clean_printed,
    entry_head_count,
    fill_headword_slots,
    gloss_order_candidates,
    gloss_supports_entry,
    ids_similarity,
    load_rhyme_starts,
    match_headwords_bipartite,
    order_page_stream,
    resolve_low_prob_gloss,
    rhyme_number_heads,
)


def _mini_c2ids() -> dict[str, list[str]]:
    return {
        "𧲎": ["⿰夢豕"],
        "穹": ["⿱穴弓"],
        "𢞏": ["⿰忄宮"],
        "𥳎": ["⿱筑虫"],
        "筑": ["⿱𥫗巩"],
        "蛩": ["⿱巩虫"],
        "匑": ["⿹勹躬"],
        "躬": ["⿰身弓"],
        "楓": ["⿰木風"],
        "猦": ["⿰犭風"],
        "偑": ["⿰亻風"],
        "檒": ["⿱林風"],
        "𧆉": ["⿱⿰雚凡糸"],
        "飌": ["⿰雚風"],
        "風": ["⿵几虫"],
        "凡": ["⿵几丶"],
        "𨝭": ["⿰馮阝"],
        "馮": ["⿰冫馬"],
        "䣕": ["⿰馬阝"],
    }


def test_clean_printed_keeps_printed_form_and_drops_brackets():
    assert clean_printed("［新增］慙〈慚〉也，又音切。") == "慙也又音切"


def test_fixed_point_ids_similarity_handles_different_bracketings_and_depths():
    c2ids = _mini_c2ids()
    assert ids_similarity("⿱𥫗蛩", "𥳎", c2ids) >= 0.80
    assert ids_similarity("⿰氵䣕", "𨝭", c2ids) >= 0.80
    assert ids_similarity("⿱飌糸", "𧆉", c2ids) >= 0.55
    assert ids_similarity("⿰身弓", "匑", c2ids) >= 0.50


def test_bipartite_handles_xiaoyun_permutation_and_protects_anchor_boundary():
    c2ids = _mini_c2ids()
    # Reference 廣韻.csv order: 躬 far earlier (>10 entries before 穹), then 𧲎, 穹, 𢞏, 匑, 𥳎, 楓, 猦, 偑, 檒
    cand_hws = [
        "躬", "甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸",
        "𧲎", "穹", "𢞏", "匑", "𥳎", "楓", "猦", "偑", "檒",
    ]
    # Edition order permutes 𥳎/匑 AND 檒/偑/楓/猦, and prints 匑 as ⿰身弓 (躬)
    preds = [
        ("⿰夢豕", 0.90),
        ("⿱穴弓", 0.98),
        ("⿰忄宫", 0.96),
        ("⿱𥫗蛩", 0.82),
        ("⿰身弓", 0.93),
        ("⿱林風", 0.95),
        ("⿰亻風", 0.95),
        ("⿰木風", 0.95),
        ("⿰犭風", 0.95),
    ]
    aligned = match_headwords_bipartite(preds, cand_hws, c2ids)
    got = [aligned[i][1] for i in range(len(preds))]
    assert got == ["𧲎", "穹", "𢞏", "𥳎", "匑", "檒", "偑", "楓", "猦"]


def test_gloss_alignment_emits_printed_allograph_and_leading_continuation():
    # Vocab has 慚 (printed in 四庫) and 也, plus 'other'; 廣韻.csv spells 慙也
    class_to_idx = {"慚": 0, "也": 1, "高": 2, "other": 3}
    probs = np.array(
        [
            [0.92, 0.02, 0.01, 0.05],  # box 0: printed 慚
            [0.01, 0.95, 0.01, 0.03],  # box 1: 也
        ],
        dtype=np.float32,
    )
    al = align_gloss_sequence(probs, [0, 1], ["慙", "也"], class_to_idx, 3)
    assert al[0][0] == "慚" and al[0][1] >= 0.90
    assert al[1][0] == "也" and al[1][1] >= 0.90

    entries = [("懜", "慙也國語云"), ("𧲎", "獸似豕")]
    lead = align_leading_gloss(probs, [0, 1], entries, first_entry_idx=1, class_to_idx=class_to_idx, other_idx=3)
    assert lead[0][0] == "慚"
    assert lead[1][0] == "也"


def test_gloss_fanqie_first_order_and_visual_veto_and_oov_han2ids():
    assert gloss_order_candidates("高也去宮切七") == ["高也去宮切七", "去宮切高也七"]

    # Simulate 四庫's 去弓切高也七 (with 弓 instead of 宮)
    classes = ["去", "弓", "切", "高", "也", "七", "宮", "獸", "如", "豕", "other"]
    c2i = {c: i for i, c in enumerate(classes)}
    probs = np.full((6, len(classes)), 0.001, dtype=np.float32)
    for row_idx, ch in enumerate(["去", "弓", "切", "高", "也", "七"]):
        probs[row_idx, c2i[ch]] = 0.95
    al = align_gloss_best_order(probs, list(range(6)), "高也去宮切七", c2i, c2i["other"], idx_to_class=classes)
    assert [al[i][0] for i in range(6)] == ["去", "弓", "切", "高", "也", "七"]

    # Simulate 獸如豕 vs 獸似豕 (veto forcing low-prob char onto 0.98-confident 如) + OOV 𥳎 via han2ids
    probs2 = np.full((4, len(classes)), 0.001, dtype=np.float32)
    probs2[0, c2i["獸"]] = 0.90
    probs2[1, c2i["如"]] = 0.98
    probs2[2, c2i["豕"]] = 0.95
    probs2[3, c2i["other"]] = 0.90
    c2ids = _mini_c2ids() | {"崑": ["⿱山昆"], "崐": ["⿰山昆"]}
    al2 = align_gloss_sequence(
        probs2,
        [0, 1, 2, 3],
        ["獸", "似", "豕", "崐"],
        c2i,
        c2i["other"],
        oov_ids={3: "⿱山昆"},
        c2ids=c2ids,
        idx_to_class=classes,
    )
    assert [al2[i][0] for i in range(4)] == ["獸", "如", "豕", "崑"]


def test_midpage_abbreviated_long_gloss_is_not_truncated_and_disambiguates_printed_form():
    full_gloss = "木名" + "甲乙丙丁戊己庚辛壬癸" * 4 + "山海經曰黃帝殺蚩尤"
    observed = ["木", "名", "山", "海", "經", "曰", "黃", "帝", "殺", "蚩", "尤", "声", "声"]
    classes = sorted(set(full_gloss) | set(observed) | {"聲", "other"})
    c2i = {c: i for i, c in enumerate(classes)}
    probs = np.full((len(observed), len(classes)), 0.001, dtype=np.float32)
    for row_idx, ch in enumerate(observed):
        probs[row_idx, c2i[ch]] = 0.95
    # Box 11 prints full 聲 (⿱殸耳), while box 12 genuinely prints 声 (⿱士尸)
    c2ids = {"聲": ["⿱殸耳"], "声": ["⿱士尸"]}
    al = align_gloss_best_order(
        probs,
        list(range(len(observed))),
        full_gloss + "聲聲",
        c2i,
        c2i["other"],
        oov_ids={11: "⿱殸耳", 12: "⿱士尸"},
        c2ids=c2ids,
        idx_to_class=classes,
        is_page_end=False,
    )
    assert [al[i][0] for i in range(len(observed))] == [
        "木", "名", "山", "海", "經", "曰", "黃", "帝", "殺", "蚩", "尤", "聲", "声",
    ]


def test_order_page_stream_tracks_leading_gloss_before_first_headword():
    active = [
        {"r": "gloss", "b": [920, 100, 960, 140]},  # top-right leading gloss
        {"r": "gloss", "b": [860, 100, 900, 140]},  # left sub-lane leading gloss
        {"r": "headword", "b": [860, 220, 960, 320]},
        {"r": "gloss", "b": [920, 340, 960, 380]},
    ]
    hws, stream = order_page_stream(active)
    assert hws == [2]
    assert stream == [(-1, [0, 1]), (2, [3])]


def test_gloss_variants_disambiguate_mi_without_grass():
    class_to_idx = {"蘪": 0, "麋": 1, "蕪": 2, "other": 3}
    # Crop 0 visually matches 麋 (no 艹), crop 1 matches 蕪
    probs_no_grass = np.array([[0.10, 0.70, 0.05, 0.15], [0.02, 0.03, 0.90, 0.05]], dtype=np.float32)
    out = align_gloss_sequence(probs_no_grass, [0, 1], ["蘪", "蕪"], class_to_idx, 3)
    assert out[0][0] == "麋"
    assert out[1][0] == "蕪"

    # Crop 0 visually matches 蘪 (with 艹) -> preserves 蘪 without blind conversion
    probs_with_grass = np.array([[0.75, 0.10, 0.05, 0.10], [0.02, 0.03, 0.90, 0.05]], dtype=np.float32)
    out2 = align_gloss_sequence(probs_with_grass, [0, 1], ["蘪", "蕪"], class_to_idx, 3)
    assert out2[0][0] == "蘪"


def test_resolve_low_prob_gloss_han2ids_confirmation_and_variant():
    c2ids = {"聞": ["⿵門耳"], "門": ["⿰𠁣𠃌丶"], "眀": ["⿰目月"], "宮": ["⿱宀呂"], "弓": ["弓"]}
    idx_to_class = ["聞", "眀", "宮", "弓", "other"]

    # Lookalike misfire (classifier says 眀 0.71, aligned is 聞 3e-6) -> han2ids ⿵門心 confirms 聞
    row_wen = np.array([3e-6, 0.71, 0.0, 0.0, 0.29], dtype=np.float32)
    assert resolve_low_prob_gloss("聞", 3e-6, row_wen, idx_to_class, "⿵門心", c2ids, seg_confident=True) == "聞"

    # Real edition variant (去弓切 vs 去宮切): aligned 宮 has 3e-9 and sim=0, classifier says 弓 0.44
    row_gong = np.array([0.26, 0.30, 3e-9, 0.44, 0.0], dtype=np.float32)
    assert resolve_low_prob_gloss("宮", 3e-9, row_gong, idx_to_class, "⿹𠄎丿", c2ids, seg_confident=True) == "弓"


def test_known_misreading_never_replaces_the_text():
    # Both readers see 目 where 曰 is printed, however sure they are
    c2ids = {"曰": ["⿴囗一"], "目": ["⿴囗二"]}
    idx_to_class = ["目", "曰", "other"]
    for row in (np.array([0.6, 1e-5, 0.0]), np.array([0.99, 1e-5, 0.0])):
        assert resolve_low_prob_gloss("曰", 1e-5, row, idx_to_class, "⿴囗二", c2ids, seg_confident=True) == "曰"
        for oov in ({0: "⿴囗二"}, None):
            out = align_gloss_sequence(
                row[None], [0], ["曰"], {"目": 0, "曰": 1}, 2, oov_ids=oov, c2ids=c2ids, idx_to_class=idx_to_class
            )
            assert out[0][0] == "曰"


def test_known_misreading_covers_allographs_and_skipped_boxes():
    # 為 is an allograph of 爲 in the variant table and still a misreading of it
    c2ids = {"爲": ["⿱爫為"], "為": ["⿻為一"], "說": ["⿰言兌"], "説": ["⿰言兑"], "訧": ["⿰言尤"]}
    for oov in ({0: "⿻為一"}, None):
        out = align_gloss_sequence(
            np.array([[0.9, 0.02, 0.0]]), [0], ["爲"], {"為": 0, "爲": 1}, 2,
            oov_ids=oov, c2ids=c2ids, idx_to_class=["為", "爲", "other"],
        )
        assert out[0][0] == "爲"
    # A cheap skip must not let the visual fallback bring the misreading back
    out = align_gloss_sequence(
        np.array([[0.85, 1e-5, 0.0]]), [0], ["曰"], {"目": 0, "曰": 1}, 2,
        skip_char_pen=-1.6, idx_to_class=["目", "曰", "other"],
    )
    assert out[0][0] == "曰"
    # han2ids spelling a real allograph outweighs the misreading
    row = np.array([0.9, 1e-5, 0.0])
    variants = {"說": ("説",)}
    assert resolve_low_prob_gloss(
        "說", 1e-5, row, ["訧", "說", "other"], "⿰言兑", c2ids, variant_map=variants
    ) == "説"


def test_resolve_low_prob_gloss_accepts_similar_printed_variant():
    # 俗作𪔢 is printed where the transcription has 俗作𪔴; both contain 鼓
    c2ids = {"𪔢": ["⿱鼓㚅"], "𪔴": ["⿱鼓隆"], "鼓": ["⿰壴支"], "隆": ["⿰阝㚅"]}
    idx_to_class = ["𪔢", "𪔴", "other"]
    row = np.array([0.43, 1e-5, 0.3], dtype=np.float32)
    assert resolve_low_prob_gloss("𪔴", 1e-5, row, idx_to_class, "⿱鼓㚅", c2ids, seg_confident=True) == "𪔢"
    # An exact reading of the expected character wins over the classifier
    assert resolve_low_prob_gloss("𪔴", 1e-5, row, idx_to_class, "⿱鼓隆", c2ids, seg_confident=True) == "𪔴"
    # The same holds when the reading is known before alignment
    out = align_gloss_sequence(
        row[None], [0], ["𪔴"], {"𪔢": 0, "𪔴": 1}, 2, oov_ids={0: "⿱鼓㚅"}, c2ids=c2ids, idx_to_class=idx_to_class
    )
    assert out[0][0] == "𪔢"


def test_match_headwords_large_homophone_group_permutation():
    # Large 小韻 (e.g. 因 with 20+ headwords): exact IDS match displaced by 13 positions behind
    # an earlier anchor must still match (e.g. 茵/烟 on 四庫 0136) instead of falling to NONE.
    cand_hws = [
        "因", "茵", "禋", "闉", "駰", "湮", "烟", "氤",
        "絪", "垔", "陻", "㘻", "堙", "洇", "姻", "婣", "諲", "裀", "𦎣", "㧢",
    ]
    c2ids = {
        "因": ["⿴囗大"], "茵": ["⿱艹因"], "禋": ["⿰示垔"], "烟": ["⿰火因"],
        "堙": ["⿰土垔"], "𦎣": ["⿰羊垔"], "㧢": ["⿰扌因"],
    }
    # Edition puts 堙 and 𦎣 before 禋, 茵, 烟 (displaced by 11-13 positions)
    preds = [
        ("⿴囗大", 0.95), ("⿰土垔", 0.95), ("⿰示垔", 0.95),
        ("⿱艹因", 0.95), ("⿰羊垔", 0.95), ("⿰火因", 0.95),
    ]
    out = match_headwords_bipartite(preds, cand_hws, c2ids)
    assert out[2][1] == "禋"
    assert out[3][1] == "茵"
    assert out[5][1] == "烟"


def test_component_variants_normalize_radical_forms():
    c2ids = {
        "釭": ["⿰釒工"],
        "肛": ["⿰⺼工"],
        "玒": ["⿰𤣩工"],
        "飤": ["⿰𩙿司"],
    }
    assert ids_similarity("⿰金工", "釭", c2ids) == 1.0
    assert ids_similarity("⿰月工", "肛", c2ids) == 1.0
    assert ids_similarity("⿰王工", "玒", c2ids) == 1.0
    assert ids_similarity("⿰食司", "飤", c2ids) == 1.0


def test_load_ids_table_reads_ids_input_corpus(tmp_path):
    import gzip
    import json

    from glyph_atlas.dictionary_align import load_ids_table

    corpus = {
        "descriptions": {
            "columns": ["subject", "text", "resolved", "prov", "regions", "role", "status"],
            "rows": [
                ["ucs:91ED", "⿰金工", None, [0], "", "source", "ready"],
                ["ucs:91ED", "⿰金dt工.", None, [1], "", "source", "ready"],
                ["ucs:91ED", "⿰釒工", None, [2], "", "source", "ready"],
                ["ucs:91ED", "ignored", None, [3], "", "source", "draft"],
                ["x:X-0001", "⿰人口", None, [0], "", "source", "ready"],
            ],
        }
    }
    gz = tmp_path / "ids-corpus.json.gz"
    with gzip.open(gz, "wt", encoding="utf-8") as fh:
        json.dump(corpus, fh, ensure_ascii=False)
    c2ids = load_ids_table(gz)
    assert c2ids["釭"] == ["⿰金工", "⿰釒工"]


def test_match_headwords_fuses_charid_probabilities():
    # When han2ids outputs a complex stroke formula with low IDS similarity (e.g. 烏, 麤),
    # fusing 20k char-ID probabilities still anchors both headwords cleanly.
    cand_hws = ["甲", "烏", "麤", "乙"]
    c2ids = {"甲": ["甲"], "烏": ["⿱丿鳥"], "麤": ["⿱鹿麀"], "乙": ["乙"]}
    preds = [("甲", 0.95), ("⿱丿#(一-𠃍)灬", 0.60), ("⿱虫比", 0.55), ("乙", 0.95)]
    class_to_idx = {"甲": 0, "烏": 1, "麤": 2, "乙": 3, "other": 4}
    hw_probs = np.array(
        [
            [0.95, 0.01, 0.01, 0.01, 0.02],
            [0.01, 0.95, 0.01, 0.01, 0.02],
            [0.01, 0.01, 0.92, 0.01, 0.05],
            [0.01, 0.01, 0.01, 0.95, 0.02],
        ],
        dtype=np.float32,
    )
    out = match_headwords_bipartite(preds, cand_hws, c2ids, hw_probs=hw_probs, class_to_idx=class_to_idx, other_idx=4)
    assert [out[i][1] for i in range(4)] == ["甲", "烏", "麤", "乙"]


def test_fill_headword_slots_places_a_single_gap():
    # 終(73) □ 潀(75): the box between them can only be 眾(74)
    assert fill_headword_slots({0: 73, 2: 75}, 3) == {1: 74}


def test_fill_headword_slots_skips_entries_used_out_of_order():
    # Entry 84 is printed after 85, so only 83 is free between 82 and 85
    assert fill_headword_slots({0: 82, 2: 85, 3: 84, 4: 86}, 5) == {1: 83}


def test_fill_headword_slots_leaves_surplus_and_ambiguous_runs():
    assert fill_headword_slots({0: 10, 2: 11}, 3) == {}
    assert fill_headword_slots({0: 10, 2: 14}, 3) == {}
    assert fill_headword_slots({1: 10}, 3) == {}


def test_entry_head_count_keeps_whole_entry_pages():
    page = {i: 100 + i for i in range(20)}
    assert entry_head_count(page, 20, 999) == 20
    # Unread heads at the foot of a page stay
    assert entry_head_count(page, 22, 999) == 22
    # Entries resume after a damaged stretch
    assert entry_head_count(page | {25: 125, 26: 126}, 27, 999) == 27
    assert entry_head_count({}, 0, 999) == 0


def test_entry_head_count_drops_back_matter():
    # The last entry (99) is unread at position 9; the appendix after it matched 97 by chance
    page = {i: 90 + i for i in range(9) if i != 7} | {15: 97}
    assert entry_head_count(page, 25, 99) == 10
    # Only four entries are left before the appendix
    assert entry_head_count({0: 96, 1: 97, 2: 98, 3: 99}, 10, 99) == 4
    # An appendix page: scattered matches without a sequence
    assert entry_head_count({0: 40, 3: 45, 5: 51, 8: 36}, 12, 999) == 0


def test_gloss_supports_entry_needs_half_of_the_boxes():
    al = {0: ("又", 0.9, True), 1: ("之", 0.8, True), 2: ("仲", 0.0, True), 3: ("切", 0.7, True)}
    assert gloss_supports_entry(al, 4)
    assert not gloss_supports_entry({0: ("又", 0.9, True)}, 4)
    assert gloss_supports_entry({}, 0)


def test_rhyme_number_heads_precede_a_rhyme_without_missing_entries():
    # 五 stands between the last entry of one rhyme (764) and 支 (765)
    assert rhyme_number_heads({0: 763, 1: 764, 3: 765}, {765}) == {2}
    assert rhyme_number_heads({0: 764, 3: 765}, {765}) == {1, 2}
    # An entry is missing, or the next entry does not open a rhyme
    assert rhyme_number_heads({0: 763, 2: 765}, {765}) == set()
    assert rhyme_number_heads({0: 763, 2: 764}, {765}) == set()


def test_load_rhyme_starts_counts_as_entries_do(tmp_path):
    path = tmp_path / "rhymes.csv"
    path.write_text("韻目原貌,字頭,釋義\n東,東,\n東,,\n東,菄,\n冬,冬,\n", encoding="utf-8")
    assert load_rhyme_starts(path) == {0, 2}


def test_fill_headword_slots_gives_each_entry_once():
    slots = fill_headword_slots({0: 10, 2: 14, 3: 11, 5: 15, 6: 12, 7: 16}, 8)
    assert slots == {1: 13}


def test_entry_head_count_keeps_a_reordered_last_group():
    assert entry_head_count({0: 95, 1: 96, 2: 99, 3: 97, 4: 98}, 5, 99) == 5
