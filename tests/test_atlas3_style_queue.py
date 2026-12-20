from __future__ import annotations

import gzip
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "atlas3"))

import style_queue  # noqa: E402


def _make_crop_id(page: int, slot: int) -> int:
    return (page << 24) | slot


def test_map_style_and_scoring() -> None:
    assert style_queue.map_style("fangsong") == "ming"
    assert style_queue.map_style("regular") == "regular"
    assert style_queue.map_style("oracle") is None
    assert style_queue.map_style("bronze") is None

    _, _, _, reason_compat, disagrees_compat = style_queue.score_prediction(
        {"regular": 0.92, "ming": 0.08}, "regular", "formal"
    )
    assert not disagrees_compat
    assert reason_compat == "uncertain"

    _, _, _, reason_disagree, disagrees_coarse = style_queue.score_prediction(
        {"cursive": 0.91, "running": 0.09}, "cursive", "formal"
    )
    assert disagrees_coarse
    assert reason_disagree == "disagree"


def test_r2_evidence_and_ranked_queue_chunks(tmp_path: Path) -> None:
    c1 = _make_crop_id(10, 1)  # disagrees (formal vs cursive) -> tier 0
    c2 = _make_crop_id(10, 2)  # unassessed -> tier 1
    c3 = _make_crop_id(10, 3)  # high-confidence agreeing -> dropped from queue, kept in R2 evidence
    c4 = _make_crop_id(10, 4)  # unmapped oracle -> R2 evidence only
    c5 = _make_crop_id(10, 5)  # same book as c1/c2 -> capped by max_per_book=2
    c6 = _make_crop_id(11, 1)  # book 2, uncertain -> queued

    ids = {f"u{i}": cid for i, cid in enumerate([c1, c2, c3, c4, c5, c6], 1)}
    crops = {
        c1: (1, 0, 4, 2),
        c2: (1, 0, 2, 0),
        c3: (1, 0, 7, 1),
        c4: (1, 0, 2, 0),
        c5: (1, 0, 2, 0),
        c6: (2, 1, 7, 3),
    }
    style_keys = {0: "cursive", 1: "running", 2: "unassessed", 4: "formal", 7: "regular", 9: "ming"}

    preds = [
        {"id": "u1", "style": "cursive", "style_alt": "running", "probabilities": {"cursive": 0.90, "running": 0.10}, "model": "v0.7"},
        {"id": "u2", "style": "fangsong", "style_alt": "regular", "probabilities": {"fangsong": 0.55, "regular": 0.45}, "model": "v0.7"},
        {"id": "u3", "style": "regular", "style_alt": "ming", "probabilities": {"regular": 0.96, "ming": 0.04}, "model": "v0.7"},
        {"id": "u4", "style": "oracle", "style_alt": "seal", "probabilities": {"oracle": 0.80, "seal": 0.20}, "model": "v0.7"},
        {"id": "u5", "style": "running", "style_alt": "cursive", "probabilities": {"running": 0.51, "cursive": 0.49}, "model": "v0.7"},
        {"id": "u6", "style": "regular", "style_alt": "running", "probabilities": {"regular": 0.60, "running": 0.40}, "model": "v0.7"},
        {"id": "missing", "style": "regular", "probabilities": {"regular": 0.9}, "model": "v0.7"},
    ]

    r2_pages, queue_rows, stats = style_queue.resolve_and_select(
        preds, ids, crops, style_keys, max_queue=10, max_per_book=2, max_confidence=0.85
    )

    assert stats["resolved_to_r2"] == 6
    assert stats["missing_from_mirror"] == 1
    assert stats["dropped_high_confidence_agree"] == 1
    assert stats["unmapped_style_r2_only"] == 1
    assert stats["capped_by_per_book"] == 1
    assert [r["crop"] for r in queue_rows] == [c1, c5, c6]

    digest = style_queue.compute_run_digest(
        "build1", ["v0.7"], queue_rows, r2_pages, max_queue=10, max_per_book=2, max_confidence=0.85, chunk_size=2
    )
    pointer, evidence_bytes, queue_bytes = style_queue.write_r2_run(
        tmp_path, "build1", f"style-{digest}", digest, r2_pages, queue_rows, models=["v0.7"], stats=stats, chunk_size=2
    )
    assert evidence_bytes > 0 and queue_bytes > 0
    assert pointer["chunks"] == 2
    assert pointer["queued"] == 3

    chunk0 = json.loads(gzip.decompress((tmp_path / "build1" / f"style-{digest}" / "queue-0000.json.gz").read_bytes()))
    chunk1 = json.loads(gzip.decompress((tmp_path / "build1" / f"style-{digest}" / "queue-0001.json.gz").read_bytes()))
    assert [row[1] for row in chunk0] == [c1, c5]
    assert [row[1] for row in chunk1] == [c6]

    # Single-statement D1 site pointer activation (zero new D1 tables)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE site(key TEXT PRIMARY KEY, value TEXT)")
    groups = style_queue.build_activation_sql(pointer)
    assert len(groups) == 1 and len(groups[0]) == 1
    db.executescript(groups[0][0])
    stored = json.loads(db.execute("SELECT value FROM site WHERE key='style_queue_run'").fetchone()[0])
    assert stored == pointer

    # Digest changes when revision changes
    changed = [{**queue_rows[0], "revision": 99}, *queue_rows[1:]]
    digest2 = style_queue.compute_run_digest(
        "build1", ["v0.7"], changed, r2_pages, max_queue=10, max_per_book=2, max_confidence=0.85, chunk_size=2
    )
    assert digest != digest2


def test_kana_calligraphic_skipped_while_print_kana_stays_queued() -> None:
    k_brush = _make_crop_id(20, 1)  # kana, cursive vs running -> skipped from queue, kept in R2
    k_print = _make_crop_id(20, 2)  # kana, ming vs gothic -> queued
    h_brush = _make_crop_id(20, 3)  # kanji, cursive vs regular -> queued
    ids = {"k1": k_brush, "k2": k_print, "h1": h_brush}
    crops = {
        k_brush: (1, 0, 1, 0, 3),  # category 3 = kana, running
        k_print: (1, 0, 2, 0, 3),  # category 3 = kana, unassessed
        h_brush: (1, 0, 7, 0, 2),  # category 2 = kanji, regular
    }
    style_keys = {0: "cursive", 1: "running", 2: "unassessed", 7: "regular", 9: "ming", 10: "gothic"}
    category_keys = {2: "kanji", 3: "kana"}
    preds = [
        {"id": "k1", "style": "cursive", "style_alt": "running", "probabilities": {"cursive": 0.65, "running": 0.35}, "model": "v0.7"},
        {"id": "k2", "style": "ming", "style_alt": "gothic", "probabilities": {"ming": 0.58, "gothic": 0.42}, "model": "v0.7"},
        {"id": "h1", "style": "cursive", "style_alt": "regular", "probabilities": {"cursive": 0.88, "regular": 0.12}, "model": "v0.7"},
    ]

    r2_pages, queue_rows, stats = style_queue.resolve_and_select(
        preds, ids, crops, style_keys, category_keys=category_keys, max_queue=10, max_per_book=10, max_confidence=0.85
    )
    assert stats["resolved_to_r2"] == 3
    assert stats["skipped_kana_calligraphic"] == 1
    assert 1 in r2_pages[20]  # k_brush kept in R2 evidence
    assert [r["crop"] for r in queue_rows] == [h_brush, k_print]

