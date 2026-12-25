from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

import pyarrow.parquet as pq
import pytest

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_atlas_index as exp


def _make_local_mirror(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    (out / "pages").mkdir(parents=True)
    db = sqlite3.connect(out / "atlas.sqlite")
    db.executescript(
        """
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, title TEXT);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, book INTEGER NOT NULL, rev INTEGER NOT NULL);
        CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE, head INTEGER);
        CREATE TABLE codes(field TEXT NOT NULL, code INTEGER NOT NULL, key TEXT NOT NULL, PRIMARY KEY(field, code));
        CREATE TABLE crops(id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, book INTEGER NOT NULL, char INTEGER, category INTEGER, state INTEGER NOT NULL);
        CREATE TABLE reviews(crop INTEGER PRIMARY KEY, x INTEGER, y INTEGER, w INTEGER, h INTEGER);

        INSERT INTO books VALUES (1, 'codh-tensho:TE00039', '說文解字'), (2, 'guangyun-chongxiu:1', '廣韻卷一');
        INSERT INTO pages VALUES
            (10, 'codh-tensho:TE00039:p0002', 1, 1),
            (11, 'corpus:gy-chongxiu:guangyun-chongxiu:1:0', 2, 1);
        INSERT INTO graphemes VALUES (1, '說', 1), (2, '説', 1), (3, '東', 3);
        INSERT INTO codes VALUES ('state', 0, 'pending'), ('state', 1, 'confirmed'), ('category', 1, 'seal'), ('category', 2, 'kanji');
        """
    )
    c1 = (10 << exp.PAGE_SHIFT) + 0
    c2 = (10 << exp.PAGE_SHIFT) + 1
    c3 = (11 << exp.PAGE_SHIFT) + 0
    db.executemany(
        "INSERT INTO crops VALUES (?, ?, ?, ?, ?, ?)",
        [
            (c1, 0, 1, 2, 1, 1),
            (c2, 0, 1, None, 1, 0),  # unlabelled crop kept per 寧濫毋缺
            (c3, 1, 2, 3, 2, 1),
        ],
    )
    db.execute("INSERT INTO reviews VALUES (?, 11, 22, 33, 44)", (c1,))
    db.commit()
    db.close()

    photo = "/atlas/media/" + "a" * 64 + ".webp"
    bundle10 = {
        "key": "codh-tensho:TE00039:p0002",
        "book": 1,
        "rev": 1,
        "page": {"page_number": 2, "width": 2400, "height": 2000, "photo": photo, "licence": "PD"},
        "crops": [
            {"slot": 0, "id": "te:0", "line_id": "l1", "box": {"x": 1, "y": 2, "w": 3, "h": 4}, "image": "/atlas/media/c1.webp"},
            {"slot": 1, "id": "te:1", "line_id": "l2", "box": {"x": 5, "y": 6, "w": 7, "h": 8}, "image": "/atlas/media/c2.webp"},
        ],
    }
    (out / "pages" / "10-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle10).encode("utf-8")))

    bundle11 = {
        "key": "corpus:gy-chongxiu:guangyun-chongxiu:1:0",
        "book": 2,
        "rev": 1,
        "page": None,
        "crops": [{"slot": 0, "id": "gy:0", "record_place": ["packs/gy.bin", 0, 100]}],
    }
    (out / "pages" / "11-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle11).encode("utf-8")))

    rec_db = sqlite3.connect(out / "records.sqlite")
    rec_db.execute("CREATE TABLE records(object TEXT, offset INTEGER, size INTEGER, text TEXT NOT NULL, PRIMARY KEY(object, offset, size))")
    rec_db.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?)",
        (
            "packs/gy.bin",
            0,
            100,
            json.dumps(
                {
                    "id": "gy:0",
                    "char": "東",
                    "licence": "PD",
                    "source": {"page_id": "guangyun-chongxiu:12", "line_id": "gy:l1"},
                    "box": {"x": 100, "y": 200, "w": 50, "h": 60},
                    "image": "/atlas/media/c3.webp",
                }
            ),
        ),
    )
    rec_db.commit()
    rec_db.close()
    return out


def test_export_atlas_index_streams_paged_and_corpus_crops(tmp_path: Path) -> None:
    out_dir = _make_local_mirror(tmp_path)
    src = exp.LocalSource(out_dir)
    try:
        release = exp.export_atlas_index(src, tmp_path / "dist", "2026-12-07")
    finally:
        src.close()

    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 2
    assert manifest["script"] == "atlas"
    assert manifest["counts"]["crops"] == 3
    assert manifest["counts"]["checked"] == 2
    assert manifest["counts"]["books"] == 2
    assert manifest["counts"]["distinct_chars"] == 2

    with gzip.open(release / "atlas-index-2026-12-07.tsv.gz", "rt", encoding="utf-8") as f:
        lines = [line.rstrip("\n") for line in f]
    assert lines[0] == "\t".join(exp.TSV_COLUMNS)
    assert len(lines) == 4

    table = pq.read_table(release / "atlas-index-2026-12-07.parquet")
    rows = table.to_pylist()
    assert len(rows) == 3
    # Live redrawn box (11,22,33,44) and grapheme head '說' override bundle box.
    assert rows[0]["char"] == "説"
    assert rows[0]["head"] == "說"
    assert (rows[0]["x"], rows[0]["y"], rows[0]["w"], rows[0]["h"]) == (11, 22, 33, 44)
    assert rows[0]["page_width"] == 2400
    assert rows[0]["bbox_status"] == "machine_predicted"
    assert rows[0]["bbox_version"] == "legacy"
    # Unlabelled crop kept (寧濫毋缺).
    assert rows[1]["char"] == ""
    # Corpus crop resolved from pack record.
    assert rows[2]["char"] == "東"
    assert rows[2]["page_id"] == "guangyun-chongxiu:12"
    assert rows[2]["page_number"] == 12
    assert rows[2]["kind"] == "corpus"


def test_export_atlas_index_emits_field_provenance_and_locks(tmp_path: Path) -> None:
    out_dir = _make_local_mirror(tmp_path)
    db = sqlite3.connect(out_dir / "atlas.sqlite")
    db.executescript(
        """
        ALTER TABLE crops ADD COLUMN bbox_run INTEGER;
        ALTER TABLE crops ADD COLUMN grapheme_run INTEGER;
        ALTER TABLE crops ADD COLUMN form_run INTEGER;
        ALTER TABLE crops ADD COLUMN style_run INTEGER;
        CREATE TABLE model_versions(id INTEGER PRIMARY KEY, stage TEXT NOT NULL, version TEXT NOT NULL, artifact_sha256 TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
        CREATE TABLE pipeline_runs(id INTEGER PRIMARY KEY, model_version INTEGER NOT NULL, recipe_hash TEXT NOT NULL DEFAULT '', code_commit TEXT NOT NULL DEFAULT '', source TEXT, started_at INTEGER NOT NULL, finished_at INTEGER);
        CREATE TABLE crop_field_locks(crop INTEGER NOT NULL, field INTEGER NOT NULL, cut INTEGER NOT NULL, revision INTEGER NOT NULL, verified_value TEXT, actor TEXT NOT NULL, submission TEXT, at INTEGER NOT NULL, PRIMARY KEY(crop, field)) WITHOUT ROWID;
        INSERT INTO model_versions(id, stage, version, created_at) VALUES (1, 'cutter', 'cutter-v2', 100), (2, 'style', 'style-v1', 100);
        INSERT INTO pipeline_runs(id, model_version, started_at) VALUES (10, 1, 100), (20, 2, 100);
        """
    )
    c1 = (10 << exp.PAGE_SHIFT) + 0
    db.execute("UPDATE crops SET bbox_run=10, style_run=20 WHERE id=?", (c1,))
    db.execute("INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,at) VALUES(?,1,0,0,'\"説\"','u1',100)", (c1,))
    db.commit()
    db.close()

    src = exp.LocalSource(out_dir)
    try:
        release = exp.export_atlas_index(src, tmp_path / "dist", "2026-12-08")
    finally:
        src.close()

    rows = pq.read_table(release / "atlas-index-2026-12-08.parquet").to_pylist()
    assert rows[0]["bbox_status"] == "machine_predicted"
    assert rows[0]["grapheme_status"] == "human_verified"
    assert rows[0]["form_status"] == "machine_predicted"
    assert rows[0]["style_status"] == "machine_predicted"
    assert rows[0]["bbox_version"] == "cutter-v2"
    assert rows[0]["grapheme_version"] == "legacy"
    assert rows[0]["style_version"] == "style-v1"


def test_select_retained_versions_keeps_four_weekly_and_twelve_monthly() -> None:
    versions = [
        "2026-12-27", "2026-12-20", "2026-12-13", "2026-12-06",
        "2026-11-29", "2026-11-01", "2026-10-04", "2025-11-02",
    ]
    kept = exp.select_retained_versions(versions, weekly_keep=4, monthly_keep=2)
    assert "2026-12-27" in kept
    assert "2026-12-06" in kept
    assert "2026-11-01" in kept  # first of 2026-11
    assert "2026-11-29" not in kept
    assert "2026-10-04" not in kept


def test_coalesce_ranges_merges_adjacent_pointers() -> None:
    ranges = exp.coalesce_ranges([("p.bin", 0, 100), ("p.bin", 200, 100), ("p.bin", 5_000_000, 50)])
    assert len(ranges) == 2
    assert ranges[0][:3] == ("p.bin", 0, 300)
    assert ranges[1][:3] == ("p.bin", 5_000_000, 5_000_050)


def test_cloud_source_fetch_bundle_accepts_both_gzip_and_auto_decompressed_json() -> None:
    payload = {"key": "p:1", "crops": [{"slot": 0}]}
    raw_json = json.dumps(payload).encode("utf-8")
    raw_gzip = gzip.compress(raw_json)

    class FakeR2:
        def __init__(self, data: bytes):
            self.data = data

        def get_bytes(self, key: str, **_kwargs):
            return self.data

        def close(self):
            pass

    class FakeD1:
        def close(self):
            pass

    assert exp.CloudSource(FakeD1(), FakeR2(raw_json)).fetch_bundle(1, 1) == payload
    assert exp.CloudSource(FakeD1(), FakeR2(raw_gzip)).fetch_bundle(1, 1) == payload


@pytest.mark.parametrize("code, held, stores", [(3, "", ["b2"]), (0, "manifest.json\n", ["b2", "r2"])])
def test_a_release_sent_again_replaces_the_copy_the_site_reads_first(tmp_path, monkeypatch, code, held, stores):
    manifest = {"version": "2026-12-25", "title": "Index", "content_sha256": "new", "counts": {}, "files": []}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(exp, "fetch_r2_index", lambda remote, bucket: {"datasets": {"kana": {"latest": "2026-12-20"}}})

    class Listed:
        returncode, stdout, stderr = code, held, ""

    monkeypatch.setattr("publish_open_dataset.subprocess.run", lambda *a, **kw: Listed())
    sent = []
    monkeypatch.setattr(exp, "_rclone", lambda *args, check=True: sent.append(args[-1]))
    assert exp.publish_atlas_to_r2(tmp_path)
    assert [to.split(":")[0] for to in sent if to.endswith("/2026-12-25/manifest.json")] == stores
    assert sent[-1] == "r2:glyph-atlas/datasets/index.json"


def test_an_index_that_cannot_be_read_stops_the_publish(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "2026-12-25"}))

    class Refused:
        returncode, stdout, stderr = 1, "", "503 Service Unavailable"

    monkeypatch.setattr("publish_open_dataset.subprocess.run", lambda *a, **kw: Refused())
    with pytest.raises(RuntimeError, match="failed"):
        exp.publish_atlas_to_r2(tmp_path)
