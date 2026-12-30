"""Write the catalogue that puts back what a publication replaced of people's values.

    python3 scripts/atlas3/undo.py RUN CATALOGUE [--only ID ...]
    python3 scripts/atlas3/publish.py CATALOGUE --dry-run
    python3 scripts/atlas3/publish.py CATALOGUE

RUN is a publication's folder under `out/publish/`. Its `replaced.json` names each crop and field where it
replaced a person's value, and `before.sqlite` holds those crops as they stood. CATALOGUE gets each of them as
published now with those fields as they were, the runs spelt with the earlier labels, and the locks people held
(`restores`). A field the publication did not replace stays as it is now.

A crop reviewed, claimed or published since is left as it is and named, and so is one the publication removed.
Nothing is sent.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import publish
from build import OUT
from publish import MARK_STATES, graphemes_of
from relabel import (
    BASED,
    COLUMNS,
    CORPUS,
    RUNS,
    corpus_row,
    crop_of,
    ngrams,
    styled,
    unit,
)

# What a crop's row and its record say of its label; the rest of the record is its box and pictures.
LABEL_COLUMNS, LABEL_DATA = ("character", "family", "visual_group", "category"), {"label", "script", "jibo", "suspect"}
# Stands in a run for a crop whose earlier label was none.
NONE = "\0"


def changed_since(entries, chunk=200):
    """The crops D1 holds a review, a style, a claim or a publication of since the publication left them. A round's
    seen or hard mark is none, and a claim moves no revision, so its lock says when it was made."""
    left, since = {e["crop"]: e for e in entries if e["left_at"] is not None}, set()
    for i in range(0, len(crops := sorted(left)), chunk):
        values = ",".join(f"({cid},{left[cid]['left_at']},{left[cid]['made']})" for cid in crops[i:i + chunk])
        since |= {r["crop"] for r in publish.query("glyph-atlas-v3", (
            f"WITH v(crop, at, made) AS (VALUES {values}) SELECT v.crop FROM v WHERE NOT EXISTS (SELECT 1 FROM crops c WHERE c.id=v.crop) "
            "OR EXISTS (SELECT 1 FROM crop_field_locks l WHERE l.crop=v.crop AND l.at>v.made) "
            f"OR EXISTS (SELECT 1 FROM events e WHERE e.crop=v.crop AND e.revision>v.at AND e.kind NOT IN ({','.join(map(str, MARK_STATES))})) "
            "OR EXISTS (SELECT 1 FROM crops c WHERE c.id=v.crop AND (c.revision - v.at) > "
            f"(SELECT count(*) FROM events e WHERE e.crop=v.crop AND e.revision>v.at AND e.kind IN ({','.join(map(str, MARK_STATES))})))"))}
    return since


def plan(replaced, since, only=None):
    """The replaced entries to put back, by crop, and the crops left with why."""
    back, left = {}, {}
    for entry in replaced:
        if only and entry["id"] not in only:
            continue
        if entry["left_at"] is None:
            left[entry["id"]] = "was removed"
        elif entry["crop"] in since:
            left[entry["id"]] = "was reviewed, claimed or published since"
        else:
            back.setdefault(entry["id"], []).append(entry)
    return back, left


def earlier(now, before, fields, base_style):
    """A crop's `units` row as published now, with `fields` as they stood before."""
    row, was = dict(zip(COLUMNS, now, strict=True)), dict(zip(COLUMNS, before, strict=True))
    data, old = json.loads(row["data"]), json.loads(was["data"])
    if "grapheme" in fields:
        row |= {c: was[c] for c in LABEL_COLUMNS}
    if "bbox" in fields:
        row["state"] = was["state"]
    if "style" in fields:
        row["style"] = was["style"]
    elif base_style:
        # The row holds a reviewer's style, which is not the publication's to give.
        row["style"] = base_style
    label, rest = (old if "grapheme" in fields else data), (old if "bbox" in fields else data)
    row["data"] = json.dumps({**{k: v for k, v in rest.items() if k not in LABEL_DATA}, **{k: v for k, v in label.items() if k in LABEL_DATA}},
                             ensure_ascii=False, separators=(",", ":"))
    row["revision"] += 1
    return tuple(row[c] for c in COLUMNS)


def base_style(atlas, cid):
    """The style a publication gave a crop that now holds a reviewer's, or None."""
    row = styled(atlas, cid) and atlas.execute(
        "SELECT k.key FROM reviews r JOIN codes k ON k.field='style' AND k.code=r.base_style WHERE r.crop=?", (cid,)).fetchone()
    return row[0] if row else None


def catalogue(path, back, before, mirror, atlas, runs):
    """Write the crops of `back` with their replaced fields as `before` holds them, and the runs they are in."""
    rows, corpus, moved, restores = [], [], {}, {}
    for text, entries in sorted(back.items()):
        crop, fields = crop_of(atlas, entries[0]["crop"]), {e["change"] for e in entries}
        label = next((e["from"] for e in entries if e["change"] == "grapheme"), None)
        head = label and atlas.execute("SELECT h.text FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE g.text=?", (label,)).fetchone()[0]
        if crop["kind"] == 1:
            crow = list(corpus_row(atlas, text, crop, (label, head)))
            has_corpus_before = before.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='corpus_units'").fetchone() is not None
            saved_corpus = has_corpus_before and before.execute("SELECT visual_group FROM corpus_units WHERE id=?", (text,)).fetchone()
            if saved_corpus is not None:
                crow[CORPUS.index("visual_group")] = saved_corpus[0]
            corpus.append(tuple(crow))
        else:
            was = before.execute(f"SELECT {','.join(COLUMNS)} FROM units WHERE id=?", (text,)).fetchone()
            rows.append(earlier(unit(atlas, text, crop), was, fields, base_style(atlas, crop["id"])))
        if "grapheme" in fields:
            moved[crop["id"]] = (label or NONE, head or NONE)
        restores |= {(text, e["field"]): e for e in entries if not e.get("flag")}
    listed, starts = ngrams(moved, mirror, atlas, runs)
    listed = [(r[0], "", None, *r[3:]) if NONE in r[1] else r for r in listed]
    # A run the publication removed is written again, while its other crops read as they did.
    known = {text: cid for text, cid in ((t, mirror.execute("SELECT id FROM ids WHERE text=?", (t,)).fetchone()[0])
                                         for r in before.execute("SELECT first, second, third FROM unit_ngrams") for t in r if t)}
    there = {tuple(r) for r in runs.execute(
        f"SELECT first, size, graphemes, second, third FROM runs WHERE first IN ({','.join(map(str, known.values())) or 'NULL'})")}
    for r in before.execute(f"SELECT {','.join(RUNS)} FROM unit_ngrams"):
        members, written = [t for t in r[4:7] if t], graphemes_of(r[2] or r[1])
        saved_id = (known[r[4]], r[0], r[1], known.get(r[5]), known.get(r[6]) if r[6] else None)
        if saved_id in there or not any(known[t] in moved for t in members) or len(written) != len(members):
            continue
        if all(known[t] in moved or ((crop := crop_of(atlas, known[t])) and crop["character"] in (None, part)) for t, part in zip(members, written)):
            listed = [x for x in listed if not (x[4] == r[4] and x[0] == r[0])]
            listed.append(tuple(r))
            if (r[4], known[r[4]]) not in starts and known[r[4]] not in moved:
                starts.append((r[4], known[r[4]]))
    # As relabel.py: the runs of a crop in a reviewer's style, unless it is put back here, wait for an export.
    late = {text for text, first in starts if text not in back and styled(atlas, first)}
    for text, first in starts:
        if text not in late and text not in back:
            crop = crop_of(atlas, first)
            (corpus if crop["kind"] == 1 else rows).append((corpus_row if crop["kind"] == 1 else unit)(atlas, text, crop))
    db = sqlite3.connect(path)
    for name, columns, values in (
            ("units", COLUMNS, rows), ("corpus_units", CORPUS, corpus), ("unit_ngrams", RUNS, [r for r in listed if r[4] not in late]),
            ("based_on", BASED, [(r[0], crop["revision"], crop["page_rev"]) for r in rows + corpus
                                 for crop in [crop_of(atlas, mirror.execute("SELECT id FROM ids WHERE text=?", (r[0],)).fetchone()[0])]]),
            ("replaces", ("id", "field"), sorted({(text, e["change"]) for text, entries in back.items() for e in entries})),
            ("base_styles", ("id", "style"), sorted({(text, e["base_style"]) for text, entries in back.items() for e in entries if e.get("base_style")})),
            ("restores", ("id", "field", "value", "actor", "submission", "at"),
             [(*key, *(e[k] for k in ("value", "by", "submission", "at"))) for key, e in sorted(restores.items())])):
        if values or name == "units":
            db.execute(f"CREATE TABLE {name}({','.join(columns)})")
            db.executemany(f"INSERT INTO {name} VALUES({','.join('?' * len(columns))})", values)
    db.commit()
    db.close()
    return late


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    parser.add_argument("catalogue", type=Path)
    parser.add_argument("--only", nargs="+", metavar="ID", help="put back these crops alone")
    args = parser.parse_args()
    if not (args.run / "replaced.json").exists():
        sys.exit(f"{args.run} replaced no person's value")
    if args.catalogue.exists():
        sys.exit(f"{args.catalogue} exists; an undo is written into a new file")
    mirror, atlas, runs = (sqlite3.connect(f"file:{OUT / name}?mode=ro", uri=True) for name in ("mirror.sqlite", "atlas.sqlite", "atlas-runs.sqlite"))
    atlas.row_factory = runs.row_factory = sqlite3.Row
    before = sqlite3.connect(f"file:{args.run / 'before.sqlite'}?mode=ro", uri=True)
    replaced = json.loads((args.run / "replaced.json").read_text())
    back, left = plan(replaced, changed_since(replaced), set(args.only or ()))
    late = catalogue(args.catalogue, back, before, mirror, atlas, runs) if back else set()
    print(f"{len(back)} crops to put back" + (f" -> {args.catalogue}" if back else ""), flush=True)
    for text in sorted(late):
        print(f"runs left as they are: {text} starts them and has a reviewer's style", flush=True)
    for text, why in sorted(left.items()):
        print(f"left out: {text}: {why}", flush=True)


if __name__ == "__main__":
    main()
