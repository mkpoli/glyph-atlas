"""Reclaim R2 storage from legacy per-crop context_image cutouts on hosted pages.

Five staged, dry-run-by-default subcommands preserve zero-downtime serving across the 24 h
`MEDIA_SHARD_SECONDS` edge cache window:

1. `rewrite-bundles` — read each live page at its `(id, rev)` from `atlas.sqlite`, strip
   `context_image`/`context_box`/`context_image_place` from eligible crops on pages carrying a
   hosted `page.photo`, set `context_basis = "page_photo"`, write bumped `<id>-<rev+1>.json.gz`
   bundles, update `atlas.sqlite` `pages.rev` when `--apply` is set (keeping the publisher mirror
   in sync so the next publish never reuses `<id>-<rev+1>`), and emit guarded D1 SQL.
2. `plan-prune` — load every live page bundle at its exact `(id, rev)` from `atlas.sqlite`
   (including `page.photo`, `cuts`, and `encodings`), require an explicit `--candidates` file,
   prune only unreferenced candidate keys from `v3/media/` shards, and queue changed shards in
   `media/unsent`.
3. `compact-packs` — identify both fully dead packs (0 live keys) and fragmented packs, stream
   surviving byte ranges into new content-addressed `packs/<sha256>.bin` files locally, record
   retirement intent (`status: "pending_upload"`) BEFORE repointing `v3/media/` shards, and queue
   changed shards in `media/unsent`. Upload new packs to R2 before uploading `media/unsent`.
4. `mark-uploaded` — stamp `uploaded_at` on `pending_upload` entries in `retired-packs.json` once
   both the new packs and the repointed `v3/media/` shards are confirmed live in R2.
5. `delete-retired` — verify every pack in `retired-packs.json` has `uploaded_at` aged >= 25 h
   (> 24 h edge cache TTL) and is referenced by zero `v3/media/` shards, then emit the verified
   deletable object list (`--out-list`) for R2 deletion.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

HOSTED_MEDIA_RE = re.compile(r"^/atlas/media/([a-f0-9]{64})\.webp$")
DEFAULT_PACK_BYTES = 64 * 1024 * 1024
DEFAULT_MIN_WASTE_RATIO = 0.30
DEFAULT_MIN_WASTE_BYTES = 5 * 1024 * 1024
# Strictly exceeds `MEDIA_SHARD_SECONDS = 86400` in `apps/cloudflare/src/atlas3Media.ts`.
MIN_RETIRE_AGE_SECONDS = 25 * 3600
WEBP = "image/webp"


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
    if not (
        isinstance(scale, list)
        and len(scale) >= 2
        and _valid_positive_number(scale[0])
        and _valid_positive_number(scale[1])
    ):
        return False
    return True


def has_iiif_page_service(page: dict | None) -> bool:
    """True when a page bundle carries a public HTTPS IIIF `page.service` and positive dimensions."""
    if not isinstance(page, dict):
        return False
    service = page.get("service")
    if not isinstance(service, str) or not service.startswith("https://"):
        return False
    host = service.removeprefix("https://").split("/", 1)[0].split(":", 1)[0].lower()
    if not host or host == "localhost" or host.endswith((".local", ".internal")):
        return False
    return _valid_positive_number(page.get("width")) and _valid_positive_number(page.get("height"))


def _is_unit_scale(entry: dict) -> bool:
    scale = entry.get("source_scale", [1, 1])
    return isinstance(scale, list) and len(scale) >= 2 and scale[0] == 1 and scale[1] == 1


def rewrite_bundle(bundle: dict) -> tuple[dict | None, set[str]]:
    """Strip per-crop `context_image` cutouts from a hosted-page or IIIF-service bundle.

    Returns `(updated_bundle, stripped_keys)`. Returns `(None, set())` when the bundle has
    neither a hosted `page.photo` nor a public HTTPS IIIF `page.service`, or no crop needs rewriting.
    """
    page = bundle.get("page")
    hosted = has_hosted_page_photo(page)
    iiif = (not hosted) and has_iiif_page_service(page)
    if not hosted and not iiif:
        return None, set()

    crops = bundle.get("crops")
    if not isinstance(crops, list):
        return None, set()

    basis = "page_photo" if hosted else "derived_viewport"
    changed = False
    stripped: set[str] = set()
    new_crops: list[dict] = []
    for entry in crops:
        if not _crop_matches_page_photo(entry) or (iiif and not _is_unit_scale(entry)):
            new_crops.append(entry)
            continue

        ctx_key = media_key(entry.get("context_image"))
        has_legacy_ctx = any(k in entry for k in ("context_image", "context_box", "context_image_place"))

        # Historical `cuts[]` only serve `cut.image` (the tiny crop); strip legacy `cut.context_image`.
        cuts = entry.get("cuts")
        cuts_changed = False
        new_cuts = cuts
        if isinstance(cuts, list):
            rebuilt_cuts = []
            for cut in cuts:
                if isinstance(cut, dict) and any(k in cut for k in ("context_image", "context_box", "context_image_place")):
                    if ck := media_key(cut.get("context_image")):
                        stripped.add(ck)
                    rebuilt_cuts.append({k: v for k, v in cut.items() if k not in ("context_image", "context_box", "context_image_place")})
                    cuts_changed = True
                else:
                    rebuilt_cuts.append(cut)
            if cuts_changed:
                new_cuts = rebuilt_cuts

        if not has_legacy_ctx and not cuts_changed:
            new_crops.append(entry)
            continue

        updated = {
            k: v
            for k, v in entry.items()
            if k not in ("context_image", "context_box", "context_image_place")
        }
        if cuts_changed:
            updated["cuts"] = new_cuts
        if has_legacy_ctx:
            updated["context_basis"] = basis
        new_crops.append(updated)
        changed = True
        if ctx_key:
            stripped.add(ctx_key)

    if not changed:
        return None, set()

    next_bundle = dict(bundle)
    next_bundle["rev"] = int(bundle["rev"]) + 1
    next_bundle["crops"] = new_crops
    return next_bundle, stripped


def collect_record_keys(record: dict) -> set[str]:
    """Return every hosted `/atlas/media/<key>.webp` key referenced by one crop/corpus record."""
    keys: set[str] = set()
    for field in ("image", "context_image"):
        if k := media_key(record.get(field)):
            keys.add(k)
    for nested_list in (record.get("cuts") or (), record.get("encodings") or ()):
        for item in nested_list:
            if not isinstance(item, dict):
                continue
            for field in ("image", "context_image"):
                if k := media_key(item.get(field)):
                    keys.add(k)
    return keys


def collect_bundle_keys(bundle: dict) -> set[str]:
    """Return every hosted `/atlas/media/<key>.webp` key still referenced by a page bundle."""
    keys: set[str] = set()
    page = bundle.get("page")
    if isinstance(page, dict):
        if k := media_key(page.get("photo")):
            keys.add(k)
    for entry in bundle.get("crops") or ():
        if not isinstance(entry, dict):
            continue
        keys.update(collect_record_keys(entry))
    return keys


def collect_corpus_pack_keys(
    bundles: Iterable[dict],
    read_range: Callable[[str, int, int], bytes],
) -> set[str]:
    """Read every `record_place` pointer across `bundles` and collect all referenced media keys."""
    keys: set[str] = set()
    pointers: list[tuple[str, int, int]] = []
    for bundle in bundles:
        for entry in bundle.get("crops") or ():
            if not isinstance(entry, dict) or entry.get("retired"):
                continue
            place = entry.get("record_place")
            if isinstance(place, list) and len(place) == 3:
                pointers.append((str(place[0]), int(place[1]), int(place[2])))
    pointers.sort()
    for obj, offset, size in pointers:
        raw = read_range(obj, offset, size)
        if len(raw) != size:
            raise RuntimeError(f"short corpus record read in {obj}@{offset}: expected {size}, got {len(raw)}")
        rec = json.loads(raw)
        if isinstance(rec, dict):
            keys.update(collect_record_keys(rec))
    return keys


def live_page_revisions(atlas_db: Path) -> list[tuple[int, int]]:
    """Return sorted `(page_id, rev)` pairs from `atlas.sqlite`."""
    with sqlite3.connect(f"file:{atlas_db}?mode=ro", uri=True) as con:
        rows = con.execute("SELECT id, rev FROM pages ORDER BY id").fetchall()
    return [(int(pid), int(rev)) for pid, rev in rows]


def load_live_page_bundles(atlas_db: Path, bundles_dir: Path) -> list[tuple[int, int, dict]]:
    """Load exactly one bundle per live page at its `(id, rev)` in `atlas.sqlite`.

    Raises `FileNotFoundError` if any live page bundle is missing so pruning can never
    mistake an unreadable page's images for unreferenced keys.
    """
    loaded: list[tuple[int, int, dict]] = []
    missing: list[str] = []
    for pid, rev in live_page_revisions(atlas_db):
        path = bundles_dir / f"{pid}-{rev}.json.gz"
        if not path.is_file():
            missing.append(path.name)
            continue
        loaded.append((pid, rev, json.loads(gzip.decompress(path.read_bytes()))))
    if missing:
        sample = ", ".join(missing[:5])
        raise FileNotFoundError(f"missing {len(missing)} live page bundle(s) in {bundles_dir}: {sample}")
    return loaded


def load_shards(media_dir: Path) -> dict[str, dict]:
    """Load all `<prefix>.json.gz` shards from `media_dir`."""
    shards: dict[str, dict] = {}
    for path in sorted(media_dir.glob("*.json.gz")):
        prefix = path.name.removesuffix(".json.gz")
        shards[prefix] = json.loads(gzip.decompress(path.read_bytes()))
    return shards


def write_shard(media_dir: Path, prefix: str, shard: dict, *, queue_unsent: bool = True) -> Path:
    """Atomically write one gzipped shard JSON file and record it in `media/unsent`."""
    media_dir.mkdir(parents=True, exist_ok=True)
    if queue_unsent:
        with open(media_dir / "unsent", "a") as unsent:
            unsent.write(f"{prefix}\n")
    target = media_dir / f"{prefix}.json.gz"
    part = target.with_suffix(".part")
    part.write_bytes(gzip.compress(json.dumps(shard, separators=(",", ":")).encode()))
    os.replace(part, target)
    return target


def plan_prune(
    shards: dict[str, dict],
    referenced_keys: set[str],
    candidate_keys: set[str],
) -> tuple[list[str], int]:
    """Identify keys inside `candidate_keys - referenced_keys` that are safe to remove.

    Requires an explicit `candidate_keys` set so uninspected consumers (such as corpus packs
    or historical assets) can never be pruned by omission.
    """
    prunable: list[str] = []
    reclaimable_bytes = 0
    for prefix, shard in sorted(shards.items()):
        for rest, entry in shard.get("keys", {}).items():
            full_key = prefix + rest
            if full_key not in candidate_keys or full_key in referenced_keys:
                continue
            prunable.append(full_key)
            reclaimable_bytes += int(entry[2])
    prunable.sort()
    return prunable, reclaimable_bytes


def apply_prune(media_dir: Path, shards: dict[str, dict], prunable_keys: Iterable[str]) -> list[str]:
    """Remove `prunable_keys` from `shards`, persist changed shards, and queue them in `unsent`."""
    by_prefix: dict[str, list[str]] = defaultdict(list)
    for key in prunable_keys:
        by_prefix[key[:3]].append(key[3:])
    changed_prefixes: list[str] = []
    for prefix, rests in sorted(by_prefix.items()):
        shard = shards.get(prefix)
        if not shard:
            continue
        removed = False
        for rest in rests:
            if shard["keys"].pop(rest, None) is not None:
                removed = True
        if removed:
            write_shard(media_dir, prefix, shard, queue_unsent=True)
            changed_prefixes.append(prefix)
    return changed_prefixes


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
    span_bytes: int

    @property
    def waste_bytes(self) -> int:
        return max(0, self.span_bytes - self.live_bytes)

    @property
    def waste_ratio(self) -> float:
        return (self.waste_bytes / self.span_bytes) if self.span_bytes > 0 else 0.0


def analyze_packs(
    shards: dict[str, dict],
    pack_sizes: dict[str, int] | None = None,
) -> tuple[dict[str, PackStats], dict[str, list[LiveEntry]]]:
    """Compute live bytes vs. pack byte size for every pack in `shards` and `pack_sizes`.

    Packs present in `pack_sizes` with zero live keys are included with `live_count=0` so
    fully dead packs can be retired directly without compaction.
    """
    by_pack: dict[str, list[LiveEntry]] = defaultdict(list)
    for prefix, shard in shards.items():
        objects = shard.get("objects", [])
        for rest, rec in shard.get("keys", {}).items():
            obj = objects[rec[0]]
            offset, size = int(rec[1]), int(rec[2])
            ctype = rec[3] if len(rec) > 3 else None
            by_pack[obj].append(LiveEntry(prefix + rest, obj, offset, size, ctype))

    stats: dict[str, PackStats] = {}
    all_packs = set(by_pack) | set(pack_sizes or ())
    for obj in sorted(all_packs):
        entries = by_pack.get(obj, [])
        entries.sort(key=lambda e: (e.offset, e.key))
        live_bytes = sum(e.size for e in entries)
        max_end = max((e.offset + e.size for e in entries), default=0)
        span_bytes = max(max_end, int((pack_sizes or {}).get(obj, 0)))
        stats[obj] = PackStats(obj=obj, live_count=len(entries), live_bytes=live_bytes, span_bytes=span_bytes)
    return stats, by_pack


def select_dead_packs(stats: dict[str, PackStats]) -> list[PackStats]:
    """Return packs with zero surviving keys (reclaimable directly without compaction)."""
    dead = [s for s in stats.values() if s.live_count == 0 and s.span_bytes > 0]
    dead.sort(key=lambda s: (-s.span_bytes, s.obj))
    return dead


def select_packs_to_compact(
    stats: dict[str, PackStats],
    *,
    min_waste_ratio: float = DEFAULT_MIN_WASTE_RATIO,
    min_waste_bytes: int = DEFAULT_MIN_WASTE_BYTES,
) -> list[PackStats]:
    """Select partially live packs whose dead-byte fraction and absolute waste exceed thresholds."""
    selected = [
        s
        for s in stats.values()
        if s.live_count > 0 and s.waste_ratio >= min_waste_ratio and s.waste_bytes >= min_waste_bytes
    ]
    selected.sort(key=lambda s: (-s.waste_bytes, s.obj))
    return selected


def compact_packs(
    selected_packs: list[str],
    entries_by_pack: dict[str, list[LiveEntry]],
    read_range: Callable[[str, int, int], bytes],
    output_dir: Path,
    *,
    max_pack_bytes: int = DEFAULT_PACK_BYTES,
) -> tuple[list[tuple[str, Path, int]], dict[str, tuple[str, int, int, str | None]]]:
    """Stream surviving entries from `selected_packs` into new content-addressed packs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[tuple[str, Path, int]] = []
    repoint: dict[str, tuple[str, int, int, str | None]] = {}

    buf = bytearray()
    pending: list[tuple[str, int, int, str | None]] = []

    def flush() -> None:
        if not buf:
            return
        digest = hashlib.sha256(buf).hexdigest()
        obj_name = f"packs/{digest}.bin"
        local_path = output_dir / f"{digest}.bin"
        tmp_path = local_path.with_suffix(".part")
        tmp_path.write_bytes(buf)
        os.replace(tmp_path, local_path)
        written.append((obj_name, local_path, len(buf)))
        for key, off, sz, ctype in pending:
            repoint[key] = (obj_name, off, sz, ctype)
        buf.clear()
        pending.clear()

    for pack_obj in selected_packs:
        for entry in entries_by_pack.get(pack_obj, ()):
            if buf and len(buf) + entry.size > max_pack_bytes:
                flush()
            raw = read_range(entry.obj, entry.offset, entry.size)
            if len(raw) != entry.size:
                raise RuntimeError(
                    f"short range read for {entry.key} in {entry.obj}@{entry.offset}: "
                    f"expected {entry.size} bytes, got {len(raw)}"
                )
            offset = len(buf)
            buf.extend(raw)
            pending.append((entry.key, offset, entry.size, entry.content_type))

    flush()
    return written, repoint


def repoint_shards(
    media_dir: Path,
    shards: dict[str, dict],
    repoint_map: dict[str, tuple[str, int, int, str | None]],
) -> list[str]:
    """Update shard entries to new compacted packs, compact `objects`, and queue in `unsent`."""
    by_prefix: dict[str, list[tuple[str, tuple[str, int, int, str | None]]]] = defaultdict(list)
    for key, target in repoint_map.items():
        by_prefix[key[:3]].append((key[3:], target))

    changed: list[str] = []
    for prefix, updates in sorted(by_prefix.items()):
        shard = shards.get(prefix)
        if not shard:
            continue
        old_objects = shard.get("objects", [])
        keys_map = shard.get("keys", {})
        applied = False
        for rest, (new_obj, new_offset, new_size, new_ctype) in updates:
            if rest not in keys_map:
                continue
            keys_map[rest] = (new_obj, new_offset, new_size, new_ctype)
            applied = True
        if not applied:
            continue

        new_objects: list[str] = []
        obj_index: dict[str, int] = {}
        new_keys: dict[str, list] = {}
        for rest, val in keys_map.items():
            if isinstance(val, tuple):
                obj_name, offset, size, ctype = val
            else:
                obj_name = old_objects[val[0]]
                offset, size = val[1], val[2]
                ctype = val[3] if len(val) > 3 else None
            idx = obj_index.get(obj_name)
            if idx is None:
                idx = len(new_objects)
                obj_index[obj_name] = idx
                new_objects.append(obj_name)
            rec: list = [idx, offset, size]
            if ctype not in (None, WEBP):
                rec.append(ctype)
            new_keys[rest] = rec

        rebuilt = {"objects": new_objects, "keys": new_keys}
        shards[prefix] = rebuilt
        write_shard(media_dir, prefix, rebuilt, queue_unsent=True)
        changed.append(prefix)
    return changed


def mark_retired_uploaded(retired_records: list[dict], *, uploaded_at: float | None = None) -> int:
    """Stamp `uploaded_at` on all `pending_upload` records once shards are live on R2."""
    ts = time.time() if uploaded_at is None else uploaded_at
    updated = 0
    for item in retired_records:
        if item.get("status") == "pending_upload" or item.get("uploaded_at") is None:
            item["status"] = "uploaded"
            item["uploaded_at"] = ts
            updated += 1
    return updated


def check_retire_ready(
    retired_records: list[dict],
    shards: dict[str, dict],
    *,
    now: float | None = None,
    min_age_seconds: int = MIN_RETIRE_AGE_SECONDS,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Return `(deletable_objects, blocked[(object, reason)])`.

    Blocks deletion if any shard still references the object, if shards have not been marked
    uploaded (`uploaded_at` missing), or if `now - uploaded_at < min_age_seconds`.
    """
    current = time.time() if now is None else now
    still_referenced: set[str] = set()
    for shard in shards.values():
        objects = shard.get("objects", [])
        for rec in shard.get("keys", {}).values():
            still_referenced.add(objects[rec[0]])

    deletable: list[str] = []
    blocked: list[tuple[str, str]] = []
    for item in retired_records:
        obj = item["object"]
        if obj in still_referenced:
            blocked.append((obj, "still referenced by v3/media shard"))
            continue
        uploaded_at = item.get("uploaded_at")
        if uploaded_at is None or item.get("status") == "pending_upload":
            blocked.append((obj, "repointed shards not marked uploaded yet"))
            continue
        age = current - float(uploaded_at)
        if age < min_age_seconds:
            remaining_h = (min_age_seconds - age) / 3600
            blocked.append((obj, f"cache hold active ({remaining_h:.1f}h remaining)"))
            continue
        deletable.append(obj)
    return deletable, blocked


def _cmd_rewrite_bundles(args: argparse.Namespace) -> int:
    atlas_db = Path(args.atlas_db)
    bundles_dir = Path(args.bundles_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    live_bundles = load_live_page_bundles(atlas_db, bundles_dir)
    rewritten: list[tuple[int, int, int, dict]] = []
    all_stripped: set[str] = set()
    sql_lines: list[str] = []

    for page_id, old_rev, bundle in live_bundles:
        updated, stripped = rewrite_bundle(bundle)
        if updated is None:
            continue
        new_rev = int(updated["rev"])
        rewritten.append((page_id, old_rev, new_rev, updated))
        all_stripped.update(stripped)
        sql_lines.append(f"UPDATE pages SET rev = {new_rev} WHERE id = {page_id} AND rev = {old_rev};")

    if args.apply and rewritten:
        for page_id, _old_rev, new_rev, updated in rewritten:
            dest = bundles_dir / f"{page_id}-{new_rev}.json.gz"
            part = dest.with_suffix(".part")
            part.write_bytes(gzip.compress(json.dumps(updated, separators=(",", ":")).encode(), mtime=0))
            os.replace(part, dest)
        with sqlite3.connect(atlas_db) as con:
            for page_id, old_rev, new_rev, _updated in rewritten:
                cur = con.execute("UPDATE pages SET rev = ? WHERE id = ? AND rev = ?", (new_rev, page_id, old_rev))
                if cur.rowcount != 1:
                    raise RuntimeError(f"page {page_id} rev moved from {old_rev} during rewrite")
        (out_dir / "stripped-context-keys.txt").write_text("\n".join(sorted(all_stripped)) + ("\n" if all_stripped else ""))
        (out_dir / "bump-pages.sql").write_text("\n".join(sql_lines) + ("\n" if sql_lines else ""))

    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"[{mode}] bundles rewritten: {len(rewritten)}/{len(live_bundles)}, stripped context keys: {len(all_stripped)}")
    return 0


def _cmd_plan_prune(args: argparse.Namespace) -> int:
    atlas_db = Path(args.atlas_db)
    media_dir = Path(args.media_dir)
    bundles_dir = Path(args.bundles_dir)
    shards = load_shards(media_dir)

    live_bundles = [b for _pid, _rev, b in load_live_page_bundles(atlas_db, bundles_dir)]
    referenced: set[str] = set()
    for bundle in live_bundles:
        referenced.update(collect_bundle_keys(bundle))
    if args.packs_dir:
        packs_root = Path(args.packs_dir)

        def read_local_range(obj: str, offset: int, size: int) -> bytes:
            with open(packs_root / obj, "rb") as fh:
                fh.seek(offset)
                return fh.read(size)

        referenced.update(collect_corpus_pack_keys(live_bundles, read_local_range))
    for extra in args.extra_referenced or ():
        for line in Path(extra).read_text().splitlines():
            k = line.strip()
            if k:
                referenced.add(k)

    candidates = {line.strip() for line in Path(args.candidates).read_text().splitlines() if line.strip()}
    prunable, reclaimable_bytes = plan_prune(shards, referenced, candidates)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    if args.apply and prunable:
        changed = apply_prune(media_dir, shards, prunable)
        print(f"[{mode}] pruned {len(prunable)} keys ({reclaimable_bytes / 1e9:.3f} GB) across {len(changed)} shards (queued in unsent)")
    else:
        print(f"[{mode}] prunable keys: {len(prunable)} ({reclaimable_bytes / 1e9:.3f} GB), referenced: {len(referenced)}")
    return 0


def _cmd_compact_packs(args: argparse.Namespace) -> int:
    if args.apply:
        missing = [f for f in ("packs_dir", "out_dir", "retired_json") if not getattr(args, f)]
        if missing:
            sys.exit(f"--apply requires {', '.join('--' + f.replace('_', '-') for f in missing)}")

    media_dir = Path(args.media_dir)
    shards = load_shards(media_dir)
    if not args.pack_sizes_json:
        print("WARNING: --pack-sizes-json omitted; trailing dead bytes and fully dead packs will not be detected.", file=sys.stderr)
    pack_sizes = json.loads(Path(args.pack_sizes_json).read_text()) if args.pack_sizes_json else None
    stats, by_pack = analyze_packs(shards, pack_sizes=pack_sizes)
    dead = select_dead_packs(stats)
    selected = select_packs_to_compact(
        stats,
        min_waste_ratio=args.min_waste_ratio,
        min_waste_bytes=args.min_waste_bytes,
    )
    total_waste = sum(s.waste_bytes for s in selected) + sum(s.span_bytes for s in dead)
    total_live = sum(s.live_bytes for s in selected)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    if not args.apply or (not selected and not dead):
        print(
            f"[{mode}] dead packs: {len(dead)}, packs to compact: {len(selected)}, "
            f"surviving: {total_live / 1e9:.3f} GB, reclaimable waste: {total_waste / 1e9:.3f} GB"
        )
        return 0

    packs_root = Path(args.packs_dir)
    retired_path = Path(args.retired_json)
    existing = json.loads(retired_path.read_text()) if retired_path.exists() else []
    known = {item["object"] for item in existing}
    # Record retirement intent BEFORE repointing shards so a crash cannot orphan old packs.
    for s in (*dead, *selected):
        if s.obj not in known:
            existing.append({
                "object": s.obj,
                "status": "pending_upload",
                "uploaded_at": None,
                "waste_bytes": s.span_bytes if s.live_count == 0 else s.waste_bytes,
            })
            known.add(s.obj)
    retired_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_ret = retired_path.with_suffix(".part")
    tmp_ret.write_text(json.dumps(existing, indent=2) + "\n")
    os.replace(tmp_ret, retired_path)

    def read_local_range(obj: str, offset: int, size: int) -> bytes:
        with open(packs_root / obj, "rb") as fh:
            fh.seek(offset)
            return fh.read(size)

    written, repoint_map = compact_packs(
        [s.obj for s in selected],
        by_pack,
        read_local_range,
        Path(args.out_dir),
        max_pack_bytes=args.max_pack_bytes,
    )
    changed_shards = repoint_shards(media_dir, shards, repoint_map)
    print(
        f"[{mode}] recorded {len(dead)} dead + {len(selected)} compacted packs in {retired_path}, "
        f"wrote {len(written)} new packs, repointed {len(changed_shards)} shards (queued in unsent). "
        "Upload new packs first, then upload media/unsent, then run `mark-uploaded`."
    )
    return 0


def _cmd_mark_uploaded(args: argparse.Namespace) -> int:
    retired_path = Path(args.retired_json)
    records = json.loads(retired_path.read_text())
    count = mark_retired_uploaded(records)
    tmp = retired_path.with_suffix(".part")
    tmp.write_text(json.dumps(records, indent=2) + "\n")
    os.replace(tmp, retired_path)
    print(f"Marked {count} retired pack(s) as uploaded; 25h cache hold clock started.")
    return 0


def _cmd_delete_retired(args: argparse.Namespace) -> int:
    media_dir = Path(args.media_dir)
    retired_records = json.loads(Path(args.retired_json).read_text())
    shards = load_shards(media_dir)
    deletable, blocked = check_retire_ready(retired_records, shards, min_age_seconds=args.min_age_seconds)
    print(f"deletable packs: {len(deletable)}, blocked: {len(blocked)}")
    for obj, reason in blocked[:10]:
        print(f"  BLOCKED {obj}: {reason}")
    if args.out_list and deletable:
        out_path = Path(args.out_list)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(deletable) + "\n")
        print(f"Wrote {len(deletable)} verified deletable pack name(s) to {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reclaim legacy per-crop context_image storage from R2 packs.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rw = sub.add_parser("rewrite-bundles", help="Strip context_image from live hosted page bundles.")
    p_rw.add_argument("--atlas-db", required=True, help="Local atlas.sqlite mirror (updated in sync on --apply).")
    p_rw.add_argument("--bundles-dir", required=True, help="Directory holding `<id>-<rev>.json.gz` bundles.")
    p_rw.add_argument("--out-dir", required=True, help="Directory for stripped-context-keys.txt and bump-pages.sql.")
    p_rw.add_argument("--apply", action="store_true")
    p_rw.set_defaults(func=_cmd_rewrite_bundles)

    p_pr = sub.add_parser("plan-prune", help="Audit live page bundles and prune unreferenced candidate keys.")
    p_pr.add_argument("--atlas-db", required=True, help="Local atlas.sqlite mirror for exact live page revisions.")
    p_pr.add_argument("--media-dir", required=True)
    p_pr.add_argument("--bundles-dir", required=True)
    p_pr.add_argument("--candidates", required=True, help="File of candidate 64-hex keys (e.g. stripped-context-keys.txt).")
    p_pr.add_argument("--packs-dir", help="Local directory holding corpus record packs to audit `record_place` references.")
    p_pr.add_argument("--extra-referenced", action="append", help="File of additional referenced 64-hex keys.")
    p_pr.add_argument("--apply", action="store_true")
    p_pr.set_defaults(func=_cmd_plan_prune)

    p_cp = sub.add_parser("compact-packs", help="Compact fragmented packs into new content-addressed packs.")
    p_cp.add_argument("--media-dir", required=True)
    p_cp.add_argument("--packs-dir", help="Local directory holding source pack files (required with --apply).")
    p_cp.add_argument("--out-dir", help="Output directory for compacted packs (required with --apply).")
    p_cp.add_argument("--retired-json", help="Path to record retired pack intent (required with --apply).")
    p_cp.add_argument("--pack-sizes-json", help="JSON map of {object: byte_size} for trailing-waste and dead-pack detection.")
    p_cp.add_argument("--min-waste-ratio", type=float, default=DEFAULT_MIN_WASTE_RATIO)
    p_cp.add_argument("--min-waste-bytes", type=int, default=DEFAULT_MIN_WASTE_BYTES)
    p_cp.add_argument("--max-pack-bytes", type=int, default=DEFAULT_PACK_BYTES)
    p_cp.add_argument("--apply", action="store_true")
    p_cp.set_defaults(func=_cmd_compact_packs)

    p_up = sub.add_parser("mark-uploaded", help="Stamp uploaded_at on pending_upload retired packs after R2 shard upload.")
    p_up.add_argument("--retired-json", required=True)
    p_up.set_defaults(func=_cmd_mark_uploaded)

    p_del = sub.add_parser("delete-retired", help="Verify >25h post-upload hold and zero shard references.")
    p_del.add_argument("--media-dir", required=True)
    p_del.add_argument("--retired-json", required=True)
    p_del.add_argument("--out-list", help="Write verified deletable pack names (one per line) to this file.")
    p_del.add_argument("--min-age-seconds", type=int, default=MIN_RETIRE_AGE_SECONDS)
    p_del.set_defaults(func=_cmd_delete_retired)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
