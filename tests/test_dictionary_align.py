"""Unit tests for open-vocabulary IDS bipartite dictionary alignment and gloss correspondence."""

from __future__ import annotations

import numpy as np

from glyph_atlas.dictionary_align import (
    align_gloss_sequence,
    align_leading_gloss,
    clean_printed,
    ids_similarity,
    match_headwords_bipartite,
    order_page_stream,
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


def test_gloss_alignment_handles_leading_continuation_and_allograph_variants():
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
    assert al[0][0] == "慙" and al[0][1] >= 0.90
    assert al[1][0] == "也" and al[1][1] >= 0.90

    entries = [("懜", "慙也國語云"), ("𧲎", "獸似豕")]
    lead = align_leading_gloss(probs, [0, 1], entries, first_entry_idx=1, class_to_idx=class_to_idx, other_idx=3)
    assert lead[0][0] == "慙"
    assert lead[1][0] == "也"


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
