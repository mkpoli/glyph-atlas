"""Write the catalogue that files published collected crops under the category their character is of now.

    python3 scripts/atlas3/recategorise.py odoriji <catalogue.sqlite>
    python3 scripts/atlas3/publish.py <catalogue.sqlite> --dry-run
    python3 scripts/atlas3/publish.py <catalogue.sqlite>

Every collected crop whose character `cloudflare_schema.category_of` files under the category given,
and which the site holds under another, is written as the `units` row its entry and its row in
out/atlas.sqlite make, at its own revision, with only the category changed: the publisher takes a
catalogue's category where the catalogue speaks for the crop's revision. Its character, state, style
and runs stay as they are. A crop in a style a reviewer gave it is left out, and listed, as relabel.py
leaves it. The catalogue names the revision of each crop and page it was made from (`based_on`), and
the publisher refuses it once one of them has moved on. Every file but the catalogue is only read here.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from build import OUT
from relabel import BASED, COLUMNS, RUNS, crop_of, styled, unit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloudflare_schema import category_of


def recategorised(category, mirror, atlas):
    """The `units` rows of the crops to file under `category`, and the crops left out with why."""
    rows, left = [], {}
    for cid, text in atlas.execute("SELECT c.id, g.text FROM crops c JOIN graphemes g ON g.id=c.char WHERE c.kind=0"):
        if category_of(text) != category:
            continue
        crop = crop_of(atlas, cid)
        if crop["category_key"] == category:
            continue
        (name,) = mirror.execute("SELECT text FROM ids WHERE id=?", (cid,)).fetchone()
        if styled(atlas, cid):
            left[name] = "has a reviewer's style"
            continue
        row = list(unit(atlas, name, crop))
        row[COLUMNS.index("category")] = category
        data = json.loads(row[COLUMNS.index("data")])
        if "category" in data:
            row[COLUMNS.index("data")] = json.dumps({**data, "category": category}, ensure_ascii=False, separators=(",", ":"))
        rows.append(tuple(row))
    return rows, left


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("category")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        sys.exit(f"{args.output} exists; a catalogue is written into a new file")
    mirror, atlas = (sqlite3.connect(f"file:{OUT / name}?mode=ro", uri=True) for name in ("mirror.sqlite", "atlas.sqlite"))
    atlas.row_factory = sqlite3.Row
    rows, left = recategorised(args.category, mirror, atlas)
    based = []
    for row in rows:
        crop = crop_of(atlas, mirror.execute("SELECT id FROM ids WHERE text=?", (row[0],)).fetchone()[0])
        based.append((row[0], crop["revision"], crop["page_rev"]))
    db = sqlite3.connect(args.output)
    db.execute(f"CREATE TABLE units({','.join(COLUMNS)})")
    db.executemany(f"INSERT INTO units VALUES({','.join('?' * len(COLUMNS))})", rows)
    db.execute(f"CREATE TABLE based_on({','.join(BASED)})")
    db.executemany(f"INSERT INTO based_on VALUES({','.join('?' * len(BASED))})", based)
    db.execute(f"CREATE TABLE unit_ngrams({','.join(RUNS)})")
    db.commit()
    print(f"{len(rows)} crops filed under {args.category} -> {args.output}", flush=True)
    for name, why in sorted(left.items()):
        print(f"left out: {name}: {why}", flush=True)


if __name__ == "__main__":
    main()
