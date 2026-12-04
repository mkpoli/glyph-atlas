#!/usr/bin/env python3
"""Load dictionary auto-grapheme `has_grapheme` assertions into `glyph-atlas-v3`.

    uv run scripts/atlas3/load_dict_graphemes.py work/dict-graphemes/links.tsv \
        --mirror work/atlas-v3/out/mirror.sqlite \
        --atlas work/atlas-v3/out/atlas.sqlite \
        --out work/dict-graphemes/sql

By default this runs in dry-run mode: it resolves `(source, entry_id)` against `mirror.sqlite` and
`atlas.sqlite`, skips any crop that already has a live `has_grapheme` assertion (preserving all human
reviews), writes batched SQL files (`INSERT OR IGNORE` into `assertions` and `assertion_evidence`,
plus `current_claims` resolution via `claims.resolve_statements`), and writes `summary.json`.

Pass `--send` to execute the generated SQL parts against remote D1 `glyph-atlas-v3`.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

# Allow running both as `python3 scripts/atlas3/load_dict_graphemes.py` and via `uv run`.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import claims

ROOT = _HERE.parents[1]
CF_DIR = ROOT / "apps" / "cloudflare"
BATCH_CROPS = 1500


def sql_lit(value: str | float | None) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def source_prefixes(sources_dir: Path, mirror_path: Path | None = None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    base_prefix_by_source: dict[str, str] = {}
    for p in sorted(sources_dir.glob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        pref = data.get("prefix")
        copies = data.get("copies")
        if not pref or not isinstance(copies, list):
            continue
        base_prefix_by_source[p.stem] = str(pref)
        prefixes = [f"{pref}-{c['id']}" for c in copies if isinstance(c, dict) and c.get("id")]
        if prefixes:
            out[p.stem] = prefixes
    base_prefix_by_source.setdefault("guangyun-zecuntang", "gy")
    out.setdefault("guangyun-zecuntang", ["gy-chongxiu", "gy-naj", "gy-jusong", "gy-photographs", "gy-song", "gy-ioc"])

    if mirror_path and mirror_path.exists():
        m = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
        try:
            live = {
                row[0]
                for row in m.execute("SELECT DISTINCT substr(text, 1, instr(text, ':') - 1) FROM ids")
                if row[0]
            }
        finally:
            m.close()
        # Keep xinxiu-yupian (`yp-jin`) distinct from daguangyi-yupian (other `yp-*` copies).
        claimed = {pref for ps in out.values() for pref in ps}
        for src, base in base_prefix_by_source.items():
            if src == "xinxiu-yupian":
                continue
            for live_pref in sorted(live):
                if live_pref.startswith(f"{base}-") and live_pref not in claimed:
                    out.setdefault(src, []).append(live_pref)
                    claimed.add(live_pref)
    return out


def read_links(path: Path, *, sources: set[str] | None = None, tiers: set[str] | None = None) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if sources and row["source"] not in sources:
                continue
            if tiers and row["tier"] not in tiers:
                continue
            if not row.get("target_grapheme", "").startswith("U+"):
                continue
            rows.append(row)
    return rows


def resolve_crops(
    links: list[dict[str, str]],
    prefixes_by_source: dict[str, list[str]],
    mirror_path: Path,
    atlas_path: Path,
) -> tuple[list[dict], dict[str, int]]:
    """Match links to live `(subject, crop, cut)` rows, skipping crops that already have a live `has_grapheme`."""
    stats: dict[str, int] = Counter()
    by_source_eid: dict[tuple[str, str], dict[str, str]] = {}
    for row in links:
        by_source_eid[(row["source"], row["entry_id"])] = row

    candidate_to_link: dict[str, dict[str, str]] = {}
    for (src, eid), row in by_source_eid.items():
        for pref in prefixes_by_source.get(src, []):
            candidate_to_link[f"{pref}:{eid}:0"] = row

    mirror = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
    matched_ids: list[tuple[str, int]] = []
    try:
        cand_list = list(candidate_to_link)
        for i in range(0, len(cand_list), 900):
            chunk = cand_list[i : i + 900]
            qs = ",".join("?" for _ in chunk)
            matched_ids.extend(mirror.execute(f"SELECT text, id FROM ids WHERE text IN ({qs})", chunk).fetchall())
    finally:
        mirror.close()

    stats["matched_in_mirror"] = len(matched_ids)
    if not matched_ids:
        return [], dict(stats)

    atlas = sqlite3.connect(f"file:{atlas_path}?mode=ro", uri=True)
    cut_of: dict[int, int] = {}
    already_claimed: set[int] = set()
    try:
        crop_ids = [cid for _, cid in matched_ids]
        for i in range(0, len(crop_ids), 900):
            chunk = crop_ids[i : i + 900]
            qs = ",".join("?" for _ in chunk)
            for cid, cut in atlas.execute(f"SELECT id, cut FROM crops WHERE id IN ({qs})", chunk):
                cut_of[int(cid)] = int(cut)
            for (cid,) in atlas.execute(
                f"SELECT DISTINCT a.crop FROM assertions a "
                f"WHERE a.crop IN ({qs}) AND a.predicate='has_grapheme' "
                f"AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')",
                chunk,
            ):
                already_claimed.add(int(cid))
    finally:
        atlas.close()

    records: list[dict] = []
    for subject, cid in sorted(matched_ids, key=lambda pair: pair[1]):
        if cid not in cut_of:
            stats["missing_in_atlas"] += 1
            continue
        if cid in already_claimed:
            stats["skipped_existing_claim"] += 1
            continue
        link = candidate_to_link[subject]
        records.append({
            "subject": subject,
            "crop": cid,
            "cut": cut_of[cid],
            **link,
        })
    stats["ready"] = len(records)
    return records, dict(stats)


def build_sql_parts(records: list[dict], *, run_id: str, now: str, batch_crops: int = BATCH_CROPS) -> list[list[str]]:
    """Build batched SQL statements inserting `assertions`, `assertion_evidence`, and resolving `current_claims`."""
    parts: list[list[str]] = []
    for i in range(0, len(records), batch_crops):
        chunk = records[i : i + batch_crops]
        stmts: list[str] = []
        slots: list[tuple[str, str, str, str]] = []
        for r in chunk:
            aid = f"dg:{r['crop']}:{r['target_grapheme']}"
            tier = r["tier"] if r["tier"] in ("attested", "derived") else "derived"
            actor = "dict-gloss" if tier == "attested" else "dict-gloss-llm"
            method = r.get("method") or actor
            conf = float(r["confidence"]) if r.get("confidence") else 0.95
            stmts.append(
                "INSERT OR IGNORE INTO assertions("
                "id,submission,subject,crop,cut,predicate,scope,slot,object,value,alternative_set,"
                "tier,asserted_by,asserted_at,confidence,confidence_scheme,method,run,legacy"
                ") VALUES("
                f"{sql_lit(aid)},NULL,{sql_lit(r['subject'])},{r['crop']},{r['cut']},"
                f"'has_grapheme','','',{sql_lit(r['target_grapheme'])},NULL,NULL,"
                f"{sql_lit(tier)},{sql_lit(actor)},{sql_lit(now)},{conf},'dict-gloss',{sql_lit(method)},{sql_lit(run_id)},NULL);"
            )
            crop_ref = f"{r['subject']}@cut:{r['cut']}"
            source_ref = f"{r['source']}:{r['entry_id']}"
            stmts.append(
                "INSERT OR IGNORE INTO assertion_evidence(assertion,kind,ref,crop,cut,locator) VALUES("
                f"{sql_lit(aid)},'crop',{sql_lit(crop_ref)},{r['crop']},{r['cut']},NULL);"
            )
            stmts.append(
                "INSERT OR IGNORE INTO assertion_evidence(assertion,kind,ref,crop,cut,locator) VALUES("
                f"{sql_lit(aid)},'source',{sql_lit(source_ref)},NULL,NULL,{sql_lit((r.get('gloss') or '')[:120])});"
            )
            slots.append((r["subject"], "has_grapheme", "", ""))
        stmts.extend(claims.resolve_statements(slots))
        parts.append(stmts)
    return parts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("links", type=Path, help="Path to links.tsv from scripts/extract_dict_graphemes.py")
    ap.add_argument("--mirror", type=Path, default=ROOT / "work/atlas-v3/out/mirror.sqlite")
    ap.add_argument("--atlas", type=Path, default=ROOT / "work/atlas-v3/out/atlas.sqlite")
    ap.add_argument("--sources-dir", type=Path, default=ROOT / "data/sources")
    ap.add_argument("--sources", nargs="*", help="Limit to these dictionary source IDs")
    ap.add_argument("--tiers", nargs="*", default=["attested"], help="Tiers to include (default: attested; pass attested derived for LLM too)")
    ap.add_argument("--out", type=Path, required=True, help="Output folder for SQL parts and summary.json")
    ap.add_argument("--run-id", type=str, default=None, help="Run identifier recorded on assertions.run")
    ap.add_argument("--batch-crops", type=int, default=BATCH_CROPS, help="Crops per SQL part file")
    ap.add_argument("--send", action="store_true", help="Execute generated SQL parts against remote D1 glyph-atlas-v3")
    ap.add_argument("--replay-local", action="store_true", help="Also replay sent SQL parts onto local --atlas SQLite")
    args = ap.parse_args(argv)

    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    run_id = args.run_id or f"dict-graphemes-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"

    links = read_links(
        args.links,
        sources=set(args.sources) if args.sources else None,
        tiers=set(args.tiers) if args.tiers else None,
    )
    records, stats = resolve_crops(links, source_prefixes(args.sources_dir, args.mirror), args.mirror, args.atlas)
    parts = build_sql_parts(records, run_id=run_id, now=now, batch_crops=args.batch_crops)

    args.out.mkdir(parents=True, exist_ok=True)
    part_files: list[Path] = []
    for idx, stmts in enumerate(parts):
        pf = args.out / f"part-{idx:04d}.sql"
        pf.write_text("\n".join(stmts) + "\n", encoding="utf-8")
        part_files.append(pf)

    by_source = defaultdict(int)
    for r in records:
        by_source[r["source"]] += 1

    summary = {
        "run_id": run_id,
        "at": now,
        "links_input": len(links),
        "parts": len(part_files),
        "stats": stats,
        "by_source": dict(sorted(by_source.items())),
        "sent": False,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"prepared {len(records):,} has_grapheme assertions in {len(part_files)} SQL parts under {args.out}")
    print(f"stats: {stats}")

    if not args.send:
        print("dry-run complete; pass --send to execute against remote D1 glyph-atlas-v3")
        return 0

    for pf in part_files:
        done = pf.with_suffix(".sql.done")
        if done.exists():
            continue
        log = pf.with_suffix(".sql.log")
        for attempt in range(1, 5):
            res = subprocess.run(
                ["bunx", "wrangler", "d1", "execute", "glyph-atlas-v3", "--remote", "--yes", "--file", str(pf.resolve())],
                cwd=CF_DIR,
                capture_output=True,
                text=True,
                check=False,
            )
            out_text = (res.stdout or "") + (res.stderr or "")
            log.write_text(out_text, encoding="utf-8")
            # Wrangler occasionally returns "Not currently importing anything." right after D1 finishes the import.
            if res.returncode == 0 or ("Processed " in out_text and "Not currently importing anything." in out_text):
                break
            if attempt < 4:
                time.sleep(5 * attempt)
        else:
            print(f"failed on {pf} after 4 attempts (see {log}); fix and rerun to resume", file=sys.stderr)
            return res.returncode or 1
        done.touch()
        if args.replay_local:
            db = sqlite3.connect(args.atlas)
            try:
                db.executescript(pf.read_text(encoding="utf-8"))
                db.commit()
            finally:
                db.close()

    summary["sent"] = True
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"sent {len(part_files)} parts to glyph-atlas-v3; run scripts/atlas3/answers.py next to refresh counts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
