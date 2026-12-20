"""Publish `glyph-style` predictions: full distributions go to immutable R2 page objects
(`v3/styles/<build>/<run>/<page>.json.gz`) and a capped sparse active-learning queue goes into D1
(`style_runs` + `style_queue`, `migrations-atlas/0053_style_queue.sql`).

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/style_queue.py \
        --predictions ../glyph-style/predictions.jsonl \
        [--max-queue 20000] [--max-per-book 100] [--max-confidence 0.85] \
        [--run-id <id>] [--send]

Design invariants:
- Full prediction distributions across all crops are stored ONLY in R2 (0 D1 row writes).
- D1 `style_queue` stores at most `--max-queue` active-learning candidates ranked offline by
  disagreement + uncertainty (`1 - 0.65*margin - 0.35*top1`) with per-book diversity capping.
- Old runs are pruned from `style_queue` and `style_runs` on activation so D1 storage stays flat.
- Source crops in `crops` are never deleted or modified.
- Dry-run is the default: writes R2 page objects locally, builds SQL parts, and prints an exact
  D1 row-write and storage cost report without touching Cloudflare.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import math
import os
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

from build import OUT
from load_history import GROUP, built, deliver
from publish import applied, lit, query

PAGE_SHIFT = 24
SLOT_MASK = (1 << PAGE_SHIFT) - 1

# Map glyph-style taxonomy labels to Glyph Atlas `data/vocab/style.yaml` keys.
# Unmapped paleographic labels (e.g. oracle, bronze) map to None and are kept in R2 evidence only.
TAXONOMY_TO_ATLAS: dict[str, str | None] = {
    "regular": "regular",
    "running": "running",
    "cursive": "cursive",
    "clerical": "clerical",
    "seal": "seal",
    "ming": "ming",
    "fangsong": "ming",
    "gothic": "gothic",
    "oracle": None,
    "bronze": None,
}

# Coarse style groups in Glyph Atlas that do not contradict a fine prediction of the same family.
COARSE_COMPATIBLE: dict[str, frozenset[str]] = {
    "formal": frozenset({"regular", "clerical", "seal"}),
    "printed": frozenset({"ming", "gothic"}),
}

D1_MONTHLY_INCLUDED_WRITES = 50_000_000
RUNS = OUT / "style-queue"
EVIDENCE_OUT = OUT / "style-runs"


def map_style(label: str | None) -> str | None:
    """Map a `glyph-style` label to its Glyph Atlas vocabulary key, or None if unmapped."""
    if not label or not isinstance(label, str):
        return None
    return TAXONOMY_TO_ATLAS.get(label.strip().lower())


def crop_page_slot(crop_id: int) -> tuple[int, int]:
    return crop_id >> PAGE_SHIFT, crop_id & SLOT_MASK


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def score_prediction(
    probabilities: dict[str, float],
    predicted: str | None,
    current_style: str | None,
) -> tuple[float, float, float, str, bool]:
    """Return `(uncertainty, top1, margin, reason, disagrees)`.

    Matches `glyph_style.active.select_active_queue`:
      uncertainty = 1 - 0.65 * margin - 0.35 * top1
    """
    probs = sorted(
        (float(v) for v in probabilities.values() if isinstance(v, (int, float)) and math.isfinite(v)),
        reverse=True,
    )
    top1 = probs[0] if probs else 0.0
    top2 = probs[1] if len(probs) > 1 else 0.0
    margin = max(0.0, top1 - top2)
    uncertainty = max(0.0, min(1.0, 1.0 - 0.65 * margin - 0.35 * top1))

    disagrees = False
    if predicted and current_style and current_style not in ("unassessed", "mixed"):
        compat = COARSE_COMPATIBLE.get(current_style)
        if compat is not None:
            disagrees = predicted not in compat
        else:
            disagrees = predicted != current_style

    if disagrees:
        reason = "disagree"
    elif not current_style or current_style in ("unassessed", "mixed"):
        reason = "unassessed"
    else:
        reason = "uncertain"
    return uncertainty, top1, margin, reason, disagrees


def read_predictions(paths: list[Path]) -> list[dict]:
    """Read one or more `glyph-style` predictions JSONL files, deduplicating by last-seen `id`."""
    by_id: dict[str, dict] = {}
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for lineno, raw in enumerate(fh, 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    sys.exit(f"{path}:{lineno}: invalid JSON: {exc}")
                crop_key = row.get("id")
                if not isinstance(crop_key, str) or not crop_key:
                    sys.exit(f"{path}:{lineno}: prediction missing string `id`")
                probs = row.get("probabilities") or {}
                if not isinstance(probs, dict):
                    sys.exit(f"{path}:{lineno}: `probabilities` must be an object")
                by_id[crop_key] = row
    return list(by_id.values())


def resolve_and_select(
    predictions: list[dict],
    ids: dict[str, int],
    crops: dict[int, tuple[int, int, int | None, int]],
    style_keys: dict[int, str],
    *,
    max_queue: int = 20_000,
    max_per_book: int = 100,
    max_confidence: float | None = 0.85,
) -> tuple[dict[int, dict[int, dict]], list[dict], dict[str, int]]:
    """Resolve predictions against `mirror` + `atlas`, partition into R2 page objects and a
    capped sparse D1 active-learning queue.

    `crops` maps `crop_id -> (book, cut, style_code, revision)`.
    Returns `(r2_pages, queue_rows, stats)`.
    """
    stats: dict[str, int] = defaultdict(int)
    stats["predictions_read"] = len(predictions)
    r2_pages: dict[int, dict[int, dict]] = defaultdict(dict)
    candidates: list[dict] = []

    for pred in predictions:
        text_id = pred["id"]
        crop_id = ids.get(text_id)
        if crop_id is None:
            stats["missing_from_mirror"] += 1
            continue
        crop_info = crops.get(crop_id)
        if crop_info is None:
            stats["missing_from_crops"] += 1
            continue
        book, cut, style_code, revision = crop_info
        current_key = style_keys.get(style_code) if style_code is not None else None
        raw_style = pred.get("style")
        raw_alt = pred.get("style_alt")
        mapped_style = map_style(raw_style)
        mapped_alt = map_style(raw_alt)
        probs = pred.get("probabilities") or {}
        model_name = pred.get("model") or ""

        uncertainty, top1, margin, reason, disagrees = score_prediction(probs, mapped_style, current_key)
        page, slot = crop_page_slot(crop_id)
        r2_pages[page][slot] = {
            "cut": cut,
            "model": model_name,
            "style": raw_style,
            "atlas_style": mapped_style,
            "style_alt": raw_alt,
            "atlas_alt": mapped_alt,
            "probabilities": {k: round(float(v), 5) for k, v in probs.items()},
            "confidence": round(top1, 5),
            "margin": round(margin, 5),
        }
        stats["resolved_to_r2"] += 1

        if mapped_style is None:
            stats["unmapped_style_r2_only"] += 1
            continue
        if max_confidence is not None and not disagrees and current_key not in (None, "unassessed", "mixed") and top1 > max_confidence:
            stats["dropped_high_confidence_agree"] += 1
            continue

        # Priority: disagreements first (tier 0), then unassessed (tier 1), then uncertain (tier 2),
        # highest uncertainty first, deterministic tie-break on crop_id.
        tier = 0 if reason == "disagree" else (1 if reason == "unassessed" else 2)
        candidates.append({
            "crop": crop_id,
            "book": book,
            "cut": cut,
            "revision": revision,
            "input_style": style_code,
            "reason": reason,
            "predicted": mapped_style,
            "predicted_alt": mapped_alt,
            "confidence": round(top1, 5),
            "margin": round(margin, 5),
            "uncertainty": uncertainty,
            "sort_key": (tier, -uncertainty, crop_id),
        })

    candidates.sort(key=lambda item: item["sort_key"])
    per_book: dict[int, int] = defaultdict(int)
    selected: list[dict] = []
    for item in candidates:
        if len(selected) >= max_queue:
            stats["capped_by_max_queue"] += 1
            continue
        if max_per_book > 0 and per_book[item["book"]] >= max_per_book:
            stats["capped_by_per_book"] += 1
            continue
        per_book[item["book"]] += 1
        selected.append({
            "crop": item["crop"],
            "cut": item["cut"],
            "revision": item["revision"],
            "input_style": item["input_style"],
            "rank": len(selected) + 1,
            "reason": item["reason"],
            "predicted": item["predicted"],
            "predicted_alt": item["predicted_alt"],
            "confidence": item["confidence"],
            "margin": item["margin"],
        })

    stats["queued_for_d1"] = len(selected)
    stats["r2_pages"] = len(r2_pages)
    return dict(r2_pages), selected, dict(stats)


def write_r2_evidence(
    out_dir: Path,
    build: str,
    run_id: str,
    r2_pages: dict[int, dict[int, dict]],
    *,
    models: list[str],
    stats: dict[str, int],
) -> tuple[Path, int]:
    """Write gzipped per-page R2 objects and a run manifest locally; returns `(manifest_path, total_bytes)`."""
    run_dir = out_dir / build / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    for page, slots in sorted(r2_pages.items()):
        payload = gzip.compress(
            compact({str(s): slots[s] for s in sorted(slots)}).encode("utf-8"),
            mtime=0,
        )
        path = run_dir / f"{page}.json.gz"
        part = path.with_suffix(".part")
        part.write_bytes(payload)
        os.replace(part, path)
        total_bytes += len(payload)

    manifest = {
        "run": run_id,
        "build": build,
        "prefix": f"v3/styles/{build}/{run_id}/",
        "models": sorted(set(models)),
        "pages": len(r2_pages),
        "crops": sum(len(slots) for slots in r2_pages.values()),
        "stats": stats,
    }
    manifest_path = run_dir / "manifest.json"
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    total_bytes += len(manifest_bytes)
    return manifest_path, total_bytes


def compute_run_digest(
    build: str,
    models: list[str],
    queue_rows: list[dict],
    r2_pages: dict[int, dict[int, dict]],
    *,
    max_queue: int,
    max_per_book: int,
    max_confidence: float | None,
) -> str:
    """Hash the complete canonical snapshot (config, models, R2 evidence, and full queue rows)
    so distinct cuts/revisions/probabilities never collide on the same run ID."""
    h = hashlib.sha256()
    h.update(compact({
        "build": build,
        "models": sorted(set(models)),
        "max_queue": max_queue,
        "max_per_book": max_per_book,
        "max_confidence": max_confidence,
        "queue": [
            (
                r["rank"], r["crop"], r["cut"], r["revision"], r["input_style"],
                r["reason"], r["predicted"], r["predicted_alt"], r["confidence"], r["margin"],
            )
            for r in queue_rows
        ],
    }).encode("utf-8"))
    for page in sorted(r2_pages):
        h.update(f"\n{page}:".encode("utf-8"))
        h.update(compact({str(s): r2_pages[page][s] for s in sorted(r2_pages[page])}).encode("utf-8"))
    return h.hexdigest()[:12]


def measure_local_queue_bytes(queue_rows: list[dict]) -> int:
    """Measure exact SQLite allocated bytes for `style_queue` (single WITHOUT ROWID B-tree)."""
    mem = sqlite3.connect(":memory:")
    mem.execute(
        """CREATE TABLE style_queue(
          run TEXT NOT NULL, rank INTEGER NOT NULL, crop INTEGER NOT NULL,
          cut INTEGER NOT NULL, revision INTEGER NOT NULL, input_style INTEGER,
          reason TEXT NOT NULL, predicted TEXT, predicted_alt TEXT,
          confidence REAL, margin REAL,
          PRIMARY KEY(run, rank, crop)
        ) WITHOUT ROWID"""
    )
    mem.executemany(
        "INSERT INTO style_queue VALUES('style-measure',?,?,?,?,?,?,?,?,?,?)",
        [
            (
                r["rank"], r["crop"], r["cut"], r["revision"], r["input_style"],
                r["reason"], r["predicted"], r["predicted_alt"], r["confidence"], r["margin"],
            )
            for r in queue_rows
        ],
    )
    page_count = mem.execute("PRAGMA page_count").fetchone()[0]
    page_size = mem.execute("PRAGMA page_size").fetchone()[0]
    mem.close()
    return int(page_count * page_size)


def build_sql_groups(
    run_id: str,
    build: str,
    manifest_key: str,
    created_at: int,
    queue_rows: list[dict],
    *,
    prune_old: bool = True,
) -> tuple[list[list[str]], int]:
    """Build SQL statement groups for staging, populating, activating, and optionally pruning old runs.

    With `PRIMARY KEY(run, rank, crop) WITHOUT ROWID` and zero secondary indexes, each `style_queue`
    insert or delete is 1 B-tree write. Validates crop uniqueness offline before emitting SQL.
    Returns `(groups, new_candidate_writes)`.
    """
    seen_crops: set[int] = set()
    for r in queue_rows:
        if r["crop"] in seen_crops:
            raise ValueError(f"duplicate crop {r['crop']} in style_queue batch")
        seen_crops.add(r["crop"])

    groups: list[list[str]] = []
    # 1. Stage run header
    groups.append([
        (
            "INSERT OR REPLACE INTO style_runs(id, build, manifest, status, created_at) "
            f"VALUES ({lit(run_id)}, {lit(build)}, {lit(manifest_key)}, 'staging', {lit(created_at)});"
        ),
        f"DELETE FROM style_queue WHERE run = {lit(run_id)};",
    ])
    # 2. Insert sparse queue rows in bounded groups (respecting 90 KB statement limit via load_history.built)
    row_stmts = [
        (
            "INSERT INTO style_queue(run, rank, crop, cut, revision, input_style, reason, predicted, predicted_alt, confidence, margin) "
            f"VALUES ({lit(run_id)}, {lit(r['rank'])}, {lit(r['crop'])}, {lit(r['cut'])}, {lit(r['revision'])}, "
            f"{lit(r['input_style'])}, {lit(r['reason'])}, {lit(r['predicted'])}, "
            f"{lit(r['predicted_alt'])}, {lit(r['confidence'])}, {lit(r['margin'])});"
        )
        for r in queue_rows
    ]
    for i in range(0, len(row_stmts), GROUP):
        groups.append(row_stmts[i : i + GROUP])

    # 3. Activate atomically + prune previous runs to keep D1 storage flat
    finalize = [
        f"UPDATE style_runs SET status = 'ready' WHERE id = {lit(run_id)};",
        (
            "INSERT INTO site(key, value) VALUES ('style_queue_run', "
            f"{lit(run_id)}) ON CONFLICT(key) DO UPDATE SET value = excluded.value;"
        ),
    ]
    if prune_old:
        finalize.append(f"DELETE FROM style_queue WHERE run <> {lit(run_id)};")
        finalize.append(f"DELETE FROM style_runs WHERE id <> {lit(run_id)};")
    groups.append(finalize)

    return groups, len(queue_rows)


def format_report(
    run_id: str,
    build: str,
    stats: dict[str, int],
    r2_bytes: int,
    d1_queue_bytes: int,
    new_rows: int,
    old_queue_rows: int,
    old_run_rows: int,
    parts_count: int | None,
) -> str:
    # Single WITHOUT ROWID B-tree on style_queue: N new + M deleted + 2*R deleted run headers
    # + 4 run/site metadata writes + 2*P import stamps (estimated under D1's index-aware accounting).
    p = parts_count if isinstance(parts_count, int) else 1
    total_writes = new_rows + old_queue_rows + 2 * old_run_rows + 4 + 2 * p
    pct_monthly = (total_writes / D1_MONTHLY_INCLUDED_WRITES) * 100
    lines = [
        f"style-queue run: {run_id} (build {build})",
        f"predictions read: {stats.get('predictions_read', 0):,}",
        f"resolved to R2 evidence: {stats.get('resolved_to_r2', 0):,} crops across {stats.get('r2_pages', 0):,} page objects ({r2_bytes / 1024:.1f} KiB gzipped)",
        f"queued for D1 style_queue: {stats.get('queued_for_d1', 0):,} sparse candidates (measured local SQLite table: {d1_queue_bytes / 1024:.1f} KiB, 1 B-tree, 0 secondary indexes)",
        f"dropped high-confidence agreeing: {stats.get('dropped_high_confidence_agree', 0):,}",
        f"capped by --max-per-book: {stats.get('capped_by_per_book', 0):,}",
        f"capped by --max-queue: {stats.get('capped_by_max_queue', 0):,}",
        f"missing from mirror/crops: {stats.get('missing_from_mirror', 0) + stats.get('missing_from_crops', 0):,}",
        f"estimated D1 row writes: ~{total_writes:,} (N={new_rows:,} + M={old_queue_rows:,} + 2*R={2 * old_run_rows:,} + 4 + 2*P={2 * p}; {pct_monthly:.4f}% of 50M monthly included writes)",
        f"SQL parts: {parts_count if parts_count is not None else 'existing'}",
    ]
    return "\n".join(lines) + "\n"


def has_table(db: sqlite3.Connection, table: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--predictions", type=Path, nargs="+", required=True, help="glyph-style predictions JSONL file(s)")
    parser.add_argument("--max-queue", type=int, default=20_000, help="maximum sparse candidates written to D1 (default: 20000)")
    parser.add_argument("--max-per-book", type=int, default=100, help="maximum candidates per book in D1 queue (default: 100)")
    parser.add_argument("--max-confidence", type=float, default=0.85, help="drop agreeing crops above this confidence (default: 0.85)")
    parser.add_argument("--run-id", type=str, default=None, help="explicit run id (default: content-hashed style-<digest>)")
    parser.add_argument("--no-prune", action="store_true", help="keep previous runs in D1 style_queue instead of pruning them")
    parser.add_argument("--r2-uploaded", action="store_true", help="confirm R2 evidence objects and manifest are uploaded before --send activates D1")
    parser.add_argument("--send", action="store_true", help="apply SQL parts to glyph-atlas-v3 (requires --r2-uploaded)")
    args = parser.parse_args()

    if args.max_queue < 0:
        parser.error("--max-queue must be non-negative")
    if args.send and not args.r2_uploaded:
        parser.error("--send requires --r2-uploaded after uploading the R2 evidence directory and manifest")

    lock = open(OUT / "mirror.lock", "w")  # noqa: SIM115
    fcntl.flock(lock, fcntl.LOCK_EX)

    mirror = sqlite3.connect(f"file:{OUT / 'mirror.sqlite'}?mode=ro", uri=True)
    if has_table(mirror, "pending") and mirror.execute("SELECT 1 FROM pending").fetchone():
        sys.exit("a publish is unfinished; finish it with publish.py first")
    build = mirror.execute("SELECT value FROM meta WHERE key='build'").fetchone()[0]

    atlas = sqlite3.connect(OUT / "atlas.sqlite")
    if args.send and not has_table(atlas, "style_queue"):
        sys.exit("the local copy has no style_queue table; apply migrations-atlas/0053_style_queue.sql to it and D1 first")
    if args.send and not applied("glyph-atlas-v3", f"build:{build}"):
        sys.exit(f"glyph-atlas-v3 was not loaded from build {build}; the local copy does not describe it")

    predictions = read_predictions(args.predictions)
    ids = dict(mirror.execute("SELECT text, id FROM ids"))
    style_keys = dict(atlas.execute("SELECT code, key FROM codes WHERE field='style'"))
    # Only load crop metadata for IDs referenced in this prediction batch to keep memory small.
    resolved_ids = sorted({ids[p["id"]] for p in predictions if p["id"] in ids})
    crops: dict[int, tuple[int, int, int | None, int]] = {}
    for i in range(0, len(resolved_ids), 900):
        chunk = resolved_ids[i : i + 900]
        placeholders = ",".join("?" for _ in chunk)
        for cid, book, cut, style, rev in atlas.execute(
            f"SELECT id, book, cut, style, revision FROM crops WHERE id IN ({placeholders})", chunk
        ):
            crops[cid] = (book, cut, style, rev)

    r2_pages, queue_rows, stats = resolve_and_select(
        predictions,
        ids,
        crops,
        style_keys,
        max_queue=args.max_queue,
        max_per_book=args.max_per_book,
        max_confidence=args.max_confidence,
    )

    models = [str(p.get("model") or "") for p in predictions if p.get("model")]
    digest = compute_run_digest(
        build,
        models,
        queue_rows,
        r2_pages,
        max_queue=args.max_queue,
        max_per_book=args.max_per_book,
        max_confidence=args.max_confidence,
    )
    run_id = args.run_id or f"style-{digest}"
    manifest_key = f"v3/styles/{build}/{run_id}/manifest.json"

    # Refuse conflicting reuse of an explicit run_id against a different snapshot.
    existing_manifest = EVIDENCE_OUT / build / run_id / "manifest.json"
    if existing_manifest.exists():
        prev = json.loads(existing_manifest.read_text(encoding="utf-8"))
        if prev.get("digest") and prev["digest"] != digest:
            sys.exit(f"run {run_id} already exists with different snapshot digest {prev['digest']} != {digest}; choose a new --run-id")

    manifest_path, r2_bytes = write_r2_evidence(EVIDENCE_OUT, build, run_id, r2_pages, models=models, stats=stats)
    manifest_obj = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_obj["digest"] = digest
    manifest_path.write_text(json.dumps(manifest_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    old_rows = (
        atlas.execute("SELECT count(*) FROM style_queue WHERE run <> ?", (run_id,)).fetchone()[0]
        if has_table(atlas, "style_queue") and not args.no_prune
        else 0
    )
    old_runs = (
        atlas.execute("SELECT count(*) FROM style_runs WHERE id <> ?", (run_id,)).fetchone()[0]
        if has_table(atlas, "style_runs") and not args.no_prune
        else 0
    )
    groups, new_rows = build_sql_groups(
        run_id,
        build,
        manifest_key,
        int(time.time() * 1000),
        queue_rows,
        prune_old=not args.no_prune,
    )
    run_dir = RUNS / run_id
    parts_count = built(run_dir, "rows", groups)
    d1_queue_bytes = measure_local_queue_bytes(queue_rows)
    report = format_report(run_id, build, stats, r2_bytes, d1_queue_bytes, new_rows, old_rows, old_runs, parts_count)
    (OUT / "style-queue-report.txt").write_text(report, encoding="utf-8")
    print(report, end="", flush=True)

    if not args.send:
        print(f"dry run: R2 evidence -> {EVIDENCE_OUT / build / run_id}, SQL parts -> {run_dir}; nothing sent to D1", flush=True)
        return
    deliver(run_dir, atlas)
    print(f"style queue {run_id} loaded into D1", flush=True)


if __name__ == "__main__":
    main()
