"""Reclaim R2 storage from per-crop context cutouts on pages that carry a hosted page photograph.

The viewer draws such a crop's surroundings from `page.photo`, so its `context_image` is unused weight.
Image bytes sit in shared packs (`packs/<sha256>.bin`) beside crops and photographs that stay, so a
pack is freed by copying what survives into new packs and deleting the old one. The stages run in
order; each reads the state the one before left in the work folder (`out/reclaim/` by default), is a
dry run without `--apply`, and can be run again after a stop.

1. `plan` reads every live page bundle, lists the context keys no bundle would still name once the
   bundles are rewritten (`dead-keys.txt`), and chooses the packs to retire among the packs those keys
   sit in (`plan.json`). A pack that holds none of them is never touched. With `--records-dir` it
   also reads the corpus records; `prune` always does, so a key a record names is kept either way
   and its old pack stays.
2. `compact` copies the surviving images of the chosen packs into new content-addressed packs and
   records each move in `moves.jsonl`. It changes nothing shared and needs only the image map, the
   dead keys and the plan, so it can run on another machine against the bucket (`--remote`).
3. `switch` holds the publish lock. It points the image map at the new packs, rewrites each affected
   bundle once (contexts stripped, `image_place` pointers moved), uploads the bundles, moves
   `pages.rev` in D1 and in `atlas.sqlite`, and sends the changed shards. Old and new packs both stay
   readable, so every cached bundle and shard keeps working.
4. `prune`, at least 24 h later (the edge keeps a bundle entry that long), audits again and takes the
   dead keys that are still unnamed out of the image map.
5. `delete`, at least 25 h after that (the edge keeps a shard for 24 h), deletes each retired pack
   that no shard and no bundle pointer names any more.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import outside_uses

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ATLAS3_DIR", ROOT / "work/atlas-v3"))
DATABASE = "glyph-atlas-v3"
HOSTED_MEDIA_RE = re.compile(r"^/atlas/media/([a-f0-9]{64})\.webp$")
MEDIA_URL_RE = re.compile(rb"/atlas/media/([a-f0-9]{64})\.webp")
DEFAULT_PACK_BYTES = 64 * 1024 * 1024
DEFAULT_MIN_WASTE_RATIO = 0.30
DEFAULT_MIN_WASTE_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_KEPT_RATIO = 0.25
#: Packs deleted between two looks at what other sites show.
DELETE_BATCH = 100
# `BUNDLE_EDGE_SECONDS` in `apps/cloudflare/src/atlas3.ts`: a cached entry may name a context this long.
BUNDLE_HOLD_SECONDS = 24 * 3600
# Strictly exceeds `MEDIA_SHARD_SECONDS = 86400` in `apps/cloudflare/src/atlas3Media.ts`.
MIN_RETIRE_AGE_SECONDS = 25 * 3600
WEBP = "image/webp"
CONTEXT_FIELDS = ("context_image", "context_box", "context_image_place")
PLACED = (("image", "image_place"), ("context_image", "context_image_place"))
Place = tuple[str, int, int]


def media_key(url: str | None) -> str | None:
    """Extract the 64-hex media key from a hosted `/atlas/media/<key>.webp` URL, or None."""
    if not isinstance(url, str):
        return None
    m = HOSTED_MEDIA_RE.fullmatch(url)
    return m.group(1) if m else None


def _valid_positive_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _valid_finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def has_hosted_page_photo(page: dict | None) -> bool:
    """True when a page bundle carries a valid hosted `page.photo` and positive dimensions."""
    if not isinstance(page, dict):
        return False
    return (
        media_key(page.get("photo")) is not None
        and _valid_positive_number(page.get("width"))
        and _valid_positive_number(page.get("height"))
    )


def _crop_matches_page_photo(entry: dict) -> bool:
    """Match the Worker's `pagePhotoContextFor` preconditions exactly."""
    if (
        not isinstance(entry, dict)
        or entry.get("retired")
        or entry.get("record_place")
        or entry.get("context") is False
        or entry.get("proxyable") is False
    ):
        return False
    box = entry.get("crop_box")
    if not isinstance(box, dict):
        return False
    if not (
        _valid_finite_number(box.get("x"))
        and _valid_finite_number(box.get("y"))
        and _valid_positive_number(box.get("w"))
        and _valid_positive_number(box.get("h"))
    ):
        return False
    scale = entry.get("source_scale", [1, 1])
    return isinstance(scale, list) and len(scale) >= 2 and _valid_positive_number(scale[0]) and _valid_positive_number(scale[1])


def _moved(item: dict, place_of: Callable[[str, list], Place | None]) -> dict | None:
    out = None
    for url_field, place_field in PLACED:
        place = item.get(place_field)
        key = media_key(item.get(url_field))
        if key is None or not isinstance(place, list) or len(place) < 3:
            continue
        new = place_of(key, place)
        if new is not None and list(new) != place[:3]:
            out = dict(item) if out is None else out
            out[place_field] = [*new, *place[3:]]
    return out


def move_places(entry: dict, place_of: Callable[[str, list], Place | None]) -> dict | None:
    """`entry` with its pack pointers (its own, its `cuts`' and its `encodings`') set to what
    `place_of(key, place)` answers, or None when none moves."""
    changed = _moved(entry, place_of)
    current = changed or entry
    for field in ("cuts", "encodings"):
        items = current.get(field)
        if not isinstance(items, list):
            continue
        rebuilt = [(_moved(item, place_of) or item) if isinstance(item, dict) else item for item in items]
        if any(new is not old for new, old in zip(rebuilt, items)):
            current = {**current, field: rebuilt}
            changed = current
    return changed


def _strip_entry(entry: dict, stripped: set[str]) -> dict | None:
    """`entry` without its context cutout and its historical cuts' cutouts, or None when it has none."""
    has_context = any(k in entry for k in CONTEXT_FIELDS)
    cuts = entry.get("cuts")
    rebuilt_cuts = None
    if isinstance(cuts, list) and any(isinstance(c, dict) and any(k in c for k in CONTEXT_FIELDS) for c in cuts):
        rebuilt_cuts = []
        for cut in cuts:
            if isinstance(cut, dict) and any(k in cut for k in CONTEXT_FIELDS):
                if key := media_key(cut.get("context_image")):
                    stripped.add(key)
                cut = {k: v for k, v in cut.items() if k not in CONTEXT_FIELDS}
            rebuilt_cuts.append(cut)
    if not has_context and rebuilt_cuts is None:
        return None
    if key := media_key(entry.get("context_image")):
        stripped.add(key)
    updated = {k: v for k, v in entry.items() if k not in CONTEXT_FIELDS}
    if rebuilt_cuts is not None:
        updated["cuts"] = rebuilt_cuts
    if has_context:
        updated["context_basis"] = "page_photo"
    return updated


def rewrite_bundle(
    bundle: dict,
    place_of: Callable[[str, list], Place | None] | None = None,
) -> tuple[dict | None, set[str]]:
    """The bundle one revision on, with the keys of the contexts it no longer names, or (None, set())
    when nothing changes.

    Contexts are stripped only on pages carrying a hosted `page.photo`, whose pixels are the cached
    source file's. A page served only by IIIF keeps its cutouts, because the service's full size can
    differ from the scan the boxes were measured on. With `place_of`, pack pointers move on any page.
    """
    crops = bundle.get("crops")
    if not isinstance(crops, list):
        return None, set()
    strip = has_hosted_page_photo(bundle.get("page"))
    changed = False
    stripped: set[str] = set()
    new_crops: list = []
    for entry in crops:
        if strip and _crop_matches_page_photo(entry) and (updated := _strip_entry(entry, stripped)) is not None:
            entry, changed = updated, True
        if place_of is not None and isinstance(entry, dict) and (moved := move_places(entry, place_of)) is not None:
            entry, changed = moved, True
        new_crops.append(entry)
    if not changed:
        return None, set()
    return {**bundle, "rev": int(bundle["rev"]) + 1, "crops": new_crops}, stripped


def named_keys(raw: bytes) -> set[str]:
    """Every image key a bundle's or a record's JSON names, wherever in it."""
    return {m.decode() for m in MEDIA_URL_RE.findall(raw)}


def live_page_revisions(atlas_db: Path) -> list[tuple[int, int]]:
    """Sorted `(page_id, rev)` pairs from `atlas.sqlite`; a page of revision 0 has no bundle yet."""
    with sqlite3.connect(f"file:{atlas_db}?mode=ro", uri=True, timeout=600) as con:
        rows = con.execute("SELECT id, rev FROM pages WHERE rev > 0 ORDER BY id").fetchall()
    return [(int(pid), int(rev)) for pid, rev in rows]


def iter_live_page_bundles(atlas_db: Path, bundles_dir: Path) -> Iterator[tuple[int, int, dict]]:
    """Each live page's bundle at its `(id, rev)` in `atlas.sqlite`, one at a time.

    Raises `FileNotFoundError` before the first when any is missing, so an unreadable page's images
    are never taken for unnamed ones.
    """
    revisions = live_page_revisions(atlas_db)
    missing = [f"{pid}-{rev}.json.gz" for pid, rev in revisions if not (bundles_dir / f"{pid}-{rev}.json.gz").is_file()]
    if missing:
        raise FileNotFoundError(f"missing {len(missing)} live page bundle(s) in {bundles_dir}: {', '.join(missing[:5])}")
    for pid, rev in revisions:
        yield pid, rev, json.loads(gzip.decompress((bundles_dir / f"{pid}-{rev}.json.gz").read_bytes()))


def encode_bundle(bundle: dict) -> bytes:
    return gzip.compress(json.dumps(bundle, ensure_ascii=False).encode(), mtime=0)


def record_pointers(bundle: dict) -> Iterator[Place]:
    for entry in bundle.get("crops") or ():
        place = entry.get("record_place") if isinstance(entry, dict) else None
        if isinstance(place, list) and len(place) == 3:
            yield str(place[0]), int(place[1]), int(place[2])


def local_reader(root: Path) -> Callable[[str, int, int], bytes]:
    """Byte ranges of pack files under `root` (`root/packs/<name>.bin`)."""
    def read(obj: str, offset: int, size: int) -> bytes:
        with open(root / obj, "rb") as fh:
            fh.seek(offset)
            return fh.read(size)
    return read


def audit(
    atlas_db: Path,
    bundles_dir: Path,
    read_record: Callable[[str, int, int], bytes] | None,
) -> tuple[set[str], dict[str, int]]:
    """The context keys nothing names once every bundle is rewritten, with counts.

    Two passes over the bundles: the first collects what a rewrite strips, the second drops every
    stripped key that a rewritten bundle or a corpus record still names. Without `read_record` the
    corpus records go unread and the counts say so.
    """
    stripped: set[str] = set()
    counts = {"pages": 0, "pages_stripped": 0, "records": 0, "records_read": 0}
    for _pid, _rev, bundle in iter_live_page_bundles(atlas_db, bundles_dir):
        counts["pages"] += 1
        updated, keys = rewrite_bundle(bundle)
        if updated is not None:
            counts["pages_stripped"] += 1
            stripped |= keys
    named: set[str] = set()
    pointers: list[Place] = []
    for _pid, _rev, bundle in iter_live_page_bundles(atlas_db, bundles_dir):
        updated, _keys = rewrite_bundle(bundle)
        named |= named_keys(json.dumps(updated or bundle).encode()) & stripped
        pointers.extend(record_pointers(bundle))
    counts["records"] = len(pointers)
    if read_record is not None:
        pointers.sort()
        for obj, offset, size in pointers:
            raw = read_record(obj, offset, size)
            if len(raw) != size:
                raise RuntimeError(f"short corpus record read in {obj}@{offset}: expected {size}, got {len(raw)}")
            named |= named_keys(raw) & stripped
            counts["records_read"] += 1
    counts["stripped"] = len(stripped)
    counts["still_named"] = len(named)
    return stripped - named, counts


# --- image map -------------------------------------------------------------------------------------


def iter_shards(media_dir: Path) -> Iterator[tuple[str, dict]]:
    for path in sorted(media_dir.glob("*.json.gz")):
        yield path.name.removesuffix(".json.gz"), json.loads(gzip.decompress(path.read_bytes()))


def write_shard(media_dir: Path, prefix: str, shard: dict, *, queue_unsent: bool = True) -> Path:
    """Write one shard whole, listed in `media/unsent` first so a stop between the two leaves it queued."""
    media_dir.mkdir(parents=True, exist_ok=True)
    if queue_unsent:
        with open(media_dir / "unsent", "a") as unsent:
            unsent.write(f"{prefix}\n")
    target = media_dir / f"{prefix}.json.gz"
    part = target.with_suffix(".part")
    part.write_bytes(gzip.compress(json.dumps(shard, separators=(",", ":")).encode()))
    os.replace(part, target)
    return target


def read_shard(media_dir: Path, prefix: str) -> dict | None:
    path = media_dir / f"{prefix}.json.gz"
    return json.loads(gzip.decompress(path.read_bytes())) if path.is_file() else None


def shard_place(shard: dict, rest: str) -> tuple[str, int, int, str | None] | None:
    rec = shard["keys"].get(rest)
    if rec is None:
        return None
    return shard["objects"][rec[0]], int(rec[1]), int(rec[2]), (rec[3] if len(rec) > 3 else None)


def rebuild_shard(shard: dict, placed: dict[str, tuple[str, int, int, str | None]]) -> dict:
    """The shard with the keys in `placed` at their new places and `objects` holding only packs in use."""
    objects: list[str] = []
    index: dict[str, int] = {}
    keys: dict[str, list] = {}
    for rest in shard["keys"]:
        obj, offset, size, ctype = placed.get(rest) or shard_place(shard, rest)
        if obj not in index:
            index[obj] = len(objects)
            objects.append(obj)
        keys[rest] = [index[obj], offset, size] + ([] if ctype in (None, WEBP) else [ctype])
    return {"objects": objects, "keys": keys}


@dataclass(frozen=True)
class LiveEntry:
    key: str
    obj: str
    offset: int
    size: int
    content_type: str | None


@dataclass(frozen=True)
class PackStats:
    obj: str
    live_count: int
    live_bytes: int
    dead_bytes: int
    span_bytes: int

    @property
    def waste_bytes(self) -> int:
        return max(0, self.span_bytes - self.live_bytes)

    @property
    def waste_ratio(self) -> float:
        return (self.waste_bytes / self.span_bytes) if self.span_bytes > 0 else 0.0


def pack_usage(shards: Iterable[tuple[str, dict]], dead: set[str], pack_sizes: dict[str, int]) -> dict[str, PackStats]:
    """Surviving and dead bytes of every pack that holds a dead key. `span_bytes` is the pack's size in
    the bucket; a pack whose size is unknown is left out, so it is never chosen."""
    live: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    gone: dict[str, int] = defaultdict(int)
    for prefix, shard in shards:
        objects = shard["objects"]
        for rest, rec in shard["keys"].items():
            obj = objects[rec[0]]
            if prefix + rest in dead:
                gone[obj] += int(rec[2])
            else:
                live[obj][0] += 1
                live[obj][1] += int(rec[2])
    return {obj: PackStats(obj, live[obj][0], live[obj][1], dead_bytes, int(pack_sizes[obj]))
            for obj, dead_bytes in sorted(gone.items()) if obj in pack_sizes}


def choose_packs(
    usage: dict[str, PackStats],
    *,
    min_waste_ratio: float = DEFAULT_MIN_WASTE_RATIO,
    min_waste_bytes: int = DEFAULT_MIN_WASTE_BYTES,
) -> tuple[list[PackStats], list[PackStats]]:
    """`(dead, compact)`: packs nothing survives in, and packs whose waste passes both thresholds."""
    dead = sorted((s for s in usage.values() if s.live_count == 0), key=lambda s: (-s.span_bytes, s.obj))
    compact = sorted((s for s in usage.values()
                      if s.live_count and s.waste_ratio >= min_waste_ratio and s.waste_bytes >= min_waste_bytes),
                     key=lambda s: (-s.waste_bytes, s.obj))
    return dead, compact


def surviving_entries(shards: Iterable[tuple[str, dict]], packs: set[str], dead: set[str]) -> dict[str, list[LiveEntry]]:
    by_pack: dict[str, list[LiveEntry]] = defaultdict(list)
    for prefix, shard in shards:
        objects = shard["objects"]
        for rest, rec in shard["keys"].items():
            obj = objects[rec[0]]
            if obj in packs and prefix + rest not in dead:
                by_pack[obj].append(LiveEntry(prefix + rest, obj, int(rec[1]), int(rec[2]), rec[3] if len(rec) > 3 else None))
    for entries in by_pack.values():
        entries.sort(key=lambda e: (e.offset, e.key))
    return by_pack


def compact_packs(
    selected_packs: list[str],
    entries_by_pack: dict[str, list[LiveEntry]],
    read_range: Callable[[str, int, int], bytes],
    output_dir: Path,
    *,
    max_pack_bytes: int = DEFAULT_PACK_BYTES,
    sink: Callable[[str, Path, list[dict]], None] | None = None,
) -> list[tuple[str, int]]:
    """Copy the surviving entries of `selected_packs` into new content-addressed packs under
    `output_dir`. `sink(object, path, moves)` is called once per finished pack with its moves
    (`key`, `old`, `new`, `offset`, `size`, `type`). Returns the new packs as `(object, bytes)`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[tuple[str, int]] = []
    buf = bytearray()
    pending: list[tuple[LiveEntry, int]] = []

    def flush() -> None:
        if not buf:
            return
        obj_name = f"packs/{hashlib.sha256(buf).hexdigest()}.bin"
        local_path = output_dir / obj_name.removeprefix("packs/")
        part = local_path.with_suffix(".part")
        part.write_bytes(buf)
        os.replace(part, local_path)
        written.append((obj_name, len(buf)))
        if sink is not None:
            sink(obj_name, local_path, [{"key": e.key, "old": e.obj, "new": obj_name, "offset": offset, "size": e.size,
                                         "type": e.content_type} for e, offset in pending])
        buf.clear()
        pending.clear()

    for pack_obj in selected_packs:
        for entry in entries_by_pack.get(pack_obj, ()):
            if buf and len(buf) + entry.size > max_pack_bytes:
                flush()
            raw = read_range(entry.obj, entry.offset, entry.size)
            if len(raw) != entry.size:
                raise RuntimeError(f"short range read for {entry.key} in {entry.obj}@{entry.offset}: "
                                   f"expected {entry.size} bytes, got {len(raw)}")
            pending.append((entry, len(buf)))
            buf.extend(raw)
    flush()
    return written


def repoint_shards(media_dir: Path, moves: dict[str, dict]) -> tuple[list[str], int, int]:
    """Point each moved key at its new pack, where the image map still holds it at the place it was
    copied from or already at the new one. Returns `(changed shards, keys moved, keys skipped)`."""
    by_prefix: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for key, move in moves.items():
        by_prefix[key[:3]].append((key[3:], move))
    changed: list[str] = []
    moved = skipped = 0
    for prefix, members in sorted(by_prefix.items()):
        shard = read_shard(media_dir, prefix)
        if shard is None:
            skipped += len(members)
            continue
        placed: dict[str, tuple[str, int, int, str | None]] = {}
        for rest, move in members:
            now = shard_place(shard, rest)
            if now is None or now[2] != move["size"]:
                skipped += 1
            elif now[0] == move["new"] and now[1] == move["offset"]:
                continue
            elif now[0] == move["old"]:
                placed[rest] = (move["new"], move["offset"], move["size"], now[3])
            else:
                skipped += 1
        if placed:
            write_shard(media_dir, prefix, rebuild_shard(shard, placed))
            changed.append(prefix)
            moved += len(placed)
    return changed, moved, skipped


def prune_keys(media_dir: Path, keys: Iterable[str], *, apply: bool) -> tuple[list[str], int, int]:
    """Take `keys` out of the image map. Returns `(changed shards, keys removed, bytes they held)`."""
    by_prefix: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        by_prefix[key[:3]].append(key[3:])
    changed: list[str] = []
    removed = freed = 0
    for prefix, rests in sorted(by_prefix.items()):
        shard = read_shard(media_dir, prefix)
        if shard is None:
            continue
        held = [rest for rest in rests if rest in shard["keys"]]
        if not held:
            continue
        freed += sum(int(shard["keys"][rest][2]) for rest in held)
        removed += len(held)
        if apply:
            for rest in held:
                del shard["keys"][rest]
            write_shard(media_dir, prefix, rebuild_shard(shard, {}))
        changed.append(prefix)
    return changed, removed, freed


def unmapped(media_dir: Path, keys: set[str]) -> set[str]:
    """Which of `keys` the image map has no place for."""
    left = set(keys)
    for prefix, shard in iter_shards(media_dir):
        left -= {prefix + rest for rest in shard["keys"]}
    return left


def referenced_packs(media_dir: Path, atlas_db: Path, bundles_dir: Path) -> set[str]:
    """Every pack a shard key, a bundle pointer or a corpus record pointer names."""
    packs: set[str] = set()
    for _prefix, shard in iter_shards(media_dir):
        objects = shard["objects"]
        packs.update(objects[rec[0]] for rec in shard["keys"].values())

    def places(item: dict) -> None:
        for field in ("image_place", "context_image_place", "record_place"):
            place = item.get(field)
            if isinstance(place, list) and place:
                packs.add(str(place[0]))

    for _pid, _rev, bundle in iter_live_page_bundles(atlas_db, bundles_dir):
        for entry in bundle.get("crops") or ():
            if not isinstance(entry, dict):
                continue
            places(entry)
            for field in ("cuts", "encodings"):
                for item in entry.get(field) or ():
                    if isinstance(item, dict):
                        places(item)
    return packs


def check_retire_ready(
    retired: list[dict],
    referenced: set[str],
    *,
    now: float | None = None,
    min_age_seconds: int = MIN_RETIRE_AGE_SECONDS,
) -> tuple[list[str], list[tuple[str, str]]]:
    """`(deletable objects, blocked [(object, reason)])` among the retired packs not yet deleted."""
    current = time.time() if now is None else now
    deletable: list[str] = []
    blocked: list[tuple[str, str]] = []
    for item in retired:
        obj = item["object"]
        if item.get("deleted_at") is not None:
            continue
        if obj in referenced:
            blocked.append((obj, "still named by the image map or a bundle"))
        elif item.get("pruned_at") is None:
            blocked.append((obj, "dead keys not pruned yet"))
        elif current - float(item["pruned_at"]) < min_age_seconds:
            blocked.append((obj, f"cache hold active ({(min_age_seconds - (current - float(item['pruned_at']))) / 3600:.1f} h remaining)"))
        else:
            deletable.append(obj)
    return deletable, blocked


# --- the bucket and D1 -----------------------------------------------------------------------------


class Site:
    """The calls that reach R2 and D1, as `publish.py` makes them."""

    def __init__(self, out: Path) -> None:
        import media_map
        import publish
        if out.resolve() != publish.OUT.resolve():
            sys.exit(f"--out is {out} but publish.py sends from {publish.OUT}; set ATLAS3_DIR")
        self.publish, self.media_map = publish, media_map
        self.bucket = f"{publish.BOTH_REMOTE}:{publish.BUCKET}"

    def page_revisions(self, ids: list[int]) -> dict[int, int]:
        found: dict[int, int] = {}
        for i in range(0, len(ids), 500):
            chunk = ",".join(map(str, ids[i:i + 500]))
            found.update((int(r["id"]), int(r["rev"])) for r in self.publish.query(DATABASE, f"SELECT id, rev FROM pages WHERE id IN ({chunk})"))
        return found

    def applied(self, stamp: str) -> bool:
        return self.publish.applied(DATABASE, stamp)

    def send_sql(self, path: Path, stamp: str) -> bool:
        return self.publish.send(DATABASE, path, stamp)

    def upload_bundles(self, files: list[Path]) -> None:
        """Bundles to `v3/pages/`, never over an object of the same name with other bytes."""
        if not files:
            return
        names = "".join(f.name + "\n" for f in files)
        target = f"{self.bucket}/{self.publish.BUNDLE_PREFIX}"
        done = subprocess.run(["rclone", "copy", str(files[0].parent), target, "--files-from-raw", "-", "--immutable", "--checksum",
                               "--transfers", "16", "--s3-no-check-bucket", "--header-upload", "Content-Type: application/json",
                               "--header-upload", "Content-Encoding: gzip"], input=names, text=True, check=False)
        listed = subprocess.run(["rclone", "lsf", target, "--files-from-raw", "-"], input=names, text=True, capture_output=True, check=False)
        if done.returncode or not set(listed.stdout.split()) >= {f.name for f in files}:
            sys.exit("bundle upload failed, or the bucket holds another bundle under one of these revisions; nothing moved in D1")

    def send_shards(self) -> int:
        self.publish.verify_media_packs({})
        return self.media_map.send(self.publish.upload)

    def pack_sizes(self) -> dict[str, int]:
        return list_pack_sizes(self.bucket)

    def delete_packs(self, objects: list[str]) -> None:
        names = "".join(obj.removeprefix("packs/") + "\n" for obj in objects)
        done = subprocess.run(["rclone", "delete", f"{self.bucket}/packs", "--files-from-raw", "-", "--s3-no-check-bucket"],
                              input=names, text=True, check=False)
        if done.returncode:
            sys.exit("rclone delete failed; run delete again")


def list_pack_sizes(bucket: str) -> dict[str, int]:
    listing = subprocess.run(["rclone", "lsf", f"{bucket}/packs", "--files-only", "--max-depth", "1", "--format", "ps",
                              "--separator", " ", "--s3-no-check-bucket"], capture_output=True, text=True, check=False)
    if listing.returncode:
        sys.exit(f"cannot list packs: {listing.stderr.strip() or 'rclone lsf failed'}")
    return read_pack_sizes(listing.stdout)


def read_pack_sizes(text: str) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for line in text.splitlines():
        name, _, size = line.rpartition(" ")
        if name and size.isdecimal():
            sizes[f"packs/{name}"] = int(size)
    return sizes


class RemotePacks:
    """Byte ranges of packs in the bucket, one pack on disk at a time."""

    def __init__(self, bucket: str, scratch: Path) -> None:
        self.bucket, self.scratch, self.obj, self.handle = bucket, scratch, None, None
        scratch.mkdir(parents=True, exist_ok=True)

    def __call__(self, obj: str, offset: int, size: int) -> bytes:
        if obj != self.obj:
            self.close()
            target = self.scratch / "source.bin"
            done = subprocess.run(["rclone", "copyto", f"{self.bucket}/{obj}", str(target), "--s3-no-check-bucket"], check=False)
            if done.returncode:
                raise RuntimeError(f"cannot fetch {obj}")
            self.obj, self.handle = obj, open(target, "rb")  # noqa: SIM115 -- closed with the next pack
        self.handle.seek(offset)
        return self.handle.read(size)

    def close(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None
            (self.scratch / "source.bin").unlink(missing_ok=True)


def unfinished_publish(out: Path) -> bool:
    """Whether a publish stopped part-way: its bundles may be in the bucket under revisions the local
    copy does not hold yet, and only the publisher can finish it."""
    mirror = out / "mirror.sqlite"
    if not mirror.exists():
        return False
    with sqlite3.connect(f"file:{mirror}?mode=ro", uri=True, timeout=600) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='pending'").fetchone():
            return False
        return con.execute("SELECT 1 FROM pending").fetchone() is not None


def send_page_revisions(
    site,
    rows: list[tuple[int, int, int]],
    files: list[Path],
    work: Path,
    commit: Callable[[list[tuple[int, int, int]]], None],
    *,
    chunk: int = 1000,
) -> None:
    """Upload rewritten bundles, then move `pages.rev` in D1 a part at a time, each row only from the
    revision it was rewritten from, and `commit` each part to the local copy once D1 holds it. The
    rows of a part are written to `switch-rows.jsonl` first, so a stop between D1 and the local copy
    is repaired by `settle_page_revisions` on the next run."""
    held = site.page_revisions([pid for pid, _old, _new in rows])
    wrong = [pid for pid, old, new in rows if held.get(pid) not in (old, new)]
    if wrong:
        sys.exit(f"D1 holds another revision for {len(wrong)} page(s), for example {wrong[:5]}; nothing sent")
    site.upload_bundles(files)
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        owed = [row for row in part if held[row[0]] == row[1]]
        if owed:
            body = "\n".join(f"UPDATE pages SET rev={new} WHERE id={pid} AND rev={old};" for pid, old, new in owed)
            stamp = f"reclaim-contexts.{hashlib.sha256(body.encode()).hexdigest()[:12]}"
            with open(work / "switch-rows.jsonl", "a") as intents:
                intents.write("".join(json.dumps(row) + "\n" for row in owed))
            path = work / f"bump-pages-{stamp.rsplit('.', 1)[1]}.sql"
            path.write_text(body + f"\nINSERT INTO imports(stamp, at) VALUES('{stamp}', unixepoch());\n")
            if not site.send_sql(path, stamp):
                sys.exit(f"{path.name} did not apply; run switch again")
            now = site.page_revisions([pid for pid, _old, _new in owed])
            wrong = [pid for pid, _old, new in owed if now.get(pid) != new]
            if wrong:
                sys.exit(f"{len(wrong)} page(s) kept their old revision in D1, for example {wrong[:5]}")
        commit(part)


def settle_page_revisions(site, work: Path, atlas_db: Path) -> int:
    """Finish a switch that stopped after D1 took a part and before the local copy did: every recorded
    row the local copy still holds at its old revision and D1 at its new one moves locally."""
    path = work / "switch-rows.jsonl"
    if not path.exists():
        return 0
    rows = [tuple(json.loads(line)) for line in path.read_text().splitlines() if line]
    with sqlite3.connect(atlas_db, timeout=600) as con:
        local = dict(con.execute("SELECT id, rev FROM pages"))
        behind = [(pid, old, new) for pid, old, new in rows if local.get(pid) == old]
        held = site.page_revisions([pid for pid, _old, _new in behind]) if behind else {}
        moved = [(pid, old, new) for pid, old, new in behind if held.get(pid) == new]
        con.executemany("UPDATE pages SET rev=? WHERE id=? AND rev=?", [(new, pid, old) for pid, old, new in moved])
    return len(moved)


# --- stages ----------------------------------------------------------------------------------------


def hold_lock(out: Path):
    """The publish lock (`out/mirror.lock`), held until the process exits."""
    lock = open(out / "mirror.lock", "w")  # noqa: SIM115
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("a publish holds out/mirror.lock; waiting for it", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def read_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    part.write_text(json.dumps(value, indent=1) + "\n")
    os.replace(part, path)


def read_keys(path: Path) -> set[str]:
    return set(path.read_text().split()) if path.exists() else set()


def read_moves(path: Path) -> dict[str, dict]:
    moves: dict[str, dict] = {}
    if path.exists():
        with open(path) as lines:
            for line in lines:
                move = json.loads(line)
                moves[move["key"]] = move
    return moves


def record_reader(args) -> Callable[[str, int, int], bytes] | None:
    return local_reader(Path(args.records_dir)) if args.records_dir else None


def named_in_reviews(folder: Path, keys: set[str]) -> set[str]:
    """Which of `keys` a stored review names as what its reviewer saw. `folder` holds a copy of
    `v3/review-evidence/` and `v3/review-legacy/`."""
    named: set[str] = set()
    for kind in ("review-evidence", "review-legacy"):
        files = list((folder / kind).glob("*.json.gz"))
        if not files:
            sys.exit(f"{folder / kind} holds no reviews; copy v3/{kind}/ from the bucket first")
        for path in files:
            named |= named_keys(gzip.decompress(path.read_bytes())) & keys
    return named


def shown_elsewhere() -> dict:
    return outside_uses.shown_elsewhere()


def check_current(shown: dict) -> None:
    outside_uses.check_current(shown)


def named_elsewhere(args, keys: set[str], shown: dict) -> set[str]:
    """Which of `keys` a stored review names or another site shows."""
    named = named_in_reviews(Path(args.reviews_dir), keys) if args.reviews_dir else set()
    print(f"named by a stored review {len(named)}")
    for site, held in shown.items():
        print(f"shown by {site} {len(held.keys & keys)}")
        named |= held.keys & keys
    return named


def upload_pack(args, obj: str, path: Path) -> None:
    done = subprocess.run(["rclone", "copyto", str(path), f"{args.remote}/{obj}", "--immutable", "--size-only", "--s3-no-check-bucket"], check=False)
    if done.returncode:
        raise RuntimeError(f"cannot upload {obj}")
    path.unlink()


def move_line(move: dict) -> str:
    return json.dumps(move, separators=(",", ":")) + "\n"


def _cmd_plan(args) -> int:
    out, work = Path(args.out), Path(args.work)
    if args.apply and not args.reviews_dir:
        sys.exit("plan --apply reads the stored reviews: give --reviews-dir")
    dead, counts = audit(out / "atlas.sqlite", out / "pages", record_reader(args))
    extra = read_keys(Path(args.dead_keys_file)) if args.dead_keys_file else set()
    if extra:
        reader = record_reader(args)
        if reader is None:
            sys.exit("--dead-keys-file needs --records-dir to check the corpus records")
        still_named = named_in(out / "atlas.sqlite", out / "pages", reader, extra)
        extra -= still_named
        print(f"extra dead keys {len(extra)} of {len(extra) + len(still_named)}; "
              f"still named by a live bundle or record {len(still_named)}")
        dead |= extra
    dead -= named_elsewhere(args, dead, shown_elsewhere())
    sizes = read_pack_sizes(Path(args.pack_sizes).read_text()) if args.pack_sizes else list_pack_sizes(args.remote)
    usage = pack_usage(iter_shards(out / "media"), dead, sizes)
    gone, compact = choose_packs(usage, min_waste_ratio=args.min_waste_ratio, min_waste_bytes=args.min_waste_bytes)
    freed = sum(s.span_bytes for s in gone) + sum(s.waste_bytes for s in compact)
    print(f"pages {counts['pages']}, to rewrite {counts['pages_stripped']}; contexts stripped {counts['stripped']}, "
          f"still named {counts['still_named']}, dead {len(dead)}; corpus records read {counts['records_read']}/{counts['records']}")
    print(f"packs holding dead keys {len(usage)} ({sum(s.dead_bytes for s in usage.values()) / 1e9:.2f} GB dead); "
          f"to delete outright {len(gone)}, to compact {len(compact)} ({sum(s.live_bytes for s in compact) / 1e9:.2f} GB copied); "
          f"freed {freed / 1e9:.2f} GB")
    if not args.apply:
        return 0
    work.mkdir(parents=True, exist_ok=True)
    (work / "dead-keys.txt").write_text("".join(key + "\n" for key in sorted(dead)))
    write_json(work / "plan.json", {"planned_at": time.time(), "dead": [s.obj for s in gone],
                                    "compact": [s.obj for s in compact], "sizes": {s.obj: s.span_bytes for s in (*gone, *compact)}})
    print(f"wrote {work / 'dead-keys.txt'} and {work / 'plan.json'}")
    return 0


def _cmd_compact(args) -> int:
    work = Path(args.work)
    plan = read_json(work / "plan.json", None)
    if plan is None:
        sys.exit("no plan.json: run plan --apply first")
    dead = read_keys(work / "dead-keys.txt")
    by_pack = surviving_entries(iter_shards(Path(args.media_dir)), set(plan["compact"]), dead)
    count, size = sum(map(len, by_pack.values())), sum(e.size for entries in by_pack.values() for e in entries)
    print(f"packs to compact {len(plan['compact'])}, surviving images {count} ({size / 1e9:.2f} GB)")
    if not args.apply:
        return 0
    moves_path = work / "moves.jsonl"
    if moves_path.exists():
        sys.exit(f"{moves_path} exists: a compaction already ran; remove it and {work / 'packs'} to start over")
    part = moves_path.with_suffix(".part")
    if args.packs_dir:
        reader, remote = local_reader(Path(args.packs_dir)), None
    else:
        remote = reader = RemotePacks(args.remote, Path(tempfile.mkdtemp(prefix="reclaim-", dir=work)))
    with open(part, "w") as lines:
        def sink(obj: str, path: Path, moves: list[dict]) -> None:
            if args.upload:
                upload_pack(args, obj, path)
            lines.write("".join(map(move_line, moves)))
            lines.flush()
            print(f"{obj} {len(moves)} images", flush=True)

        written = compact_packs(plan["compact"], by_pack, reader, work / "packs", max_pack_bytes=args.max_pack_bytes, sink=sink)
    if remote is not None:
        remote.close()
    write_json(work / "new-packs.json", dict(written))
    os.replace(part, moves_path)
    print(f"wrote {len(written)} packs ({sum(size for _obj, size in written) / 1e9:.2f} GB) and {moves_path}")
    return 0


def fetch_ranges(bucket: str, entries: list[LiveEntry], folder: Path, *, workers: int = 16) -> Callable[[str, int, int], bytes]:
    """Read each entry from the bucket into `folder`, skipping those a stopped run left there whole."""
    folder.mkdir(parents=True, exist_ok=True)

    def name(obj: str, offset: int) -> Path:
        return folder / f"{obj.replace('/', '-')}-{offset}"

    def fetch(entry: LiveEntry) -> None:
        path = name(entry.obj, entry.offset)
        if path.exists() and path.stat().st_size == entry.size:
            return
        read = subprocess.run(["rclone", "cat", f"{bucket}/{entry.obj}", "--offset", str(entry.offset), "--count", str(entry.size),
                               "--s3-no-check-bucket"], capture_output=True, check=False)
        if read.returncode or len(read.stdout) != entry.size:
            raise RuntimeError(f"cannot read {entry.key} in {entry.obj}")
        path.write_bytes(read.stdout)

    with ThreadPoolExecutor(workers) as pool:
        for _ in pool.map(fetch, entries):
            pass
    return lambda obj, offset, size: name(obj, offset).read_bytes()


def _cmd_keep(args) -> int:
    """Copy the planned contexts a stored review names or another site shows into packs of their own and take them off the plan."""
    work = Path(args.work)
    if "prune_started_at" in read_json(work / "state.json", {}):
        sys.exit("the prune already began, and the image map may lack what this would copy")
    plan = read_json(work / "plan.json", None)
    if plan is None or (plan["compact"] and not (work / "moves.jsonl").exists()):
        sys.exit("run plan and compact first")
    dead = read_keys(work / "dead-keys.txt")
    named = named_elsewhere(args, dead, shown_elsewhere())
    retiring = sorted({*plan["dead"], *plan["compact"]})
    held = surviving_entries(iter_shards(Path(args.out) / "media"), set(retiring), set())
    kept = {obj: [e for e in entries if e.key in named] for obj, entries in held.items()}
    # A pack that is mostly in use stays as it is, with every context in it.
    staying = {obj for obj, entries in kept.items() if sum(e.size for e in entries) > args.max_kept_ratio * plan["sizes"][obj]}
    by_pack = {obj: entries for obj, entries in kept.items() if entries and obj not in staying}
    entries = [e for found in by_pack.values() for e in found]
    planned = dead - named - {e.key for obj in staying for e in held[obj]}
    retired = [obj for obj in retiring if obj not in staying]
    print(f"planned contexts to keep {len(named)}; packs that stay {len(staying)}, to delete {len(retired)} "
          f"({sum(plan['sizes'][obj] for obj in retired) / 1e9:.2f} GB) after copying {len(entries)} contexts "
          f"({sum(e.size for e in entries) / 1e9:.2f} GB) out of {len(by_pack)}")
    if not args.apply:
        return 0
    moves: list[dict] = []

    def sink(obj: str, path: Path, moved: list[dict]) -> None:
        if args.upload:
            upload_pack(args, obj, path)
        moves.extend(moved)
        print(f"{obj} {len(moved)} images", flush=True)

    scratch = work / "kept"
    reader = local_reader(Path(args.packs_dir)) if args.packs_dir else fetch_ranges(args.remote, entries, scratch)
    written = compact_packs(retiring, by_pack, reader, work / "packs", max_pack_bytes=args.max_pack_bytes, sink=sink)
    write_json(work / "new-packs.json", {**read_json(work / "new-packs.json", {}), **dict(written)})
    moves_path, part = work / "moves.jsonl", work / "moves.part"
    earlier = moves_path.read_text() if moves_path.exists() else ""
    part.write_text(earlier + "".join(map(move_line, moves)))
    os.replace(part, moves_path)
    # Off the plan last: a run stopped before this copies them again.
    part = work / "dead-keys.part"
    part.write_text("".join(key + "\n" for key in sorted(planned)))
    os.replace(part, work / "dead-keys.txt")
    shutil.rmtree(scratch, ignore_errors=True)
    print(f"wrote {len(written)} packs ({sum(size for _obj, size in written) / 1e9:.2f} GB); run switch to point the image map at them")
    return 0


def _cmd_switch(args, site=None) -> int:
    out, work = Path(args.out), Path(args.work)
    plan = read_json(work / "plan.json", None)
    if plan is None:
        sys.exit("no plan.json: run plan --apply first")
    if plan["compact"] and not (work / "moves.jsonl").exists():
        sys.exit("no moves.jsonl: run compact --apply first")
    lock = hold_lock(out) if args.apply else None  # noqa: F841 -- held until exit
    if unfinished_publish(out):
        sys.exit("an earlier publish is unfinished; run a publish to finish it first")
    moves = read_moves(work / "moves.jsonl")
    retiring = set(plan["dead"]) | set(plan["compact"])
    media_dir, atlas_db, pages_dir = out / "media", out / "atlas.sqlite", out / "pages"
    site = site or (Site(out) if args.apply else None)
    if args.apply:
        settled = settle_page_revisions(site, work, atlas_db)
        if settled:
            print(f"finished an earlier switch: {settled} page revisions taken from D1", flush=True)
        new_packs: dict[str, int] = defaultdict(int)
        for move in moves.values():
            new_packs[move["new"]] = max(new_packs[move["new"]], move["offset"] + move["size"])
        held = site.pack_sizes()
        short = [obj for obj, size in new_packs.items() if held.get(obj, -1) < size]
        if short:
            sys.exit(f"{len(short)} new pack(s) missing or short in the bucket, for example {short[:3]}; upload them first")
        shards, moved, skipped = repoint_shards(media_dir, moves)
        if shards:
            # Whoever sends these shards, this run or a publish after a stop, cached ones name the old packs for a day.
            write_json(work / "state.json", {**read_json(work / "state.json", {}), "switched_at": time.time()})
        print(f"image map: {moved} keys moved in {len(shards)} shards, {skipped} left where they are", flush=True)

    unresolved = 0
    cache: dict[str, dict | None] = {}

    def place_of(key: str, place: list) -> Place | None:
        nonlocal unresolved
        if place[0] not in retiring:
            return None
        if (move := moves.get(key)) is not None:
            return move["new"], move["offset"], move["size"]
        prefix = key[:3]
        if prefix not in cache:
            if len(cache) > 64:
                cache.clear()
            cache[prefix] = read_shard(media_dir, prefix)
        now = shard_place(cache[prefix], key[3:]) if cache[prefix] else None
        if now is not None and now[0] not in retiring:
            return now[:3]
        unresolved += 1
        return None

    rows: list[tuple[int, int, int]] = []
    files: list[Path] = []
    stripped: set[str] = set()
    for pid, rev, bundle in iter_live_page_bundles(atlas_db, pages_dir):
        updated, keys = rewrite_bundle(bundle, place_of)
        if updated is None:
            continue
        rows.append((pid, rev, rev + 1))
        stripped |= keys
        if args.apply:
            path = pages_dir / f"{pid}-{rev + 1}.json.gz"
            part = path.with_suffix(".part")
            part.write_bytes(encode_bundle(updated))
            os.replace(part, path)
            files.append(path)
    print(f"[{'APPLIED' if args.apply else 'DRY-RUN'}] bundles to rewrite {len(rows)}, contexts stripped {len(stripped)}, "
          f"pointers into retiring packs left as they are {unresolved}", flush=True)
    if not args.apply:
        return 0
    if rows:
        def commit(part: list[tuple[int, int, int]]) -> None:
            with sqlite3.connect(atlas_db, timeout=600) as con:
                for pid, old, new in part:
                    if con.execute("UPDATE pages SET rev=? WHERE id=? AND rev=?", (new, pid, old)).rowcount != 1:
                        raise RuntimeError(f"page {pid} left revision {old} during the switch")

        send_page_revisions(site, rows, files, work, commit)
    sent = site.send_shards()
    state = read_json(work / "state.json", {})
    if rows or sent or "switched_at" not in state:
        state["switched_at"] = time.time()
    write_json(work / "state.json", state)
    print(f"sent {len(rows)} bundles and {sent} shards; prune from {time.strftime('%Y-%m-%d %H:%M', time.localtime(state['switched_at'] + BUNDLE_HOLD_SECONDS))}")
    return 0


def _cmd_prune(args, site=None) -> int:
    out, work = Path(args.out), Path(args.work)
    plan = read_json(work / "plan.json", None)
    state = read_json(work / "state.json", {})
    if plan is None or "switched_at" not in state:
        sys.exit("the switch has not run")
    wait = state["switched_at"] + BUNDLE_HOLD_SECONDS - time.time()
    if args.apply and wait > 0:
        sys.exit(f"cached bundle entries may name the contexts for another {wait / 3600:.1f} h")
    if args.apply and not args.records_dir:
        sys.exit("prune --apply reads the corpus records: give --records-dir")
    if args.apply and not args.reviews_dir:
        sys.exit("prune --apply reads the stored reviews: give --reviews-dir")
    lock = hold_lock(out) if args.apply else None  # noqa: F841 -- held until exit
    if unfinished_publish(out):
        sys.exit("an earlier publish is unfinished; run a publish to finish it first")
    site = site or (Site(out) if args.apply else None)
    _dead, counts = audit(out / "atlas.sqlite", out / "pages", None)
    if counts["stripped"]:
        # Published since the switch. Their contexts are for a later plan, and a planned key one of them names is kept.
        print(f"{counts['pages_stripped']} bundle(s) published since the switch carry contexts", flush=True)
    # The audit cannot rediscover the keys the switch stripped: check the planned ones.
    planned = read_keys(work / "dead-keys.txt")
    named = named_in(out / "atlas.sqlite", out / "pages", record_reader(args), planned)
    shown = shown_elsewhere()
    named |= named_elsewhere(args, planned, shown)
    dead = planned - named
    if args.apply:
        # A prune that broke off may have taken out, unsent, what is needed by now.
        if lost := unmapped(out / "media", named):
            sys.exit(f"the local image map already lacks {len(lost)} images that must stay; put them back before anything is sent")
        check_current(shown)
        write_json(work / "state.json", {**state, "prune_started_at": state.get("prune_started_at", time.time())})
    shards, removed, freed = prune_keys(out / "media", dead, apply=args.apply)
    print(f"[{'APPLIED' if args.apply else 'DRY-RUN'}] planned {len(planned)}, named again {len(named)}, "
          f"removed {removed} keys ({freed / 1e9:.2f} GB) in {len(shards)} shards", flush=True)
    if not args.apply:
        return 0
    sent = site.send_shards()
    now = time.time()
    retired = read_json(work / "retired.json", [])
    known = {item["object"] for item in retired}
    retired += [{"object": obj, "size": plan["sizes"].get(obj), "pruned_at": None, "deleted_at": None}
                for obj in (*plan["dead"], *plan["compact"]) if obj not in known]
    for item in retired:
        if item.get("pruned_at") is None or removed:
            item["pruned_at"] = now
    write_json(work / "retired.json", retired)
    print(f"sent {sent} shards; delete from {time.strftime('%Y-%m-%d %H:%M', time.localtime(now + MIN_RETIRE_AGE_SECONDS))}")
    return 0


def named_in(atlas_db: Path, bundles_dir: Path, read_record, keys: set[str]) -> set[str]:
    """Which of `keys` a live bundle or a corpus record names."""
    named: set[str] = set()
    pointers: list[Place] = []
    for _pid, _rev, bundle in iter_live_page_bundles(atlas_db, bundles_dir):
        named |= named_keys(json.dumps(bundle).encode()) & keys
        pointers.extend(record_pointers(bundle))
    if read_record is not None:
        pointers.sort()
        for obj, offset, size in pointers:
            raw = read_record(obj, offset, size)
            if len(raw) != size:
                raise RuntimeError(f"short corpus record read in {obj}@{offset}: expected {size}, got {len(raw)}")
            named |= named_keys(raw) & keys
    return named


def _cmd_delete(args, site=None) -> int:
    out, work = Path(args.out), Path(args.work)
    retired = read_json(work / "retired.json", [])
    lock = hold_lock(out) if args.apply else None  # noqa: F841 -- held until exit
    if unfinished_publish(out):
        sys.exit("an earlier publish is unfinished; run a publish to finish it first")
    site = site or (Site(out) if args.apply else None)
    # A switch run again after the prune repoints keys anew, and cached shards name the old packs for a day.
    wait = read_json(work / "state.json", {}).get("switched_at", 0) + MIN_RETIRE_AGE_SECONDS - time.time()
    if args.apply and wait > 0:
        sys.exit(f"the last switch sent shards {MIN_RETIRE_AGE_SECONDS / 3600 - wait / 3600:.1f} h ago; delete in {wait / 3600:.1f} h")
    shown = shown_elsewhere()
    lost = {site: missing for site, held in shown.items() if (missing := unmapped(out / "media", held.keys))}
    if lost:
        sys.exit("the image map lacks images another site shows: " + ", ".join(f"{site} {len(keys)}" for site, keys in lost.items()))
    referenced = referenced_packs(out / "media", out / "atlas.sqlite", out / "pages")
    deletable, blocked = check_retire_ready(retired, referenced)
    sizes = {item["object"]: item.get("size") or 0 for item in retired}
    print(f"[{'APPLIED' if args.apply else 'DRY-RUN'}] deletable packs {len(deletable)} "
          f"({sum(sizes[obj] for obj in deletable) / 1e9:.2f} GB), blocked {len(blocked)}")
    reasons: dict[str, int] = defaultdict(int)
    for _obj, reason in blocked:
        reasons[reason] += 1
    for reason, count in sorted(reasons.items()):
        print(f"  blocked {count}: {reason}")
    if not args.apply or not deletable:
        return 0
    if (out / "media" / "unsent").exists():
        sys.exit("out/media/unsent lists shards the bucket has not received; send them (a publish does) before deleting")
    for start in range(0, len(deletable), DELETE_BATCH):
        batch = deletable[start:start + DELETE_BATCH]
        check_current(shown)
        site.delete_packs(batch)
        gone, now = set(batch), time.time()
        for item in retired:
            if item["object"] in gone:
                item["deleted_at"] = now
        write_json(work / "retired.json", retired)
    print(f"deleted {len(deletable)} packs")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reclaim the storage of context cutouts on pages with a hosted photograph.")
    sub = parser.add_subparsers(dest="command", required=True)

    def stage(name: str, func, text: str):
        p = sub.add_parser(name, help=text)
        p.add_argument("--out", default=str(HERE / "out"), help="The local copy (`atlas.sqlite`, `pages/`, `media/`).")
        p.add_argument("--work", default=str(HERE / "out" / "reclaim"), help="Where the stages keep their state.")
        p.add_argument("--apply", action="store_true")
        p.set_defaults(func=func)
        return p

    remote = f"{os.environ.get('ATLAS_BOTH_REMOTE', 'atlasfiles')}:glyph-atlas"
    reviews = "Folder holding copies of `v3/review-evidence/` and `v3/review-legacy/`; a context they name is kept."
    p = stage("plan", _cmd_plan, "List the dead context keys and choose the packs to retire.")
    p.add_argument("--records-dir", help="Folder holding the corpus record packs (`packs/<name>.bin`).")
    p.add_argument("--reviews-dir", help=reviews)
    p.add_argument("--pack-sizes", help="`rclone lsf --format ps --separator ' '` listing of the bucket's packs; listed when absent.")
    p.add_argument("--remote", default=remote)
    p.add_argument("--min-waste-ratio", type=float, default=DEFAULT_MIN_WASTE_RATIO)
    p.add_argument("--min-waste-bytes", type=int, default=DEFAULT_MIN_WASTE_BYTES)
    p.add_argument("--dead-keys-file", help="context keys a rewritten corpus record no longer names; "
                   "checked against live bundles and `--records-dir` before they are planned")

    p = stage("compact", _cmd_compact, "Copy what survives in the chosen packs into new packs.")
    p.add_argument("--media-dir", default=str(HERE / "out" / "media"), help="The image map shards to read.")
    p.add_argument("--packs-dir", help="Read source packs from this folder (`packs/<name>.bin`) and not the bucket.")
    p.add_argument("--remote", default=remote)
    p.add_argument("--upload", action="store_true", help="Upload each new pack as it is written and drop the local file.")
    p.add_argument("--max-pack-bytes", type=int, default=DEFAULT_PACK_BYTES)

    p = stage("keep", _cmd_keep, "Copy the planned contexts a review names or another site shows into new packs, before another switch.")
    p.add_argument("--max-kept-ratio", type=float, default=DEFAULT_MAX_KEPT_RATIO, help="A pack of which more must be kept stays whole.")
    p.add_argument("--reviews-dir", required=True, help=reviews)
    p.add_argument("--packs-dir", help="Read source packs from this folder (`packs/<name>.bin`) and not the bucket.")
    p.add_argument("--remote", default=remote)
    p.add_argument("--upload", action="store_true", help="Upload each new pack as it is written and drop the local file.")
    p.add_argument("--max-pack-bytes", type=int, default=DEFAULT_PACK_BYTES)

    stage("switch", _cmd_switch, "Point the image map and the bundles at the new packs and strip the contexts.")
    p = stage("prune", _cmd_prune, "Take the dead keys out of the image map, 24 h after the switch.")
    p.add_argument("--records-dir", help="Folder holding the corpus record packs (`packs/<name>.bin`).")
    p.add_argument("--reviews-dir", help=reviews)
    stage("delete", _cmd_delete, "Delete the retired packs nothing names, 25 h after the prune.")

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
