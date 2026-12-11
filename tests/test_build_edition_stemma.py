"""Tests for scripts/build_edition_stemma.py."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from build_edition_stemma import (  # noqa: E402
    build_visual_matrices,
    classify_unicode_ref,
    compute_coverage_safe_parsimony,
    compute_unicode_refs,
    compute_variant_substitutions,
    crop_box_from_context,
    edition_for_book_key,
    nj_tree,
    pick_chronological_outgroup,
    upgma_tree,
)


def test_classify_unicode_ref_and_rows():
    assert classify_unicode_ref("廣") == "ref-uro"
    assert classify_unicode_ref("\u3400") == "ref-ext-a"
    assert classify_unicode_ref("𠻜") == "ref-ext-bj"
    assert classify_unicode_ref("⿰口率") == "ref-unencoded"

    rows = compute_unicode_refs([{"廣", "\u3400", "𠻜", "⿰口率"}, {"廣", "韻"}])
    by_id = {r["id"]: r["values"] for r in rows}
    assert by_id["ref-uro"] == [0.25, 1.0]
    assert by_id["ref-ext-a"] == [0.25, 0.0]
    assert by_id["ref-ext-bj"] == [0.25, 0.0]
    assert by_id["ref-unencoded"] == [0.25, 0.0]


def test_pick_chronological_outgroup():
    dates = {
        "ed-a": {"witness_year": 1704, "witness_year_to": 1704, "witness_label": "1704", "witness_kind": "witness"},
        "ed-b": {"witness_year": 1169, "witness_year_to": 1169, "witness_label": "1169", "witness_kind": "witness"},
        "ed-c": {"witness_year": 1008, "witness_year_to": 1008, "witness_label": "1008", "witness_kind": "composed"},
    }
    ed, label = pick_chronological_outgroup(["ed-a", "ed-b", "ed-c"], dates)
    assert ed == "ed-b"
    assert label == "1169"
    # Falls back to composed only when no witness dates exist
    ed2, label2 = pick_chronological_outgroup(["ed-c"], dates)
    assert ed2 == "ed-c"
    assert label2 == "1008"


def test_coverage_safe_parsimony_ignores_shared_absence():
    # ed-c and ed-d share only absence of 'x','y', and share 'z' -> should not be artificially identical on absent sites
    editions = ["ed-a", "ed-b", "ed-c", "ed-d"]
    ed_chars = {
        "ed-a": {"a", "b", "c"},
        "ed-b": {"a", "b", "d"},
        "ed-c": {"c", "e"},
        "ed-d": {"d", "e"},
    }
    mat, inf_count = compute_coverage_safe_parsimony(editions, ed_chars)
    assert inf_count == 5
    # ed-a and ed-b share {a,b} out of {a,b,c,d} -> Jaccard dist 0.5
    assert mat[0][1] == 0.5
    # ed-c and ed-d share {e} out of {c,d,e} -> Jaccard dist 0.6667
    assert mat[2][3] == 0.6667


def test_variant_substitutions_and_rooted_trees():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE graphemes (id INTEGER PRIMARY KEY, text TEXT, head INTEGER)")
    conn.executemany(
        "INSERT INTO graphemes VALUES (?, ?, ?)",
        [(1, "體", 1), (2, "体", 1), (3, "嶺", 3), (4, "岭", 3)],
    )
    editions = ["ed-1", "ed-2", "ed-3"]
    ed_char_crops = {
        "ed-1": {"體": "c1", "嶺": "c2"},
        "ed-2": {"體": "c3", "嶺": "c4"},
        "ed-3": {"体": "c5", "岭": "c6"},
    }
    res = compute_variant_substitutions(conn, editions, ed_char_crops, outgroup="ed-1")
    assert res["variant_sub_count"] == 2
    assert res["variant_sub_dist"][0][1] == 0.0
    assert res["variant_sub_dist"][0][2] == 1.0
    assert len(res["critical_variants"]) == 2
    assert res["nj_variant"]["children"][0]["name"] == "ed-1"

    upgma = upgma_tree(editions, res["variant_sub_dist"])
    assert "children" in upgma
    nj = nj_tree(editions, res["variant_sub_dist"], outgroup="ed-1")
    assert nj["children"][0]["name"] == "ed-1"


def test_crop_box_from_context_scales_and_validates():
    from PIL import Image

    im = Image.new("L", (500, 1000), color=255)
    ctx = {"x": 100, "y": 0, "w": 1000, "h": 2000}
    box = {"x": 300, "y": 400, "w": 200, "h": 200}
    cropped = crop_box_from_context(im, ctx, box)
    assert cropped is not None
    assert cropped.size == (100, 100)
    # Out-of-bounds box is rejected
    assert crop_box_from_context(im, ctx, {"x": 0, "y": 0, "w": 50, "h": 50}) is None


def test_edition_for_book_key_handles_colon_and_dash_volumes():
    assert edition_for_book_key("zhengzitong-hyl:10") == "zhengzitong-hyl"
    assert edition_for_book_key("zihui-edo:1") == "zihui-edo"
    assert edition_for_book_key("guangyun-siku") == "guangyun-siku"
    assert edition_for_book_key("guangyun-siku-v1") == "guangyun-siku"
    assert edition_for_book_key("unknown-book:1") is None


def test_build_visual_matrices_computes_weighted_distances_and_rooted_trees():
    import numpy as np

    editions = ["ed-1", "ed-2", "ed-3"]
    sample_chars = ["廣", "韻"]
    ed_char_crops = {
        "ed-1": {"廣": "a1", "韻": "a2"},
        "ed-2": {"廣": "b1", "韻": "b2"},
        "ed-3": {"廣": "c1", "韻": "c2"},
    }
    e1 = np.array([1.0, 0.0], dtype=np.float32)
    e2 = np.array([0.0, 1.0], dtype=np.float32)
    dino = {"a1": e1, "a2": e1, "b1": e1, "b2": e1, "c1": e2, "c2": e2}
    ink = {"a1": e1, "a2": e1, "b1": e1, "b2": e1, "c1": e2, "c2": e2}
    res = build_visual_matrices(editions, sample_chars, ed_char_crops, dino, ink, outgroup="ed-1")
    assert res["dino_dist"][0][1] == 0.0
    assert res["dino_dist"][0][2] == 1.0
    assert res["combined_dist"][0][2] == 1.0
    assert res["nj_combined"]["children"][0]["name"] == "ed-1"
    assert "children" in res["upgma_combined"]
