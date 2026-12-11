#!/usr/bin/env python3
"""Merge same-lineage cross-edition suggestions into v3 vote page shards (`v3/votes/<build>/<page>.json.gz`).

Reads `out/edition-headwords/cross-edition-suggestions.json` (produced by
`scripts/suggest_cross_edition.py`), resolves each `target_crop_id` to `(page, slot)` and its
current `crops.cut` in `work/atlas-v3/out/atlas.sqlite`, merges compact `edition.candidates`
tuples into `work/atlas-v3/out/votes/<page>.json.gz` without disturbing existing `visual` or
`context` readings, and optionally uploads modified shards to R2.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import sqlite3
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import votes

REPO = HERE.parent.parent
ATLAS3_OUT = Path(os.environ.get("ATLAS3_DIR", REPO / "work/atlas-v3")) / "out"
DEFAULT_SUGGESTIONS = REPO / "out/edition-headwords/cross-edition-suggestions.json"
DEFAULT_ATLAS = ATLAS3_OUT / "atlas.sqlite"
DEFAULT_VOTES = ATLAS3_OUT / "votes"

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
CROCKFORD_VAL = {ch: i for i, ch in enumerate(CROCKFORD)}
MAX_SAFE_INT = (1 << 53) - 1


def decode_crop_id(public_id: str) -> int:
    """Decode a Crockford base-32 public crop ID into its 64-bit integer key."""
    text = public_id.strip().lower().replace("o", "0").replace("i", "1").replace("l", "1")
    if not text or len(text) > 11 or text[0] == "0":
        raise ValueError(f"invalid crop_id {public_id!r}")
    value = 0
    for ch in text:
        if ch not in CROCKFORD_VAL:
            raise ValueError(f"invalid Crockford base-32 character {ch!r} in {public_id!r}")
        value = value * 32 + CROCKFORD_VAL[ch]
    if value > MAX_SAFE_INT or (value >> 24) <= 0:
        raise ValueError(f"crop_id out of range: {public_id!r}")
    return value


@contextlib.contextmanager
def mirror_lock(out_dir: Path):
    """Acquire `out/mirror.lock` matching `publish.py` so vote shard writes never race."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / "mirror.lock"
    with lock_path.open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"another publish holds {lock_path}; waiting for it", flush=True)
            fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def merge_suggestions(
    suggestions: list[dict],
    atlas_db: Path,
    votes_dir: Path,
    *,
    apply: bool = False,
    stage_dir: Path | None = None,
    prune: bool = False,
) -> tuple[str, list[Path], dict[str, int]]:
    """Merge `suggestions` into `votes_dir` (or `stage_dir` when staging for upload).

    Returns `(build_id, written_paths, stats)`.
    """
    by_crop_id: dict[int, list[list[str]]] = defaultdict(list)
    seen_per_crop: dict[int, set[tuple[str, str, str]]] = defaultdict(set)
    for item in suggestions:
        target_cid = (item.get("target_crop_id") or "").strip()
        suggested_char = (item.get("suggested_char") or "").strip()
        if not target_cid or not suggested_char:
            continue
        crop_int = decode_crop_id(target_cid)
        src_ed = (item.get("source_edition") or "").strip()
        src_cid = (item.get("source_crop_id") or "").strip()
        kind = (item.get("match_kind") or "exact-anchor").strip()
        dedupe = (suggested_char, src_ed, src_cid)
        if dedupe in seen_per_crop[crop_int]:
            continue
        seen_per_crop[crop_int].add(dedupe)
        by_crop_id[crop_int].append([suggested_char, src_ed, src_cid, kind])

    conn = sqlite3.connect(atlas_db)
    try:
        build_row = conn.execute("SELECT key FROM codes WHERE field='build' AND code=0").fetchone()
        if not build_row:
            raise RuntimeError(f"{atlas_db} has no build code")
        build = str(build_row[0])

        cuts: dict[int, int] = {}
        ids = list(by_crop_id)
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            placeholders = ",".join("?" for _ in chunk)
            for cid, cut in conn.execute(f"SELECT id, cut FROM crops WHERE id IN ({placeholders})", chunk):
                cuts[int(cid)] = int(cut)
    finally:
        conn.close()

    by_page: dict[int, dict[int, tuple[int, list[list[str]]]]] = defaultdict(dict)
    missing = 0
    for cid, cands in by_crop_id.items():
        if cid not in cuts:
            missing += 1
            continue
        page_id = cid >> 24
        slot_id = cid & 0xFFFFFF
        by_page[page_id][slot_id] = (cuts[cid], cands)

    candidate_pages: set[int] = set(by_page)
    if prune and votes_dir.is_dir():
        for shard in votes_dir.glob("*.json.gz"):
            stem = shard.name.removesuffix(".json.gz")
            if stem.isdigit():
                candidate_pages.add(int(stem))

    write_dir = stage_dir if stage_dir is not None else votes_dir
    changed_paths: list[Path] = []
    updated_crops = 0
    pruned_crops = 0
    stale_cut = 0

    for page_id in sorted(candidate_pages):
        page_slots = votes.read(votes_dir, page_id)
        desired = by_page.get(page_id, {})
        dirty = False

        for slot_id, (cut, cands) in sorted(desired.items()):
            existing = page_slots.get(slot_id)
            edition_payload = {"candidates": cands}
            if existing is None:
                page_slots[slot_id] = {"cut": cut, "models": None, "edition": edition_payload}
                dirty = True
                updated_crops += 1
                continue
            existing_cut = existing.get("cut", -1)
            if existing_cut > cut:
                # Never downgrade a newer cut or clobber newer visual/context readings.
                stale_cut += 1
                continue
            if existing_cut < cut:
                page_slots[slot_id] = {"cut": cut, "models": None, "edition": edition_payload}
                dirty = True
                updated_crops += 1
            elif existing.get("edition") != edition_payload:
                page_slots[slot_id] = {**existing, "edition": edition_payload}
                dirty = True
                updated_crops += 1

        if prune:
            for slot_id in list(page_slots):
                if slot_id in desired:
                    continue
                entry = page_slots[slot_id]
                if "edition" not in entry:
                    continue
                trimmed = {k: v for k, v in entry.items() if k != "edition"}
                if trimmed.get("visual") or trimmed.get("context"):
                    page_slots[slot_id] = trimmed
                else:
                    del page_slots[slot_id]
                dirty = True
                pruned_crops += 1

        if dirty:
            path = votes.write(write_dir, page_id, page_slots) if (apply or stage_dir is not None) else (write_dir / f"{page_id}.json.gz")
            changed_paths.append(path)

    stats = {
        "input_suggestions": len(suggestions),
        "target_crops": len(by_crop_id),
        "missing_in_atlas": missing,
        "stale_cut": stale_cut,
        "updated_crops": updated_crops,
        "pruned_crops": pruned_crops,
        "updated_pages": len(changed_paths),
    }
    return build, changed_paths, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suggestions", type=Path, default=DEFAULT_SUGGESTIONS)
    parser.add_argument("--atlas", type=Path, default=DEFAULT_ATLAS)
    parser.add_argument("--votes", type=Path, default=DEFAULT_VOTES)
    parser.add_argument("--apply", action="store_true", help="write updated .json.gz shards into --votes")
    parser.add_argument("--upload", action="store_true", help="stage shards, upload to R2 v3/votes/<build>/, then commit into --votes")
    parser.add_argument("--prune", action="store_true", help="remove stale edition entries from existing vote shards")
    parser.add_argument("--allow-empty-votes", action="store_true", help="permit --upload even when --votes has no existing shards")
    args = parser.parse_args(argv)

    if args.upload and not args.allow_empty_votes and (
        not args.votes.is_dir() or not any(args.votes.glob("*.json.gz"))
    ):
        raise SystemExit(
            f"refusing --upload: {args.votes} has no existing vote shards "
            "(pass --allow-empty-votes if intentional)"
        )

    payload = json.loads(args.suggestions.read_text(encoding="utf-8"))
    suggestions = payload.get("suggestions") or []
    do_write = args.apply or args.upload

    lock_ctx = mirror_lock(args.votes.parent) if do_write else contextlib.nullcontext()
    with lock_ctx:
        if args.upload:
            with tempfile.TemporaryDirectory(prefix="edition-votes-", dir=args.votes.parent) as tmp:
                stage_dir = Path(tmp)
                build, files, stats = merge_suggestions(
                    suggestions,
                    args.atlas,
                    args.votes,
                    stage_dir=stage_dir,
                    prune=args.prune,
                )
                if files:
                    import publish
                    publish.upload(files, votes.prefix(build))
                    args.votes.mkdir(parents=True, exist_ok=True)
                    for staged in files:
                        os.replace(staged, args.votes / staged.name)
        else:
            build, files, stats = merge_suggestions(
                suggestions,
                args.atlas,
                args.votes,
                apply=args.apply,
                prune=args.prune,
            )

    print(json.dumps({"build": build, "applied": do_write, "uploaded": bool(args.upload and files), **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
