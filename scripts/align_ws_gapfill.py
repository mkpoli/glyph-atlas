"""Align and label unlabelled `ws:zh:scan:*` gapfill crops using Wikisource proofread transcriptions.

For every `ws:zh:scan:*` page in `atlas.sqlite`:
1. Loads the proofread column transcriptions from `work/wikisource-zh-scans/lines.parquet`.
2. Scores unlabelled pending crops with the ONNX classifier (`CUDAExecutionProvider` when available)
   and aligns each column against its Wikisource text using already-labelled crops as anchors.
3. Restores missing live crop IDs in `page["crops"]`, canonicalizes `page["title"]` and
   `crop["source"]` to `books.title`, and restores `page_number` to the 1-based PDF page number.
4. Writes a publishable `atlas3` catalogue SQLite (and optional relabels JSON) ready for
   `scripts/atlas3/publish.py`.

Unmatched crops stay unlabelled rather than being dropped (寧濫毋缺).
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import math
import sqlite3
import sys
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image

from glyph_atlas import refs
from glyph_atlas.classify import Classifier

ATLAS3_DIR = Path(__file__).resolve().parent / "atlas3"


@lru_cache(maxsize=16384)
def equiv_codes(ch: str) -> frozenset[str]:
    codes = {f"U+{ord(ch):04X}"}
    for v, _ in refs.variants(ch):
        if len(v) == 1:
            codes.add(f"U+{ord(v):04X}")
    return frozenset(codes)


def score_char(probs: np.ndarray, cls_index: dict[str, int], other_idx: int, ch: str) -> float:
    codes = equiv_codes(ch)
    s = 0.0
    any_in_vocab = False
    for cp in codes:
        idx = cls_index.get(cp)
        if idx is not None:
            any_in_vocab = True
            s += float(probs[idx])
    if not any_in_vocab and other_idx >= 0:
        return max(float(probs[other_idx]), 0.05)
    return s


def order_column_boxes(boxes: list[dict], col_cx: float, main_w: float) -> list[dict]:
    """Order boxes in a column top-to-bottom, splitting warigaki runs into right-then-left subcolumns."""
    if not boxes:
        return []
    by_y = sorted(boxes, key=lambda c: c["box"]["y"] + c["box"]["h"] / 2)
    ordered: list[dict] = []
    warigaki_run: list[dict] = []

    def flush_warigaki() -> None:
        if not warigaki_run:
            return
        xs = [c["box"]["x"] + c["box"]["w"] / 2 for c in warigaki_run]
        mid = col_cx if (max(xs) - min(xs)) < 0.35 * main_w else (min(xs) + max(xs)) / 2
        right = sorted(
            [c for c in warigaki_run if (c["box"]["x"] + c["box"]["w"] / 2) >= mid],
            key=lambda c: c["box"]["y"] + c["box"]["h"] / 2,
        )
        left = sorted(
            [c for c in warigaki_run if (c["box"]["x"] + c["box"]["w"] / 2) < mid],
            key=lambda c: c["box"]["y"] + c["box"]["h"] / 2,
        )
        ordered.extend(right)
        ordered.extend(left)
        warigaki_run.clear()

    w_thresh = 0.72 * main_w
    for c in by_y:
        if c["box"]["w"] < w_thresh:
            warigaki_run.append(c)
        else:
            flush_warigaki()
            ordered.append(c)
    flush_warigaki()
    return ordered


def dp_align(
    col_boxes: list[dict],
    col_probs: list[np.ndarray | None],
    text: str,
    cls_index: dict[str, int],
    other_idx: int,
    *,
    skip_box_cost: float = 6.5,
    skip_char_cost: float = 5.5,
) -> list[tuple[dict, str, float]]:
    """DP sequence alignment between ordered boxes and column text.

    Returns `(crop_dict, matched_char, score)` for unlabelled boxes that aligned with support.
    """
    m = len(col_boxes)
    n = len(text)
    if m == 0 or n == 0:
        return []

    inf = 1e9
    dp = np.full((m + 1, n + 1), inf, dtype=np.float64)
    bt = np.zeros((m + 1, n + 1), dtype=np.int8)  # 1=match, 2=skip_box, 3=skip_char
    dp[0, 0] = 0.0
    for i in range(1, m + 1):
        dp[i, 0] = i * skip_box_cost
        bt[i, 0] = 2
    for j in range(1, n + 1):
        dp[0, j] = j * skip_char_cost
        bt[0, j] = 3

    scores = np.zeros((m, n), dtype=np.float64)
    costs = np.zeros((m, n), dtype=np.float64)
    for i, (c, p) in enumerate(zip(col_boxes, col_probs)):
        lbl = c.get("label") or ""
        if lbl:
            for j, ch in enumerate(text):
                if ch == lbl:
                    scores[i, j] = 1.0
                    costs[i, j] = 0.0
                else:
                    scores[i, j] = 0.0
                    costs[i, j] = 12.0
        else:
            for j, ch in enumerate(text):
                if ch == "〓":
                    scores[i, j] = 0.05
                    costs[i, j] = 4.0
                elif p is None:
                    scores[i, j] = 0.0
                    costs[i, j] = 9.2
                else:
                    sc = score_char(p, cls_index, other_idx, ch)
                    scores[i, j] = sc
                    costs[i, j] = -math.log(max(sc, 1e-4))

    for i in range(1, m + 1):
        for j in range(1, n + 1):
            c_match = dp[i - 1, j - 1] + costs[i - 1, j - 1]
            c_sbox = dp[i - 1, j] + skip_box_cost
            c_schar = dp[i, j - 1] + skip_char_cost
            if c_match <= c_sbox and c_match <= c_schar:
                dp[i, j] = c_match
                bt[i, j] = 1
            elif c_sbox <= c_schar:
                dp[i, j] = c_sbox
                bt[i, j] = 2
            else:
                dp[i, j] = c_schar
                bt[i, j] = 3

    aligned: list[tuple[int, int]] = []
    i, j = m, n
    while i > 0 or j > 0:
        move = bt[i, j]
        if move == 1:
            aligned.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif move == 2:
            i -= 1
        else:
            j -= 1
    aligned.reverse()

    out: list[tuple[dict, str, float]] = []
    confident = [
        bool(col_boxes[bi].get("label")) or scores[bi, tj] >= 0.05
        for bi, tj in aligned
    ]
    for k, (bi, tj) in enumerate(aligned):
        c = col_boxes[bi]
        if c.get("label"):
            continue
        ch = text[tj]
        if ch == "〓":
            continue
        sc = float(scores[bi, tj])
        prev_ok = k > 0 and confident[k - 1] and aligned[k - 1][0] == bi - 1 and aligned[k - 1][1] == tj - 1
        next_ok = (
            k + 1 < len(aligned)
            and confident[k + 1]
            and aligned[k + 1][0] == bi + 1
            and aligned[k + 1][1] == tj + 1
        )
        if sc >= 0.02 or (prev_ok and next_ok and c["box"]["w"] >= 24 and c["box"]["h"] >= 24):
            out.append((c, ch, sc))
    return out


def assign_columns(crops: list[dict], line_ids: list[str], page_width: int) -> dict[str, list[dict]]:
    """Assign every crop on the page to one of the page's column line_ids (or '_other')."""
    k = len(line_ids)
    if k == 0 or not crops:
        return {"_other": list(crops)}

    anchor_xs: dict[str, list[float]] = defaultdict(list)
    all_ws = [c["box"]["w"] for c in crops if c.get("box")]
    med_w = float(np.median(all_ws)) if all_ws else 80.0
    line_id_set = set(line_ids)
    for c in crops:
        lid = c.get("line_id")
        if c.get("label") and lid in line_id_set and c.get("box"):
            anchor_xs[lid].append(c["box"]["x"] + c["box"]["w"] / 2)

    known = [(i, float(np.median(anchor_xs[lid]))) for i, lid in enumerate(line_ids) if anchor_xs[lid]]
    col_xs = [0.0] * k
    if len(known) >= 2:
        idxs = np.array([p[0] for p in known], dtype=np.float64)
        xs = np.array([p[1] for p in known], dtype=np.float64)
        slope, intercept = np.polyfit(idxs, xs, 1)
        for i, lid in enumerate(line_ids):
            if anchor_xs[lid]:
                col_xs[i] = float(np.median(anchor_xs[lid]))
            else:
                col_xs[i] = float(intercept + slope * i)
    else:
        xs = [c["box"]["x"] + c["box"]["w"] / 2 for c in crops if c.get("box")]
        lo, hi = (min(xs), max(xs)) if xs else (0.0, float(page_width))
        if k == 1:
            col_xs[0] = (lo + hi) / 2
        else:
            step = (hi - lo) / (k - 1)
            for i in range(k):
                col_xs[i] = hi - i * step

    col_step = abs(col_xs[0] - col_xs[-1]) / (k - 1) if k >= 2 else med_w * 1.5
    max_dist = max(col_step * 0.55, med_w * 0.9)

    buckets: dict[str, list[dict]] = {lid: [] for lid in line_ids}
    buckets["_other"] = []
    for c in crops:
        if not c.get("box"):
            buckets["_other"].append(c)
            continue
        lid = c.get("line_id")
        if c.get("label") and lid in buckets:
            buckets[lid].append(c)
            continue
        cx = c["box"]["x"] + c["box"]["w"] / 2
        best_i = min(range(k), key=lambda i: abs(cx - col_xs[i]))
        if abs(cx - col_xs[best_i]) <= max_dist:
            buckets[line_ids[best_i]].append(c)
        else:
            buckets["_other"].append(c)
    return buckets


def _find_cached_image(image_root: Path, sha: str) -> Path | None:
    if not sha:
        return None
    matches = glob.glob(str(image_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def canonical_page_number(page_key: str) -> int | None:
    tail = page_key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else None


def merged_page_crop_ids(page_crops: list[str] | None, live_ids: list[str]) -> list[str]:
    """Preserve live crop IDs in `live_ids`, keeping `page_crops` order first and appending any missing live IDs."""
    live_set = set(live_ids)
    out: list[str] = []
    seen: set[str] = set()
    for cid in page_crops or ():
        if cid in live_set and cid not in seen:
            out.append(cid)
            seen.add(cid)
    for cid in live_ids:
        if cid not in seen:
            out.append(cid)
            seen.add(cid)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalogue-out", type=Path, required=True, help="Output atlas3 catalogue SQLite path")
    parser.add_argument("--relabels-out", type=Path, default=None, help="Optional JSON dump of aligned relabels")
    parser.add_argument("--atlas-db", type=Path, default=Path("work/atlas-v3/out/atlas.sqlite"))
    parser.add_argument("--mirror-db", type=Path, default=Path("work/atlas-v3/out/mirror.sqlite"))
    parser.add_argument("--runs-db", type=Path, default=Path("work/atlas-v3/out/atlas-runs.sqlite"))
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--lines-parquet", type=Path, default=Path("work/wikisource-zh-scans/lines.parquet"))
    parser.add_argument("--classifier", type=Path, default=Path("models/classifier/artifacts/classifier.onnx"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--book", action="append", dest="books", default=None, help="Specific ws:zh:scan:* book key(s)")
    parser.add_argument("--limit-pages", type=int, default=0)
    args = parser.parse_args(argv)

    if str(ATLAS3_DIR) not in sys.path:
        sys.path.insert(0, str(ATLAS3_DIR))
    from build import PAGE
    from publish import SUSPECT, logical_sql
    from relabel import CATEGORIES, COLUMNS, RUNS, ngrams, script_of, styled

    t0 = time.monotonic()
    atlas = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    mirror = sqlite3.connect(f"file:{args.mirror_db}?mode=ro", uri=True)
    runs = sqlite3.connect(f"file:{args.runs_db}?mode=ro", uri=True)
    atlas.row_factory = runs.row_factory = sqlite3.Row

    graphemes = {
        r[0]: (r[0], r[1])
        for r in atlas.execute(
            "SELECT g.text, h.text FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head, g.id)"
        ).fetchall()
    }

    if args.books:
        marks = ",".join("?" * len(args.books))
        book_rows = atlas.execute(
            f"SELECT id, key, title FROM books WHERE key IN ({marks}) ORDER BY key", args.books
        ).fetchall()
    else:
        book_rows = atlas.execute(
            "SELECT id, key, title FROM books WHERE key LIKE 'ws:zh:%' ORDER BY key"
        ).fetchall()

    target_doc_keys = {r["key"] for r in book_rows}
    lines_tbl = pq.read_table(args.lines_parquet)
    lines_by_page: dict[str, list[dict]] = defaultdict(list)
    for r in lines_tbl.to_pylist():
        if r["page_id"].rsplit(":", 1)[0] in target_doc_keys:
            lines_by_page[r["page_id"]].append(r)
    for page_lines_list in lines_by_page.values():
        page_lines_list.sort(key=lambda r: int(r["id"].rsplit(":c", 1)[1]))

    clf = Classifier(args.classifier)
    cls_index = {c: i for i, c in enumerate(clf.classes)}
    other_idx = cls_index.get("other", -1)
    print(f"Classifier providers: {clf.providers()}", flush=True)

    relabels: list[dict] = []
    unit_rows: list[tuple] = []
    page_rows: list[tuple[str, str, str]] = []
    moved: dict[int, tuple[str, str]] = {}
    stats: dict[str, int] = defaultdict(int)
    missing_graphemes: dict[str, int] = defaultdict(int)

    pages_seen = 0
    for b in book_rows:
        bid, doc_key, canonical_title = b["id"], b["key"], b["title"]
        pages = atlas.execute("SELECT id, key, rev FROM pages WHERE book=? ORDER BY id", (bid,)).fetchall()
        for p in pages:
            if args.limit_pages and pages_seen >= args.limit_pages:
                break
            pid, pkey, prev = p["id"], p["key"], p["rev"]
            bundle_path = args.pages_dir / f"{pid}-{prev}.json.gz"
            if not bundle_path.exists():
                continue
            pages_seen += 1
            bundle = json.loads(gzip.decompress(bundle_path.read_bytes()))
            by_slot = {e["slot"]: e for e in bundle["crops"]}

            crops_db = atlas.execute(
                f"""SELECT c.*, {logical_sql(atlas)} AS logical, p.rev AS page_rev,
                    g.text AS character, h.text AS family_text, b.key AS document, p.key AS page_key,
                    (SELECT key FROM productions WHERE id=c.production) AS production_key,
                    (SELECT key FROM codes WHERE field='visual_group' AND code=c.visual_group) AS visual_key,
                    (SELECT key FROM codes WHERE field='category' AND code=c.category) AS category_key,
                    (SELECT key FROM codes WHERE field='state' AND code=c.state) AS state_key,
                    (SELECT key FROM codes WHERE field='style' AND code=c.style) AS style_key
                FROM crops c
                LEFT JOIN graphemes g ON g.id=c.char
                LEFT JOIN graphemes h ON h.id=c.family
                JOIN books b ON b.id=c.book
                JOIN pages p ON p.id=c.id/{PAGE}
                WHERE c.id >= ? AND c.id < ? AND c.kind = 0
                ORDER BY c.id""",
                (pid * PAGE, (pid + 1) * PAGE),
            ).fetchall()

            live_entries: list[dict] = []
            crop_by_text: dict[str, sqlite3.Row] = {}
            for crop in crops_db:
                entry = by_slot.get(crop["id"] % PAGE)
                if not entry or entry.get("retired") or entry.get("withdrawn"):
                    continue
                # Reflect live label from D1/atlas.sqlite in case a reviewer labelled it.
                merged_entry = {**entry, "label": crop["character"] or ""}
                live_entries.append(merged_entry)
                crop_by_text[entry["id"]] = crop

            if not live_entries:
                continue

            # Align unlabelled pending crops against Wikisource column lines.
            unlabelled_pending = [
                e
                for e in live_entries
                if not e.get("label")
                and (crop_by_text[e["id"]]["state_key"] or "pending") == "pending"
                and not styled(atlas, crop_by_text[e["id"]]["id"])
                and e.get("box")
            ]
            aligned_map: dict[str, str] = {}
            page_lines = lines_by_page.get(pkey, [])
            if unlabelled_pending and page_lines:
                sha = next((e.get("image_sha256") for e in live_entries if e.get("image_sha256")), "")
                img_path = _find_cached_image(args.image_root, sha)
                if img_path is not None:
                    with Image.open(img_path) as img:
                        u_imgs = [
                            img.crop((
                                e["box"]["x"],
                                e["box"]["y"],
                                e["box"]["x"] + e["box"]["w"],
                                e["box"]["y"] + e["box"]["h"],
                            ))
                            for e in unlabelled_pending
                        ]
                        u_probs = clf.probabilities_many(u_imgs)
                        probs_by_id = {e["id"]: prob for e, prob in zip(unlabelled_pending, u_probs)}
                        line_ids = [r["id"] for r in page_lines]
                        line_texts = {r["id"]: r["text"] or "" for r in page_lines}
                        buckets = assign_columns(live_entries, line_ids, img.width)
                        widths = [e["box"]["w"] for e in live_entries if e.get("box")]
                        main_w = float(np.percentile(widths, 75)) if widths else 80.0
                        for lid in line_ids:
                            col_crops = buckets[lid]
                            if not col_crops:
                                continue
                            col_cx = float(np.median([c["box"]["x"] + c["box"]["w"] / 2 for c in col_crops]))
                            ordered = order_column_boxes(col_crops, col_cx, main_w)
                            col_probs = [probs_by_id.get(c["id"]) for c in ordered]
                            for c, ch, sc in dp_align(ordered, col_probs, line_texts[lid], cls_index, other_idx):
                                if ch not in graphemes or script_of(ch) not in CATEGORIES:
                                    missing_graphemes[ch] += 1
                                    stats["missing_grapheme"] += 1
                                    continue
                                aligned_map[c["id"]] = ch
                                relabels.append({
                                    "id": c["id"],
                                    "label": None,
                                    "other": ch,
                                    "score": round(sc, 4),
                                    "page": pkey,
                                })
                                stats["aligned_dp"] += 1
                stats["total_unlabelled"] += len(unlabelled_pending)
                stats["left_unlabelled"] += len(unlabelled_pending) - len(aligned_map)

            target_pnum = canonical_page_number(pkey)
            # Repair page facts: canonical title, page_number, and complete live crop IDs.
            if bundle.get("page"):
                pdata = {k: v for k, v in bundle["page"].items() if k not in ("previous", "next")}
                old_crops = pdata.get("crops") if isinstance(pdata.get("crops"), list) else []
                live_ids = [e["id"] for e in live_entries]
                # Prefer original non-gapfill crops first, then gapfill crops, while preserving order.
                orig_ids = [cid for cid in live_ids if not cid.startswith("gap:")]
                gap_ids = [cid for cid in live_ids if cid.startswith("gap:")]
                complete_crops = merged_page_crop_ids(orig_ids + old_crops, orig_ids + gap_ids)
                new_pdata = {
                    **pdata,
                    "title": canonical_title,
                    "crops": complete_crops,
                    **({"page_number": target_pnum} if target_pnum is not None else {}),
                }
                if new_pdata != pdata:
                    page_rows.append((pkey, doc_key, json.dumps(new_pdata, ensure_ascii=False, separators=(",", ":"))))
                    stats["pages_repaired"] += 1

            # Emit updated unit rows for newly aligned crops and any crop whose source/page_number needs repair.
            for crop in crops_db:
                entry = by_slot.get(crop["id"] % PAGE)
                if not entry or entry.get("retired") or entry.get("withdrawn"):
                    continue
                text_id = entry["id"]
                new_char = aligned_map.get(text_id)
                needs_meta_fix = (
                    entry.get("source") != canonical_title
                    or (target_pnum is not None and entry.get("page_number") != target_pnum)
                )
                if not new_char and not needs_meta_fix:
                    continue

                clean_entry = {k: v for k, v in entry.items() if k not in ("slot", "image_place", "context_image_place")}
                clean_entry["source"] = canonical_title
                if target_pnum is not None:
                    clean_entry["page_number"] = target_pnum
                page_field = {} if crop["page_key"] == f"book:{crop['document']}" else {"page_id": crop["page_key"]}
                data = {**clean_entry, **page_field, "suspect": bool(crop["flags"] & SUSPECT)}
                category = crop["category_key"]
                character, family = crop["character"], crop["family_text"]
                visual_key = crop["visual_key"]
                rev_out = crop["logical"]

                if new_char:
                    to = graphemes[new_char]
                    script = script_of(to[0])
                    jibo = refs.jibo_of_unit(" ".join(refs.to_code_points(to[0])))
                    data = {
                        **{k: v for k, v in data.items() if k != "jibo"},
                        "label": to[0],
                        "script": str(script),
                        "suspect": False,
                        **({"jibo": jibo} if jibo else {}),
                    }
                    category = CATEGORIES[script]
                    character, family = to
                    visual_key = None
                    rev_out = crop["logical"] + 1
                    moved[crop["id"]] = to
                    stats["units_relabelled"] += 1
                else:
                    stats["units_meta_only"] += 1

                unit_rows.append((
                    text_id, "local", character, family, visual_key, crop["production_key"],
                    category, crop["state_key"] or "pending", rev_out, crop["quiz"],
                    crop["document"], crop["style_key"],
                    json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                ))

            stats["pages_processed"] += 1
            if stats["pages_processed"] % 100 == 0:
                print(
                    f"progress: pages={stats['pages_processed']} aligned={stats['aligned_dp']} "
                    f"left={stats['left_unlabelled']} ({time.monotonic() - t0:.1f}s)",
                    flush=True,
                )

    listed_runs, _starts = ngrams(moved, mirror, atlas, runs)

    args.catalogue_out.parent.mkdir(parents=True, exist_ok=True)
    if args.catalogue_out.exists():
        args.catalogue_out.unlink()
    db = sqlite3.connect(args.catalogue_out)
    db.execute(f"CREATE TABLE units({','.join(COLUMNS)})")
    db.execute(f"CREATE TABLE unit_ngrams({','.join(RUNS)})")
    db.execute("CREATE TABLE pages(id TEXT PRIMARY KEY, document TEXT NOT NULL, data TEXT NOT NULL)")
    db.executemany(f"INSERT INTO units VALUES({','.join('?' * len(COLUMNS))})", unit_rows)
    db.executemany(f"INSERT INTO unit_ngrams VALUES({','.join('?' * len(RUNS))})", listed_runs)
    db.executemany("INSERT INTO pages VALUES(?,?,?)", page_rows)
    db.commit()
    db.close()

    if args.relabels_out is not None:
        args.relabels_out.parent.mkdir(parents=True, exist_ok=True)
        args.relabels_out.write_text(json.dumps(relabels, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        **dict(stats),
        "unit_rows": len(unit_rows),
        "page_rows": len(page_rows),
        "runs": len(listed_runs),
        "elapsed_s": round(time.monotonic() - t0, 1),
    }
    print(json.dumps(summary, ensure_ascii=False))
    if missing_graphemes:
        top = sorted(missing_graphemes.items(), key=lambda kv: -kv[1])[:15]
        print("Top missing graphemes:", top)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
