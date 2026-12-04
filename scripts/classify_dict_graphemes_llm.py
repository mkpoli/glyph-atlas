#!/usr/bin/env python3
"""Batch-classify ambiguous dictionary glosses into `LLMDecision` JSONL using the local `agy` lane.

    uv run scripts/classify_dict_graphemes_llm.py \
        ~/.local/share/show/pages/dict-auto-grapheme/ambiguous.jsonl \
        --mirror work/atlas-v3/out/mirror.sqlite \
        --atlas work/atlas-v3/out/atlas.sqlite \
        --out work/dict-graphemes/llm-decisions.jsonl \
        --batch-size 40 --max-batches 50

Only entries whose headword matches an unclaimed published crop in `mirror.sqlite` / `atlas.sqlite`
are sent to the model. Already-processed `(source, entry_id)` keys in `--out` are skipped, so runs
are safely resumable.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts/atlas3") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts/atlas3"))

import load_dict_graphemes

from glyph_atlas.dict_graphemes import is_cjk

PROMPT_HEADER = """You are a Chinese historical lexicography expert classifying dictionary headwords for Glyph Atlas.
For each entry below, decide whether the headword `char` is explicitly described by its dictionary `gloss` as a variant (俗字, 訛字, 古文, 籀文, 或體, 通字, 省文, 同字) of another single canonical character (`target_char`).

Strict rules:
- ONLY set `target_char` when the gloss clearly states that THIS headword `char` is a variant/vulgar/corrupt/ancient/identical form of `target_char` (not merely sharing a pronunciation, radical, or being a compound word).
- If the gloss says `俗作Y` / `或作Y` / `亦作Y` on a canonical headword (naming a variant of itself), set `target_char` to null (do NOT invert canonical -> variant).
- If `gloss` only mentions a book title like `風俗通` or a fanqie spelling like `訛胡切`, set `target_char` to null.
- `relation` must be one of: `vulgar`, `corrupt`, `ancient`, `variant`, `same_as`, `standard_form`.
- `confidence` is a float 0.0..1.0; use >= 0.85 only when the gloss is unambiguous.

Return ONLY a JSON array (no markdown fences, no commentary) of objects:
[{"source": "...", "entry_id": "...", "target_char": "X" or null, "relation": "...", "confidence": 0.9, "reason": "short"}]

Entries:
"""

_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)


def filter_unclaimed_published(
    ambiguous: list[dict],
    sources_dir: Path,
    mirror_path: Path,
    atlas_path: Path,
    only_sources: set[str] | None = None,
) -> list[dict]:
    """Keep only ambiguous entries that match a live published crop without an existing `has_grapheme` claim."""
    prefixes = load_dict_graphemes.source_prefixes(sources_dir, mirror_path)
    cand_to_item: dict[str, dict] = {}
    for item in ambiguous:
        if only_sources and item["source"] not in only_sources:
            continue
        for pref in prefixes.get(item["source"], []):
            cand_to_item[f"{pref}:{item['entry_id']}:0"] = item

    mirror = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
    matched: list[tuple[str, int]] = []
    try:
        cands = list(cand_to_item)
        for i in range(0, len(cands), 900):
            chunk = cands[i : i + 900]
            qs = ",".join("?" for _ in chunk)
            matched.extend(mirror.execute(f"SELECT text, id FROM ids WHERE text IN ({qs})", chunk).fetchall())
    finally:
        mirror.close()

    claimed: set[int] = set()
    if matched and atlas_path.exists():
        atlas = sqlite3.connect(f"file:{atlas_path}?mode=ro", uri=True)
        try:
            cids = [cid for _, cid in matched]
            for i in range(0, len(cids), 900):
                chunk = cids[i : i + 900]
                qs = ",".join("?" for _ in chunk)
                for (cid,) in atlas.execute(
                    f"SELECT DISTINCT a.crop FROM assertions a WHERE a.crop IN ({qs}) AND a.predicate='has_grapheme' "
                    "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')",
                    chunk,
                ):
                    claimed.add(int(cid))
        finally:
            atlas.close()

    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for text, cid in matched:
        if cid in claimed:
            continue
        item = cand_to_item[text]
        key = (item["source"], item["entry_id"])
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def parse_llm_json(raw: str) -> list[dict]:
    m = _JSON_ARRAY.search(raw)
    if not m:
        return []
    data = json.loads(m.group(0))
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for row in data:
        if not isinstance(row, dict) or "source" not in row or "entry_id" not in row:
            continue
        tgt = row.get("target_char")
        if tgt is not None and (not isinstance(tgt, str) or not is_cjk(tgt)):
            tgt = None
        out.append({
            "source": str(row["source"]),
            "entry_id": str(row["entry_id"]),
            "target_char": tgt,
            "relation": str(row.get("relation") or "variant"),
            "confidence": float(row.get("confidence", 0.0)),
            "reason": str(row.get("reason") or ""),
        })
    return out


def classify_batch_agy(batch: list[dict], model: str, timeout_s: int) -> list[dict]:
    compact = [
        {
            "source": b["source"],
            "entry_id": b["entry_id"],
            "char": b["char"],
            "prev_char": b.get("prev_char", ""),
            "next_char": b.get("next_char", ""),
            "gloss": (b.get("gloss") or "")[:140],
        }
        for b in batch
    ]
    prompt = PROMPT_HEADER + json.dumps(compact, ensure_ascii=False)
    res = subprocess.run(
        ["agy", "-p", prompt, "--model", model, "--mode", "plan"],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"agy failed (rc={res.returncode}): {res.stderr[:200]}")
    return parse_llm_json(res.stdout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ambiguous", type=Path, help="Path to ambiguous.jsonl from extract_dict_graphemes.py")
    ap.add_argument("--mirror", type=Path, default=ROOT / "work/atlas-v3/out/mirror.sqlite")
    ap.add_argument("--atlas", type=Path, default=ROOT / "work/atlas-v3/out/atlas.sqlite")
    ap.add_argument("--sources-dir", type=Path, default=ROOT / "data/sources")
    ap.add_argument("--sources", nargs="*", help="Limit to these dictionary sources")
    ap.add_argument("--out", type=Path, required=True, help="Output JSONL path (resumable)")
    ap.add_argument("--model", type=str, default="gemini-4-hydrogen-low", help="agy model slug (default: gemini-4-hydrogen-low)")
    ap.add_argument("--batch-size", type=int, default=40)
    ap.add_argument("--max-batches", type=int, default=20, help="Maximum batches per invocation (0 = unlimited)")
    ap.add_argument("--timeout", type=int, default=180, help="Per-batch timeout in seconds")
    args = ap.parse_args(argv)

    raw_amb = [json.loads(ln) for ln in args.ambiguous.read_text(encoding="utf-8").splitlines() if ln.strip()]
    todo_all = filter_unclaimed_published(
        raw_amb,
        args.sources_dir,
        args.mirror,
        args.atlas,
        only_sources=set(args.sources) if args.sources else None,
    )

    done_keys: set[tuple[str, str]] = set()
    if args.out.exists():
        for ln in args.out.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            done_keys.add((r["source"], r["entry_id"]))

    todo = [it for it in todo_all if (it["source"], it["entry_id"]) not in done_keys]
    print(f"published unclaimed ambiguous: {len(todo_all):,}; already done: {len(done_keys):,}; remaining: {len(todo):,}")
    if not todo:
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    batches_run = 0
    accepted = 0
    with args.out.open("a", encoding="utf-8") as fh:
        for i in range(0, len(todo), args.batch_size):
            if args.max_batches and batches_run >= args.max_batches:
                break
            batch = todo[i : i + args.batch_size]
            try:
                decisions = classify_batch_agy(batch, args.model, args.timeout)
            except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as exc:
                print(f"batch {batches_run + 1} error: {exc}", file=sys.stderr)
                break
            by_key = {(d["source"], d["entry_id"]): d for d in decisions}
            for item in batch:
                key = (item["source"], item["entry_id"])
                dec = by_key.get(key) or {
                    "source": item["source"],
                    "entry_id": item["entry_id"],
                    "target_char": None,
                    "relation": "none",
                    "confidence": 0.0,
                    "reason": "omitted",
                }
                if dec["target_char"] and dec["confidence"] >= 0.8:
                    accepted += 1
                fh.write(json.dumps(dec, ensure_ascii=False) + "\n")
            fh.flush()
            batches_run += 1
            print(f"batch {batches_run}: classified {len(batch)} entries (cumulative accepted >=0.8: {accepted})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
