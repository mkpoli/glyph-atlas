"""The image key map: where each published image sits in its pack, as R2 shards.

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/media_map.py <media.sqlite> [--dry-run]

An image's URL is `/atlas/media/<key>.webp`, its key the SHA-256 the exporter named it by. The map
holds one shard per first three hex digits of the key, `v3/media/<prefix>.json.gz`:
`{"objects": [pack, ...], "keys": {<rest of key>: [object index, offset, size]}}`, with a fourth
member for a content type other than image/webp. A key's place never changes: a run merges the keys
of a `media` table into the local copies under `out/media/` and uploads the shards that changed. The
publisher does the same with a catalogue's `media` table, and takes the images of withdrawn crops
out (`remove`), both only once its run is recorded as pending, so a run that stops before then
leaves the shards as they were.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import json
import os
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

from build import OUT
from pack_names import addressed

PREFIX = "v3/media/"
WEBP = "image/webp"


def shard_path(prefix):
    return OUT / "media" / f"{prefix}.json.gz"


def read_shard(prefix):
    path = shard_path(prefix)
    if not path.exists():
        return {"objects": [], "keys": {}}
    return json.loads(gzip.decompress(path.read_bytes()))


def require_range(ends, obj, offset, size):
    """Track the minimum length of each content-addressed pack. Older numbered packs live elsewhere."""
    if addressed(obj):
        if type(offset) is not int or type(size) is not int or offset < 0 or size <= 0:
            sys.exit(f"invalid image pack range in {obj} at {offset} of size {size}")
        ends[obj] = max(ends.get(obj, 0), offset + size)


def pack_ends(places):
    ends = {}
    for obj, offset, size in places:
        require_range(ends, obj, offset, size)
    return ends


def grown(rows):
    """One local shard after another that (key, object, offset, size, content_type) rows name, as (prefix, the
    shard as merged or None when it gains no key, the rows whose keys are new, and where each key's image is
    served from, as {key: [object, offset, size]}). All shards together take gigabytes, so none is kept here.
    A key names one image, so a key already mapped keeps its place, and a copy of its image in another
    pack (a page exported again) is left unused. A new key in a pack not named by its content stops the run."""
    by_prefix = defaultdict(list)
    for row in rows:
        by_prefix[row[0][:3]].append(tuple(row))
    for prefix, members in sorted(by_prefix.items()):
        shard, fresh, placed = read_shard(prefix), [], {}
        objects = {name: i for i, name in enumerate(shard["objects"])}
        for key, obj, offset, size, content_type in members:
            old = shard["keys"].get(key[3:])
            if old is not None:
                placed[key] = [shard["objects"][old[0]], old[1], old[2]]
                continue
            if not addressed(obj):
                sys.exit(f"image {key} is new and sits in {obj}, a numbered pack the bucket may hold with other bytes; "
                         "name the catalogue's packs by their content first (address_packs.py); nothing written")
            if obj not in objects:
                objects[obj] = len(shard["objects"])
                shard["objects"].append(obj)
            shard["keys"][key[3:]] = [objects[obj], offset, size] + ([] if content_type in (None, WEBP) else [content_type])
            fresh.append((key, obj, offset, size, content_type))
            placed[key] = [obj, offset, size]
        yield prefix, shard if fresh else None, fresh, placed


def grow(rows):
    """What a merge of the rows would do, with nothing written: the prefixes of the shards that gain keys, the
    rows whose keys are new, and where each key's image is served from."""
    prefixes, fresh, placed = [], [], {}
    for prefix, shard, new, places in grown(rows):
        if shard:
            prefixes.append(prefix)
        fresh += new
        placed |= places
    return prefixes, fresh, placed


def merge(rows):
    """Merge (key, object, offset, size, content_type) rows into the local shards and return the number
    of new keys and of shards they fall in."""
    rows = [tuple(row) for row in rows]
    if not all(addressed(row[1]) for row in rows):
        grow(rows)  # A key that may not be added stops the run before any shard is written.
    keys = shards = 0
    for prefix, shard, fresh, _placed in grown(rows):
        if shard:
            write({prefix: shard})
            keys, shards = keys + len(fresh), shards + 1
    return keys, shards


def write(shards):
    """Write changed shards to their local copies, each listed in `out/media/unsent` until `send` has
    uploaded it, so a run that stops between the two leaves it for the next."""
    (OUT / "media").mkdir(parents=True, exist_ok=True)
    with open(OUT / "media" / "unsent", "a") as unsent:
        unsent.write("".join(f"{prefix}\n" for prefix in shards))
    for prefix, shard in shards.items():
        # Whole or not at all: a cut-off shard uploaded later would stop every image in it.
        part = shard_path(prefix).with_suffix(".part")
        part.write_bytes(gzip.compress(json.dumps(shard, separators=(",", ":")).encode()))
        os.replace(part, shard_path(prefix))


def remove(keys):
    """Take image keys out of the local shards and return how many were mapped. A pack an image sat in
    stays in its shard's `objects`, so every other key keeps its index."""
    by_prefix = defaultdict(list)
    for key in keys:
        by_prefix[key[:3]].append(key)
    gone = 0
    for prefix, members in sorted(by_prefix.items()):
        shard = read_shard(prefix)
        found = [key for key in members if shard["keys"].pop(key[3:], None) is not None]
        if found:
            write({prefix: shard})
            gone += len(found)
    return gone


def queued_ranges(ends):
    """A send also publishes shards left by an interrupted command. Check only objects still in use."""
    unsent = OUT / "media" / "unsent"
    if unsent.exists():
        for prefix in set(unsent.read_text().split()):
            shard = read_shard(prefix)
            for index, offset, size, *_ in shard["keys"].values():
                require_range(ends, shard["objects"][index], offset, size)


def send(upload):
    """Upload the shards listed in `out/media/unsent` with `upload(files, prefix)`, then clear the list."""
    unsent = OUT / "media" / "unsent"
    if not unsent.exists():
        return 0
    prefixes = sorted(set(unsent.read_text().split()))
    missing = [prefix for prefix in prefixes if not shard_path(prefix).exists()]
    if missing:
        sys.exit(f"out/media/unsent names shards that were never written ({', '.join(missing[:5])}); "
                 "merge their media table again, then remove them from the list")
    upload([shard_path(prefix) for prefix in prefixes], PREFIX)
    unsent.unlink()
    return len(prefixes)


def main():
    from publish import upload, verify_media_packs  # publish imports this module, so it is read here

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("media", type=Path, help="an SQLite file with a media(key, object, offset, size, content_type) table")
    parser.add_argument("--dry-run", action="store_true", help="count what would change and write nothing")
    args = parser.parse_args()
    lock = open(OUT / "mirror.lock", "w")  # noqa: SIM115 -- held until the process exits
    fcntl.flock(lock, fcntl.LOCK_EX)
    src = sqlite3.connect(f"file:{args.media}?mode=ro", uri=True)
    rows = src.execute("SELECT key, object, offset, size, content_type FROM media").fetchall()
    prefixes, fresh, placed = grow(rows)
    print(f"{len(fresh)} new images in {len(prefixes)} shards", flush=True)
    if args.dry_run:
        print("dry run: nothing written or uploaded", flush=True)
        return
    verify_media_packs(pack_ends(placed.values()))
    merge(fresh)
    print(f"{send(upload)} shards uploaded", flush=True)


if __name__ == "__main__":
    main()
