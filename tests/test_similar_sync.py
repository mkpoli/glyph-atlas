"""Tests for the continuous atlas-v3 similarity sync pipeline."""
from __future__ import annotations

import fcntl
import gzip
import json
import sqlite3
import struct
import threading
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from glyph_atlas import similar_sync


def _make_atlas_out(tmp_path: Path, pages: dict[int, tuple[int, list[dict]]],
                    crops: list[tuple[int, int, int | None]], graphemes: dict[int, str],
                    pending: int = 0) -> Path:
    out = tmp_path / "atlas-out"
    (out / "pages").mkdir(parents=True, exist_ok=True)
    (out / "mirror.lock").touch()

    adb = sqlite3.connect(out / "atlas.sqlite")
    adb.execute("CREATE TABLE IF NOT EXISTS graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL)")
    adb.execute("CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY, rev INTEGER NOT NULL)")
    adb.execute("CREATE TABLE IF NOT EXISTS crops(id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, char INTEGER)")
    adb.execute("DELETE FROM graphemes")
    adb.execute("DELETE FROM pages")
    adb.execute("DELETE FROM crops")
    adb.executemany("INSERT INTO graphemes VALUES(?, ?)", graphemes.items())
    adb.executemany("INSERT INTO pages VALUES(?, ?)", [(pid, rev) for pid, (rev, _) in pages.items()])
    adb.executemany("INSERT INTO crops VALUES(?, ?, ?)", crops)
    adb.commit()
    adb.close()

    mdb = sqlite3.connect(out / "mirror.sqlite")
    mdb.execute("CREATE TABLE IF NOT EXISTS ids(text TEXT PRIMARY KEY, id INTEGER UNIQUE)")
    mdb.execute("CREATE TABLE IF NOT EXISTS pending(id INTEGER PRIMARY KEY)")
    mdb.execute("DELETE FROM ids")
    mdb.execute("DELETE FROM pending")
    for pid, (rev, entries) in pages.items():
        (out / "pages" / f"{pid}-{rev}.json.gz").write_bytes(
            gzip.compress(json.dumps({"key": f"p:{pid}", "rev": rev, "crops": entries}).encode())
        )
        for entry in entries:
            cid = (pid << 24) | int(entry["slot"])
            mdb.execute("INSERT OR REPLACE INTO ids VALUES(?, ?)", (entry["id"], cid))
    for i in range(pending):
        mdb.execute("INSERT INTO pending VALUES(?)", (i + 1,))
    mdb.commit()
    mdb.close()
    return out


def _plain_shard(entries: dict[int, tuple[list[tuple[int, int]], list[tuple[int, int]]]], k: int) -> bytes:
    """The shard format written out one neighbour at a time."""
    offsets, payload = [], b""
    for _, lists in sorted(entries.items()):
        offsets.append(len(payload))
        payload += bytes(len(found) for found in lists)
        payload += b"".join(struct.pack("<Qh", *neighbour) for found in lists for neighbour in found)
    offsets.append(len(payload))
    return (struct.pack("<4sIHH", b"GAS1", len(entries), k, 0) + struct.pack(f"<{len(entries)}Q", *sorted(entries))
            + struct.pack(f"<{len(offsets)}I", *offsets) + payload)


def test_encode_bin_shard_writes_the_format_neighbour_by_neighbour():
    rng = np.random.default_rng(7)
    crops = rng.choice(1 << 40, 60, replace=False).astype(np.int64) + 1
    crops[0] = (1 << 52) + 42
    lists = []
    for _ in range(2):
        ids = rng.integers(1, 1 << 53, (60, 6), dtype=np.uint64)
        scores = rng.integers(-1000, 1001, (60, 6), dtype=np.int16)
        ids[rng.random((60, 6)) < 0.2] = 0
        scores[rng.random((60, 6)) < 0.2] = similar_sync.EMPTY_SCORE
        ids[:3] = 0
        lists.append((ids, scores))
    for k in (4, 6):
        entries = {
            int(crop): tuple(
                [(int(i), int(s)) for i, s in zip(ids[row, :k], scores[row, :k], strict=True)
                 if i and s > similar_sync.EMPTY_SCORE]
                for ids, scores in lists
            )
            for row, crop in enumerate(crops)
        }
        assert similar_sync.encode_bin_shard(crops, *lists, k=k) == _plain_shard(entries, k)


def test_encode_bin_shard_refuses_a_list_longer_than_a_byte_can_count():
    lists = np.arange(1, 257, dtype=np.uint64)[None], np.full((1, 256), 500, dtype=np.int16)
    with pytest.raises(ValueError, match="longer than the format"):
        similar_sync.encode_bin_shard(np.array([1]), lists, lists, k=256)
    shard = similar_sync.encode_bin_shard(np.array([1]), lists, lists, k=255)
    assert shard[28:30] == b"\xff\xff"  # after the header, one crop id and two offsets


def test_encode_bin_shard_is_deterministic_and_preserves_53bit_ids():
    big_id = (1 << 52) + 42
    cid1 = (1 << 24) | 1
    crops = np.array([big_id, cid1])
    similar = np.array([[cid1], [big_id]], dtype=np.uint64), np.array([[912], [912]], dtype=np.int16)
    differently = np.array([[0], [big_id]], dtype=np.uint64), np.array([[similar_sync.EMPTY_SCORE], [500]], dtype=np.int16)
    raw1 = similar_sync.encode_bin_shard(crops, similar, differently, k=20)
    raw2 = similar_sync.encode_bin_shard(crops[::-1], *((i[::-1], s[::-1]) for i, s in (similar, differently)), k=20)
    assert raw1 == raw2
    assert similar_sync.compress_deterministic(raw1) == similar_sync.compress_deterministic(raw2)

    magic, count, k, flags = struct.unpack_from("<4sIHH", raw1, 0)
    assert (magic, count, k, flags) == (b"GAS1", 2, 20, 0)
    id0, id1 = struct.unpack_from("<QQ", raw1, 12)
    assert (id0, id1) == (cid1, big_id)


def test_snapshot_respects_lock_and_pending_and_tracks_changes(tmp_path):
    cid0 = (1 << 24) | 0
    cid1 = (1 << 24) | 1
    cid2 = (1 << 24) | 2
    pages = {
        1: (1, [
            {"slot": 0, "id": "ex:0", "image": "/atlas/media/aaa.webp"},
            {"slot": 1, "id": "ex:1", "image": "/atlas/media/bbb.webp"},
        ]),
    }
    atlas_out = _make_atlas_out(tmp_path, pages, [(cid0, 0, 1), (cid1, 0, 2)], {1: "字", 2: "宇"})
    store = tmp_path / "store"
    enc = "e" * 64

    # Exclusive lock on mirror.lock skips snapshot cleanly
    with open(atlas_out / "mirror.lock", "r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert similar_sync.snapshot(store, atlas_out, encoder=enc) == {"skipped": "mirror_locked"}
        fcntl.flock(fh, fcntl.LOCK_UN)

    # Non-empty pending table skips snapshot cleanly
    _make_atlas_out(tmp_path, pages, [(cid0, 0, 1), (cid1, 0, 2)], {1: "字", 2: "宇"}, pending=1)
    assert similar_sync.snapshot(store, atlas_out, encoder=enc)["skipped"] == "publish_pending"

    # Normal initial snapshot
    _make_atlas_out(tmp_path, pages, [(cid0, 0, 1), (cid1, 0, 2)], {1: "字", 2: "宇"}, pending=0)
    s1 = similar_sync.snapshot(store, atlas_out, encoder=enc, now=100.0)
    assert s1 == {"live": 2, "changed_pages": 1, "added": 2, "updated_label": 0, "recut": 0, "revived": 0, "retired": 0}
    db = similar_sync.open_inventory(store)
    assert db.execute("SELECT page_id, image_key FROM crops WHERE crop_id=?", (cid0,)).fetchone() == (1, "aaa")
    assert similar_sync._get_meta(db, "last_live_count") == "2"
    db.close()

    # Mark both embedded so we can test relabel vs recut vs retire
    db = similar_sync.open_inventory(store)
    db.execute("UPDATE crops SET vector_row=0, dirty_vec=0, dirty_nb=0, dirty_pub=0 WHERE crop_id=?", (cid0,))
    db.execute("UPDATE crops SET vector_row=1, dirty_vec=0, dirty_nb=0, dirty_pub=0 WHERE crop_id=?", (cid1,))
    db.commit()
    db.close()

    # Relabel cid0 (no recut), recut cid1 (new image key), add cid2
    pages2 = {
        1: (2, [
            {"slot": 0, "id": "ex:0", "image": "/atlas/media/aaa.webp"},
            {"slot": 1, "id": "ex:1", "image": "/atlas/media/bbb_recut.webp"},
            {"slot": 2, "id": "ex:2", "image": "/atlas/media/ccc.webp"},
        ]),
    }
    _make_atlas_out(tmp_path, pages2, [(cid0, 0, 2), (cid1, 0, 2), (cid2, 0, 1)], {1: "字", 2: "宇"})
    s2 = similar_sync.snapshot(store, atlas_out, encoder=enc, now=200.0)
    assert (s2["added"], s2["updated_label"], s2["recut"], s2["retired"]) == (1, 1, 1, 0)

    db = similar_sync.open_inventory(store)
    r0 = db.execute("SELECT dirty_vec, dirty_nb, label FROM crops WHERE crop_id=?", (cid0,)).fetchone()
    r1 = db.execute("SELECT dirty_vec, dirty_nb, vector_row FROM crops WHERE crop_id=?", (cid1,)).fetchone()
    db.close()
    assert r0 == (0, 1, "宇"), "relabel must not require re-embedding"
    assert r1 == (1, 1, None), "recut must clear vector_row and mark dirty_vec"

    # Retire cid2
    _make_atlas_out(tmp_path, pages2, [(cid0, 0, 2), (cid1, 0, 2)], {1: "字", 2: "宇"})
    s3 = similar_sync.snapshot(store, atlas_out, encoder=enc, now=300.0)
    assert s3["retired"] == 1 and s3["changed_pages"] == 0


def test_snapshot_follows_a_record_to_another_pack(tmp_path):
    cid, store = 1 << 24, tmp_path / "store"

    def scan(rev: int, pack: str):
        pages = {1: (rev, [{"slot": 0, "id": "ex:0", "record_place": [pack, 5, 10]}])}
        similar_sync.snapshot(store, _make_atlas_out(tmp_path, pages, [(cid, 1, None)], {}), encoder="e" * 64)
        db = similar_sync.open_inventory(store)
        row = db.execute("SELECT record_pack, image_key, dirty_vec FROM crops").fetchone()
        return db, row

    db, row = scan(1, "packs/a.bin")
    assert row == ("packs/a.bin", None, 1)
    db.execute("UPDATE crops SET image_key='k', vector_row=0, dirty_vec=0")
    db.commit()
    db.close()
    # The record moved: the key read from it and the vector stay.
    db, row = scan(2, "packs/b.bin")
    assert row == ("packs/b.bin", "k", 0)
    # A store that never followed records reads the pages it knows once more.
    db.execute("UPDATE crops SET record_pack='packs/a.bin'")
    db.execute("DELETE FROM meta WHERE key='follows_records'")
    db.commit()
    db.close()
    db, row = scan(2, "packs/b.bin")
    assert row[0] == "packs/b.bin"
    db.close()


@pytest.mark.parametrize("fresh", [True, False])
def test_a_stopped_first_reading_goes_on_where_it_stopped(tmp_path, monkeypatch, fresh):
    store, crops = tmp_path / "store", [((page << 24), 1, None) for page in range(1, 6)]

    def out(pack: str, revs: dict[int, int]) -> Path:
        return _make_atlas_out(tmp_path, {page: (rev, [{"slot": 0, "id": f"ex:{page}", "record_place": [pack, 5, 10]}])
                                          for page, rev in revs.items()}, crops, {})

    revs = dict.fromkeys(range(1, 6), 1)
    if not fresh:
        similar_sync.snapshot(store, out("packs/a.bin", revs), encoder="e" * 64)
        db = similar_sync.open_inventory(store)
        db.execute("DELETE FROM meta WHERE key='follows_records'")
        db.commit()
        db.close()

    read, whole = [], similar_sync._read_page_bundle_entries

    def stops_at_four(args):
        read.append(args[1])
        if args[1] == 4:
            raise KeyboardInterrupt
        return whole(args)

    monkeypatch.setattr(similar_sync, "_read_page_bundle_entries", stops_at_four)
    with pytest.raises(KeyboardInterrupt):
        similar_sync.snapshot(store, out("packs/b.bin", revs), encoder="e" * 64, page_batch=1, workers=1)
    assert read == [1, 2, 3, 4]

    # Page 2 is published again meanwhile.
    read.clear()
    monkeypatch.setattr(similar_sync, "_read_page_bundle_entries", lambda args: read.append(args[1]) or whole(args))
    atlas_out = out("packs/b.bin", revs | {2: 2})
    similar_sync.snapshot(store, atlas_out, encoder="e" * 64, page_batch=1, workers=1)
    assert read == [2, 4, 5]
    db = similar_sync.open_inventory(store)
    assert db.execute("SELECT DISTINCT record_pack FROM crops").fetchall() == [("packs/b.bin",)]
    assert db.execute("SELECT count(*) FROM crops WHERE status='active'").fetchone() == (5,)
    assert db.execute("SELECT 1 FROM meta WHERE key='reread_to'").fetchone() is None
    db.close()
    read.clear()
    similar_sync.snapshot(store, atlas_out, encoder="e" * 64)
    assert read == []


def test_snapshot_refuses_inventory_with_wrong_page_ids(tmp_path):
    cid = (1 << 24) | 0
    pages = {1: (1, [{"slot": 0, "id": "ex:0", "image": "/atlas/media/aaa.webp"}])}
    atlas_out = _make_atlas_out(tmp_path, pages, [(cid, 0, None)], {})
    store = tmp_path / "store"
    similar_sync.snapshot(store, atlas_out, encoder="e" * 64, now=100.0)
    db = similar_sync.open_inventory(store)
    db.execute("UPDATE crops SET page_id=1024 WHERE crop_id=?", (cid,))
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="rebuild the store"):
        similar_sync.snapshot(store, atlas_out, encoder="e" * 64, now=200.0)


def test_bootstrap_incremental_neighbours_and_base_delta_publish(tmp_path, monkeypatch):
    cids = [(1 << 24) | i for i in range(6)]
    enc = "a" * 64
    pages = {
        1: (1, [{"slot": i, "id": f"ex:{i}", "image": f"/atlas/media/k{i}.webp"} for i in range(5)]),
    }
    atlas_out = _make_atlas_out(
        tmp_path, pages,
        [(cids[0], 0, 1), (cids[1], 0, 1), (cids[2], 0, 2), (cids[3], 0, 1), (cids[4], 0, None)],
        {1: "字", 2: "宇"},
    )
    store = tmp_path / "store"
    similar_sync.snapshot(store, atlas_out, encoder=enc, now=1000.0)

    # Create legacy revision containing ex:0..ex:4 plus an unmapped ex:gone
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    angles = [0.0, 0.05, 0.10, 1.0, 1.05, 2.0]
    vecs = np.array([[np.cos(a), np.sin(a)] for a in angles], dtype=np.float16)
    np.save(legacy / "vectors.npy", vecs)
    pq.write_table(pa.table({"id": [f"ex:{i}" for i in range(5)] + ["ex:gone"]}), legacy / "units.parquet")
    (legacy / "manifest.json").write_text(json.dumps({"encoder": enc}))

    boot = similar_sync.bootstrap_legacy(store, [legacy], encoder=enc)
    assert boot == {"reused": 5, "remaining": 0}

    # Full neighbour pass on CPU
    nb1 = similar_sync.update_neighbours(store, k=2, block=2, gallery=3, device="cpu")
    assert nb1["mode"] == "full" and nb1["updated"] == 5

    # Mock rclone calls to verify base -> debounced -> delta -> prune lifecycle
    uploads: list[tuple[str, str]] = []
    pointers: list[dict] = []
    purged: list[str] = []
    monkeypatch.setattr(similar_sync, "_rclone_upload", lambda d, r: uploads.append((str(d), r)))
    monkeypatch.setattr(similar_sync, "_rclone_put_json", lambda p, r, t: pointers.append(p))
    monkeypatch.setattr(similar_sync.subprocess, "run", lambda cmd, **kw: purged.append(cmd[-1]) if cmd[:2] == ["rclone", "purge"] else None)

    pub1 = similar_sync.publish(store, k=2, min_delta=2, now=1000.0)
    assert pub1["published"] and pub1["mode"] == "base"
    assert pointers[-1]["format"] == "bin-v1" and "delta" not in pointers[-1]

    # Add a 6th crop very close to cids[0] (angle 0.01) and run incremental neighbours
    pages2 = {
        1: (2, [{"slot": i, "id": f"ex:{i}", "image": f"/atlas/media/k{i}.webp"} for i in range(6)]),
    }
    _make_atlas_out(
        tmp_path, pages2,
        [(cids[0], 0, 1), (cids[1], 0, 1), (cids[2], 0, 2), (cids[3], 0, 1), (cids[4], 0, None), (cids[5], 0, 2)],
        {1: "字", 2: "宇"},
    )
    similar_sync.snapshot(store, atlas_out, encoder=enc, now=2000.0)
    # Append vector for cids[5] directly
    row5 = similar_sync._append_vectors(store, np.array([[np.cos(0.01), np.sin(0.01)]], dtype=np.float16))
    db = similar_sync.open_inventory(store)
    db.execute("UPDATE crops SET vector_row=?, dirty_vec=0, dirty_nb=1, dirty_pub=1 WHERE crop_id=?", (row5, cids[5]))
    db.commit()
    db.close()

    nb2 = similar_sync.update_neighbours(store, k=2, block=2, gallery=3, device="cpu")
    assert nb2["mode"] == "incremental" and nb2["updated"] == 1 and nb2["reverse_updated"] > 0

    # Verify cids[0] now has cids[5] as its top neighbour in the local exact array!
    paths = similar_sync._neighbour_paths(store)
    sim_ids = np.memmap(paths["sim_ids"], dtype=np.uint64, mode="r", shape=(6, 2))
    assert int(sim_ids[0, 0]) == cids[5]

    # 1 dirty crop is below min_delta=2 and within 24h -> debounced!
    pub_debounced = similar_sync.publish(store, k=2, min_delta=2, rebase_fraction=0.5, now=2100.0)
    assert pub_debounced["published"] is False and pub_debounced["reason"] == "debounced"

    # Force publish -> delta mode (keeps base untouched!)
    pub_delta = similar_sync.publish(store, k=2, min_delta=2, rebase_fraction=0.5, force=True, now=2200.0)
    assert pub_delta["published"] and pub_delta["mode"] == "delta"
    assert "delta" in pointers[-1] and pointers[-1]["base"]["revision"] == pub1["revision"]

    # An expired version stays unless pruning is asked for; the version in use always stays
    later = {"k": 2, "min_delta": 2, "force_rebase": True}
    kept = similar_sync.publish(store, now=2200.0 + 3 * 86400, **later)
    assert kept["prunable"] == [pub_delta["revision"].split("+")[1]] and purged == []
    gone = similar_sync.publish(store, now=2200.0 + 6 * 86400, prune=True, **later)
    assert pub_delta["revision"].split("+")[1] in gone["pruned"] and len(purged) == len(gone["pruned"])
    assert not any(gone["revision"] in name for name in purged)

    # Gallery shrinkage >1% refuses to publish
    db = similar_sync.open_inventory(store)
    db.execute("UPDATE crops SET status='retired' WHERE crop_id IN (?, ?)", (cids[3], cids[4]))
    db.commit()
    db.close()
    with pytest.raises(RuntimeError, match="gallery shrank"):
        similar_sync.publish(store, k=2, force=True, now=2300.0)

    # Low coverage (<40% of live crops) refuses to publish even on an initial base
    db = similar_sync.open_inventory(store)
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('last_live_count', '1000')")
    db.commit()
    db.close()
    with pytest.raises(RuntimeError, match="covers <40%"):
        similar_sync.publish(store, k=2, force=True, now=2400.0)


def _embed(store: Path, vectors: np.ndarray, labels: list[str | None], first: int) -> None:
    """Add crops to the store as the embedding step leaves them: a vector, and waiting for neighbours."""
    db = similar_sync.open_inventory(store)
    row = similar_sync._append_vectors(store, vectors)
    similar_sync._set_meta(db, "dim", str(vectors.shape[1]))
    db.executemany(
        """INSERT INTO crops(crop_id, page_id, kind, label, vector_row, status, dirty_vec, dirty_nb, dirty_pub, updated_at)
           VALUES(?, 1, 0, ?, ?, 'active', 0, 1, 1, 0)""",
        [((1 << 24) | (first + i), label, row + i) for i, label in enumerate(labels)],
    )
    db.commit()
    db.close()


def _scores(store: Path, k: int) -> list[np.ndarray]:
    paths = similar_sync._neighbour_paths(store)
    return [np.fromfile(paths[name], dtype=np.int16).reshape(-1, k) for name in ("sim_scores", "diff_scores")]


def test_a_backlog_publishes_once_in_twenty_hours_and_at_once_when_done(tmp_path, monkeypatch):
    store, hour = tmp_path / "store", 3600.0
    vectors = np.random.default_rng(1).normal(size=(100, 4)).astype(np.float16)
    modes = []
    monkeypatch.setattr(similar_sync, "_rclone_upload", lambda *args: None)
    monkeypatch.setattr(similar_sync, "_rclone_put_json", lambda pointer, *args: modes.append("delta" if "delta" in pointer else "base"))

    def embed(first: int, count: int) -> None:
        _embed(store, vectors[first:first + count], ["字"] * count, first)
        similar_sync.update_neighbours(store, k=2, device="cpu")

    def change(sql: str) -> None:
        db = similar_sync.open_inventory(store)
        db.execute(sql)
        db.commit()
        db.close()

    def publish(at: float, **options) -> str | None:
        return similar_sync.publish(store, k=2, now=at * hour, **options).get("reason")

    embed(0, 60)
    change("INSERT INTO crops(crop_id, page_id, kind, updated_at) VALUES(1, 1, 0, 0)")
    assert publish(1000) is None and modes == ["base"]

    # A tenth of the crops is new, which alone would call for a new base.
    embed(60, 10)
    assert publish(1006) == "backlog" and publish(1019.9) == "backlog"
    assert publish(1020) is None and modes == ["base", "base"]
    embed(70, 1)
    assert publish(1026) == "backlog"
    assert publish(1026, force=True) is None and modes[2:] == ["delta"]
    embed(71, 1)
    assert publish(1027, dry_run=True) == "backlog"
    db = similar_sync.open_inventory(store)
    assert not similar_sync._get_meta(db, "held_back")
    db.close()
    assert publish(1027) == "backlog"

    # A crop whose image could not be read keeps waiting, but is no backlog; the rest goes out at once.
    change("UPDATE crops SET tried_at=5 WHERE crop_id=1")
    assert publish(1028) is None and modes[3:] == ["delta"]

    # After that the usual rules hold again: a few changes of the day wait for more.
    embed(72, 1)
    change(f"UPDATE crops SET updated_at={1030 * hour}")
    assert publish(1034) == "debounced"

    # With the clock set back the usual rules decide, or nothing would go out until it caught up.
    change("UPDATE crops SET tried_at=NULL WHERE crop_id=1")
    assert publish(1040) == "backlog" and publish(900) == "debounced"


def test_neighbours_saved_in_parts_equal_one_full_pass(tmp_path, monkeypatch):
    rng = np.random.default_rng(7)
    vectors = rng.normal(size=(300, 8))
    vectors = (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float16)
    labels = [None if i % 11 == 0 else "字宇学"[i % 3] for i in range(300)]
    parts, whole = tmp_path / "parts", tmp_path / "whole"
    run = {"k": 5, "block": 16, "gallery": 70, "device": "cpu"}

    _embed(parts, vectors[:200], labels[:200], 0)
    similar_sync.update_neighbours(parts, **run)
    _embed(parts, vectors[200:], labels[200:], 200)
    clock = iter(range(1000))
    monkeypatch.setattr(similar_sync.time, "time", lambda: next(clock))
    waiting = []
    for _ in range(9):
        begun = next(clock)
        result = similar_sync.update_neighbours(parts, save_every=2, deadline=begun + 3, **run)
        waiting.append(result["remaining"])
        if not result["remaining"]:
            break
    assert waiting[0] > waiting[1] > 0 and waiting[-1] == 0

    _embed(whole, vectors, labels, 0)
    assert similar_sync.update_neighbours(whole, **run)["mode"] == "full"
    for got, want in zip(_scores(parts, 5), _scores(whole, 5), strict=True):
        assert np.array_equal(got, want)


def test_an_interrupted_block_is_done_again(tmp_path, monkeypatch):
    rng = np.random.default_rng(3)
    vectors = rng.normal(size=(60, 4)).astype(np.float16)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    store, whole = tmp_path / "store", tmp_path / "whole"
    run = {"k": 4, "block": 8, "gallery": 25, "device": "cpu"}
    _embed(store, vectors, ["字", "宇"] * 30, 0)
    merge = similar_sync._Gallery.__call__
    calls = []

    def failing(self, *args):
        calls.append(1)
        if len(calls) == 4:
            raise KeyboardInterrupt
        return merge(self, *args)

    monkeypatch.setattr(similar_sync._Gallery, "__call__", failing)
    with pytest.raises(KeyboardInterrupt):
        similar_sync.update_neighbours(store, save_every=2, **run)
    # Two of the three finished blocks were saved.
    assert similar_sync.update_neighbours(store, **run)["updated"] == 60 - 16
    _embed(whole, vectors, ["字", "宇"] * 30, 0)
    similar_sync.update_neighbours(whole, **run)
    for got, want in zip(_scores(store, 4), _scores(whole, 4), strict=True):
        assert np.array_equal(got, want)


def test_nothing_is_published_while_crops_wait(tmp_path, monkeypatch):
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"")
    monkeypatch.setattr(similar_sync, "_in_child", lambda step, *args, **kwargs: {"remaining": 0})
    monkeypatch.setattr(similar_sync, "embed_pending", lambda *args, **kwargs: {})
    monkeypatch.setattr(similar_sync, "update_neighbours", lambda *args, **kwargs: {"remaining": 3})
    monkeypatch.setattr(similar_sync, "publish", lambda *args, **kwargs: pytest.fail("published"))
    result = similar_sync.tick(tmp_path / "store", tmp_path, checkpoint=checkpoint, max_minutes=1)
    assert result["publish"] == {"published": False, "reason": "neighbours_waiting", "waiting": 3}


HERE = "e" * 64 + ".bin"
WEBP = b"RIFF\x00\x00\x00\x00WEBP"


def _image_store(tmp_path: Path, monkeypatch, *, site: dict[str, int]):
    """Crops 1-6 of page 1 and their images: 1 in a local pack, 2 named by a corpus record, 3 with a pack
    that cannot be read, 4 that neither the map nor the site has, 5 with a record without an image, 6 whose
    record cannot be read. `site` gives the status the site answers for an image key."""
    import httpx

    out, work, store = tmp_path / "out", tmp_path / "work", tmp_path / "store"
    (out / "media").mkdir(parents=True)
    (work / "a" / "packs").mkdir(parents=True)
    keys = {n: str(n) * 64 for n in range(1, 5)}
    records = [json.dumps({"image": f"/atlas/media/{keys[2]}.webp"}).encode(), json.dumps({"image": None}).encode()]
    blobs = [WEBP + b"one", WEBP + b"two", *records]
    offsets = np.cumsum([0, *map(len, blobs)])
    (work / "a" / "packs" / HERE).write_bytes(b"".join(blobs))
    places = {1: [f"packs/{HERE}", int(offsets[0]), len(blobs[0])], 2: [f"packs/{HERE}", int(offsets[1]), len(blobs[1])],
              3: ["packs/gone.bin", 0, 10]}
    for n, key in keys.items():
        shard = {"objects": [places[n][0]], "keys": {key[3:]: [0, *places[n][1:]]}} if n in places else {"objects": [], "keys": {}}
        (out / "media" / f"{key[:3]}.json.gz").write_bytes(gzip.compress(json.dumps(shard).encode()))
    db = similar_sync.open_inventory(store)
    for n in range(1, 7):
        record = {2: (f"packs/{HERE}", int(offsets[2]), len(blobs[2])), 5: (f"packs/{HERE}", int(offsets[3]), len(blobs[3])),
                  6: ("packs/gone.bin", 0, 10)}.get(n, (None, None, None))
        db.execute("""INSERT INTO crops(crop_id, page_id, kind, image_key, record_pack, record_offset, record_size, updated_at)
                      VALUES(?, 1, 0, ?, ?, ?, ?, 0)""", (n, None if n in (2, 5, 6) else keys[n], *record))
    db.commit()
    db.close()

    def answer(request):
        key = Path(request.url.path).stem
        return httpx.Response(site.get(key[0], 404), content=WEBP + b"site")

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(similar_sync.subprocess, "run", lambda *args, **kwargs: similar_sync.subprocess.CompletedProcess(args, 1, "", ""))
    return store, out, work


def _embed_fakes(monkeypatch):
    from PIL import Image

    from glyph_atlas import classify, form_clusters

    class Encoder:
        size = 2

        def __init__(self, checkpoint):
            pass

        def __call__(self, pixels):
            return np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(pixels), 1))

    monkeypatch.setattr(form_clusters, "Encoder", Encoder)
    monkeypatch.setattr(classify, "preprocess", lambda image, size: np.zeros((size, size), dtype=np.uint8))
    monkeypatch.setattr(Image, "open", lambda fh: Image.new("L", (2, 2)))


def _states(store: Path) -> dict[int, tuple]:
    db = similar_sync.open_inventory(store)
    rows = db.execute("SELECT crop_id, status, dirty_vec, tried_at IS NOT NULL FROM crops ORDER BY crop_id").fetchall()
    db.close()
    return {row[0]: row[1:] for row in rows}


def test_an_unread_image_waits_and_only_an_absent_one_is_missing(tmp_path, monkeypatch):
    store, out, work = _image_store(tmp_path, monkeypatch, site={"3": 503})
    _embed_fakes(monkeypatch)
    result = similar_sync.embed_pending(store, out, checkpoint=tmp_path, work_root=work)
    assert result == {"embedded": 2, "missing_media": 2, "unread": 2, "remaining": 2}
    embedded, missing, waiting = ("active", 0, 0), ("missing_media", 0, 1), ("active", 1, 1)
    assert _states(store) == {1: embedded, 2: embedded, 3: waiting, 4: missing, 5: missing, 6: waiting}

    # An image the map places is not missing because the site does not find it for the moment.
    store2, out2, work2 = _image_store(tmp_path / "again", monkeypatch, site={})
    similar_sync.embed_pending(store2, out2, checkpoint=tmp_path, work_root=work2)
    assert _states(store2)[3] == waiting


def test_unread_crops_go_behind_the_new_ones_and_old_marks_are_looked_at_again(tmp_path, monkeypatch):
    store, out, work = _image_store(tmp_path, monkeypatch, site={"3": 503})
    _embed_fakes(monkeypatch)
    db = similar_sync.open_inventory(store)
    db.execute("UPDATE crops SET tried_at=5 WHERE crop_id=3")
    db.execute("UPDATE crops SET status='missing_media', dirty_vec=0 WHERE crop_id=1")
    db.commit()
    rows, placed = similar_sync._pending(db, 10, out / "media", 10.0)
    assert [row[0] for row in rows] == [4, 2, 5, 6, 3] and placed == {}
    db.close()
    similar_sync.embed_pending(store, out, checkpoint=tmp_path, work_root=work)
    assert _states(store)[1] == ("active", 0, 0)


def test_crops_come_in_the_order_their_images_lie_in_the_packs(tmp_path, monkeypatch):
    store, media = tmp_path / "store", tmp_path / "media"
    media.mkdir()
    places = {"aaa1": ("packs/b.bin", 50, 5), "aaa2": ("packs/a.bin", 90, 5), "bbb1": ("packs/a.bin", 10, 5),
              "bbb2": ("packs/b.bin", 0, 5), "ccc1": None}
    for prefix in ("aaa", "bbb", "ccc"):
        here = {key: place for key, place in places.items() if key.startswith(prefix) and place}
        packs = sorted({place[0] for place in here.values()})
        shard = {"objects": packs, "keys": {key[3:]: [packs.index(p[0]), *p[1:]] for key, p in here.items()}}
        (media / f"{prefix}.json.gz").write_bytes(gzip.compress(json.dumps(shard).encode()))
    db = similar_sync.open_inventory(store)
    db.executemany("INSERT INTO crops(crop_id, page_id, kind, image_key, updated_at) VALUES(?, 1, 0, ?, 0)",
                   [(1, "ccc1"), *enumerate(sorted(places)[:4], 2), (6, "bbb1")])
    db.commit()
    assert similar_sync._pending(db, 10, media, 0.0)[0] == [
        (cid, key, None, None, None) for cid, key in ((4, "bbb1"), (6, "bbb1"), (3, "aaa2"), (5, "bbb2"), (2, "aaa1"), (1, "ccc1"))]
    rows, placed = similar_sync._pending(db, 3, media, 0.0)
    assert [row[0] for row in rows] == [4, 6, 3] and placed == {key: places[key] for key in ("bbb1", "aaa2")}
    db.execute("DELETE FROM crops WHERE image_key != 'ccc1'")
    assert similar_sync._pending(db, 3, media, 0.0) == ([(1, "ccc1", None, None, None)], {})
    db.execute("DELETE FROM crops")
    assert similar_sync._pending(db, 3, media, 0.0) == ([], {})
    db.close()


def test_records_are_read_first_so_that_their_images_come_in_pack_order_too(tmp_path, monkeypatch):
    store, out, work = _image_store(tmp_path, monkeypatch, site={})
    _embed_fakes(monkeypatch)
    db = similar_sync.open_inventory(store)
    assert similar_sync._name_images(db, similar_sync._Packs(work), 10, deadline=0.0) == (0, 0)
    # As many as the run takes, counting those that have a key: 1, 3 and 4.
    assert similar_sync._name_images(db, similar_sync._Packs(work), 3) == (0, 0)
    assert similar_sync._name_images(db, similar_sync._Packs(work), 10) == (1, 1)
    assert db.execute("SELECT image_key FROM crops WHERE crop_id=2").fetchone() == ("2" * 64,)
    assert {cid: state for cid, state in _states(store).items() if cid > 4} == {5: ("missing_media", 0, 1), 6: ("active", 1, 1)}
    # The picture of 2 lies behind that of 1 in the one pack there is; 6 has had its turn in this run.
    assert [row[0] for row in similar_sync._pending(db, 10, out / "media", 0.0)[0]][:2] == [1, 2]
    assert 6 not in [row[0] for row in similar_sync._pending(db, 10, out / "media", 0.0)[0]]
    db.close()


def test_past_the_deadline_nothing_is_sorted_or_loaded(tmp_path, monkeypatch):
    store, out, work = _image_store(tmp_path, monkeypatch, site={})
    _embed_fakes(monkeypatch)
    monkeypatch.setattr(similar_sync, "_pending", lambda *args: pytest.fail("the queue was sorted"))
    before = _states(store)
    result = similar_sync.embed_pending(store, out, checkpoint=tmp_path, work_root=work, deadline=1.0)
    assert result["embedded"] == 0 and result["remaining"] == sum(state[1] for state in before.values())
    assert _states(store) == before


def test_a_lost_answer_is_asked_for_once_more(tmp_path, monkeypatch):
    import httpx

    pauses = []
    monkeypatch.setattr(similar_sync.time, "sleep", pauses.append)
    packs = similar_sync._Packs(tmp_path, remotes=("one", "two"))
    packs.links["p"], packs.making["p"] = ["first", "second"], threading.Lock()

    def ask(*answers):
        asked, left = [], list(answers)

        class Client:
            def get(self, url, headers):
                asked.append(url)
                answer = left.pop(0)
                if answer is None:
                    raise httpx.ReadTimeout("lost")
                return httpx.Response(answer, content=b"abcd")

        return packs._stretch(Client(), "p", 0, 4), asked

    assert ask(None, 206) == (b"abcd", ["first", "first"])
    assert ask(503, 206) == (b"abcd", ["first", "first"])
    assert ask(404, 206) == (b"abcd", ["first", "second"])
    assert ask(None, None, 503, None) == (None, ["first", "first", "second", "second"])
    assert pauses == [packs.PAUSE] * 4
    # Once the time of the run is up, nothing is asked for twice.
    packs.deadline = 1.0
    assert ask(None, 503) == (None, ["first", "second"])
    assert len(pauses) == 4


def test_near_parts_of_a_pack_are_read_together(tmp_path, monkeypatch):
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / HERE).write_bytes(bytes(range(100)))
    monkeypatch.setattr(similar_sync._Packs, "GAP", 10)
    monkeypatch.setattr(similar_sync._Packs, "STRETCH", 14)
    reads = []
    stretch = similar_sync._Packs._stretch
    monkeypatch.setattr(similar_sync._Packs, "_stretch",
                        lambda self, client, *part: reads.append(part) or stretch(self, client, *part))
    places = {n: (f"packs/{HERE}", offset, 5) for n, offset in enumerate((0, 8, 8, 30, 50, 60, 96))}
    got = similar_sync._Packs(tmp_path, remotes=()).read(places)
    assert got == {n: bytes(range(p[1], p[1] + 5)) for n, p in places.items() if n != 6}
    assert sorted(reads) == [(f"packs/{HERE}", *part) for part in ((0, 13), (30, 35), (50, 55), (60, 65), (96, 101))]


def test_no_image_is_asked_of_the_site_after_the_deadline(monkeypatch):
    import httpx

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(
        transport=httpx.MockTransport(lambda request: pytest.fail("asked after the deadline"))))
    assert similar_sync._fetch_from_site(["1", "2"], "https://site.example", deadline=0.0) == ({}, set())


def test_crops_not_asked_for_in_time_keep_their_place(tmp_path, monkeypatch):
    store, out, work = _image_store(tmp_path, monkeypatch, site={})
    _embed_fakes(monkeypatch)
    now = [0.0]

    def slow(*args):
        now[0] = 100.0
        return {}, set(), {}

    monkeypatch.setattr(similar_sync, "_name_images", lambda *args: (0, 0))
    monkeypatch.setattr(similar_sync, "_load_images", slow)
    monkeypatch.setattr(similar_sync.time, "time", lambda: now[0])
    similar_sync.embed_pending(store, out, checkpoint=tmp_path, work_root=work, deadline=50.0)
    assert set(_states(store).values()) == {("active", 1, 0)}


def test_laps_add_up_by_step(monkeypatch):
    clock = iter([0.0, 1.0, 3.5, 4.5])
    monkeypatch.setattr(similar_sync.time, "perf_counter", lambda: next(clock))
    laps = similar_sync._Laps()
    for step in ("read", "embed", "read"):
        laps.lap(step)
    assert str(laps) == "read 2.0s, embed 2.5s"
