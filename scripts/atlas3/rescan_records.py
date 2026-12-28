"""Show a published corpus book on a new scan of the same copy, its crops, reviews and claims as they are.

    python scripts/atlas3/rescan_records.py complete LIVE BEFORE --books jiyun-song
    python scripts/atlas3/rescan_records.py gather MOVED BEFORE --books jiyun-song
    python scripts/rescan_boxes.py also LIVE SCAN MOVED
    python scripts/atlas3/rescan_records.py build MOVED BEFORE OUT --books jiyun-song [--page KEY ...] [--facts FACTS.json]

MOVED is what `scripts/rescan_boxes.py` wrote: `boxes.jsonl` (each crop's old and new box) and `leaves/`, one
picture per page of the site. BEFORE holds the published files: `books/<book>.json.gz` from `v3/corpus-pages/books`
and `packs/<sha256>.bin`, the record packs the crops' entries name. FACTS.json holds the fields of the new scan
(`attribution`, `shelfmark`), given to the page lists and the crop records.

`complete` comes before `rescan_boxes.py match`. It finds the published crops that stand in no page list, adds them to
the lists in BEFORE/complete and to LIVE, the folder of `fetch_live_pages.py`, and stops when a crop's page is not there.

`gather` reads from D1 every box it holds for the books: redrawn boxes that wait for their cut (`reviews`), the boxes
of earlier redraws, which an undo puts back (`events`), claims on a redrawn box (`assertion_evidence`) and the crops
members drew by hand (`page_crops`). They go to MOVED/site.json, and the boxes with no new place yet to
MOVED/also.jsonl. Run it again right before publishing.

A crop keeps its number, its cut and its label. Its record takes the new box and a picture cut from the new scan,
and its entry lists the version it had as an earlier one, so a citation of it still resolves. OUT gets:

- `records.sqlite` with `packs/`: the catalogue for `publish.py` (`record_places`, `media`), with the crops' pictures
  and the pages' photographs;
- `books/<book>.json.gz`: the page lists, for `v3/corpus-pages/books/`;
- `site.sql`: the boxes D1 holds, each changed only while it is as `gather` read it;
- `back/`: the same three for the way back, over the packs that are published now.

With `--page` only those pages change. A run stops when a crop of a page has no new box. Nothing is sent.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from pack_corpus_images import OUT, AddressedPacks
from PIL import Image
from publish import lit, query

from glyph_atlas import tone
from glyph_atlas.review.media import MediaCache

PAGE = 1 << 24
#: The longer side of a page's photograph and its quality, as `corpus_pages.py` hosts them.
PHOTO_EDGE, PHOTO_QUALITY = 3000, 80
CROP_EDGE = 480


def key_of(url: str) -> str:
    return url.rsplit("/", 1)[-1].removesuffix(".webp")


def zipped(value) -> bytes:
    return gzip.compress(packed(value).encode(), mtime=0)


def entries(books: list[str]) -> dict[int, dict]:
    """The published bundle entry of each live crop of the books, by crop number."""
    atlas = sqlite3.connect(f"file:{OUT / 'atlas.sqlite'}?mode=ro", uri=True)
    found = {}
    for book in books:
        for page, rev in atlas.execute("SELECT p.id, p.rev FROM pages p JOIN books b ON b.id = p.book "
                                       "WHERE p.rev > 0 AND substr(b.key, 1, ?) = ?", (len(book) + 1, f"{book}:")):
            bundle = json.loads(gzip.decompress((OUT / "pages" / f"{page}-{rev}.json.gz").read_bytes()))
            found.update({page * PAGE + e["slot"]: e for e in bundle["crops"] if e.get("record_place") and not e.get("retired")})
    return found


def packed(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def version(record: dict, number: int) -> dict:
    """A crop as its record shows it, as an earlier version of the bundle entry; a number below 0 is no cut's."""
    return {"cut": number, "box": dict(record["box"]), "pixels": record.get("image_sha256") or record.get("source_revision"),
            "image": record["image"], "at": None}


def write_catalogue(path: Path, media, places) -> None:
    db = sqlite3.connect(path)
    if media:
        db.execute("CREATE TABLE media(key TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, "
                   "size INTEGER NOT NULL, content_type TEXT NOT NULL)")
        db.executemany("INSERT INTO media VALUES(?, ?, ?, ?, 'image/webp')", media)
    db.execute("CREATE TABLE record_places(id TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, size INTEGER NOT NULL, "
               "old_object TEXT NOT NULL, old_offset INTEGER NOT NULL, old_size INTEGER NOT NULL, expected_cut INTEGER NOT NULL, cuts TEXT)")
    db.executemany("INSERT INTO record_places VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)", places)
    db.commit()
    db.close()


def box_of(row: dict, prefix: str = "") -> dict | None:
    return None if row[prefix + "x"] is None else {k: row[prefix + k] for k in "xywh"}


def box_in(ref: str) -> dict | None:
    """The box a claim's reference names after its last `@`, or None."""
    parts = ref.rpartition("@")[2].split(",")
    return dict(zip("xywh", map(int, parts), strict=True)) if len(parts) == 4 and all(p.isdigit() for p in parts) else None


def place(page: str, box: dict) -> tuple:
    return (page, *(box[k] for k in "xywh"))


def page_lists(before: Path, books: list[str]) -> list[tuple[Path, dict]]:
    folder = before / "complete" / "books"
    read = ((file, json.loads(gzip.decompress(file.read_bytes())))
            for file in sorted((folder if folder.exists() else before / "books").glob("*.json.gz")))
    return [(file, book) for file, book in read if book["document"].rpartition(":")[0] in books]


def overlap(a: list[int], b: list[int]) -> float:
    """The shared part of two boxes, of the smaller one."""
    wide = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    return wide * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])) / max(1, min(a[2] * a[3], b[2] * b[3]))


def complete(live: Path, before: Path, books: list[str]) -> dict:
    """The page lists with every published crop, into `before/complete`, and those crops into `live`'s pages.

    A crop can be published and stand in no page list. One that lies on a listed box moves with its page and stays off the list.
    A crop listed at another place than its record gives is listed at the record's: that place is where its picture was cut.
    """
    if (before / "complete").exists():
        sys.exit(f"{before / 'complete'} holds an earlier run; remove it and take {live}'s pages.jsonl from before that run")
    lists, published = page_lists(before, books), entries(books)
    listed: dict[int, set[tuple]] = {}
    for _, book in lists:
        for page in book["pages"]:
            for unit in page["units"]:
                listed.setdefault(unit[0], set()).add((page["id"], *unit[1:5]))
    pages: dict[str, list] = {}
    for _, book in lists:
        for page in book["pages"]:
            pages.setdefault(page["id"], []).append((book["document"], page))
    rows = {row["id"]: row for row in map(json.loads, (live / "pages.jsonl").open())}
    packs, hidden, added, astray, lost, chars = {}, [], [], [], {}, {}
    for number, entry in published.items():
        name, offset, size = entry["record_place"]
        packs.setdefault(name, (before / name).open("rb")).seek(offset)
        record = json.loads(packs[name].read(size))
        source, box = record["source"], [record["box"][k] for k in "xywh"]
        key = source["page_id"]
        if number in listed:
            if listed[number] == {(key, *box)}:
                continue
            astray.append(entry["id"])
            for page in (page for places in pages.values() for _, page in places):
                page["units"] = [unit for unit in page["units"] if unit[0] != number]
        if key not in pages:
            if key not in rows:
                lost[key] = lost.get(key, 0) + 1
                continue
            row, own = rows[key], [book for _, book in lists if book["document"] == source["document_id"]]
            if not own:
                sys.exit(f"{entry['id']} belongs to {source['document_id']}, which has no page list in {before / 'books'}")
            page = {"id": key, "seq": row["seq"], "page_number": row["seq"] + 1, "width": row["width"], "height": row["height"],
                    "service": None, "source_url": None, "photo": row["image_url"], "units": []}
            own[0]["pages"] = sorted([*own[0]["pages"], page], key=lambda p: p["seq"])
            pages[key] = [(source["document_id"], page)]
        page = next((page for document, page in pages[key] if document == source["document_id"]), pages[key][0][1])
        added.append((key, page, [number, *box, source["line_id"]]))
        chars[number] = record["char"]
    if lost:
        sys.exit(f"crops on pages that {live} does not have: {lost}")
    # Only now is every listed crop at its place, so a crop is a double of one that the page does show.
    for key, page, unit in added:
        if any(overlap(unit[1:5], other[1:5]) > .5 for _, on in pages[key] for other in on["units"]
               if other[0] in published and other[0] not in hidden):
            hidden.append(unit[0])
        page["units"].append(unit)
    for key, places in pages.items():
        if key in rows:
            known = {tuple(unit["box"][k] for k in "xywh") for unit in rows[key]["units"] if unit["box"]}
            rows[key]["units"] += [{"id": str(unit[0]), "box": dict(zip("xywh", unit[1:5], strict=True)), "character": chars.get(unit[0]),
                                    "state": "pending"} for _, page in places for unit in page["units"] if tuple(unit[1:5]) not in known]
    folder = before / "complete" / "books"
    folder.mkdir(parents=True)
    for file, book in lists:
        (folder / file.name).write_bytes(zipped(book))
    (before / "complete" / "hidden.json").write_text(json.dumps(hidden))
    (live / "pages.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows.values()))
    return {"listed": len(listed), "published": len(published), "added": len(added) - len(astray), "listed at a wrong place": astray,
            "on a listed box": len(hidden)}


def new_places(moved: Path) -> dict[tuple, dict]:
    """Every old box with its new one, by page."""
    files = [moved / "boxes.jsonl", moved / "also-moved.jsonl"]
    return {place(r["page"], r["old"]): r["new"] for f in files if f.exists() for r in map(json.loads, f.open()) if r["new"]}


def gather(moved: Path, before: Path, books: list[str]) -> dict:
    lists = page_lists(before, books)
    page_of = {unit[0]: page["id"] for _, book in lists for page in book["pages"] for unit in page["units"]}
    stored = sorted({number // PAGE for number in page_of})
    if not stored:
        sys.exit(f"no page list in {before / 'books'} holds crops of {', '.join(books)}")

    def among(column: str) -> str:
        """Whether a crop number lies on one of the books' storage pages, as ranges an index can walk."""
        firsts = [n for n in stored if n - 1 not in held_pages]
        lasts = [n for n in stored if n + 1 not in held_pages]
        return "(" + " OR ".join(f"{column} BETWEEN {a * PAGE} AND {(b + 1) * PAGE - 1}" for a, b in zip(firsts, lasts, strict=True)) + ")"

    held_pages = set(stored)
    keys = ",".join(lit(page["id"]) for _, book in lists for page in book["pages"])
    # Boxes of an earlier cut stay as they are: that cut keeps its own picture. A crop taken off the site has no row in `crops`.
    site = {
        "reviews": query("glyph-atlas-v3", f"SELECT crop,x,y,w,h FROM reviews WHERE {among('crop')} AND x IS NOT NULL"),
        "events": query("glyph-atlas-v3", "SELECT e.id,e.crop,e.x,e.y,e.w,e.h,e.was_x,e.was_y,e.was_w,e.was_h FROM events e "
                                          f"LEFT JOIN crops c ON c.id=e.crop WHERE {among('e.crop')} AND e.cut=coalesce(c.cut,(SELECT max(n.cut) FROM events n WHERE n.crop=e.crop)) "
                                          "AND (e.x IS NOT NULL OR e.was_x IS NOT NULL)"),
        "assertion_evidence": query("glyph-atlas-v3", "SELECT e.assertion,e.ref,e.crop FROM assertion_evidence e "
                                                      f"JOIN crops c ON c.id=e.crop WHERE {among('e.crop')} AND e.cut>c.cut AND e.kind='crop'"),
        "page_crops": query("glyph-atlas-v3", f"SELECT id,page_key,x,y,w,h,active FROM page_crops WHERE page_key IN ({keys})"),
    }
    for table in ("reviews", "events", "assertion_evidence"):
        gone = {row["crop"] for row in site[table]} - set(page_of)
        if gone:
            print(f"{table}: {len(gone)} crops are in no page list and keep their boxes, e.g. {min(gone)}")
        site[table] = [{**row, "page": page_of[row["crop"]]} for row in site[table] if row["crop"] in page_of]
    site["assertion_evidence"] = [row for row in site["assertion_evidence"] if box_in(row["ref"])]
    for row in site["page_crops"]:
        row["page"] = row.pop("page_key")
    held = {place(page["id"], dict(zip("xywh", unit[1:5], strict=True))) for _, book in lists for page in book["pages"]
            for unit in page["units"]}
    held |= {place(row["page"], box) for table in ("reviews", "events", "page_crops") for row in site[table]
             for prefix in ("", "was_") if prefix + "x" in row and (box := box_of(row, prefix))}
    held |= {place(row["page"], box_in(row["ref"])) for row in site["assertion_evidence"]}
    (moved / "site.json").write_text(packed(site))
    known = {place(r["page"], r["old"]) for r in map(json.loads, (moved / "boxes.jsonl").open())}
    also = sorted(held - known)
    (moved / "also.jsonl").write_text("".join(packed({"page": p, "box": dict(zip("xywh", b, strict=True))}) + "\n" for p, *b in also))
    return {**{table: len(rows) for table, rows in site.items()}, "boxes to place": len(also)}


class Places(dict):
    def __missing__(self, key):
        sys.exit(f"the box {key[1:]} on {key[0]}, held by the site, has no new place: run rescan_boxes.py also, then look at that page")


def site_sql(site: dict, places: dict[tuple, dict], pages: set[str]) -> tuple[list[str], list[str]]:
    """The statements that take the boxes D1 holds to the new scan, and those that take them back."""
    there, back = [], []

    def change(table: str, key: str, names: list[str], old: list, new: list) -> None:
        for sql, was, now in ((there, old, new), (back, new, old)):
            sql.append(f"UPDATE {table} SET {','.join(f'{n}={v}' for n, v in zip(names, now, strict=True))} WHERE {key} AND "
                       + " AND ".join(f"{n}={v}" for n, v in zip(names, was, strict=True)) + ";\n")

    for table, key in (("reviews", "crop"), ("events", "id"), ("page_crops", "id")):
        for row in site[table]:
            if pages and row["page"] not in pages:
                continue
            if table == "page_crops" and not row["active"] and place(row["page"], box_of(row)) not in places:
                print(f"{row['id']}, withdrawn, has no place on the new scan of {row['page']} and keeps its box")
                continue
            names, old, new = [], [], []
            for prefix in ("", "was_"):
                if prefix + "x" in row and (box := box_of(row, prefix)):
                    names += [prefix + k for k in "xywh"]
                    old += box.values()
                    new += (places[place(row["page"], box)][k] for k in "xywh")
            named = row[key] if isinstance(row[key], int) else lit(row[key])
            change(table, f"{key}={named}", names, old, new)
    for row in site["assertion_evidence"]:
        if pages and row["page"] not in pages:
            continue
        head, box = row["ref"].rpartition("@")[0], places[place(row["page"], box_in(row["ref"]))]
        change("assertion_evidence", f"assertion={lit(row['assertion'])} AND kind='crop'", ["ref"], [lit(row["ref"])],
               [lit(f"{head}@{','.join(str(box[k]) for k in 'xywh')}")])
    return there, back


def leaf_of(moved: Path, page: str) -> Path:
    return moved / "leaves" / f"{page.replace(':', '_')}.webp"


def build(moved: Path, before: Path, out: Path, books: list[str], pages: set[str], facts: dict, corpus: Path, hide: bool = False) -> dict:
    new, left = new_places(moved), set(pages)
    sql, back_sql = site_sql(json.loads((moved / "site.json").read_text()), Places(new), pages)
    published = entries(books)
    cuts = dict(sqlite3.connect(f"file:{OUT / 'atlas.sqlite'}?mode=ro", uri=True).execute("SELECT id, cut FROM crops WHERE id IN "
                f"({','.join(str(c) for c in published)})"))
    for folder in ("books", "back/books", "back/packs"):
        (out / folder).mkdir(parents=True)
    render = Path(tempfile.mkdtemp(prefix="rescan-"))
    media, images, records = MediaCache(corpus_root=corpus, directory=render), AddressedPacks(out), AddressedPacks(out)
    packs, seen, places = {}, set(), {}
    hidden = set(json.loads(file.read_text())) if (file := before / "complete" / "hidden.json").exists() else set()

    def picture(url: str) -> Path:
        file = media.materialize(key_of(url))
        if key_of(url) not in seen:
            seen.add(key_of(url))
            images.add(key_of(url), file.read_bytes())
        return file

    done, covers = 0, []
    for file, book in page_lists(before, books):
        touched = False
        empty = {p["id"] for p in book["pages"] if not p["units"] and not leaf_of(moved, p["id"]).exists()}
        if pages:
            left -= empty
            empty &= pages
        covers += sorted(empty)
        if hide:
            touched = bool(empty)
            book["pages"] = [p for p in book["pages"] if p["id"] not in empty]
        for page in book["pages"]:
            if page["id"] in empty or pages and page["id"] not in pages:        # an empty page keeps its picture
                continue
            touched = True
            left.discard(page["id"])
            leaf = leaf_of(moved, page["id"]).resolve()
            if not leaf.exists():
                sys.exit(f"{page['id']} has crops and no picture in the new scan")
            with Image.open(leaf) as opened:
                page["width"], page["height"] = opened.size
            page["photo"] = media.local(leaf, edge=PHOTO_EDGE, quality=PHOTO_QUALITY)
            picture(page["photo"])
            page["service"] = None
            page.pop("link", None)
            units = []
            for unit in page["units"]:
                number, old = unit[0], dict(zip("xywh", unit[1:5], strict=True))
                entry = published.get(number)
                if entry is None:
                    continue  # a crop taken off the site
                if (box := new.get(place(page["id"], old))) is None:
                    sys.exit(f"{page['id']}: crop {number} has no new box")
                if box == old:
                    sys.exit(f"{page['id']}: crop {number} has the same box on both scans, so its two versions would share a name")
                name, offset, size = entry["record_place"]
                if name not in packs:
                    packs[name] = (before / name).open("rb")
                    shutil.copyfile(before / name, out / "back" / name)
                packs[name].seek(offset)
                record = json.loads(packs[name].read(size))
                if record["id"] != entry["id"] or record["box"] != old:
                    sys.exit(f"{entry['id']}: its record holds {record['id']} at {record['box']}, not {old}")
                number_before = min([0, *(c["cut"] for c in entry.get("cuts") or ())]) - 1
                shown = version(record, number_before)
                record["box"] = record["crop_box"] = box
                # What led to the first scan: its context picture, its scale and its image service.
                record.update(context_image=None, context_box=None, context_basis="page_photo")
                record.pop("source_scale", None)
                if record["source"].get("image_service"):
                    record["source"]["image_service"] = None
                record["image"] = media.local(leaf, [box[k] for k in "xywh"], edge=CROP_EDGE)
                record.update(tone.crop_tone(picture(record["image"])))
                record.update({k: v for k, v in facts.items() if k in record})
                record["source"] = {**record["source"], **{k: v for k, v in facts.items() if k in record["source"]}}
                records.add(entry["id"], packed(record).encode())
                places[entry["id"]] = (entry["record_place"], cuts[number], packed([shown]), packed([version(record, number_before - 1)]))
                if number not in hidden:
                    units.append([number, *(box[k] for k in "xywh"), *unit[5:]])
            page["units"] = units
            for rendered in render.glob("??/*.webp"):
                rendered.unlink()
            done += 1
            if done % 25 == 0:
                print(done, "pages", flush=True)
        if touched:
            if not pages:
                book.update({k: v for k, v in facts.items()})
            (out / "books" / file.name).write_bytes(zipped(book))
            shutil.copyfile(before / "books" / file.name, out / "back" / "books" / file.name)
    if left:
        sys.exit(f"{len(left)} pages are in no page list, e.g. {next(iter(left))}")
    images.flush()
    records.flush()
    write_catalogue(out / "records.sqlite", images.rows,
                    [(i, *new, *places[i][0], places[i][1], places[i][2]) for i, *new in records.rows])
    write_catalogue(out / "back" / "records.sqlite", [],
                    [(i, *places[i][0], *new, places[i][1], places[i][3]) for i, *new in records.rows])
    (out / "site.sql").write_text("".join(sql))
    (out / "back" / "site.sql").write_text("".join(back_sql))
    shutil.rmtree(render, ignore_errors=True)
    if covers:
        print(len(covers), "empty pages are not in the new scan and", "leave the page lists:" if hide else "keep their picture:", *covers)
    return {"pages": done, "crops": len(places), "boxes in D1": len(sql), "pictures": len(images.rows),
            "bytes": sum(f.stat().st_size for f in (out / "packs").iterdir())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("complete", "gather", "build"))
    parser.add_argument("moved", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--books", action="append", required=True, help="the books' key without the volume, `jiyun-song` for `jiyun-song:1` (repeatable)")
    parser.add_argument("--page", action="append", default=[], help="change this page only (repeatable)")
    parser.add_argument("--facts", type=Path, help="JSON: the new scan's attribution and shelf mark")
    parser.add_argument("--hide-empty", action="store_true",
                        help="leave the first scan's covers and blank leaves out of the page lists; `back/` shows them again")
    args = parser.parse_args()
    if args.step == "complete":
        print(json.dumps(complete(args.moved, args.before, args.books)))
        return
    if args.step == "gather":
        print(json.dumps(gather(args.moved, args.before, args.books)))
        return
    if args.out is None or args.out.exists():
        sys.exit("build writes the change into a new folder: name one that does not exist")
    facts = json.loads(args.facts.read_text()) if args.facts else {}
    corpus = Path(os.path.realpath(args.moved / "leaves")).parent
    print(json.dumps(build(args.moved, args.before, args.out, args.books, set(args.page), facts, corpus, args.hide_empty)))


if __name__ == "__main__":
    main()
