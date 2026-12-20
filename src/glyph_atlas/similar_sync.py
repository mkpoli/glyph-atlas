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
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .similar import NEIGHBOURS, shard_of

BIN_MAGIC = b"GAS1"
BASE_SHARD_DIGITS = 3
DELTA_SHARD_DIGITS = 2
PAGE_SHIFT = 24
CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
EMPTY_SCORE = -32768


def public_id(crop_id: int) -> str:
    """Encode an integer v3 crop id using the same Crockford base32 as `atlas3.ts`."""
    if not isinstance(crop_id, int) or crop_id <= 0:
        raise ValueError(f"invalid crop id: {crop_id!r}")
    number, encoded = crop_id, ""
    while number:
        number, digit = divmod(number, 32)
        encoded = CROCKFORD[digit] + encoded
    return encoded


def encode_bin_shard(entries: dict[int, tuple[list[tuple[int, float]], list[tuple[int, float]]]],
                     *, k: int = NEIGHBOURS) -> bytes:
    """Serialize `{crop_id: (similar, filed_differently)}` to deterministic `GAS1` binary format."""
    ordered = sorted(entries.items(), key=lambda kv: kv[0])
    count = len(ordered)
    header = struct.pack("<4sIHH", BIN_MAGIC, count, k, 0)
    ids_buf = bytearray(count * 8)
    offsets_buf = bytearray((count + 1) * 4)
    payload = bytearray()
    for i, (cid, (sim, diff)) in enumerate(ordered):
        struct.pack_into("<Q", ids_buf, i * 8, cid)
        struct.pack_into("<I", offsets_buf, i * 4, len(payload))
        sim_slice = sim[:k]
        diff_slice = diff[:k]
        payload.append(len(sim_slice))
        payload.append(len(diff_slice))
        for nid, score in sim_slice:
            milli = max(-32767, min(32767, int(round(score * 1000.0))))
            payload += struct.pack("<Qh", nid, milli)
        for nid, score in diff_slice:
            milli = max(-32767, min(32767, int(round(score * 1000.0))))
            payload += struct.pack("<Qh", nid, milli)
    struct.pack_into("<I", offsets_buf, count * 4, len(payload))
    return header + bytes(ids_buf) + bytes(offsets_buf) + bytes(payload)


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
            updated_at REAL NOT NULL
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
    return db


def _get_meta(db: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def _set_meta(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, value))


def _content_fingerprint(image_key: str | None, source_id: str | None, encoder: str) -> str:
    basis = f"img:{image_key}" if image_key else f"src:{source_id or ''}"
    return hashlib.sha256(f"{basis}:{encoder}".encode()).hexdigest()[:24]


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
        changed_pages = [(pid, rev) for pid, rev in live_pages.items() if known_pages.get(pid) != rev]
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
                        f"SELECT crop_id, label, image_key, fingerprint, vector_row, status FROM crops WHERE page_id IN ({placeholders})",
                        batch_pids,
                    ):
                        existing_batch[row[0]] = row[1:]

                upserts = []
                updates_revive = []
                updates_recut = []
                updates_label = []
                updates_meta = []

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
                            prev_label, prev_img_key, prev_fp, vec_row, prev_status = prev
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
                           dirty_vec=?, dirty_nb=1, dirty_pub=1, updated_at=? WHERE crop_id=?""",
                        updates_revive,
                    )
                if updates_recut:
                    db.executemany(
                        """UPDATE crops SET label=?, image_key=?, record_pack=?, record_offset=?, record_size=?,
                           fingerprint=?, vector_row=NULL, status='active', dirty_vec=1, dirty_nb=1, dirty_pub=1, updated_at=?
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
                db.executemany("INSERT OR REPLACE INTO pages(page_id, rev) VALUES(?, ?)", batch)
                db.commit()
                if len(changed_pages) >= page_batch and ((start + len(batch)) % (page_batch * 2) == 0 or start + len(batch) == len(changed_pages)):
                    _log(f"snapshot: {start + len(batch)}/{len(changed_pages)} pages ({added} added, {time.time() - t0:.1f}s)")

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


def _resolve_media_locations(atlas_out: Path, wanted_keys: set[str], work_root: Path) -> dict[str, tuple[Path, int, int]]:
    """Resolve `image_key -> (local_pack_path, offset, size)` using `atlas_out/media/` shards + local packs."""
    if not wanted_keys:
        return {}
    # Index local pack files once by basename (`<sha256>.bin` or `pack-NNNN.bin`)
    local_packs: dict[str, Path] = {}
    for candidate in work_root.glob("**/packs/*.bin"):
        local_packs.setdefault(f"packs/{candidate.name}", candidate)
    if not local_packs:
        return {}

    by_shard: dict[str, list[str]] = defaultdict(list)
    for key in wanted_keys:
        by_shard[key[:3]].append(key)

    resolved: dict[str, tuple[Path, int, int]] = {}
    media_dir = atlas_out / "media"
    for prefix, keys in by_shard.items():
        shard_path = media_dir / f"{prefix}.json.gz"
        if not shard_path.is_file():
            continue
        try:
            data = json.loads(gzip.decompress(shard_path.read_bytes()))
        except (OSError, ValueError):
            continue
        objects = data.get("objects") or []
        entries = data.get("entries") or {}
        for key in keys:
            rec = entries.get(key)
            if not rec or len(rec) < 3:
                continue
            obj_name = objects[rec[0]] if isinstance(rec[0], int) and rec[0] < len(objects) else None
            if obj_name and obj_name in local_packs:
                resolved[key] = (local_packs[obj_name], int(rec[1]), int(rec[2]))
    return resolved


def _is_webp(data: bytes) -> bool:
    return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _fetch_webp_bytes(keys: list[str], base_url: str, *, workers: int = 8) -> dict[str, bytes]:
    from concurrent.futures import ThreadPoolExecutor
    import httpx

    out: dict[str, bytes] = {}
    if not keys:
        return out
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        def one(key: str) -> tuple[str, bytes | None]:
            try:
                resp = client.get(f"{base_url.rstrip('/')}/atlas/media/{key}.webp")
                resp.raise_for_status()
                if _is_webp(resp.content):
                    return key, resp.content
            except httpx.HTTPError:
                pass
            return key, None

        with ThreadPoolExecutor(workers) as pool:
            for key, body in pool.map(one, keys):
                if body is not None:
                    out[key] = body
    return out


def embed_pending(store: Path, atlas_out: Path, *, checkpoint: Path, work_root: Path = Path("work"),
                  base_url: str = "https://glyphatlas.org", max_embed: int = 50000,
                  batch_size: int = 512, workers: int = 4) -> dict:
    """Embed pending crops in bounded chunks, appending directly to `vectors.f16`."""
    from PIL import Image
    from .classify import preprocess
    from .form_clusters import Encoder

    db = open_inventory(store)
    try:
        rows = db.execute(
            """SELECT crop_id, source_id, image_key FROM crops
               WHERE status='active' AND dirty_vec=1
               ORDER BY crop_id LIMIT ?""",
            (max_embed,),
        ).fetchall()
        if not rows:
            return {"embedded": 0, "missing_media": 0, "remaining": 0}

        wanted_keys = {img_key for _, _, img_key in rows if img_key}
        local_packs = _resolve_media_locations(atlas_out, wanted_keys, work_root)
        encoder = Encoder(checkpoint)
        dim = int(_get_meta(db, "dim", "0") or 0)

        embedded = 0
        missing = 0
        chunk_size = 4096
        for start in range(0, len(rows), chunk_size):
            chunk = rows[start:start + chunk_size]
            need_http = [img_key for _, _, img_key in chunk if img_key and img_key not in local_packs]
            fetched = _fetch_webp_bytes(list(dict.fromkeys(need_http)), base_url, workers=max(4, workers))

            ok_cids: list[int] = []
            ok_arrays: list[np.ndarray] = []
            bad_cids: list[int] = []

            for cid, _src_id, img_key in chunk:
                raw: bytes | None = None
                if img_key and img_key in local_packs:
                    pack_path, offset, size = local_packs[img_key]
                    try:
                        with open(pack_path, "rb") as fh:
                            fh.seek(offset)
                            raw = fh.read(size)
                    except OSError:
                        raw = None
                elif img_key and img_key in fetched:
                    raw = fetched[img_key]

                if not raw:
                    bad_cids.append(cid)
                    continue
                try:
                    with Image.open(io.BytesIO(raw)) as img:
                        ok_arrays.append(np.asarray(preprocess(img, size=encoder.size), dtype=np.uint8))
                    ok_cids.append(cid)
                except (OSError, ValueError):
                    bad_cids.append(cid)

            if ok_cids:
                vecs_parts = []
                for b in range(0, len(ok_arrays), batch_size):
                    vecs_parts.append(encoder(np.stack(ok_arrays[b:b + batch_size])).astype(np.float16))
                batch_vecs = np.concatenate(vecs_parts, axis=0)
                if dim == 0:
                    dim = int(batch_vecs.shape[1])
                    _set_meta(db, "dim", str(dim))
                row_start = _append_vectors(store, batch_vecs)
                db.executemany(
                    "UPDATE crops SET vector_row=?, dirty_vec=0, dirty_nb=1, dirty_pub=1 WHERE crop_id=?",
                    [(row_start + i, cid) for i, cid in enumerate(ok_cids)],
                )
                embedded += len(ok_cids)

            if bad_cids:
                db.executemany(
                    "UPDATE crops SET status='missing_media', dirty_vec=0 WHERE crop_id=?",
                    [(cid,) for cid in bad_cids],
                )
                missing += len(bad_cids)
            db.commit()

        remaining = db.execute("SELECT count(*) FROM crops WHERE status='active' AND dirty_vec=1").fetchone()[0]
        _log(f"embed_pending: embedded={embedded}, missing_media={missing}, remaining={remaining}")
        return {"embedded": embedded, "missing_media": missing, "remaining": remaining}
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


def _merge_topk_row(ids_row: np.ndarray, scores_row: np.ndarray, cand_id: int, cand_score: int) -> bool:
    """Insert `(cand_id, cand_score)` into a descending top-k row if it beats the worst slot."""
    if cand_score <= int(scores_row[-1]):
        return False
    # Avoid duplicates
    existing = np.flatnonzero(ids_row == cand_id)
    if existing.size:
        idx = int(existing[0])
        if cand_score <= int(scores_row[idx]):
            return False
        scores_row[idx] = cand_score
    else:
        ids_row[-1] = cand_id
        scores_row[-1] = cand_score
    order = np.argsort(-scores_row, kind="stable")
    ids_row[:] = ids_row[order]
    scores_row[:] = scores_row[order]
    return True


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


def update_neighbours(store: Path, *, k: int = NEIGHBOURS, block: int = 1024, gallery: int = 262144,
                      full: bool = False, device: str | None = None) -> dict:
    """Compute exact top-k neighbours: full on catch-up, or incremental `new x all` afterwards.

    Uses PyTorch CUDA when available (default), with a pure-NumPy CPU path for CI and small galleries.
    """
    use_torch = False
    torch = None
    if device != "cpu":
        try:
            import torch as _torch
            if device == "cuda" or _torch.cuda.is_available():
                torch = _torch
                use_torch = True
        except ImportError:
            if device == "cuda":
                raise
    dev = "cuda" if use_torch else "cpu"
    db = open_inventory(store)
    try:
        dim = int(_get_meta(db, "dim", "0") or 0)
        nrows = _vector_count(store, dim)
        if dim == 0 or nrows == 0:
            return {"updated": 0, "reverse_updated": 0, "mode": "empty"}

        active = db.execute(
            "SELECT crop_id, vector_row, label, dirty_nb FROM crops WHERE status='active' AND vector_row IS NOT NULL ORDER BY vector_row"
        ).fetchall()
        if len(active) < 2:
            return {"updated": 0, "reverse_updated": 0, "mode": "too_small"}

        paths = _neighbour_paths(store)
        is_full = full or not paths["meta"].is_file()

        crop_ids = np.array([r[0] for r in active], dtype=np.uint64)
        vec_rows = np.array([r[1] for r in active], dtype=np.int64)
        labels = [r[2] for r in active]
        dirty_mask = np.array([bool(r[3]) for r in active], dtype=bool)

        retired_dirty = {
            r[0] for r in db.execute("SELECT crop_id FROM crops WHERE status='retired' AND dirty_nb=1")
        }

        sim_ids, sim_scores, diff_ids, diff_scores = _grow_neighbour_arrays(store, nrows, k)

        if is_full:
            query_indices = np.arange(len(active), dtype=np.int64)
        else:
            # Also re-query any active crop whose stored neighbours contain a retired crop.
            if retired_dirty:
                retired_arr = np.fromiter(retired_dirty, dtype=np.uint64)
                active_sim = sim_ids[vec_rows]
                active_diff = diff_ids[vec_rows]
                stale = np.isin(active_sim, retired_arr).any(axis=1) | np.isin(active_diff, retired_arr).any(axis=1)
                dirty_mask |= stale
            query_indices = np.flatnonzero(dirty_mask)

        if query_indices.size == 0:
            if retired_dirty:
                db.execute("UPDATE crops SET dirty_nb=0 WHERE status='retired' AND dirty_nb=1")
                db.commit()
            return {"updated": 0, "reverse_updated": 0, "mode": "idle"}

        mem_vecs = np.memmap(store / "vectors.f16", dtype=np.float16, mode="r", shape=(nrows, dim))
        gallery_np = np.array(mem_vecs[vec_rows], copy=True)
        codes: dict[str, int] = {}
        label_codes_np = np.array([codes.setdefault(lb, len(codes)) if lb else -1 for lb in labels], dtype=np.int64)
        width = min(k, len(active) - 1)

        if use_torch:
            gallery_vecs = torch.from_numpy(gallery_np).to(dev)
            label_codes = torch.from_numpy(label_codes_np).to(dev)

        reverse_updated = 0
        if not is_full:
            min_sim = sim_scores[vec_rows, width - 1].astype(np.int32)
            min_diff = diff_scores[vec_rows, width - 1].astype(np.int32)

        for start in range(0, len(query_indices), block):
            q_idx = query_indices[start:start + block]
            if use_torch:
                q_pos = torch.from_numpy(q_idx).to(dev)
                query = gallery_vecs[q_pos]
                own = label_codes[q_pos]

                best_sim_s = torch.full((len(q_idx), 0), -2.0, device=dev)
                best_sim_i = torch.zeros((len(q_idx), 0), dtype=torch.long, device=dev)
                best_diff_s = torch.full((len(q_idx), 0), -2.0, device=dev)
                best_diff_i = torch.zeros((len(q_idx), 0), dtype=torch.long, device=dev)

                for chunk in range(0, len(active), gallery):
                    g_end = min(len(active), chunk + gallery)
                    scores = (query @ gallery_vecs[chunk:g_end].T).float()
                    inside = q_pos - chunk
                    mine = (inside >= 0) & (inside < scores.shape[1])
                    if mine.any():
                        scores[torch.nonzero(mine).squeeze(1), inside[mine]] = -2.0

                    other = label_codes[chunk:g_end]
                    differ = scores.masked_fill((other[None, :] == own[:, None]) | (other[None, :] < 0), -2.0)

                    ls, li = scores.topk(min(width, scores.shape[1]), dim=1)
                    best_sim_s = torch.cat([best_sim_s, ls], dim=1)
                    best_sim_i = torch.cat([best_sim_i, li + chunk], dim=1)
                    best_sim_s, pick = best_sim_s.topk(min(width, best_sim_s.shape[1]), dim=1)
                    best_sim_i = best_sim_i.gather(1, pick)

                    ds, di = differ.topk(min(width, differ.shape[1]), dim=1)
                    best_diff_s = torch.cat([best_diff_s, ds], dim=1)
                    best_diff_i = torch.cat([best_diff_i, di + chunk], dim=1)
                    best_diff_s, pick_d = best_diff_s.topk(min(width, best_diff_s.shape[1]), dim=1)
                    best_diff_i = best_diff_i.gather(1, pick_d)

                    if not is_full:
                        milli = torch.clamp(torch.round(scores * 1000.0), -32767, 32767).to(torch.int32)
                        thresh_s = torch.from_numpy(min_sim[chunk:g_end]).to(dev)
                        hits_s = torch.nonzero(milli > thresh_s[None, :], as_tuple=False).cpu().numpy()
                        for qi_local, gi_local in hits_s:
                            g_idx = chunk + int(gi_local)
                            q_global = int(q_idx[int(qi_local)])
                            if g_idx == q_global:
                                continue
                            sc = int(milli[int(qi_local), int(gi_local)].item())
                            g_vrow = int(vec_rows[g_idx])
                            q_cid = int(crop_ids[q_global])
                            if _merge_topk_row(sim_ids[g_vrow], sim_scores[g_vrow], q_cid, sc):
                                min_sim[g_idx] = int(sim_scores[g_vrow, width - 1])
                                reverse_updated += 1
                            if label_codes_np[g_idx] >= 0 and label_codes_np[q_global] >= 0 and label_codes_np[g_idx] != label_codes_np[q_global]:
                                if _merge_topk_row(diff_ids[g_vrow], diff_scores[g_vrow], q_cid, sc):
                                    min_diff[g_idx] = int(diff_scores[g_vrow, width - 1])

                sim_s_np = best_sim_s.cpu().numpy()
                sim_i_np = best_sim_i.cpu().numpy()
                diff_s_np = best_diff_s.cpu().numpy()
                diff_i_np = best_diff_i.cpu().numpy()
            else:
                query_np = gallery_np[q_idx].astype(np.float32)
                own_np = label_codes_np[q_idx]
                sim_s_np = np.full((len(q_idx), 0), -2.0, dtype=np.float32)
                sim_i_np = np.zeros((len(q_idx), 0), dtype=np.int64)
                diff_s_np = np.full((len(q_idx), 0), -2.0, dtype=np.float32)
                diff_i_np = np.zeros((len(q_idx), 0), dtype=np.int64)

                for chunk in range(0, len(active), gallery):
                    g_end = min(len(active), chunk + gallery)
                    scores = query_np @ gallery_np[chunk:g_end].astype(np.float32).T
                    inside = q_idx - chunk
                    mine = (inside >= 0) & (inside < scores.shape[1])
                    if mine.any():
                        scores[np.nonzero(mine)[0], inside[mine]] = -2.0

                    other = label_codes_np[chunk:g_end]
                    differ = np.where((other[None, :] == own_np[:, None]) | (other[None, :] < 0), -2.0, scores)

                    ls, li = _topk_2d_numpy(scores, width)
                    sim_s_np = np.concatenate([sim_s_np, ls], axis=1)
                    sim_i_np = np.concatenate([sim_i_np, li + chunk], axis=1)
                    sim_s_np, pick = _topk_2d_numpy(sim_s_np, width)
                    sim_i_np = np.take_along_axis(sim_i_np, pick, axis=1)

                    ds, di = _topk_2d_numpy(differ, width)
                    diff_s_np = np.concatenate([diff_s_np, ds], axis=1)
                    diff_i_np = np.concatenate([diff_i_np, di + chunk], axis=1)
                    diff_s_np, pick_d = _topk_2d_numpy(diff_s_np, width)
                    diff_i_np = np.take_along_axis(diff_i_np, pick_d, axis=1)

                    if not is_full:
                        milli = np.clip(np.round(scores * 1000.0), -32767, 32767).astype(np.int32)
                        hits_q, hits_g = np.nonzero(milli > min_sim[chunk:g_end][None, :])
                        for qi_local, gi_local in zip(hits_q, hits_g, strict=True):
                            g_idx = chunk + int(gi_local)
                            q_global = int(q_idx[int(qi_local)])
                            if g_idx == q_global:
                                continue
                            sc = int(milli[int(qi_local), int(gi_local)])
                            g_vrow = int(vec_rows[g_idx])
                            q_cid = int(crop_ids[q_global])
                            if _merge_topk_row(sim_ids[g_vrow], sim_scores[g_vrow], q_cid, sc):
                                min_sim[g_idx] = int(sim_scores[g_vrow, width - 1])
                                reverse_updated += 1
                            if label_codes_np[g_idx] >= 0 and label_codes_np[q_global] >= 0 and label_codes_np[g_idx] != label_codes_np[q_global]:
                                if _merge_topk_row(diff_ids[g_vrow], diff_scores[g_vrow], q_cid, sc):
                                    min_diff[g_idx] = int(diff_scores[g_vrow, width - 1])

            for n, active_idx in enumerate(q_idx):
                vrow = int(vec_rows[active_idx])
                sim_ids[vrow] = 0
                sim_scores[vrow] = EMPTY_SCORE
                diff_ids[vrow] = 0
                diff_scores[vrow] = EMPTY_SCORE

                valid_s = sim_s_np[n] > -1.5
                ns = int(valid_s.sum())
                if ns:
                    sim_ids[vrow, :ns] = crop_ids[sim_i_np[n, valid_s]]
                    sim_scores[vrow, :ns] = np.clip(np.round(sim_s_np[n, valid_s] * 1000.0), -32767, 32767).astype(np.int16)

                if labels[active_idx]:
                    valid_d = diff_s_np[n] > -1.5
                    nd = int(valid_d.sum())
                    if nd:
                        diff_ids[vrow, :nd] = crop_ids[diff_i_np[n, valid_d]]
                        diff_scores[vrow, :nd] = np.clip(np.round(diff_s_np[n, valid_d] * 1000.0), -32767, 32767).astype(np.int16)

        sim_ids.flush()
        sim_scores.flush()
        diff_ids.flush()
        diff_scores.flush()

        db.executemany(
            "UPDATE crops SET dirty_nb=0, dirty_pub=1 WHERE crop_id=?",
            [(int(crop_ids[i]),) for i in query_indices],
        )
        if retired_dirty:
            db.execute("UPDATE crops SET dirty_nb=0 WHERE status='retired' AND dirty_nb=1")
        db.commit()
        _log(f"update_neighbours: mode={'full' if is_full else 'incremental'}, updated={int(query_indices.size)}, reverse={reverse_updated}, gallery={len(active)}")
        return {
            "updated": int(query_indices.size),
            "reverse_updated": reverse_updated,
            "mode": "full" if is_full else "incremental",
            "gallery": len(active),
        }
    finally:
        db.close()


def _write_bin_shards(store: Path, rows: list[tuple[int, int]], out_dir: Path, *, digits: int, k: int) -> dict:
    """Write gzipped `GAS1` shards for `(crop_id, vector_row)` pairs."""
    paths = _neighbour_paths(store)
    meta = json.loads(paths["meta"].read_text())
    nrows = int(meta["rows"])
    arr_k = int(meta["k"])
    sim_ids = np.memmap(paths["sim_ids"], dtype=np.uint64, mode="r", shape=(nrows, arr_k))
    sim_scores = np.memmap(paths["sim_scores"], dtype=np.int16, mode="r", shape=(nrows, arr_k))
    diff_ids = np.memmap(paths["diff_ids"], dtype=np.uint64, mode="r", shape=(nrows, arr_k))
    diff_scores = np.memmap(paths["diff_scores"], dtype=np.int16, mode="r", shape=(nrows, arr_k))

    buckets: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for cid, vrow in rows:
        buckets[shard_of(public_id(cid), digits)].append((cid, vrow))

    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    digest = hashlib.sha256()

    for shard_name in sorted(buckets):
        entries = {}
        for cid, vrow in buckets[shard_name]:
            s_list = [
                (int(nid), int(sc) / 1000.0)
                for nid, sc in zip(sim_ids[vrow, :k], sim_scores[vrow, :k], strict=True)
                if nid > 0 and sc > EMPTY_SCORE
            ]
            d_list = [
                (int(nid), int(sc) / 1000.0)
                for nid, sc in zip(diff_ids[vrow, :k], diff_scores[vrow, :k], strict=True)
                if nid > 0 and sc > EMPTY_SCORE
            ]
            entries[cid] = (s_list, d_list)
        gz = compress_deterministic(encode_bin_shard(entries, k=k))
        (out_dir / f"{shard_name}.bin.gz").write_bytes(gz)
        total_bytes += len(gz)
        digest.update(shard_name.encode())
        digest.update(hashlib.sha256(gz).digest())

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
                        grace_seconds: float, now: float, dry_run: bool) -> list[str]:
    pruned = []
    rows = db.execute("SELECT prefix, published_at FROM published ORDER BY published_at ASC").fetchall()
    for prefix, published_at in rows:
        if prefix in keep or (now - published_at) < grace_seconds:
            continue
        if not dry_run:
            subprocess.run(["rclone", "purge", f"{r2_bucket}/similar/{prefix}"], check=False)
            db.execute("DELETE FROM published WHERE prefix=?", (prefix,))
        pruned.append(prefix)
    if not dry_run and pruned:
        db.commit()
    return pruned


def publish(store: Path, *, k: int = NEIGHBOURS, min_delta: int = 500, max_delta_age_hours: float = 24.0,
            rebase_days: float = 7.0, rebase_fraction: float = 0.05, grace_hours: float = 48.0,
            min_coverage: float = 0.4,
            r2_bucket: str = "r2:glyph-atlas", force: bool = False, force_rebase: bool = False,
            dry_run: bool = False, now: float | None = None) -> dict:
    """Publish debounced delta shards or a weekly base rebase to R2, then prune expired prefixes."""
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

        if not need_rebase and not force:
            if not dirty:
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
                _rclone_upload(staging / "base", f"{r2_bucket}/similar/{new_rev}")
                _rclone_put_json(pointer, f"{r2_bucket}/similar/current.json", staging / "current.json")
                if base_rev and base_rev != new_rev:
                    _set_meta(db, "prev_base_revision", base_rev)
                    prev_base_rev = base_rev
                _set_meta(db, "base_revision", new_rev)
                _set_meta(db, "delta_revision", "")
                _set_meta(db, "last_rebase_at", str(clock))
                _set_meta(db, "last_publish_at", str(clock))
                _set_meta(db, "gallery_count", str(n_active))
                db.execute("INSERT OR REPLACE INTO published(prefix, kind, published_at) VALUES(?, 'base', ?)", (new_rev, clock))
                db.execute("UPDATE crops SET dirty_pub=0 WHERE dirty_pub=1")
                db.commit()
            keep = {r for r in (new_rev, prev_base_rev) if r}
            pruned = _prune_old_prefixes(db, r2_bucket, keep=keep, grace_seconds=grace_hours * 3600.0, now=clock, dry_run=dry_run)
            shutil.rmtree(staging, ignore_errors=True)
            return {"published": True, "mode": "base", "revision": new_rev, **summary, "pruned": pruned, "dry_run": dry_run}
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
                _rclone_upload(staging / "delta", f"{r2_bucket}/similar/{new_delta}")
                _rclone_put_json(pointer, f"{r2_bucket}/similar/current.json", staging / "current.json")
                _set_meta(db, "delta_revision", new_delta)
                _set_meta(db, "last_publish_at", str(clock))
                _set_meta(db, "gallery_count", str(n_active))
                db.execute("INSERT OR REPLACE INTO published(prefix, kind, published_at) VALUES(?, 'delta', ?)", (new_delta, clock))
                db.commit()
            keep = {r for r in (base_rev, prev_base_rev, new_delta) if r}
            pruned = _prune_old_prefixes(db, r2_bucket, keep=keep, grace_seconds=grace_hours * 3600.0, now=clock, dry_run=dry_run)
            shutil.rmtree(staging, ignore_errors=True)
            return {"published": True, "mode": "delta", "revision": f"{base_rev}+{new_delta}", **summary, "pruned": pruned, "dry_run": dry_run}
    finally:
        db.close()


def tick(store: Path, atlas_out: Path, *, checkpoint: Path, legacy_dirs: list[Path] | None = None,
         work_root: Path = Path("work"), max_embed: int = 50000, k: int = NEIGHBOURS,
         min_delta: int = 500, force_publish: bool = False, force_rebase: bool = False,
         dry_run: bool = False) -> dict:
    """Run one resumable continuous-sync tick: snapshot -> bootstrap -> embed -> neighbours -> publish."""
    encoder = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    snap = snapshot(store, atlas_out, encoder=encoder)
    if "skipped" in snap:
        return {"snapshot": snap}

    boot = bootstrap_legacy(store, legacy_dirs or [], encoder=encoder) if legacy_dirs else {"reused": 0, "remaining": 0}
    emb = embed_pending(store, atlas_out, checkpoint=checkpoint, work_root=work_root, max_embed=max_embed)
    nb = update_neighbours(store, k=k)
    pub = publish(store, k=k, min_delta=min_delta, force=force_publish, force_rebase=force_rebase, dry_run=dry_run)
    return {"snapshot": snap, "bootstrap": boot, "embed": emb, "neighbours": nb, "publish": pub}
