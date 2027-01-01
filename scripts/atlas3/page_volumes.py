"""Show every page of a corpus book with all its boxes, in the volume it belongs to.

A page's address opens the one volume named for it in `v3/corpus-pages/map/`. When the lists of two volumes both hold a
page, it would show only the boxes of one of them: a crop filed under a wrong volume hides the rest of its page, and on
an opening where one volume ends and the next begins half of the boxes are missing.

    python scripts/atlas3/page_volumes.py LIVE OUT BOOK

LIVE holds the published `books/*.json.gz` (at least every volume of BOOK), `map/*.json.gz` and `index.json.gz`. OUT gets
the files that change, under the same names:

- the page's own volume, told by its boxes and the pages around it, names the boxes other volumes list there in `others`;
  the page view shows them, and lists by volume keep every box where it was;
- the map names that volume, and gains pages it lacked; the index counts the pages again.

Run it again after `corpus_pages.py`, which builds all lists and the map anew.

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

NEAR = 5  # Pages to each side that tell which volume a page belongs to.
PICTURE = ("service", "photo", "link")


def read(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))


def volume(document: str) -> tuple:
    tail = document.rpartition(":")[2]
    return (0, int(tail), "") if tail.isascii() and tail.isdigit() else (1, 0, tail)


def settle(lists: dict[str, dict], named: dict[str, str]) -> dict[str, str]:
    """Write `others` into `lists`, in place; return the volume to open for every page."""
    places: dict[str, dict[str, dict]] = {}
    for document in sorted(lists, key=volume):
        for page in lists[document]["pages"]:
            page.pop("others", None)
            if document in (entries := places.setdefault(page["id"], {})):
                raise SystemExit(f"{document} lists {page['id']} twice; nothing written")
            entries[document] = page
    for key, entries in places.items():
        if len({(p.get("width"), p.get("height"), any(p.get(f) for f in PICTURE)) for p in entries.values()}) > 1:
            raise SystemExit(f"{' and '.join(entries)} measure {key} on different pictures; nothing written")
    filled = {d: [p["seq"] for p in b["pages"] if p["units"] and p.get("seq") is not None] for d, b in lists.items()}

    def weight(document: str, page: dict) -> int:
        seq = page.get("seq")
        near = 0 if seq is None else sum(0 < abs(n - seq) <= NEAR for n in filled[document])
        return len(page["units"]) + near

    homes = {}
    for key, entries in places.items():
        home = homes[key] = max(entries, key=lambda d: (weight(d, entries[d]), named.get(key) == d))
        seen = {u[0] for u in entries[home]["units"]}
        others = []
        for document, page in entries.items():
            for unit in page["units"]:
                if unit[0] not in seen:
                    seen.add(unit[0])
                    others.append(unit)
        if others:
            entries[home]["others"] = others
    return homes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("live", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("book", help="the book without its volume, such as yupian-yuan")
    args = ap.parse_args()
    lists, before = {}, {}
    for file in sorted((args.live / "books").glob("*.json.gz")):
        if file.name.removesuffix(".json.gz").rpartition(":")[0] == args.book:
            bundle = read(file)
            lists[bundle["document"]], before[bundle["document"]] = bundle, read(file)
    if not lists:
        ap.error(f"no list of {args.book} in {args.live / 'books'}")
    shards = {f.name.removesuffix(".json.gz"): read(f) for f in (args.live / "map").glob("*.json.gz")}
    if set(shards) != set("0123456789abcdef"):
        ap.error(f"the 16 map files are not all in {args.live / 'map'}")
    index = read(args.live / "index.json.gz")
    named = {k: v for shard in shards.values() for k, v in shard.items()}
    absent = {d for d in {*index, *named.values()} if d.rpartition(":")[0] == args.book} - set(lists)
    if absent:
        ap.error(f"the lists of {', '.join(sorted(absent, key=volume))} are not in {args.live / 'books'}")
    homes = settle(lists, named)

    changed = [d for d in lists if lists[d] != before[d]]
    for document in changed:
        write(args.out / "books" / f"{document}.json.gz", lists[document])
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
