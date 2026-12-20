"""Publish `glyph-style` predictions purely to immutable R2 objects with a single D1 `site` pointer:
- Full per-crop prediction distributions: `v3/styles/<build>/<run>/<page>.json.gz`
- Ranked active-learning queue chunks: `v3/styles/<build>/<run>/queue-XXXX.json.gz`
- Manifest: `v3/styles/<build>/<run>/manifest.json`
- D1 activation: 1 `site` row update (`key = 'style_queue_run'`) — zero new D1 tables, zero D1
  migrations, zero D1 queue storage, ~1–3 D1 row writes per run regardless of queue size.

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/style_queue.py \
        --predictions ../glyph-style/predictions.jsonl \
        [--max-queue 20000] [--max-per-book 100] [--max-confidence 0.85] \
        [--chunk-size 256] [--run-id <id>] [--r2-uploaded --send]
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
from collections import defaultdict
from pathlib import Path

from build import OUT
from load_history import built, deliver
from publish import applied, lit

PAGE_SHIFT = 24
SLOT_MASK = (1 << PAGE_SHIFT) - 1
DEFAULT_CHUNK_SIZE = 256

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

# Calligraphic regular/running/cursive splits are ill-posed on isolated kana/odoriji crops
# (hiragana/hentaigana are cursive derivations of man'yōgana); typographic print styles
# (`ming`, `gothic`, `printed`) remain visually distinguishable and stay eligible.
KANA_CATEGORIES: frozenset[str] = frozenset({"kana", "odoriji"})
PRINT_STYLES: frozenset[str] = frozenset({"ming", "gothic", "printed"})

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
    crops: dict[int, tuple],
    style_keys: dict[int, str],
    *,
    category_keys: dict[int, str] | None = None,
    max_queue: int = 20_000,
    max_per_book: int = 100,
    max_confidence: float | None = 0.85,
) -> tuple[dict[int, dict[int, dict]], list[dict], dict[str, int]]:
    """Resolve predictions against `mirror` + `atlas`, returning `(r2_pages, queue_rows, stats)`.

    `crops` maps `crop_id -> (book, cut, style_code, revision)` or
    `(book, cut, style_code, revision, category_code)`.
    """
    stats: dict[str, int] = defaultdict(int)
    stats["predictions_read"] = len(predictions)
    r2_pages: dict[int, dict[int, dict]] = defaultdict(dict)
    candidates: list[dict] = []
    cat_map = category_keys or {}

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
        book, cut, style_code, revision = crop_info[:4]
        category_code = crop_info[4] if len(crop_info) > 4 else None
        category_key = cat_map.get(category_code) if category_code is not None else None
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
        if category_key in KANA_CATEGORIES and mapped_style not in PRINT_STYLES and current_key not in PRINT_STYLES:
            stats["skipped_kana_calligraphic"] += 1
            continue
        if max_confidence is not None and not disagrees and current_key not in (None, "unassessed", "mixed") and top1 > max_confidence:
            stats["dropped_high_confidence_agree"] += 1
            continue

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
        if max_queue > 0 and len(selected) >= max_queue:
            stats["capped_by_max_queue"] += 1
            continue
        if max_per_book > 0 and per_book[item["book"]] >= max_per_book:
            stats["capped_by_per_book"] += 1
            continue
        per_book[item["book"]] += 1
        selected.append({
            "rank": len(selected) + 1,
            "crop": item["crop"],
            "cut": item["cut"],
            "revision": item["revision"],
            "input_style": item["input_style"],
            "reason": item["reason"],
            "predicted": item["predicted"],
            "predicted_alt": item["predicted_alt"],
            "confidence": item["confidence"],
            "margin": item["margin"],
        })

    stats["queued"] = len(selected)
    stats["r2_pages"] = len(r2_pages)
    return dict(r2_pages), selected, dict(stats)


def compute_run_digest(
    build: str,
    models: list[str],
    queue_rows: list[dict],
    r2_pages: dict[int, dict[int, dict]],
    *,
    max_queue: int,
    max_per_book: int,
    max_confidence: float | None,
    chunk_size: int,
) -> str:
    """Hash the complete canonical snapshot (config, models, R2 evidence, and full queue rows)."""
    h = hashlib.sha256()
    h.update(compact({
        "build": build,
        "models": sorted(set(models)),
        "max_queue": max_queue,
        "max_per_book": max_per_book,
        "max_confidence": max_confidence,
        "chunk_size": chunk_size,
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


def write_r2_run(
    out_dir: Path,
    build: str,
    run_id: str,
    digest: str,
    r2_pages: dict[int, dict[int, dict]],
    queue_rows: list[dict],
    *,
    models: list[str],
    stats: dict[str, int],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> tuple[dict, int, int]:
    """Write immutable per-page evidence objects, rank-ordered queue chunks, and manifest locally.

    Returns `(pointer_dict, evidence_bytes, queue_chunk_bytes)`.
    """
    seen_crops: set[int] = set()
    for r in queue_rows:
        if r["crop"] in seen_crops:
            raise ValueError(f"duplicate crop {r['crop']} in style queue")
        seen_crops.add(r["crop"])

    run_dir = out_dir / build / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    evidence_bytes = 0
    for page, slots in sorted(r2_pages.items()):
        payload = gzip.compress(
            compact({str(s): slots[s] for s in sorted(slots)}).encode("utf-8"),
            mtime=0,
        )
        path = run_dir / f"{page}.json.gz"
        part = path.with_suffix(".part")
        part.write_bytes(payload)
        os.replace(part, path)
        evidence_bytes += len(payload)

    queue_bytes = 0
    chunk_count = math.ceil(len(queue_rows) / chunk_size) if queue_rows else 0
    for idx in range(chunk_count):
        slice_rows = queue_rows[idx * chunk_size : (idx + 1) * chunk_size]
        tuples = [
            [
                r["rank"], r["crop"], r["cut"], r["revision"], r["input_style"],
                r["reason"], r["predicted"], r["predicted_alt"], r["confidence"], r["margin"],
            ]
            for r in slice_rows
        ]
        payload = gzip.compress(compact(tuples).encode("utf-8"), mtime=0)
        path = run_dir / f"queue-{idx:04d}.json.gz"
        part = path.with_suffix(".part")
        part.write_bytes(payload)
        os.replace(part, path)
        queue_bytes += len(payload)

    prefix = f"v3/styles/{build}/{run_id}/"
    pointer = {
        "run": run_id,
        "build": build,
        "manifest": f"{prefix}manifest.json",
        "prefix": prefix,
        "chunk_size": chunk_size,
        "chunks": chunk_count,
        "queued": len(queue_rows),
    }
    manifest = {
        **pointer,
        "digest": digest,
        "models": sorted(set(models)),
        "pages": len(r2_pages),
        "crops": sum(len(slots) for slots in r2_pages.values()),
        "stats": stats,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (run_dir / "manifest.json").write_bytes(manifest_bytes)
    return pointer, evidence_bytes + len(manifest_bytes), queue_bytes


def build_activation_sql(pointer: dict) -> list[list[str]]:
    """Single-statement D1 pointer activation (`site.key = 'style_queue_run'`)."""
    return [[
        (
            "INSERT INTO site(key, value) VALUES ('style_queue_run', "
            f"{lit(compact(pointer))}) ON CONFLICT(key) DO UPDATE SET value = excluded.value;"
        )
    ]]


def format_report(
    pointer: dict,
    stats: dict[str, int],
    evidence_bytes: int,
    queue_bytes: int,
) -> str:
    lines = [
        f"style-queue run: {pointer['run']} (build {pointer['build']})",
        f"predictions read: {stats.get('predictions_read', 0):,}",
        f"R2 per-page evidence: {stats.get('resolved_to_r2', 0):,} crops across {stats.get('r2_pages', 0):,} pages ({evidence_bytes / 1024:.1f} KiB gzipped)",
        f"R2 ranked queue chunks: {pointer['queued']:,} candidates across {pointer['chunks']} chunk(s) of {pointer['chunk_size']} ({queue_bytes / 1024:.1f} KiB gzipped)",
        f"skipped kana calligraphic (kept in R2): {stats.get('skipped_kana_calligraphic', 0):,}",
        f"dropped high-confidence agreeing: {stats.get('dropped_high_confidence_agree', 0):,}",
        f"capped by --max-per-book: {stats.get('capped_by_per_book', 0):,}",
        f"capped by --max-queue: {stats.get('capped_by_max_queue', 0):,}",
        f"missing from mirror/crops: {stats.get('missing_from_mirror', 0) + stats.get('missing_from_crops', 0):,}",
        "D1 writes on activation: ~3 (1 site pointer update + 2 import stamp entries; 0 queue table rows, 0 bytes D1 queue storage)",
    ]
    return "\n".join(lines) + "\n"


def has_table(db: sqlite3.Connection, table: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--predictions", type=Path, nargs="+", required=True, help="glyph-style predictions JSONL file(s)")
    parser.add_argument("--max-queue", type=int, default=20_000, help="maximum ranked candidates in R2 queue (0 = unlimited; default: 20000)")
    parser.add_argument("--max-per-book", type=int, default=100, help="maximum candidates per book (default: 100)")
    parser.add_argument("--max-confidence", type=float, default=0.85, help="drop agreeing crops above this confidence (default: 0.85)")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="candidates per immutable R2 queue chunk (default: 256)")
    parser.add_argument("--run-id", type=str, default=None, help="explicit run id (default: content-hashed style-<digest>)")
    parser.add_argument("--r2-uploaded", action="store_true", help="confirm R2 objects and manifest are uploaded before --send flips the D1 site pointer")
    parser.add_argument("--send", action="store_true", help="activate site.style_queue_run in glyph-atlas-v3 (requires --r2-uploaded)")
    args = parser.parse_args()

    if args.max_queue < 0 or args.chunk_size < 1:
        parser.error("--max-queue must be >= 0 and --chunk-size must be >= 1")
    if args.send and not args.r2_uploaded:
        parser.error("--send requires --r2-uploaded after uploading the R2 run directory and manifest")

    lock = open(OUT / "mirror.lock", "w")  # noqa: SIM115
    fcntl.flock(lock, fcntl.LOCK_EX)

    mirror = sqlite3.connect(f"file:{OUT / 'mirror.sqlite'}?mode=ro", uri=True)
    if has_table(mirror, "pending") and mirror.execute("SELECT 1 FROM pending").fetchone():
        sys.exit("a publish is unfinished; finish it with publish.py first")
    build = mirror.execute("SELECT value FROM meta WHERE key='build'").fetchone()[0]

    atlas = sqlite3.connect(OUT / "atlas.sqlite")
    if args.send and not applied("glyph-atlas-v3", f"build:{build}"):
        sys.exit(f"glyph-atlas-v3 was not loaded from build {build}; the local copy does not describe it")

    predictions = read_predictions(args.predictions)
    ids = dict(mirror.execute("SELECT text, id FROM ids"))
    style_keys = dict(atlas.execute("SELECT code, key FROM codes WHERE field='style'"))
    category_keys = dict(atlas.execute("SELECT code, key FROM codes WHERE field='category'"))
    resolved_ids = sorted({ids[p["id"]] for p in predictions if p["id"] in ids})
    crops: dict[int, tuple[int, int, int | None, int, int | None]] = {}
    for i in range(0, len(resolved_ids), 900):
        chunk = resolved_ids[i : i + 900]
        placeholders = ",".join("?" for _ in chunk)
        for cid, book, cut, style, rev, cat in atlas.execute(
            f"SELECT id, book, cut, style, revision, category FROM crops WHERE id IN ({placeholders})", chunk
        ):
            crops[cid] = (book, cut, style, rev, cat)

    r2_pages, queue_rows, stats = resolve_and_select(
        predictions,
        ids,
        crops,
        style_keys,
        category_keys=category_keys,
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
        chunk_size=args.chunk_size,
    )
    run_id = args.run_id or f"style-{digest}"

    existing_manifest = EVIDENCE_OUT / build / run_id / "manifest.json"
    if existing_manifest.exists():
        prev = json.loads(existing_manifest.read_text(encoding="utf-8"))
        if prev.get("digest") and prev["digest"] != digest:
            sys.exit(f"run {run_id} already exists with different snapshot digest {prev['digest']} != {digest}; choose a new --run-id")

    pointer, evidence_bytes, queue_bytes = write_r2_run(
        EVIDENCE_OUT,
        build,
        run_id,
        digest,
        r2_pages,
        queue_rows,
        models=models,
        stats=stats,
        chunk_size=args.chunk_size,
    )

    groups = build_activation_sql(pointer)
    run_dir = RUNS / run_id
    built(run_dir, "rows", groups)
    report = format_report(pointer, stats, evidence_bytes, queue_bytes)
    (OUT / "style-queue-report.txt").write_text(report, encoding="utf-8")
    print(report, end="", flush=True)

    if not args.send:
        print(f"dry run: R2 run -> {EVIDENCE_OUT / build / run_id}, activation SQL -> {run_dir}; nothing sent to D1", flush=True)
        return
    deliver(run_dir, atlas)
    print(f"style queue {run_id} activated in D1 site.style_queue_run", flush=True)


if __name__ == "__main__":
    main()
