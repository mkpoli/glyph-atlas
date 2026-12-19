#!/usr/bin/env python3
"""Build the 篇海 headword collation that /stemma's collation tab plays.

    python3 scripts/build_pianhai_collation.py [--site DIR] [--mirror PATH]

Reads the pairs of 成化本 and 正德本 headwords prepared from 玄晖allen's boxes
(`items.json` under `--site`, default `~/.local/share/pianhai-allen/site`) and names each head by
the public id of its published crop, from the id allocation in `mirror.sqlite` (`--mirror`,
default `$ATLAS3_DIR/out/mirror.sqlite`, `ATLAS3_DIR` defaulting to `work/atlas-v3`). A head
whose crop is not published yet is written as null; run this again after a publish to fill it.

Writes:
- `apps/review/static/data/pianhai-collation.json`: the pairs as the page reads them, with
  example pairs for each label from the answers in `data/collation/pianhai-owner-answers.json`.
- `apps/cloudflare/src/collationPairs.json`: every pair id, which the Worker takes answers for.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps/review/static/data/pianhai-collation.json"
PAIRS = ROOT / "apps/cloudflare/src/collationPairs.json"
ANSWERS = ROOT / "data/collation/pianhai-owner-answers.json"
EXAMPLES = 6
DIGITS = "0123456789abcdefghjkmnpqrstvwxyz"
CREDIT = {"author": "玄晖allen", "title": "篇海两版原书与切框数据", "date": "2026-12-18"}


def public_id(crop: int) -> str:
    """A crop's id as public URLs write it: Crockford base 32, lower case (`atlas3.ts` `publicId`)."""
    out = ""
    while True:
        out = DIGITS[crop % 32] + out
        crop //= 32
        if crop == 0:
            return out


def resolver(mirror: Path):
    db = sqlite3.connect(f"file:{mirror}?mode=ro", uri=True)

    def resolve(unit: str | None) -> str | None:
        if not unit:
            return None
        row = db.execute("SELECT id FROM ids WHERE text=?", (unit,)).fetchone()
        return public_id(row[0]) if row else None
    return resolve


def item(raw: dict, resolve) -> dict:
    out = {"id": raw["id"], "cls": raw["cls"]}
    if raw.get("score") is not None and raw["cls"] not in ("grp", "add", "mark"):
        out["score"] = round(raw["score"], 4)
    for key in ("shift", "group", "ucv", "ink"):
        if raw.get(key) is not None:
            out[key] = raw[key]
    for key in ("cr", "zr", "cl", "zl"):
        out[key] = raw.get(key) or ([] if key.endswith("r") else "")
    out["c"] = [resolve(u) for u in raw.get("c") or []]
    out["z"] = [resolve(u) for u in raw.get("z") or []]
    if raw.get("c_context"):
        out["cx"] = resolve(raw["c_context"])
    out["ch"] = raw.get("c_heads") or []
    out["zh"] = raw.get("z_heads") or []
    return out


def examples(items: list[dict], answers: list[dict]) -> dict:
    """Up to EXAMPLES pairs for each label, the latest answers first, where both sides are published."""
    by_id = {x["id"]: x for x in items}
    out: dict[str, list] = {}
    for answer in sorted(answers, key=lambda a: -a["t"]):
        x = by_id.get(answer["id"])
        if answer.get("label") in (None, "skip") or not x or not x["c"] or not x["z"] or None in x["c"] or None in x["z"]:
            continue
        shown = out.setdefault(answer["label"], [])
        if len(shown) < EXAMPLES:
            shown.append({"c": x["c"], "z": x["z"], "wrong": answer.get("wrong")})
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", type=Path, default=Path.home() / ".local/share/pianhai-allen/site")
    atlas3 = Path(os.environ.get("ATLAS3_DIR", ROOT / "work/atlas-v3"))
    parser.add_argument("--mirror", type=Path, default=atlas3 / "out/mirror.sqlite")
    args = parser.parse_args()
    if not args.mirror.exists():
        sys.exit(f"{args.mirror} not found; pass --mirror or set ATLAS3_DIR")
    resolve = resolver(args.mirror)
    raw = json.loads((args.site / "items.json").read_text())
    items = [item(x, resolve) for x in raw]
    ids = [x["id"] for x in items]
    if len(set(ids)) != len(ids):
        sys.exit("items.json repeats a pair id")
    answers = json.loads(ANSWERS.read_text())
    unknown = [a["id"] for a in answers if a["id"] not in set(ids)]
    if unknown:
        sys.exit(f"{len(unknown)} answers name no pair, for example {unknown[:3]}")
    heads = [h for x in items for h in x["c"] + x["z"]]
    published = sum(h is not None for h in heads)
    OUT.write_text(json.dumps({"work": "pianhai", "credit": CREDIT, "items": items,
                               "examples": examples(items, answers)},
                              ensure_ascii=False, separators=(",", ":")) + "\n")
    PAIRS.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=0) + "\n")
    print(f"{len(items)} pairs, {published}/{len(heads)} heads published -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
