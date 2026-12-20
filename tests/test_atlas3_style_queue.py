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

    # Formal coarse group is compatible with regular, disagrees with cursive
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


def test_resolve_and_select_caps_d1_while_keeping_all_in_r2(tmp_path: Path) -> None:
    c1 = _make_crop_id(10, 1)  # disagrees (formal vs cursive) -> tier 0
    c2 = _make_crop_id(10, 2)  # unassessed -> tier 1
    c3 = _make_crop_id(10, 3)  # high-confidence agreeing -> dropped from D1, kept in R2
    c4 = _make_crop_id(10, 4)  # unmapped oracle -> R2 only
    c5 = _make_crop_id(10, 5)  # same book as c1/c2 -> capped by max_per_book=2
    c6 = _make_crop_id(11, 1)  # book 2, uncertain -> queued

    ids = {f"u{i}": cid for i, cid in enumerate([c1, c2, c3, c4, c5, c6], 1)}
    crops = {
        c1: (1, 0, 4, 2),  # book 1, formal
        c2: (1, 0, 2, 0),  # book 1, unassessed
        c3: (1, 0, 7, 1),  # book 1, regular
        c4: (1, 0, 2, 0),  # book 1, unassessed
        c5: (1, 0, 2, 0),  # book 1, unassessed
        c6: (2, 1, 7, 3),  # book 2, regular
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

    # All 6 resolved crops go to R2 (never discarded)
    assert stats["resolved_to_r2"] == 6
    assert stats["missing_from_mirror"] == 1
    assert stats["dropped_high_confidence_agree"] == 1
    assert stats["unmapped_style_r2_only"] == 1
    assert stats["capped_by_per_book"] == 1
    assert len(r2_pages[10]) == 5
    assert len(r2_pages[11]) == 1
    assert r2_pages[10][2]["atlas_style"] == "ming"  # fangsong -> ming
    assert r2_pages[10][4]["atlas_style"] is None  # oracle -> R2 only

    # Queue order: c1 (disagree) -> c5 (unassessed, more uncertain than c2) -> c6 (book 2, uncertain); c2 capped by max_per_book=2
    assert [r["crop"] for r in queue_rows] == [c1, c5, c6]
    assert [r["rank"] for r in queue_rows] == [1, 2, 3]
    assert queue_rows[0]["reason"] == "disagree"
    assert queue_rows[1]["reason"] == "unassessed"
    assert queue_rows[2]["reason"] == "uncertain"

    # Write R2 evidence + verify gzipped output
    manifest_path, total_bytes = style_queue.write_r2_evidence(
        tmp_path, "build1", "style-test1", r2_pages, models=["v0.7"], stats=stats
    )
    assert total_bytes > 0
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["crops"] == 6
    page10 = json.loads(gzip.decompress((tmp_path / "build1" / "style-test1" / "10.json.gz").read_bytes()))
    assert "3" in page10  # high-confidence crop kept in R2


def test_sql_groups_apply_and_prune_old_runs() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE site(key TEXT PRIMARY KEY, value TEXT)")
    migration = (ROOT / "apps" / "cloudflare" / "migrations-atlas" / "0053_style_queue.sql").read_text(encoding="utf-8")
    db.executescript(migration)

    # Seed an old run (column order: run, rank, crop, cut, revision, input_style, reason, predicted, predicted_alt, confidence, margin)
    db.execute("INSERT INTO style_runs VALUES('style-old', 'b1', 'm0', 'ready', 1)")
    db.execute("INSERT INTO style_queue VALUES('style-old', 1, 999, 0, 0, 2, 'unassessed', 'regular', 'ming', 0.6, 0.2)")

    rows = [
        {"crop": 100, "cut": 0, "revision": 1, "input_style": 4, "rank": 1, "reason": "disagree", "predicted": "cursive", "predicted_alt": "running", "confidence": 0.91, "margin": 0.82},
        {"crop": 200, "cut": 2, "revision": 0, "input_style": 2, "rank": 2, "reason": "unassessed", "predicted": "ming", "predicted_alt": "regular", "confidence": 0.55, "margin": 0.10},
    ]
    groups, new_rows = style_queue.build_sql_groups("style-new", "b1", "v3/styles/b1/style-new/manifest.json", 123456, rows)
    assert new_rows == 2
    for g in groups:
        db.executescript("\n".join(g))

    assert db.execute("SELECT value FROM site WHERE key='style_queue_run'").fetchone() == ("style-new",)
    assert db.execute("SELECT id, status FROM style_runs").fetchall() == [("style-new", "ready")]
    assert db.execute("SELECT crop, rank, predicted FROM style_queue ORDER BY rank").fetchall() == [
        (100, 1, "cursive"),
        (200, 2, "ming"),
    ]
    # Confirm zero secondary indexes on style_queue
    assert db.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='style_queue' AND sql IS NOT NULL").fetchall() == []
    # Confirm run digest changes when cut/revision/confidence changes (prevents stale SQL reuse)
    d1 = style_queue.compute_run_digest("b1", ["v0.7"], rows, {}, max_queue=20000, max_per_book=100, max_confidence=0.85)
    rows_changed = [{**rows[0], "revision": 2}, rows[1]]
    d2 = style_queue.compute_run_digest("b1", ["v0.7"], rows_changed, {}, max_queue=20000, max_per_book=100, max_confidence=0.85)
    assert d1 != d2
