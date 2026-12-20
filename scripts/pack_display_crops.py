"""Move the display crop descriptors into the SQLite store `MediaCache` reads.

    uv run scripts/pack_display_crops.py [--directory DIR] [--delete] [--workers N]

Every `<key[:2]>/<key>.json` under the directory is checked against its name and inserted; a rerun
inserts nothing it already holds. `--delete` removes a JSON file only after the store answers for its
key, so an interrupted run loses nothing. A file whose content does not hash to its name is reported
and kept for inspection.
"""

from __future__ import annotations

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from glyph_atlas import images
from glyph_atlas.review.media import open_store

PROGRESS = 1_000_000


def read(path: Path) -> tuple[str, str] | None:
    """The key and spec of one descriptor, or None when its content does not hash to its name."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != path.stem:
        return None
    return path.stem, raw.decode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="display crop directory (default: the image cache's)")
    parser.add_argument("--delete", action="store_true", help="remove the JSON files the store now holds")
    parser.add_argument("--workers", type=int, default=8, help="parallel file readers")
    parser.add_argument("--batch", type=int, default=20_000, help="rows per transaction")
    args = parser.parse_args()
    directory = args.directory or images.cache_root() / "display-crops"
    store = open_store(directory)
    shards = sorted(path for path in directory.iterdir() if path.is_dir() and len(path.name) == 2)
    read_count = inserted = bad = 0
    bad_paths: set[Path] = set()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for shard in shards:
            paths = sorted(shard.glob("*.json"))
            for start in range(0, len(paths), args.batch):
                chunk = paths[start:start + args.batch]
                before = store.total_changes
                rows = []
                for path, row in zip(chunk, pool.map(read, chunk), strict=True):
                    if row is None:
                        bad += 1
                        bad_paths.add(path)
                    else:
                        rows.append(row)
                if rows:
                    store.execute("BEGIN")
                    try:
                        store.executemany("INSERT OR IGNORE INTO descriptors(key, spec) VALUES (?, ?)", rows)
                        store.execute("COMMIT")
                    except Exception:
                        store.execute("ROLLBACK")
                        raise
                inserted += store.total_changes - before
                read_count += len(chunk)
                if read_count // PROGRESS != (read_count - len(chunk)) // PROGRESS:
                    print(f"read {read_count:,} files, inserted {inserted:,} rows, {bad:,} bad", flush=True)
    print(f"read {read_count:,} files, inserted {inserted:,} rows, {bad:,} bad", flush=True)
    if not args.delete:
        return
    removed = 0
    for shard in shards:
        for path in sorted(shard.glob("*.json")):
            if path in bad_paths:
                continue
            if store.execute("SELECT 1 FROM descriptors WHERE key = ?", (path.stem,)).fetchone() is None:
                continue
            path.unlink()
            removed += 1
            if removed % PROGRESS == 0:
                print(f"removed {removed:,} files", flush=True)
        try:
            shard.rmdir()
        except OSError:
            # A descriptor that failed its check, or a rendered image, still lives here.
            pass
    print(f"removed {removed:,} files", flush=True)


if __name__ == "__main__":
    main()
