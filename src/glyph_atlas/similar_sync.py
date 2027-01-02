"""Continuous, low-cost similarity pipeline sourced directly from atlas-v3.

Maintains a local incremental store (`work/similar/v3/`):
- `inventory.sqlite`: live crop membership, labels, content-addressed image fingerprints,
  append-only vector row indices, dirty flags, and publication history.
- `vectors.f16`: append-only float16 unit vectors (`N x dim`), never rewritten on update.
- `neighbours/{sim_ids.u64, sim_scores.i16, diff_ids.u64, diff_scores.i16}`: exact local
  top-k neighbour arrays updated incrementally via `new x all` GPU matmuls.

Publishes gzipped binary shards (`GAS1` / `bin-v1`) to R2 using a Base + Delta layout:
- Base (`shard_digits=3`, 4,096 shards): rewritten on catch-up, weekly, or when delta >= 5%,
  directly from local exact arrays with zero GPU work.
- Delta (`shard_digits=2`, <= 256 shards): published on debounced ticks for newly added or
  changed crops without invalidating the 24h edge cache on base shards.
"""
from __future__ import annotations

import fcntl
import gzip
import hashlib
import io
import json
import multiprocessing
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .crop_ids import PAGE_SHIFT
from .crop_ids import public_id as _public_id
from .similar import NEIGHBOURS, shard_of

BIN_MAGIC = b"GAS1"
BASE_SHARD_DIGITS = 3
DELTA_SHARD_DIGITS = 2
EMPTY_SCORE = -32768
#: A neighbour as a shard stores it.
NEIGHBOUR = np.dtype([("id", "<u8"), ("score", "<i2")])
#: Shards packed at a time. Most of the time goes to gzip, which runs beside other threads.
PACKERS = 4
#: The score of a pair that may not match, under any cosine.
NO_MATCH = -2.0
#: The floor of a list that takes no candidates, over any score.
NO_FLOOR = 1 << 20


def public_id(crop_id: int) -> str:
    """Encode an integer v3 crop id using the same Crockford base32 as `atlas3.ts`."""
    if not isinstance(crop_id, int) or crop_id <= 0:
        raise ValueError(f"invalid crop id: {crop_id!r}")
    return _public_id(crop_id)


def encode_bin_shard(crops: np.ndarray, similar: tuple[np.ndarray, np.ndarray],
                     differently: tuple[np.ndarray, np.ndarray], *, k: int = NEIGHBOURS) -> bytes:
    """One `GAS1` shard, in the order of the crop ids. `similar` and `differently` are `(ids, scores)`
    with a row of up to `k` neighbours for each crop; the score is the cosine in thousandths."""
    order = np.argsort(crops, kind="stable")
    count = len(order)
    ids = np.concatenate([similar[0][order, :k], differently[0][order, :k]], axis=1)
    scores = np.concatenate([similar[1][order, :k], differently[1][order, :k]], axis=1)
    filled = (ids > 0) & (scores > EMPTY_SCORE)
    split = similar[0][:, :k].shape[1]
    lengths = np.stack([filled[:, :split].sum(axis=1), filled[:, split:].sum(axis=1)], axis=1)

    offsets = np.zeros(count + 1, dtype=np.int64)
    np.cumsum(2 + lengths.sum(axis=1) * NEIGHBOUR.itemsize, out=offsets[1:])
    if lengths.max(initial=0) > 0xFF or offsets[-1] > 0xFFFFFFFF:
        raise ValueError("a list of neighbours, or the shard, is longer than the format can say")
    payload = np.empty(offsets[-1], dtype=np.uint8)
    is_length = np.zeros(offsets[-1], dtype=bool)
    for n in range(2):
        payload[offsets[:-1] + n] = lengths[:, n]
        is_length[offsets[:-1] + n] = True
    neighbours = np.empty(int(filled.sum()), dtype=NEIGHBOUR)
    neighbours["id"] = ids[filled]
    neighbours["score"] = scores[filled]
    payload[~is_length] = neighbours.view(np.uint8)

    header = struct.pack("<4sIHH", BIN_MAGIC, count, k, 0)
    return b"".join([header, crops[order].astype("<u8").tobytes(), offsets.astype("<u4").tobytes(), payload.tobytes()])


def compress_deterministic(raw: bytes) -> bytes:
    """Gzip with fixed mtime=0 so identical shard contents produce identical bytes."""
    return gzip.compress(raw, compresslevel=6, mtime=0)


def open_inventory(store: Path) -> sqlite3.Connection:
    store.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(store / "inventory.sqlite")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pages (
            page_id INTEGER PRIMARY KEY,
            rev INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS crops (
            crop_id INTEGER PRIMARY KEY,
            page_id INTEGER NOT NULL,
            source_id TEXT,
            kind INTEGER NOT NULL,
            label TEXT,
            image_key TEXT,
            record_pack TEXT,
            record_offset INTEGER,
            record_size INTEGER,
            fingerprint TEXT,
            vector_row INTEGER,
            status TEXT NOT NULL DEFAULT 'active',
            dirty_vec INTEGER NOT NULL DEFAULT 1,
            dirty_nb INTEGER NOT NULL DEFAULT 1,
            dirty_pub INTEGER NOT NULL DEFAULT 1,
            updated_at REAL NOT NULL,
            -- When the image was last looked for without an embedding coming of it.
            tried_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_crops_source ON crops(source_id);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_vec ON crops(status, dirty_vec);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_nb ON crops(status, dirty_nb);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_pub ON crops(status, dirty_pub);
        CREATE TABLE IF NOT EXISTS published (
            prefix TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            published_at REAL NOT NULL
        );
    """)
    if "tried_at" not in {column[1] for column in db.execute("PRAGMA table_info(crops)")}:
        db.execute("ALTER TABLE crops ADD COLUMN tried_at REAL")
    return db


def _get_meta(db: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def _set_meta(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, value))


def _content_fingerprint(image_key: str | None, source_id: str | None, encoder: str) -> str:
    basis = f"img:{image_key}" if image_key else f"src:{source_id or ''}"
    return hashlib.sha256(f"{basis}:{encoder}".encode()).hexdigest()[:24]


class _Laps:
    """Wall time by step: `lap(step)` adds the time since the lap before to `step`."""

    def __init__(self) -> None:
        self.spent: dict[str, float] = {}
        self.at = time.perf_counter()

    def lap(self, step: str) -> None:
        now = time.perf_counter()
        self.spent[step] = self.spent.get(step, 0.0) + now - self.at
        self.at = now

    def __str__(self) -> str:
        return ", ".join(f"{step} {seconds:.1f}s" for step, seconds in self.spent.items())


def _extract_image_key(image_url: str | None) -> str | None:
    if not image_url or not isinstance(image_url, str):
        return None
    if image_url.startswith("/atlas/media/") and image_url.endswith(".webp"):
        return image_url[len("/atlas/media/"):-len(".webp")]
    return None


def _read_page_bundle(pages_dir: Path, page_id: int, rev: int) -> dict | None:
    path = pages_dir / f"{page_id}-{rev}.json.gz"
    if not path.is_file():
        return None
    try:
        return json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, ValueError):
        return None


def _log(msg: str) -> None:
    print(f"[similar-sync] {msg}", file=sys.stderr, flush=True)


def _create_crop_indexes(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_crops_source ON crops(source_id);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_vec ON crops(status, dirty_vec);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_nb ON crops(status, dirty_nb);
        CREATE INDEX IF NOT EXISTS idx_crops_dirty_pub ON crops(status, dirty_pub);
    """)


def _drop_crop_indexes(db: sqlite3.Connection) -> None:
    db.executescript("""
        DROP INDEX IF EXISTS idx_crops_source;
        DROP INDEX IF EXISTS idx_crops_dirty_vec;
        DROP INDEX IF EXISTS idx_crops_dirty_nb;
        DROP INDEX IF EXISTS idx_crops_dirty_pub;
    """)


def _read_page_bundle_entries(args: tuple[Path, int, int]) -> tuple[int, int, dict[int, tuple[str | None, str | None, str | None, int | None, int | None]]]:
    pages_dir, pid, rev = args
    bundle = _read_page_bundle(pages_dir, pid, rev)
    info: dict[int, tuple[str | None, str | None, str | None, int | None, int | None]] = {}
    if bundle:
        for entry in bundle.get("crops", ()):
            slot = entry.get("slot")
            if slot is None:
                continue
            cid = (pid << PAGE_SHIFT) | int(slot)
            src = entry.get("id")
            img_key = _extract_image_key(entry.get("image"))
            rp = entry.get("record_place")
            r_pack, r_off, r_sz = (rp[0], int(rp[1]), int(rp[2])) if isinstance(rp, list) and len(rp) == 3 else (None, None, None)
            info[cid] = (src, img_key, r_pack, r_off, r_sz)
    return pid, rev, info


def snapshot(store: Path, atlas_out: Path, *, encoder: str, now: float | None = None,
             page_batch: int = 1000, workers: int = 4) -> dict:
    """Snapshot live atlas-v3 crops under shared `mirror.lock`, streaming changed pages in resumable batches."""
    t0 = time.time()
    clock = t0 if now is None else now
    lock_path = atlas_out / "mirror.lock"
    lock_fd = None
    if lock_path.exists():
        lock_fd = os.open(lock_path, os.O_RDONLY)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lock_fd)
            return {"skipped": "mirror_locked"}

    db = None
    mdb = None
    try:
        mirror_path = atlas_out / "mirror.sqlite"
        atlas_path = atlas_out / "atlas.sqlite"
        if not atlas_path.is_file() or not mirror_path.is_file():
            return {"skipped": "missing_atlas_db"}

        mdb = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
        has_pending = mdb.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending'"
        ).fetchone()
        if has_pending:
            pending_count = mdb.execute("SELECT count(*) FROM pending").fetchone()[0]
            if pending_count > 0:
                return {"skipped": "publish_pending", "pending": pending_count}

        with sqlite3.connect(f"file:{atlas_path}?mode=ro", uri=True) as adb:
            graphemes = {gid: unicodedata.normalize("NFC", txt) if txt else None
                         for gid, txt in adb.execute("SELECT id, text FROM graphemes")}
            live_pages = dict(adb.execute("SELECT id, rev FROM pages"))
            by_page: dict[int, list[tuple[int, int, int | None]]] = defaultdict(list)
            live_count = 0
            for cid, kind, char_id in adb.execute("SELECT id, kind, char FROM crops WHERE kind < 2"):
                by_page[cid >> PAGE_SHIFT].append((cid, kind, char_id))
                live_count += 1
        _log(f"snapshot: read {live_count} live crops across {len(live_pages)} pages in {time.time() - t0:.1f}s")

        db = open_inventory(store)
        old_encoder = _get_meta(db, "encoder")
        if old_encoder and old_encoder != encoder:
            raise ValueError(f"store encoder {old_encoder[:12]} differs from {encoder[:12]}; start a new store")
        corrupt = db.execute(
            f"SELECT crop_id, page_id FROM crops WHERE page_id != (crop_id >> {PAGE_SHIFT}) LIMIT 1"
        ).fetchone()
        if corrupt:
            raise ValueError(
                f"inventory row {corrupt[0]} has page_id {corrupt[1]}, expected {corrupt[0] >> PAGE_SHIFT}; "
                "rebuild the store"
            )
        _set_meta(db, "encoder", encoder)

        known_pages = dict(db.execute("SELECT page_id, rev FROM pages"))
        # A store from before moved records were followed reads every page once more, in the order of their ids.
        # `reread_to` is the last of them already read, so that a stopped reading goes on from there.
        follows = _get_meta(db, "follows_records") == "1"
        reread_to = int(_get_meta(db, "reread_to", "0") or 0)
        changed_pages = [(pid, rev) for pid, rev in sorted(live_pages.items())
                         if known_pages.get(pid) != rev or not follows and pid > reread_to]
        existing_count = db.execute("SELECT count(*) FROM crops").fetchone()[0]
        bulk_mode = existing_count == 0 and len(changed_pages) > 1000
        if bulk_mode:
            _log(f"snapshot: initial bulk load ({len(changed_pages)} pages); deferring secondary indexes")
            _drop_crop_indexes(db)
            db.commit()

        def lookup_source(cid: int) -> str | None:
            row = mdb.execute("SELECT text FROM ids WHERE id=?", (cid,)).fetchone()
            return row[0] if row else None

        added = updated_label = recut = revived = 0
        pages_dir = atlas_out / "pages"

        # Process changed pages in resumable batches so each batch commits promptly and RAM stays bounded.
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for start in range(0, len(changed_pages), page_batch):
                batch = changed_pages[start:start + page_batch]
                batch_pids = [pid for pid, _ in batch]
                # Load existing rows only for pages in this batch
                existing_batch: dict[int, tuple] = {}
                if not bulk_mode and batch_pids:
                    placeholders = ",".join("?" * len(batch_pids))
                    for row in db.execute(
                        f"SELECT crop_id, label, image_key, fingerprint, vector_row, status, record_pack, record_offset, record_size "
                        f"FROM crops WHERE page_id IN ({placeholders})",
                        batch_pids,
                    ):
                        existing_batch[row[0]] = row[1:]

                upserts = []
                updates_revive = []
                updates_recut = []
                updates_label = []
                updates_meta = []
                updates_place = []

                for pid, rev, bmap in pool.map(_read_page_bundle_entries, [(pages_dir, p, r) for p, r in batch]):
                    for cid, kind, char_id in by_page.get(pid, ()):
                        label = graphemes.get(char_id) if char_id is not None else None
                        binfo = bmap.get(cid)
                        prev = existing_batch.get(cid)

                        if prev is None:
                            src = (binfo[0] if binfo else None) or lookup_source(cid)
                            img_key = binfo[1] if binfo else None
                            r_pack, r_off, r_sz = binfo[2:5] if binfo else (None, None, None)
                            fp = _content_fingerprint(img_key, src, encoder)
                            upserts.append((cid, pid, src, kind, label, img_key, r_pack, r_off, r_sz, fp, None, "active", 1, 1, 1, clock))
                            added += 1
                        else:
                            prev_label, prev_img_key, prev_fp, vec_row, prev_status, *prev_place = prev
                            if binfo and binfo[2] and list(binfo[2:5]) != prev_place:
                                updates_place.append((*binfo[2:5], cid))
                            img_key = binfo[1] if binfo else prev_img_key
                            src = (binfo[0] if binfo else None) or lookup_source(cid)
                            new_fp = _content_fingerprint(img_key, src, encoder) if binfo else prev_fp
                            if prev_status == "retired":
                                revived += 1
                                dirty_vec = 1 if (vec_row is None or new_fp != prev_fp) else 0
                                updates_revive.append((label, img_key, new_fp, dirty_vec, clock, cid))
                            elif binfo and new_fp != prev_fp:
                                recut += 1
                                updates_recut.append((label, img_key, binfo[2], binfo[3], binfo[4], new_fp, clock, cid))
                            elif label != prev_label:
                                updated_label += 1
                                updates_label.append((label, clock, cid))
                            elif binfo and (prev_img_key is None and img_key is not None):
                                updates_meta.append((img_key, binfo[2], binfo[3], binfo[4], new_fp, clock, cid))

                if upserts:
                    db.executemany(
                        """INSERT OR REPLACE INTO crops(crop_id, page_id, source_id, kind, label, image_key,
                           record_pack, record_offset, record_size, fingerprint, vector_row, status,
                           dirty_vec, dirty_nb, dirty_pub, updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        upserts,
                    )
                if updates_revive:
                    db.executemany(
                        """UPDATE crops SET status='active', label=?, image_key=?, fingerprint=?,
                           dirty_vec=?, dirty_nb=1, dirty_pub=1, tried_at=NULL, updated_at=? WHERE crop_id=?""",
                        updates_revive,
                    )
                if updates_recut:
                    db.executemany(
                        """UPDATE crops SET label=?, image_key=?, record_pack=?, record_offset=?, record_size=?,
                           fingerprint=?, vector_row=NULL, status='active', dirty_vec=1, dirty_nb=1, dirty_pub=1, tried_at=NULL, updated_at=?
                           WHERE crop_id=?""",
                        updates_recut,
                    )
                if updates_label:
                    db.executemany(
                        "UPDATE crops SET label=?, dirty_nb=1, dirty_pub=1, updated_at=? WHERE crop_id=?",
                        updates_label,
                    )
                if updates_meta:
                    db.executemany(
                        """UPDATE crops SET image_key=?, record_pack=?, record_offset=?, record_size=?,
                           fingerprint=?, updated_at=? WHERE crop_id=?""",
                        updates_meta,
                    )
                if updates_place:
                    db.executemany(
                        "UPDATE crops SET record_pack=?, record_offset=?, record_size=?, tried_at=NULL WHERE crop_id=?",
                        updates_place,
                    )
                db.executemany("INSERT OR REPLACE INTO pages(page_id, rev) VALUES(?, ?)", batch)
                if not follows:
                    reread_to = max(reread_to, batch_pids[-1])
                    _set_meta(db, "reread_to", str(reread_to))
                db.commit()
                if len(changed_pages) >= page_batch and ((start + len(batch)) % (page_batch * 2) == 0 or start + len(batch) == len(changed_pages)):
                    _log(f"snapshot: {start + len(batch)}/{len(changed_pages)} pages ({added} added, {time.time() - t0:.1f}s)")
        _set_meta(db, "follows_records", "1")
        db.execute("DELETE FROM meta WHERE key='reread_to'")
        db.commit()

        # Reconcile label changes / retirements / additions on unchanged pages (skipped on empty initial load).
        retired = 0
        if not bulk_mode:
            changed_set = {pid for pid, _ in changed_pages}
            live_ids: set[int] = set()
            unchanged_label_updates = []
            unchanged_revives = []
            unchanged_adds = []
            existing_unchanged = {
                row[0]: row[1:]
                for row in db.execute("SELECT crop_id, page_id, label, vector_row, status FROM crops")
                if row[1] not in changed_set
            }
            for pid, items in by_page.items():
                for cid, kind, char_id in items:
                    live_ids.add(cid)
                    if pid in changed_set:
                        continue
                    label = graphemes.get(char_id) if char_id is not None else None
                    prev = existing_unchanged.get(cid)
                    if prev is None:
                        src = lookup_source(cid)
                        fp = _content_fingerprint(None, src, encoder)
                        unchanged_adds.append((cid, pid, src, kind, label, None, None, None, None, fp, None, "active", 1, 1, 1, clock))
                        added += 1
                    else:
                        _, prev_label, vec_row, prev_status = prev
                        if prev_status == "retired":
                            revived += 1
                            unchanged_revives.append((label, 1 if vec_row is None else 0, clock, cid))
                        elif label != prev_label:
                            updated_label += 1
                            unchanged_label_updates.append((label, clock, cid))
            if unchanged_adds:
                db.executemany(
                    """INSERT OR REPLACE INTO crops(crop_id, page_id, source_id, kind, label, image_key,
                       record_pack, record_offset, record_size, fingerprint, vector_row, status,
                       dirty_vec, dirty_nb, dirty_pub, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    unchanged_adds,
                )
            if unchanged_revives:
                db.executemany(
                    "UPDATE crops SET status='active', label=?, dirty_vec=?, dirty_nb=1, dirty_pub=1, updated_at=? WHERE crop_id=?",
                    unchanged_revives,
                )
            if unchanged_label_updates:
                db.executemany(
                    "UPDATE crops SET label=?, dirty_nb=1, dirty_pub=1, updated_at=? WHERE crop_id=?",
                    unchanged_label_updates,
                )
            retired_ids = [
                row[0]
                for row in db.execute("SELECT crop_id FROM crops WHERE status!='retired'")
                if row[0] not in live_ids
            ]
            if retired_ids:
                retired = len(retired_ids)
                db.executemany(
                    "UPDATE crops SET status='retired', dirty_nb=1, dirty_pub=1, updated_at=? WHERE crop_id=?",
                    [(clock, cid) for cid in retired_ids],
                )
            db.commit()

        if bulk_mode:
            t_idx = time.time()
            _create_crop_indexes(db)
            db.commit()
            _log(f"snapshot: built secondary indexes in {time.time() - t_idx:.1f}s")

        _log(f"snapshot: done in {time.time() - t0:.1f}s (live={live_count}, added={added}, label={updated_label}, recut={recut}, retired={retired})")
        _set_meta(db, "last_live_count", str(live_count))
        db.commit()
        return {
            "live": live_count,
            "changed_pages": len(changed_pages),
            "added": added,
            "updated_label": updated_label,
            "recut": recut,
            "revived": revived,
            "retired": retired,
        }
    finally:
        if db is not None:
            db.close()
        if mdb is not None:
            mdb.close()
        if lock_fd is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)


def _vector_count(store: Path, dim: int) -> int:
    path = store / "vectors.f16"
    if not path.is_file() or dim <= 0:
        return 0
    return path.stat().st_size // (dim * 2)


def _append_vectors(store: Path, batch: np.ndarray) -> int:
    """Append float16 rows to `vectors.f16` and return the starting row index."""
    arr = np.ascontiguousarray(batch, dtype=np.float16)
    dim = arr.shape[1]
    path = store / "vectors.f16"
    start = _vector_count(store, dim)
    with open(path, "ab") as fh:
        fh.write(arr.tobytes())
    return start


def bootstrap_legacy(store: Path, legacy_dirs: list[Path], *, encoder: str) -> dict:
    """Stream compatible vectors from legacy `work/similar/<rev>` directories into `vectors.f16`."""
    db = open_inventory(store)
    try:
        pending = dict(
            db.execute(
                "SELECT source_id, crop_id FROM crops WHERE status='active' AND dirty_vec=1 AND source_id IS NOT NULL"
            )
        )
        if not pending:
            return {"reused": 0, "remaining": 0}

        reused = 0
        dim = int(_get_meta(db, "dim", "0") or 0)
        for directory in legacy_dirs:
            manifest_path = directory / "manifest.json"
            units_path = directory / "units.parquet"
            vecs_path = directory / "vectors.npy"
            if not (manifest_path.is_file() and units_path.is_file() and vecs_path.is_file()):
                continue
            manifest = json.loads(manifest_path.read_text())
            if manifest.get("encoder") != encoder:
                continue
            ids = pq.read_table(units_path, columns=["id"])["id"].to_pylist()
            old_vecs = np.load(vecs_path, mmap_mode="r")
            if dim == 0:
                dim = int(old_vecs.shape[1])
                _set_meta(db, "dim", str(dim))
            elif old_vecs.shape[1] != dim:
                continue

            matched_rows = []
            matched_cids = []
            for row_idx, src_id in enumerate(ids):
                cid = pending.pop(src_id, None)
                if cid is not None:
                    matched_rows.append(row_idx)
                    matched_cids.append(cid)

            chunk = 16384
            for i in range(0, len(matched_rows), chunk):
                rows_slice = matched_rows[i:i + chunk]
                cids_slice = matched_cids[i:i + chunk]
                start = _append_vectors(store, old_vecs[rows_slice])
                db.executemany(
                    "UPDATE crops SET vector_row=?, dirty_vec=0, dirty_nb=1, dirty_pub=1 WHERE crop_id=?",
                    [(start + j, cid) for j, cid in enumerate(cids_slice)],
                )
                db.commit()
                reused += len(cids_slice)

        remaining = db.execute("SELECT count(*) FROM crops WHERE status='active' AND dirty_vec=1").fetchone()[0]
        _log(f"bootstrap_legacy: reused={reused}, remaining={remaining}")
        return {"reused": reused, "remaining": remaining}
    finally:
        db.close()


Place = tuple[str, int, int]


def _image_places(media_dir: Path, keys: set[str]) -> tuple[dict[str, Place], set[str]]:
    """Where the image map puts each key, as `(pack, offset, size)`, and the keys it does not hold. A key
    whose shard cannot be read is in neither."""
    by_shard: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        by_shard[key[:3]].append(key)
    placed: dict[str, Place] = {}
    unmapped: set[str] = set()
    for prefix, members in by_shard.items():
        try:
            shard = json.loads(gzip.decompress((media_dir / f"{prefix}.json.gz").read_bytes()))
            objects, entries = shard["objects"], shard["keys"]
        except (OSError, EOFError, ValueError, KeyError):
            continue
        for key in members:
            entry = entries.get(key[3:])
            if entry is None:
                unmapped.add(key)
            else:
                placed[key] = (objects[entry[0]], int(entry[1]), int(entry[2]))
    return placed, unmapped


class _Packs:
    """Reads parts of packs, from this disk or by signed link from the buckets, a stretch at a time."""

    #: A pack named by the hash of its content is the same file wherever it lies.
    NAME = re.compile(r"[0-9a-f]{64}\.bin")
    #: Parts this close are read in one request. What lies between them is fetched for nothing, and images of
    #: one run lie far apart: at 1 MB nearly all of the download was gaps.
    GAP = 32 << 10
    #: The most one request reads.
    STRETCH = 4 << 20
    #: Seconds before a stretch is asked for again.
    PAUSE = 1.0
    #: From this `time.time()` on, no stretch is asked for again.
    deadline: float | None = None

    def __init__(self, work_root: Path, *, remotes: tuple[str, ...] = ("r2:glyph-atlas", "b2:glyph-atlas"),
                 workers: int = 16):
        self.local = {f"packs/{name}": Path(folder, name) for folder, _folders, names in os.walk(work_root)
                      if os.path.basename(folder) == "packs" for name in names if self.NAME.fullmatch(name)}
        self.remotes, self.workers = remotes, workers
        self.links: dict[str, list[str]] = {}
        self.making: dict[str, threading.Lock] = {}

    def read(self, places: dict) -> dict:
        """The bytes at each `(pack, offset, size)`. What could not be read is left out."""
        import httpx

        by_pack: dict[str, list[tuple[int, int, object]]] = defaultdict(list)
        for name, (pack, offset, size) in places.items():
            if size > 0:
                by_pack[pack].append((offset, size, name))
        stretches = []
        for pack, parts in by_pack.items():
            parts.sort(key=lambda part: part[:2])
            run: list[tuple[int, int, object]] = []
            end = 0
            for offset, size, name in parts:
                if run and (offset - end > self.GAP or offset + size - run[0][0] > self.STRETCH):
                    stretches.append((pack, run, end))
                    run = []
                end = max(end, offset + size) if run else offset + size
                run.append((offset, size, name))
            stretches.append((pack, run, end))
        out: dict = {}
        with httpx.Client(timeout=60) as client, ThreadPoolExecutor(self.workers) as pool:
            for pack in by_pack:
                self.links.setdefault(pack, [])
                self.making.setdefault(pack, threading.Lock())
            for (_pack, run, _end), raw in zip(
                stretches, pool.map(lambda s: self._stretch(client, s[0], s[1][0][0], s[2]), stretches), strict=True
            ):
                start = run[0][0]
                for offset, size, name in run if raw else ():
                    if offset - start + size <= len(raw):
                        out[name] = raw[offset - start:offset - start + size]
        return out

    def _stretch(self, client, pack: str, start: int, end: int) -> bytes | None:
        import httpx

        if pack in self.local:
            try:
                with open(self.local[pack], "rb") as fh:
                    fh.seek(start)
                    raw = fh.read(end - start)
                if len(raw) == end - start:
                    return raw
            except OSError:
                pass
        for n, remote in enumerate(self.remotes):
            links = self.links[pack]
            with self.making[pack]:
                if len(links) <= n:
                    try:
                        made = subprocess.run(["rclone", "link", f"{remote}/{pack}", "--expire", "12h"],
                                              capture_output=True, text=True, check=False, timeout=60)
                        links.append(made.stdout.strip() if made.returncode == 0 else "")
                    except subprocess.TimeoutExpired:
                        links.append("")
            if not links[n]:
                continue
            # A second try where the answer was lost or the bucket was busy: all parts of the stretch hang on it.
            for again in (False, True):
                if again:
                    if self.deadline is not None and time.time() >= self.deadline:
                        break
                    time.sleep(self.PAUSE)
                try:
                    got = client.get(links[n], headers={"Range": f"bytes={start}-{end - 1}"})
                except httpx.HTTPError:
                    continue
                if got.status_code == 206:
                    return got.content
                if got.status_code != 429 and got.status_code < 500:
                    break
        return None


def _is_webp(data: bytes) -> bool:
    return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _fetch_from_site(keys: list[str], base_url: str, *, workers: int = 4,
                     deadline: float | None = None) -> tuple[dict[str, bytes], set[str]]:
    """The images the site serves for `keys`, and the keys it says it does not have (404 or 410). A key whose
    request fails in another way, or is not asked for before `deadline` (`time.time()`), is in neither."""
    import httpx

    out: dict[str, bytes] = {}
    absent: set[str] = set()
    if not keys:
        return out, absent
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        def one(key: str):
            if deadline is not None and time.time() >= deadline:
                return key, None
            try:
                return key, client.get(f"{base_url.rstrip('/')}/atlas/media/{key}.webp")
            except httpx.HTTPError:
                return key, None

        with ThreadPoolExecutor(workers) as pool:
            for key, resp in pool.map(one, keys):
                if resp is None:
                    continue
                if resp.status_code == 200 and _is_webp(resp.content):
                    out[key] = resp.content
                elif resp.status_code in (404, 410):
                    absent.add(key)
    return out, absent


#: Crops embedded in one go.
CHUNK = 2048
#: Corpus records read in one go. They are small and lie side by side.
RECORDS = 16384


def _name_images(db: sqlite3.Connection, packs: _Packs, limit: int, deadline: float | None = None) -> tuple[int, int]:
    """Read the corpus records of waiting crops that were never tried, until `limit` of them have an image
    key, and save the keys. Only then can their images be taken in the order they lie in the packs. Returns
    how many records name no image, and how many could not be read or name a picture outside the packs."""
    untried = "status='active' AND dirty_vec=1 AND tried_at IS NULL"
    wanted = limit - db.execute(f"SELECT count(*) FROM crops WHERE {untried} AND image_key IS NOT NULL").fetchone()[0]
    rows = db.execute(f"""SELECT crop_id, record_pack, record_offset, record_size FROM crops
                          WHERE {untried} AND image_key IS NULL AND record_pack IS NOT NULL
                          ORDER BY record_pack, record_offset, crop_id LIMIT ?""", (max(0, wanted),)).fetchall()
    missing = unread = 0
    for start in range(0, len(rows), RECORDS):
        if deadline is not None and time.time() >= deadline:
            break
        part = rows[start:start + RECORDS]
        records = packs.read({row[0]: row[1:] for row in part})
        named, absent, waits = [], [], []
        now = time.time()
        for cid, *_place in part:
            try:
                image = json.loads(records[cid]).get("image")
            except (KeyError, ValueError):
                waits.append((now, cid))
                continue
            key = _extract_image_key(image)
            if key:
                named.append((key, cid))
            else:
                (waits if image else absent).append((now, cid))
        db.executemany("UPDATE crops SET image_key=? WHERE crop_id=?", named)
        db.executemany("UPDATE crops SET status='missing_media', dirty_vec=0, tried_at=? WHERE crop_id=?", absent)
        db.executemany("UPDATE crops SET tried_at=? WHERE crop_id=?", waits)
        db.commit()
        missing += len(absent)
        unread += len(waits)
    return missing, unread


def _in_pack_order(db: sqlite3.Connection, media_dir: Path, limit: int) -> tuple[list[tuple], dict[str, Place]]:
    """The first `limit` crops with an image key that were never tried, in the order their images lie in the
    packs, and where those images are. Crops the image map does not place come last."""
    untried = "status='active' AND dirty_vec=1 AND tried_at IS NULL AND image_key IS NOT NULL"
    total = db.execute(f"SELECT count(*) FROM crops WHERE {untried}").fetchone()[0]
    crops = np.empty(total, dtype=np.int64)
    at = np.empty((total, 3), dtype=np.int64)
    packs: dict[str, int] = {}
    n = 0
    # A shard of the map at a time, so that the keys of millions of crops are never held together.
    for _prefix, members in groupby(db.execute(f"SELECT image_key, crop_id FROM crops WHERE {untried} ORDER BY image_key"),
                                    key=lambda row: row[0][:3]):
        rows = list(members)
        placed, _unmapped = _image_places(media_dir, {key for key, _cid in rows})
        for key, cid in rows:
            pack, offset, size = placed.get(key, (None, 0, 0))
            crops[n] = cid
            at[n] = -1 if pack is None else packs.setdefault(pack, len(packs)), offset, size
            n += 1
    # By name, so that the order is the same in every run.
    rank = np.empty(len(packs) + 1, dtype=np.int64)
    rank[[packs[name] for name in sorted(packs)]] = np.arange(len(packs))
    rank[-1] = len(packs)
    first = np.lexsort((crops, at[:, 1], rank[at[:, 0]]))[:limit]
    names = list(packs)
    rows: list[tuple] = []
    places: dict[str, Place] = {}
    for start in range(0, len(first), 10_000):
        here = first[start:start + 10_000]
        part = crops[here].tolist()
        found = {row[0]: row for row in db.execute(
            f"""SELECT crop_id, image_key, record_pack, record_offset, record_size FROM crops
                WHERE crop_id IN ({",".join("?" * len(part))})""", part)}
        rows += [found[cid] for cid in part]
        places |= {found[cid][1]: (names[pack], offset, size)
                   for cid, (pack, offset, size) in zip(part, at[here].tolist(), strict=True) if pack >= 0}
    return rows, places


def _pending(db: sqlite3.Connection, limit: int, media_dir: Path, begun: float) -> tuple[list[tuple], dict[str, Place]]:
    """Crops that wait for a vector, and where the map puts the images of some of them: those never tried
    first, then those whose image could not be read before this run, which began at `begun`. They come in the
    order their images, or the records that name their images, lie in the packs, so that one read serves many."""
    columns = "SELECT crop_id, image_key, record_pack, record_offset, record_size FROM crops WHERE status='active' AND dirty_vec=1"
    rows, placed = _in_pack_order(db, media_dir, limit)
    for which, *values in (("tried_at IS NULL AND image_key IS NULL ORDER BY record_pack, record_offset, crop_id",),
                           ("tried_at < ? ORDER BY tried_at, crop_id", begun)):
        if len(rows) < limit:
            rows += db.execute(f"{columns} AND {which} LIMIT ?", (*values, limit - len(rows))).fetchall()
    return rows, placed


def _load_images(chunk: list[tuple], packs: _Packs, media_dir: Path, base_url: str, deadline: float | None = None,
                 known: dict[str, Place] | None = None) -> tuple[dict[int, bytes], set[int], dict[int, str]]:
    """The images of `(crop_id, image_key, record_pack, record_offset, record_size)` rows; the crops known to
    have none; and the image keys found in corpus records. A crop in none of them could not be looked up.
    `known` are places already looked up in the image map."""
    keys = {row[0]: row[1] for row in chunk if row[1]}
    absent: set[int] = set()
    found: dict[int, str] = {}
    records = packs.read({row[0]: tuple(row[2:5]) for row in chunk if not row[1] and row[2]})
    for cid, raw in records.items():
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        key = _extract_image_key(record.get("image"))
        if key:
            keys[cid] = found[cid] = key
        elif not record.get("image"):
            absent.add(cid)
    placed = {key: known[key] for key in keys.values() if key in known} if known else {}
    looked_up, unmapped = _image_places(media_dir, set(keys.values()) - placed.keys())
    placed |= looked_up
    images = {key: raw for key, raw in packs.read(placed).items() if _is_webp(raw)}
    served, refused = _fetch_from_site([key for key in dict.fromkeys(keys.values()) if key not in images], base_url,
                                       deadline=deadline)
    images |= served
    absent |= {cid for cid, key in keys.items() if key in refused and key in unmapped}
    return {cid: images[key] for cid, key in keys.items() if key in images}, absent, found


def embed_pending(store: Path, atlas_out: Path, *, checkpoint: Path, work_root: Path = Path("work"),
                  base_url: str = "https://glyphatlas.org", max_embed: int = 50000,
                  batch_size: int = 512, deadline: float | None = None) -> dict:
    """Embed pending crops in bounded chunks, appending directly to `vectors.f16`, until `deadline`
    (`time.time()`).

    A crop is marked `missing_media` only when its record names no image, when neither the image map nor the
    site has its image, or when the image does not open. One whose image could not be read keeps waiting."""
    from PIL import Image

    from .classify import preprocess
    from .form_clusters import Encoder

    laps = _Laps()
    db = open_inventory(store)
    try:
        # A mark without a date is from before failed reads and missing images were told apart.
        db.execute("UPDATE crops SET status='active', dirty_vec=1 WHERE status='missing_media' AND tried_at IS NULL")
        db.commit()
        begun = time.time()
        packs = _Packs(work_root)
        packs.deadline = deadline
        missing, unread = _name_images(db, packs, max_embed, deadline)
        if deadline is not None and time.time() >= deadline:
            left = db.execute("SELECT count(*) FROM crops WHERE status='active' AND dirty_vec=1").fetchone()[0]
            return {"embedded": 0, "missing_media": missing, "unread": unread, "remaining": left}
        rows, placed = _pending(db, max_embed, atlas_out / "media", begun)
        laps.lap("find the images")
        if not rows:
            return {"embedded": 0, "missing_media": missing, "unread": unread, "remaining": unread}

        encoder = Encoder(checkpoint)
        laps.lap("load the model")
        dim = int(_get_meta(db, "dim", "0") or 0)

        embedded = 0
        for start in range(0, len(rows), CHUNK):
            if deadline is not None and time.time() >= deadline:
                break
            chunk = rows[start:start + CHUNK]
            images, absent, found = _load_images(chunk, packs, atlas_out / "media", base_url, deadline, placed)
            laps.lap("read the images")

            ok_cids: list[int] = []
            ok_arrays: list[np.ndarray] = []
            for cid, raw in images.items():
                try:
                    with Image.open(io.BytesIO(raw)) as img:
                        ok_arrays.append(np.asarray(preprocess(img, size=encoder.size), dtype=np.uint8))
                    ok_cids.append(cid)
                except (OSError, ValueError):
                    absent.add(cid)
            laps.lap("decode")

            db.executemany("UPDATE crops SET image_key=? WHERE crop_id=?", [(key, cid) for cid, key in found.items()])
            laps.lap("write")
            if ok_cids:
                vecs_parts = []
                for b in range(0, len(ok_arrays), batch_size):
                    vecs_parts.append(encoder(np.stack(ok_arrays[b:b + batch_size])).astype(np.float16))
                batch_vecs = np.concatenate(vecs_parts, axis=0)
                laps.lap("embed")
                if dim == 0:
                    dim = int(batch_vecs.shape[1])
                    _set_meta(db, "dim", str(dim))
                row_start = _append_vectors(store, batch_vecs)
                db.executemany(
                    "UPDATE crops SET vector_row=?, dirty_vec=0, dirty_nb=1, dirty_pub=1 WHERE crop_id=?",
                    [(row_start + i, cid) for i, cid in enumerate(ok_cids)],
                )
                embedded += len(ok_cids)

            now = time.time()
            waits = {row[0] for row in chunk} - set(ok_cids) - absent
            db.executemany("UPDATE crops SET status='missing_media', dirty_vec=0, tried_at=? WHERE crop_id=?",
                           [(now, cid) for cid in absent])
            # Past the deadline some were never asked for, so none of them loses its place among the new ones.
            if deadline is None or now < deadline:
                db.executemany("UPDATE crops SET tried_at=? WHERE crop_id=?", [(now, cid) for cid in waits])
            missing += len(absent)
            unread += len(waits)
            db.commit()
            laps.lap("write")

        remaining = db.execute("SELECT count(*) FROM crops WHERE status='active' AND dirty_vec=1").fetchone()[0]
        _log(f"embed_pending: embedded={embedded}, missing_media={missing}, unread={unread}, remaining={remaining}; {laps}")
        return {"embedded": embedded, "missing_media": missing, "unread": unread, "remaining": remaining}
    finally:
        db.close()


def _neighbour_paths(store: Path) -> dict[str, Path]:
    nb = store / "neighbours"
    return {
        "dir": nb,
        "sim_ids": nb / "sim_ids.u64",
        "sim_scores": nb / "sim_scores.i16",
        "diff_ids": nb / "diff_ids.u64",
        "diff_scores": nb / "diff_scores.i16",
        "meta": nb / "meta.json",
    }


def _grow_neighbour_arrays(store: Path, nrows: int, k: int) -> tuple[np.memmap, np.memmap, np.memmap, np.memmap]:
    paths = _neighbour_paths(store)
    paths["dir"].mkdir(parents=True, exist_ok=True)
    old_rows = 0
    if paths["meta"].is_file():
        meta = json.loads(paths["meta"].read_text())
        old_rows = int(meta.get("rows", 0))
        if int(meta.get("k", k)) != k:
            old_rows = 0

    def open_arr(path: Path, dtype, fill_value) -> np.memmap:
        mode = "r+" if (path.is_file() and old_rows > 0) else "w+"
        if mode == "r+" and nrows > old_rows:
            with open(path, "r+b") as fh:
                fh.truncate(nrows * k * np.dtype(dtype).itemsize)
        arr = np.memmap(path, dtype=dtype, mode=mode, shape=(nrows, k))
        if mode == "w+":
            arr[:] = fill_value
        elif nrows > old_rows:
            arr[old_rows:nrows] = fill_value
        return arr

    sim_ids = open_arr(paths["sim_ids"], np.uint64, 0)
    sim_scores = open_arr(paths["sim_scores"], np.int16, EMPTY_SCORE)
    diff_ids = open_arr(paths["diff_ids"], np.uint64, 0)
    diff_scores = open_arr(paths["diff_scores"], np.int16, EMPTY_SCORE)
    paths["meta"].write_text(json.dumps({"rows": nrows, "k": k}) + "\n")
    return sim_ids, sim_scores, diff_ids, diff_scores


def _merge_candidates(ids: np.ndarray, scores: np.ndarray, rows: np.ndarray, cand_ids: np.ndarray,
                      cand_scores: np.ndarray) -> tuple[np.ndarray, int]:
    """Insert `(row, id, score)` candidates into descending top-k rows, one entry an id, the better score
    kept. Returns the rows touched and how many candidates found a place."""
    touched = np.unique(rows)
    k = ids.shape[1]
    all_rows = np.concatenate([np.repeat(touched, k), rows])
    all_ids = np.concatenate([ids[touched].ravel(), cand_ids.astype(np.uint64)])
    all_scores = np.concatenate([scores[touched].ravel(), cand_scores.astype(np.int16)]).astype(np.int32)
    is_new = np.arange(len(all_rows)) >= len(touched) * k
    order = np.lexsort((is_new, -all_scores, all_ids, all_rows))
    first = np.ones(len(order), dtype=bool)
    first[1:] = (all_rows[order][1:] != all_rows[order][:-1]) | (all_ids[order][1:] != all_ids[order][:-1])
    kept = order[first]
    kept = kept[np.lexsort((is_new[kept], -all_scores[kept], all_rows[kept]))]
    where = np.searchsorted(touched, all_rows[kept])
    rank = np.arange(len(kept)) - np.searchsorted(where, where)
    inside = rank < k
    kept, where, rank = kept[inside], where[inside], rank[inside]
    new_ids = np.zeros((len(touched), k), dtype=np.uint64)
    new_scores = np.full((len(touched), k), EMPTY_SCORE, dtype=np.int16)
    new_ids[where, rank] = all_ids[kept]
    new_scores[where, rank] = all_scores[kept]
    ids[touched] = new_ids
    scores[touched] = new_scores
    return touched, int(is_new[kept].sum())


def _topk_2d_numpy(values: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Return descending `(scores, indices)` top-k along axis=1 in pure NumPy."""
    n_cols = values.shape[1]
    k = min(k, n_cols)
    if k == 0:
        return np.empty((values.shape[0], 0), dtype=np.float32), np.empty((values.shape[0], 0), dtype=np.int64)
    if k < n_cols:
        part = np.argpartition(-values, k - 1, axis=1)[:, :k]
        part_scores = np.take_along_axis(values, part, axis=1)
        order = np.argsort(-part_scores, axis=1, kind="stable")
        return np.take_along_axis(part_scores, order, axis=1), np.take_along_axis(part, order, axis=1)
    order = np.argsort(-values, axis=1, kind="stable")[:, :k]
    return np.take_along_axis(values, order, axis=1), order


def _milli(scores: np.ndarray) -> np.ndarray:
    return np.clip(np.round(scores * 1000.0), -32767, 32767).astype(np.int16)


class _Gallery:
    """Every embedded crop, scored a block of queries at a time, on the GPU or in NumPy."""

    def __init__(self, vectors: np.ndarray, rows: np.ndarray, labels: np.ndarray, *, width: int, chunk: int,
                 torch=None):
        self.vectors, self.rows, self.labels = vectors, rows, labels
        self.width, self.chunk, self.torch = width, chunk, torch
        if torch is not None:
            self.on_gpu = torch.empty((len(rows), vectors.shape[1]), dtype=torch.float16, device="cuda")
            for start in range(0, len(rows), chunk):
                part = np.array(vectors[rows[start:start + chunk]])
                self.on_gpu[start:start + len(part)] = torch.from_numpy(part).cuda()
            self.labels_gpu = torch.from_numpy(labels).cuda()

    def __call__(self, queries: np.ndarray, floor_sim: np.ndarray, floor_diff: np.ndarray):
        """The best matches of `queries` among all crops and among crops of another label, each as
        `(scores, positions)`; and the pairs that beat a crop's floor, as `(query, position, milli)`."""
        run = self._numpy if self.torch is None else self._torch
        best_sim, best_diff, hits_sim, hits_diff = None, None, [], []
        for start in range(0, len(self.rows), self.chunk):
            end = min(len(self.rows), start + self.chunk)
            sim, diff, over_sim, over_diff = run(queries, start, end, floor_sim[start:end], floor_diff[start:end])
            best_sim, best_diff = self._join(best_sim, sim), self._join(best_diff, diff)
            hits_sim.append(over_sim)
            hits_diff.append(over_diff)
        return best_sim, best_diff, *(tuple(np.concatenate(column) for column in zip(*hits, strict=True))
                                      for hits in (hits_sim, hits_diff))

    def _join(self, best, part):
        if best is None:
            return part
        scores = np.concatenate([best[0], part[0]], axis=1)
        positions = np.concatenate([best[1], part[1]], axis=1)
        scores, pick = _topk_2d_numpy(scores, self.width)
        return scores, np.take_along_axis(positions, pick, axis=1)

    def _numpy(self, queries, start, end, floor_sim, floor_diff):
        """One chunk of crops: the best matches of both kinds, then the pairs over a floor of both kinds."""
        query = np.array(self.vectors[self.rows[queries]], dtype=np.float32)
        scores = query @ np.array(self.vectors[self.rows[start:end]], dtype=np.float32).T
        own = (queries >= start) & (queries < end)
        scores[np.flatnonzero(own), queries[own] - start] = NO_MATCH
        ours, theirs = self.labels[queries][:, None], self.labels[start:end][None, :]
        differ = np.where((theirs == ours) | (theirs < 0) | (ours < 0), NO_MATCH, scores)
        out = []
        for values in (scores, differ):
            best, at = _topk_2d_numpy(values, self.width)
            out.append((best, at + start))
        for values, floor in ((scores, floor_sim), (differ, floor_diff)):
            milli = _milli(values)
            q, g = np.nonzero((milli > floor[None, :]) & (values > NO_MATCH))
            out.append((q, g + start, milli[q, g]))
        return out

    def _torch(self, queries, start, end, floor_sim, floor_diff):
        torch = self.torch
        at = torch.from_numpy(queries).cuda()
        scores = (self.on_gpu[at] @ self.on_gpu[start:end].T).float()
        own = torch.nonzero((at >= start) & (at < end)).squeeze(1)
        scores[own, at[own] - start] = NO_MATCH
        ours, theirs = self.labels_gpu[at][:, None], self.labels_gpu[start:end][None, :]
        barred = (theirs == ours) | (theirs < 0) | (ours < 0)
        out, hits = [], []
        for floor in (floor_sim, floor_diff):
            if out:
                scores.masked_fill_(barred, NO_MATCH)
            best, near = scores.topk(min(self.width, end - start), dim=1)
            out.append((best.cpu().numpy(), near.cpu().numpy() + start))
            # A floor is a rounded score, so a score over it is at least half a step above.
            over = (scores * 1000.0).round_() > torch.from_numpy(floor.astype(np.float32)).cuda()[None, :]
            q, g = torch.nonzero(over & (scores > NO_MATCH), as_tuple=True)
            hits.append((q.cpu().numpy(), g.cpu().numpy() + start, _milli(scores[q, g].cpu().numpy())))
        return out + hits


def update_neighbours(store: Path, *, k: int = NEIGHBOURS, block: int = 1024, gallery: int = 131072,
                      full: bool = False, device: str | None = None, save_every: int = 5,
                      deadline: float | None = None) -> dict:
    """Compute exact top-k neighbours of every waiting crop against all crops, and add it to the lists of
    the crops it is close to.

    The lists are saved every `save_every` blocks, and the work stops at `deadline` (`time.time()`); the
    next run goes on with the crops that still wait. Uses PyTorch CUDA when available (default), with a
    pure-NumPy CPU path for CI and small galleries.
    """
    laps = _Laps()
    torch = None
    if device != "cpu":
        try:
            import torch as _torch
            if device == "cuda" or _torch.cuda.is_available():
                torch = _torch
        except ImportError:
            if device == "cuda":
                raise
    db = open_inventory(store)
    try:
        dim = int(_get_meta(db, "dim", "0") or 0)
        nrows = _vector_count(store, dim)
        if dim == 0 or nrows == 0:
            return {"updated": 0, "reverse_updated": 0, "remaining": 0, "mode": "empty"}
        embedded = "status='active' AND vector_row IS NOT NULL"
        n_active = db.execute(f"SELECT count(*) FROM crops WHERE {embedded}").fetchone()[0]
        if n_active < 2:
            return {"updated": 0, "reverse_updated": 0, "remaining": 0, "mode": "too_small"}

        paths = _neighbour_paths(store)
        is_full = full or not paths["meta"].is_file() or json.loads(paths["meta"].read_text()).get("k", k) != k
        if is_full:
            # Marked first, so that an interrupted full pass is continued and not taken for a finished one.
            db.execute(f"UPDATE crops SET dirty_nb=1 WHERE {embedded}")
            db.commit()

        crop_ids = np.empty(n_active, dtype=np.uint64)
        vec_rows = np.empty(n_active, dtype=np.int64)
        labels = np.empty(n_active, dtype=np.int64)
        waiting = np.empty(n_active, dtype=bool)
        codes: dict[str, int] = {}
        for i, (cid, row, label, dirty) in enumerate(db.execute(
            f"SELECT crop_id, vector_row, label, dirty_nb FROM crops WHERE {embedded} ORDER BY vector_row"
        )):
            crop_ids[i], vec_rows[i], waiting[i] = cid, row, bool(dirty)
            labels[i] = codes.setdefault(label, len(codes)) if label else -1

        retired = np.array([r[0] for r in db.execute(
            "SELECT crop_id FROM crops WHERE status='retired' AND dirty_nb=1")], dtype=np.uint64)
        sim_ids, sim_scores, diff_ids, diff_scores = arrays = _grow_neighbour_arrays(store, nrows, k)
        if retired.size:
            # Also re-query any active crop whose stored neighbours contain a retired crop.
            for start in range(0, n_active, gallery):
                rows = vec_rows[start:start + gallery]
                for ids in (sim_ids, diff_ids):
                    waiting[start:start + gallery] |= np.isin(ids[rows], retired).any(axis=1)

        width = min(k, n_active - 1)
        # The score a new crop must beat to enter a crop's list. A waiting crop's own list is written whole
        # from all crops when its turn comes, so nothing is added to it before.
        floor_sim = np.where(waiting, NO_FLOOR, sim_scores[vec_rows, width - 1].astype(np.int32))
        floor_diff = np.where(waiting | (labels < 0), NO_FLOOR, diff_scores[vec_rows, width - 1].astype(np.int32))

        queries = np.flatnonzero(waiting)
        done = saved = reverse_updated = 0

        laps.lap("prepare")

        def save() -> None:
            nonlocal saved
            for arr in arrays:
                arr.flush()
            db.executemany(
                "UPDATE crops SET dirty_nb=0, dirty_pub=1 WHERE crop_id=?",
                [(int(cid),) for cid in crop_ids[queries[saved:done]]],
            )
            db.commit()
            saved = done

        score = None
        for start in range(0, len(queries), block):
            if deadline is not None and time.time() >= deadline:
                break
            if score is None:
                vectors = np.memmap(store / "vectors.f16", dtype=np.float16, mode="r", shape=(nrows, dim))
                score = _Gallery(vectors, vec_rows, labels, width=width, chunk=gallery, torch=torch)
                laps.lap("load the gallery")
            at = queries[start:start + block]
            best_sim, best_diff, hits_sim, hits_diff = score(at, floor_sim, floor_diff)
            laps.lap("compare")
            for ids, scores, floor, (values, near), (q, g, milli) in (
                (sim_ids, sim_scores, floor_sim, best_sim, hits_sim),
                (diff_ids, diff_scores, floor_diff, best_diff, hits_diff),
            ):
                if len(g):
                    touched, added = _merge_candidates(ids, scores, vec_rows[g], crop_ids[at[q]], milli)
                    floor[np.searchsorted(vec_rows, touched)] = scores[touched, width - 1]
                    reverse_updated += added
                found = values > NO_MATCH
                own_ids = np.zeros((len(at), k), dtype=np.uint64)
                own_scores = np.full((len(at), k), EMPTY_SCORE, dtype=np.int16)
                own_ids[:, :width] = np.where(found, crop_ids[near], 0)
                own_scores[:, :width] = np.where(found, _milli(values), EMPTY_SCORE)
                ids[vec_rows[at]] = own_ids
                scores[vec_rows[at]] = own_scores
            done += len(at)
            laps.lap("merge")
            if done - saved >= save_every * block:
                save()
                laps.lap("write")
        save()
        laps.lap("write")
        remaining = len(queries) - done
        if retired.size and not remaining:
            db.execute("UPDATE crops SET dirty_nb=0 WHERE status='retired' AND dirty_nb=1")
            db.commit()
        if not len(queries):
            return {"updated": 0, "reverse_updated": 0, "remaining": 0, "mode": "idle"}
        mode = "full" if is_full else "incremental"
        _log(f"update_neighbours: mode={mode}, updated={done}, remaining={remaining}, reverse={reverse_updated}, gallery={n_active}; {laps}")
        return {"updated": done, "reverse_updated": reverse_updated, "remaining": remaining, "mode": mode,
                "gallery": n_active}
    finally:
        db.close()


def _read_rows(path: Path, dtype: type, nrows: int, k: int, wanted: int) -> np.ndarray:
    """The neighbour array at `path`. Shards take their rows from all over it, so it is read whole where
    a twentieth of its rows or more are wanted."""
    if wanted * 20 >= nrows:
        return np.fromfile(path, dtype=dtype, count=nrows * k).reshape(nrows, k)
    return np.memmap(path, dtype=dtype, mode="r", shape=(nrows, k))


def _write_bin_shards(store: Path, rows: list[tuple[int, int]], out_dir: Path, *, digits: int, k: int) -> dict:
    """Write gzipped `GAS1` shards for `(crop_id, vector_row)` pairs."""
    paths = _neighbour_paths(store)
    meta = json.loads(paths["meta"].read_text())
    nrows = int(meta["rows"])
    arr_k = int(meta["k"])
    sim_ids, diff_ids = (_read_rows(paths[name], np.uint64, nrows, arr_k, len(rows)) for name in ("sim_ids", "diff_ids"))
    sim_scores, diff_scores = (
        _read_rows(paths[name], np.int16, nrows, arr_k, len(rows)) for name in ("sim_scores", "diff_scores")
    )

    buckets: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for cid, vrow in rows:
        buckets[shard_of(public_id(cid), digits)].append((cid, vrow))

    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    def pack(shard_name: str) -> tuple[int, bytes]:
        crops, vrows = np.array(buckets[shard_name], dtype=np.int64).T
        gz = compress_deterministic(encode_bin_shard(
            crops, (sim_ids[vrows], sim_scores[vrows]), (diff_ids[vrows], diff_scores[vrows]), k=k))
        (out_dir / f"{shard_name}.bin.gz").write_bytes(gz)
        return len(gz), hashlib.sha256(gz).digest()

    total_bytes = 0
    digest = hashlib.sha256()
    names = sorted(buckets)
    with ThreadPoolExecutor(PACKERS) as pool:
        for shard_name, (size, content) in zip(names, pool.map(pack, names), strict=True):
            total_bytes += size
            digest.update(shard_name.encode())
            digest.update(content)

    return {
        "crops": len(rows),
        "shards": len(buckets),
        "shard_digits": digits,
        "bytes": total_bytes,
        "digest": digest.hexdigest()[:12],
    }


def _rclone_upload(local_dir: Path, remote_prefix: str) -> None:
    subprocess.run(
        ["rclone", "copy", "--immutable", "--transfers", "32", "--checkers", "16",
         str(local_dir), remote_prefix],
        check=True,
    )


def _rclone_put_json(payload: dict, remote_path: str, tmp_file: Path) -> None:
    tmp_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    subprocess.run(
        ["rclone", "copyto", "--header-upload", "Content-Type: application/json",
         str(tmp_file), remote_path],
        check=True,
    )


def _prune_old_prefixes(db: sqlite3.Connection, r2_bucket: str, *, keep: set[str],
                        grace_seconds: float, now: float, delete: bool) -> list[str]:
    """The published versions past their grace that nothing reads. They are deleted only with `delete`;
    otherwise the log names them."""
    pruned = []
    rows = db.execute("SELECT prefix, published_at FROM published ORDER BY published_at ASC").fetchall()
    for prefix, published_at in rows:
        if prefix in keep or (now - published_at) < grace_seconds:
            continue
        if delete:
            subprocess.run(["rclone", "purge", f"{r2_bucket}/similar/{prefix}"], check=False)
            db.execute("DELETE FROM published WHERE prefix=?", (prefix,))
        pruned.append(prefix)
    if delete and pruned:
        db.commit()
    elif pruned:
        _log(f"publish: old versions kept, --prune deletes them: {', '.join(pruned)}")
    return pruned


def publish(store: Path, *, k: int = NEIGHBOURS, min_delta: int = 500, max_delta_age_hours: float = 24.0,
            rebase_days: float = 7.0, rebase_fraction: float = 0.05, grace_hours: float = 48.0,
            min_coverage: float = 0.4, backlog_hours: float = 20.0,
            r2_bucket: str = "r2:glyph-atlas", new_bucket: str = "b2:glyph-atlas",
            both_buckets: str = "atlasfiles:glyph-atlas", force: bool = False, force_rebase: bool = False,
            dry_run: bool = False, now: float | None = None, prune: bool = False) -> dict:
    """Publish debounced delta shards or a weekly base rebase to R2, then name the expired prefixes, or
    delete them with `prune`.

    While crops wait for their first embedding, every run changes enough for a full base. Then one is
    published at most every `backlog_hours`, and once more as soon as none waits. A list may be that much
    older; a crop withdrawn or relabelled meanwhile does not show, since the site looks up each crop of a
    list when it is asked for."""
    clock = time.time() if now is None else now
    db = open_inventory(store)
    try:
        active = db.execute(
            "SELECT crop_id, vector_row, dirty_pub, updated_at FROM crops WHERE status='active' AND vector_row IS NOT NULL"
        ).fetchall()
        n_active = len(active)
        if n_active == 0:
            return {"published": False, "reason": "empty_gallery"}

        last_live = int(_get_meta(db, "last_live_count", "0") or 0)
        if last_live > 0 and n_active < int(last_live * min_coverage):
            raise RuntimeError(
                f"embedded gallery ({n_active}) covers <{min_coverage:.0%} of live crops ({last_live}); refusing to publish"
            )

        prev_gallery = int(_get_meta(db, "gallery_count", "0") or 0)
        if prev_gallery > 0 and n_active < int(prev_gallery * 0.99):
            raise RuntimeError(f"gallery shrank from {prev_gallery} to {n_active} (>1%); refusing to publish")

        dirty = [(cid, vrow, ts) for cid, vrow, dpub, ts in active if dpub]
        base_rev = _get_meta(db, "base_revision")
        prev_base_rev = _get_meta(db, "prev_base_revision")
        last_rebase = float(_get_meta(db, "last_rebase_at", "0") or 0.0)

        need_rebase = (
            force_rebase
            or not base_rev
            or (len(dirty) / max(1, n_active)) >= rebase_fraction
            or (clock - last_rebase) >= rebase_days * 86400.0
        )

        backlog = db.execute("SELECT count(*) FROM crops WHERE status='active' AND dirty_vec=1 AND tried_at IS NULL").fetchone()[0]
        since = clock - float(_get_meta(db, "last_publish_at") or "-inf")
        if backlog and not force and not force_rebase and 0 <= since < backlog_hours * 3600.0:
            if dirty and not dry_run:
                _set_meta(db, "held_back", "1")
                db.commit()
            return {"published": False, "reason": "backlog", "waiting": backlog, "dirty": len(dirty)}
        caught_up = not backlog and _get_meta(db, "held_back") == "1"

        if not need_rebase and not force and not (caught_up and dirty):
            if not dirty:
                if not dry_run:
                    _set_meta(db, "held_back", "")
                    db.commit()
                return {"published": False, "reason": "clean"}
            oldest_dirty = min(ts for _, _, ts in dirty)
            if len(dirty) < min_delta and (clock - oldest_dirty) < max_delta_age_hours * 3600.0:
                return {"published": False, "reason": "debounced", "dirty": len(dirty)}

        staging = store / "staging"
        date_tag = time.strftime("%Y%m%d", time.gmtime(clock))

        if need_rebase:
            rows = [(cid, vrow) for cid, vrow, _, _ in active]
            summary = _write_bin_shards(store, rows, staging / "base", digits=BASE_SHARD_DIGITS, k=k)
            new_rev = f"base-{date_tag}-{summary['digest']}"
            pointer = {"format": "bin-v1", "base": {"revision": new_rev, "shard_digits": BASE_SHARD_DIGITS}}
            if not dry_run:
                _rclone_upload(staging / "base", f"{new_bucket}/similar/{new_rev}")
                _rclone_put_json(pointer, f"{r2_bucket}/similar/current.json", staging / "current.json")
                if base_rev and base_rev != new_rev:
                    _set_meta(db, "prev_base_revision", base_rev)
                    prev_base_rev = base_rev
                _set_meta(db, "base_revision", new_rev)
                _set_meta(db, "delta_revision", "")
                _set_meta(db, "last_rebase_at", str(clock))
                _set_meta(db, "last_publish_at", str(clock))
                _set_meta(db, "held_back", "")
                _set_meta(db, "gallery_count", str(n_active))
                db.execute("INSERT OR REPLACE INTO published(prefix, kind, published_at) VALUES(?, 'base', ?)", (new_rev, clock))
                db.execute("UPDATE crops SET dirty_pub=0 WHERE dirty_pub=1")
                db.commit()
            keep = {r for r in (new_rev, prev_base_rev) if r}
            pruned = _prune_old_prefixes(db, both_buckets, keep=keep, grace_seconds=grace_hours * 3600.0, now=clock, delete=prune and not dry_run)
            shutil.rmtree(staging, ignore_errors=True)
            return {"published": True, "mode": "base", "revision": new_rev, **summary, "pruned" if prune else "prunable": pruned, "dry_run": dry_run}
        else:
            rows = [(cid, vrow) for cid, vrow, _ in dirty]
            summary = _write_bin_shards(store, rows, staging / "delta", digits=DELTA_SHARD_DIGITS, k=k)
            new_delta = f"delta-{date_tag}-{summary['digest']}"
            pointer = {
                "format": "bin-v1",
                "base": {"revision": base_rev, "shard_digits": BASE_SHARD_DIGITS},
                "delta": {"revision": new_delta, "shard_digits": DELTA_SHARD_DIGITS},
            }
            if not dry_run:
                _rclone_upload(staging / "delta", f"{new_bucket}/similar/{new_delta}")
                _rclone_put_json(pointer, f"{r2_bucket}/similar/current.json", staging / "current.json")
                _set_meta(db, "delta_revision", new_delta)
                _set_meta(db, "last_publish_at", str(clock))
                _set_meta(db, "held_back", "")
                _set_meta(db, "gallery_count", str(n_active))
                db.execute("INSERT OR REPLACE INTO published(prefix, kind, published_at) VALUES(?, 'delta', ?)", (new_delta, clock))
                db.commit()
            keep = {r for r in (base_rev, prev_base_rev, new_delta) if r}
            pruned = _prune_old_prefixes(db, both_buckets, keep=keep, grace_seconds=grace_hours * 3600.0, now=clock, delete=prune and not dry_run)
            shutil.rmtree(staging, ignore_errors=True)
            return {"published": True, "mode": "delta", "revision": f"{base_rev}+{new_delta}", **summary, "pruned" if prune else "prunable": pruned, "dry_run": dry_run}
    finally:
        db.close()


def _in_child(step, *args, **kwargs):
    """Run a step in its own process, so that the memory it needs is free again for the steps after it."""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(step, *args, **kwargs).result()


def tick(store: Path, atlas_out: Path, *, checkpoint: Path, legacy_dirs: list[Path] | None = None,
         work_root: Path = Path("work"), max_embed: int = 50000, k: int = NEIGHBOURS,
         min_delta: int = 500, force_publish: bool = False, force_rebase: bool = False,
         dry_run: bool = False, max_minutes: float | None = None, prune: bool = False) -> dict:
    """Run one resumable continuous-sync tick: snapshot -> bootstrap -> embed -> neighbours -> publish.

    With `max_minutes`, embedding stops half way and the neighbours at five sixths, which leaves the rest
    for publishing. Nothing is published while a crop still waits for its neighbours."""
    begun = time.time()
    laps = _Laps()

    def until(share: float) -> float | None:
        return None if max_minutes is None else begun + max_minutes * 60.0 * share

    encoder = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    snap = _in_child(snapshot, store, atlas_out, encoder=encoder)
    if "skipped" in snap:
        return {"snapshot": snap}

    laps.lap("snapshot")
    boot = _in_child(bootstrap_legacy, store, legacy_dirs or [], encoder=encoder) if legacy_dirs else {"reused": 0, "remaining": 0}
    laps.lap("bootstrap")
    emb = embed_pending(store, atlas_out, checkpoint=checkpoint, work_root=work_root, max_embed=max_embed,
                        deadline=until(1 / 2))
    laps.lap("embedding")
    nb = update_neighbours(store, k=k, deadline=until(5 / 6))
    laps.lap("neighbours")
    if nb["remaining"]:
        pub = {"published": False, "reason": "neighbours_waiting", "waiting": nb["remaining"]}
    else:
        pub = publish(store, k=k, min_delta=min_delta, force=force_publish, force_rebase=force_rebase, dry_run=dry_run,
                      prune=prune)
        laps.lap("publishing")
    _log(f"tick: {laps}")
    return {"snapshot": snap, "bootstrap": boot, "embed": emb, "neighbours": nb, "publish": pub}
