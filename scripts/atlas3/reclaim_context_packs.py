"""Reclaim R2 storage from legacy per-crop context_image cutouts on hosted pages.

Four staged, dry-run-by-default subcommands preserve zero-downtime serving across the 24 h
`MEDIA_SHARD_SECONDS` edge cache window:

1. `rewrite-bundles` — strip `context_image`/`context_box`/`context_image_place` from crops on
   pages that already carry a hosted `page.photo`, set `context_basis = "page_photo"`, write
   bumped `<id>-<rev+1>.json.gz` bundles, and emit a guarded D1 `pages.rev` update SQL file.
2. `plan-prune` — audit all live bundles (crops, historical `cuts`, `page.photo`, plus optional
   extra key lists such as corpus packs) and prune only unreferenced keys from `v3/media/` shards.
3. `compact-packs` — stream surviving byte ranges from fragmented packs into new content-addressed
   `packs/<sha256>.bin` objects, upload them, repoint `v3/media/` shards, and record retired packs
   with a UTC timestamp in `retired-packs.json`.
4. `delete-retired` — verify every pack in `retired-packs.json` has aged past 25 h (> 24 h edge
   cache TTL) and is referenced by zero `v3/media/` shards before deleting it from R2.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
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


def has_hosted_page_photo(page: dict | None) -> bool:
    """True when a page bundle carries a valid hosted `page.photo` and positive dimensions."""
    if not isinstance(page, dict):
        return False
    return (
        media_key(page.get("photo")) is not None
        and isinstance(page.get("width"), (int, float))
        and page["width"] > 0
        and isinstance(page.get("height"), (int, float))
        and page["height"] > 0
    )


def rewrite_bundle(bundle: dict) -> tuple[dict | None, set[str]]:
    """Strip per-crop `context_image` cutouts from a hosted-page bundle.

    Returns `(updated_bundle, stripped_keys)`. Returns `(None, set())` when the bundle has no
    hosted `page.photo` or no crop needs rewriting.
    """
    if not has_hosted_page_photo(bundle.get("page")):
        return None, set()

    crops = bundle.get("crops")
    if not isinstance(crops, list):
        return None, set()

    changed = False
    stripped: set[str] = set()
    new_crops: list[dict] = []
    for entry in crops:
        if (
            not isinstance(entry, dict)
            or entry.get("retired")
            or entry.get("record_place")
            or entry.get("context") is False
            or entry.get("proxyable") is False
            or not entry.get("crop_box")
        ):
            new_crops.append(entry)
            continue

        ctx_key = media_key(entry.get("context_image"))
        has_legacy_ctx = any(k in entry for k in ("context_image", "context_box", "context_image_place"))
        if not has_legacy_ctx:
            new_crops.append(entry)
            continue

        updated = {
            k: v
            for k, v in entry.items()
            if k not in ("context_image", "context_box", "context_image_place")
        }
        updated["context_basis"] = "page_photo"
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
        for field in ("image", "context_image"):
            if k := media_key(entry.get(field)):
                keys.add(k)
        for cut in entry.get("cuts") or ():
            if not isinstance(cut, dict):
                continue
            for field in ("image", "context_image"):
                if k := media_key(cut.get(field)):
                    keys.add(k)
    return keys


def load_shards(media_dir: Path) -> dict[str, dict]:
    """Load all `<prefix>.json.gz` shards from `media_dir`."""
    shards: dict[str, dict] = {}
    for path in sorted(media_dir.glob("*.json.gz")):
        prefix = path.name.removesuffix(".json.gz")
        shards[prefix] = json.loads(gzip.decompress(path.read_bytes()))
    return shards


def write_shard(media_dir: Path, prefix: str, shard: dict) -> Path:
    """Atomically write one gzipped shard JSON file."""
    media_dir.mkdir(parents=True, exist_ok=True)
    target = media_dir / f"{prefix}.json.gz"
    part = target.with_suffix(".part")
    part.write_bytes(gzip.compress(json.dumps(shard, separators=(",", ":")).encode()))
    os.replace(part, target)
    return target


def plan_prune(
    shards: dict[str, dict],
    referenced_keys: set[str],
    candidate_keys: set[str] | None = None,
) -> tuple[list[str], int]:
    """Identify mapped keys that are safe to remove from `v3/media/` shards.

    When `candidate_keys` is given, only keys inside `candidate_keys - referenced_keys` are
    returned; otherwise any mapped key not in `referenced_keys` is returned.
    Returns `(sorted_prunable_keys, reclaimable_bytes)`.
    """
    prunable: list[str] = []
    reclaimable_bytes = 0
    for prefix, shard in sorted(shards.items()):
        for rest, entry in shard.get("keys", {}).items():
            full_key = prefix + rest
            if full_key in referenced_keys:
                continue
            if candidate_keys is not None and full_key not in candidate_keys:
                continue
            prunable.append(full_key)
            reclaimable_bytes += int(entry[2])
    prunable.sort()
    return prunable, reclaimable_bytes


def apply_prune(media_dir: Path, shards: dict[str, dict], prunable_keys: Iterable[str]) -> list[str]:
    """Remove `prunable_keys` from `shards` and persist changed shards to `media_dir`."""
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
            write_shard(media_dir, prefix, shard)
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
    """Compute live bytes vs. pack byte size for every pack referenced by `shards`.

    Pass `pack_sizes` (actual R2 object sizes, e.g. from bucket listing) so trailing dead bytes
    after the last surviving entry are counted alongside interior holes.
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
    for obj, entries in by_pack.items():
        entries.sort(key=lambda e: (e.offset, e.key))
        live_bytes = sum(e.size for e in entries)
        max_end = max((e.offset + e.size for e in entries), default=0)
        span_bytes = max(max_end, int((pack_sizes or {}).get(obj, 0)))
        stats[obj] = PackStats(obj=obj, live_count=len(entries), live_bytes=live_bytes, span_bytes=span_bytes)
    return stats, by_pack


def select_packs_to_compact(
    stats: dict[str, PackStats],
    *,
    min_waste_ratio: float = DEFAULT_MIN_WASTE_RATIO,
    min_waste_bytes: int = DEFAULT_MIN_WASTE_BYTES,
) -> list[PackStats]:
    """Select packs whose dead-byte fraction and absolute waste exceed thresholds."""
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
    """Stream surviving entries from `selected_packs` into new content-addressed packs.

    Returns `(written_packs, repoint_map)` where:
    - `written_packs` is `[(r2_object_name, local_path, byte_size), ...]`
    - `repoint_map` maps `key -> (new_r2_object_name, new_offset, size, content_type)`.
    """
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
    """Update shard entries to new compacted packs and compact each shard's `objects` table."""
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

        # Rebuild compact objects table so retired pack names leave the shard cleanly.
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
        write_shard(media_dir, prefix, rebuilt)
        changed.append(prefix)
    return changed


def check_retire_ready(
    retired_records: list[dict],
    shards: dict[str, dict],
    *,
    now: float | None = None,
    min_age_seconds: int = MIN_RETIRE_AGE_SECONDS,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Return `(deletable_objects, blocked[(object, reason)])`.

    Blocks deletion if any shard still references the object OR if `now - retired_at < min_age_seconds`.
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
        retired_at = float(item["retired_at"])
        if obj in still_referenced:
            blocked.append((obj, "still referenced by v3/media shard"))
            continue
        age = current - retired_at
        if age < min_age_seconds:
            remaining_h = (min_age_seconds - age) / 3600
            blocked.append((obj, f"cache hold active ({remaining_h:.1f}h remaining)"))
            continue
        deletable.append(obj)
    return deletable, blocked


def _cmd_rewrite_bundles(args: argparse.Namespace) -> int:
    bundles_dir = Path(args.bundles_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rewritten_dir = out_dir / "bundles"
    if args.apply:
        rewritten_dir.mkdir(parents=True, exist_ok=True)

    rewritten_count = 0
    all_stripped: set[str] = set()
    sql_lines: list[str] = []
    for path in sorted(bundles_dir.glob("*.json.gz")):
        bundle = json.loads(gzip.decompress(path.read_bytes()))
        old_rev = int(bundle["rev"])
        page_id = int(path.name.split("-", 1)[0])
        updated, stripped = rewrite_bundle(bundle)
        if updated is None:
            continue
        rewritten_count += 1
        all_stripped.update(stripped)
        new_rev = int(updated["rev"])
        sql_lines.append(f"UPDATE pages SET rev = {new_rev} WHERE id = {page_id} AND rev = {old_rev};")
        if args.apply:
            dest = rewritten_dir / f"{page_id}-{new_rev}.json.gz"
            dest.write_bytes(gzip.compress(json.dumps(updated, separators=(",", ":")).encode(), mtime=0))

    if args.apply:
        (out_dir / "stripped-context-keys.txt").write_text("\n".join(sorted(all_stripped)) + ("\n" if all_stripped else ""))
        (out_dir / "bump-pages.sql").write_text("\n".join(sql_lines) + ("\n" if sql_lines else ""))

    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"[{mode}] bundles rewritten: {rewritten_count}, stripped context keys: {len(all_stripped)}")
    return 0


def _cmd_plan_prune(args: argparse.Namespace) -> int:
    media_dir = Path(args.media_dir)
    bundles_dir = Path(args.bundles_dir)
    shards = load_shards(media_dir)

    referenced: set[str] = set()
    for path in sorted(bundles_dir.glob("*.json.gz")):
        referenced.update(collect_bundle_keys(json.loads(gzip.decompress(path.read_bytes()))))
    for extra in args.extra_referenced or ():
        for line in Path(extra).read_text().splitlines():
            k = line.strip()
            if k:
                referenced.add(k)

    candidates: set[str] | None = None
    if args.candidates:
        candidates = {line.strip() for line in Path(args.candidates).read_text().splitlines() if line.strip()}

    prunable, reclaimable_bytes = plan_prune(shards, referenced, candidates)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    if args.apply and prunable:
        changed = apply_prune(media_dir, shards, prunable)
        print(f"[{mode}] pruned {len(prunable)} keys ({reclaimable_bytes / 1e9:.3f} GB) across {len(changed)} shards")
    else:
        print(f"[{mode}] prunable keys: {len(prunable)} ({reclaimable_bytes / 1e9:.3f} GB), referenced: {len(referenced)}")
    return 0


def _cmd_compact_packs(args: argparse.Namespace) -> int:
    media_dir = Path(args.media_dir)
    shards = load_shards(media_dir)
    pack_sizes = json.loads(Path(args.pack_sizes_json).read_text()) if args.pack_sizes_json else None
    stats, by_pack = analyze_packs(shards, pack_sizes=pack_sizes)
    selected = select_packs_to_compact(
        stats,
        min_waste_ratio=args.min_waste_ratio,
        min_waste_bytes=args.min_waste_bytes,
    )
    total_waste = sum(s.waste_bytes for s in selected)
    total_live = sum(s.live_bytes for s in selected)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    if not args.apply or not selected:
        print(
            f"[{mode}] packs selected: {len(selected)}, "
            f"surviving: {total_live / 1e9:.3f} GB, reclaimable waste: {total_waste / 1e9:.3f} GB"
        )
        return 0

    packs_root = Path(args.packs_dir)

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
    now = time.time()
    retired_path = Path(args.retired_json)
    existing = json.loads(retired_path.read_text()) if retired_path.exists() else []
    existing.extend({"object": s.obj, "retired_at": now, "waste_bytes": s.waste_bytes} for s in selected)
    retired_path.parent.mkdir(parents=True, exist_ok=True)
    retired_path.write_text(json.dumps(existing, indent=2) + "\n")
    print(
        f"[{mode}] compacted {len(selected)} packs into {len(written)} new packs, "
        f"repointed {len(changed_shards)} shards, recorded {len(selected)} retired packs"
    )
    return 0


def _cmd_delete_retired(args: argparse.Namespace) -> int:
    media_dir = Path(args.media_dir)
    retired_records = json.loads(Path(args.retired_json).read_text())
    shards = load_shards(media_dir)
    deletable, blocked = check_retire_ready(retired_records, shards, min_age_seconds=args.min_age_seconds)
    print(f"[DRY-RUN] deletable packs: {len(deletable)}, blocked: {len(blocked)}")
    for obj, reason in blocked[:10]:
        print(f"  BLOCKED {obj}: {reason}")
    if args.apply and deletable:
        print("Pass the verified deletable list to rclone/wrangler R2 delete after confirming upload of compacted shards.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reclaim legacy per-crop context_image storage from R2 packs.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rw = sub.add_parser("rewrite-bundles", help="Strip context_image from hosted page bundles.")
    p_rw.add_argument("--bundles-dir", required=True)
    p_rw.add_argument("--out-dir", required=True)
    p_rw.add_argument("--apply", action="store_true")
    p_rw.set_defaults(func=_cmd_rewrite_bundles)

    p_pr = sub.add_parser("plan-prune", help="Audit references and prune unreferenced keys from v3/media/ shards.")
    p_pr.add_argument("--media-dir", required=True)
    p_pr.add_argument("--bundles-dir", required=True)
    p_pr.add_argument("--extra-referenced", action="append", help="File of additional referenced 64-hex keys (e.g. corpus packs).")
    p_pr.add_argument("--candidates", help="Restrict pruning to keys listed in this file (e.g. stripped-context-keys.txt).")
    p_pr.add_argument("--apply", action="store_true")
    p_pr.set_defaults(func=_cmd_plan_prune)

    p_cp = sub.add_parser("compact-packs", help="Compact fragmented packs into new content-addressed packs.")
    p_cp.add_argument("--media-dir", required=True)
    p_cp.add_argument("--packs-dir", help="Local directory holding source pack files (required with --apply).")
    p_cp.add_argument("--out-dir", help="Output directory for compacted packs (required with --apply).")
    p_cp.add_argument("--retired-json", help="Path to append retired pack timestamps (required with --apply).")
    p_cp.add_argument("--pack-sizes-json", help="Optional JSON map of {object: byte_size} for trailing-waste detection.")
    p_cp.add_argument("--min-waste-ratio", type=float, default=DEFAULT_MIN_WASTE_RATIO)
    p_cp.add_argument("--min-waste-bytes", type=int, default=DEFAULT_MIN_WASTE_BYTES)
    p_cp.add_argument("--max-pack-bytes", type=int, default=DEFAULT_PACK_BYTES)
    p_cp.add_argument("--apply", action="store_true")
    p_cp.set_defaults(func=_cmd_compact_packs)

    p_del = sub.add_parser("delete-retired", help="Verify >25h cache hold and zero shard references for retired packs.")
    p_del.add_argument("--media-dir", required=True)
    p_del.add_argument("--retired-json", required=True)
    p_del.add_argument("--min-age-seconds", type=int, default=MIN_RETIRE_AGE_SECONDS)
    p_del.add_argument("--apply", action="store_true")
    p_del.set_defaults(func=_cmd_delete_retired)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
