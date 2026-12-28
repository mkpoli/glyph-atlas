"""Give every page of a corpus book one volume to open in, with all its boxes.

A page's address opens the one volume named for it in `v3/corpus-pages/map/`. A page that stands in the lists of two
volumes therefore shows only the boxes of one of them: a crop filed under a wrong volume hides the rest of its page, and
on an opening where one volume ends and the next begins half of the boxes are missing.

    python scripts/atlas3/page_volumes.py LIVE OUT BOOK

LIVE holds the published `books/*.json.gz` (at least every volume of BOOK), `map/*.json.gz` and `index.json.gz`. OUT gets
the files that change, under the same names:

- a few boxes listed under another volume join the page's own list, and that volume drops the page;
- a page that two volumes really share is listed whole in both;
- the map names the volume that holds the page, by its boxes and the pages around it, and gains pages it lacked; the index counts the pages again.

Upload `books/` first, then `map/` and `index.json.gz`: the last two serve all books, so fetch them right before.
"""

import argparse
import gzip
import json
from pathlib import Path

try:
    from .corpus_pages import fnv1a_shard
except ImportError:
    from corpus_pages import fnv1a_shard

STRAY = 0.1  # A volume with at most this share of a page's boxes does not own the page.
NEAR = 5  # Pages to each side that tell which volume a page belongs to.


def read(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))


def volume(document: str) -> tuple:
    tail = document.rpartition(":")[2]
    return (0, int(tail), "") if tail.isdigit() else (1, 0, tail)


def settle(lists: dict[str, dict], named: dict[str, str]) -> dict[str, str]:
    """Put each page's boxes together in `lists`, in place; return the volume to open for every page."""
    places: dict[str, list[str]] = {}
    for document in sorted(lists, key=volume):
        for page in lists[document]["pages"]:
            places.setdefault(page["id"], []).append(document)
    numbers = {d: [p["seq"] for p in b["pages"]] for d, b in lists.items()}
    homes = {}
    for key, documents in places.items():
        if len(documents) == 1:
            homes[key] = documents[0]
            continue
        entries = {d: next(p for p in lists[d]["pages"] if p["id"] == key) for d in documents}
        held = {d: len(e["units"]) for d, e in entries.items()}
        near = {d: sum(0 < abs(n - entries[d]["seq"]) <= NEAR for n in numbers[d]) for d in documents}
        home = homes[key] = max(documents, key=lambda d: (held[d] + near[d], named.get(key) == d))
        owners = [d for d in documents
                  if d == home or held[d] > STRAY * max(held.values()) and 2 * near[d] >= near[home]]
        units, seen = [], set()
        for d in [*owners, *(d for d in documents if d not in owners)]:
            for unit in entries[d]["units"]:
                if unit[0] not in seen:
                    seen.add(unit[0])
                    units.append(unit)
        for d in documents:
            if d in owners:
                entries[d]["units"] = list(units)
            else:
                lists[d]["pages"] = [p for p in lists[d]["pages"] if p["id"] != key]
    return homes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("live", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("book", help="the book without its volume, such as yupian-yuan")
    args = ap.parse_args()
    files = [f for f in sorted((args.live / "books").glob("*.json.gz"))
             if f.name.removesuffix(".json.gz").split(":")[0] == args.book]
    if not files:
        ap.error(f"no list of {args.book} in {args.live / 'books'}")
    before = {f.name: read(f) for f in files}
    lists = {b["document"]: b for b in (read(f) for f in files)}
    shards = {f.name.removesuffix(".json.gz"): read(f) for f in (args.live / "map").glob("*.json.gz")}
    index = read(args.live / "index.json.gz")
    if len(shards) != 16:
        ap.error(f"{len(shards)} of 16 map files in {args.live / 'map'}")
    named = {k: v for shard in shards.values() for k, v in shard.items()}
    boxes = {u[0] for b in lists.values() for p in b["pages"] for u in p["units"]}
    homes = settle(lists, named)
    if boxes != {u[0] for b in lists.values() for p in b["pages"] for u in p["units"]}:
        raise SystemExit("a box was lost; nothing written")

    changed = [name for name, old in before.items() if lists[old["document"]] != old]
    for name in changed:
        write(args.out / "books" / name, lists[before[name]["document"]])
    moved = {k: d for k, d in homes.items() if named.get(k) != d}
    touched = {fnv1a_shard(k) for k in moved}
    for shard in touched:
        write(args.out / "map" / f"{shard}.json.gz",
              shards[shard] | {k: d for k, d in moved.items() if fnv1a_shard(k) == shard})
    counts = {d: len(b["pages"]) for d, b in lists.items() if index.get(d) != len(b["pages"])}
    if counts:
        write(args.out / "index.json.gz", index | counts)
    print(json.dumps({"lists": len(changed), "pages opened elsewhere": len(moved), "map files": len(touched),
                      "page counts": counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()
