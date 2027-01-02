"""Attach new corpus cuts to their source scans as part of publication."""

import gzip
import json
import subprocess
import zlib
from pathlib import Path

import unlisted
from corpus_pages import _clean_box, fnv1a_shard
from page_volumes import PICTURE, write

CORPUS = "corpus-pages/books"
MIXED = "mixed-pages"


def facts(record, place):
    source = record["source"]
    item = {key: record[key] for key in ("box", "role", "source_damage", "image", "image_size", "tone") if record.get(key)}
    return dict(item, uid=record.get("id"), document=source.get("document_id"), page=source["page_id"],
                line_id=source.get("line_id"), place=place)


def read(key):
    raw = unlisted.rclone("cat", f"{unlisted.LISTS}/{key}.json.gz")
    if not raw:
        raise ValueError(f"missing {key}.json.gz")
    return json.loads(gzip.decompress(raw))


def require_store(remote, bucket):
    target = f"{remote}:{bucket}/v3"
    if unlisted.LISTS != target:
        raise SystemExit(f"page list store {unlisted.LISTS} differs from upload destination {target}")


def check_key(book):
    if not book or "/" in book or "\\" in book or book in (".", ".."):
        raise ValueError(f"invalid book key {book!r}")


def check_scan(scan, item):
    box = _clean_box(item["box"])
    if not box or not any(scan.get(k) for k in PICTURE):
        raise ValueError(f"missing image or invalid box on {item['page']}")
    x, y, w, h = box
    if not (0 <= x < x + w <= scan["width"] and 0 <= y < y + h <= scan["height"]):
        raise ValueError(f"crop {item['id']} outside {item['page']}")
    return box


def mixed_book(book, cuts):
    key = f"{MIXED}/{book}"
    # Only a successful listing can distinguish a first attachment from a failed read.
    names = unlisted.rclone("lsf", f"{unlisted.LISTS}/{MIXED}", "--files-only").decode().splitlines()
    data = read(key) if f"{book}.json.gz" in names else {"document": book, "pages": {}}
    if data["document"] != book:
        raise ValueError(f"wrong document for {book}")
    pages = data["pages"]
    listed = {row["id"]: (page, row) for page, rows in pages.items() for row in rows}
    changed = False
    for item in cuts:
        page, cid = item["page"], item["id"]
        if cid in listed:
            old_page, old = listed[cid]
            if old_page != page or old["place"] != item["place"] or old["cut"] != 0 or old["box"] != item["box"]:
                raise ValueError(f"conflicting entry for {cid} on {page}")
            continue
        # Revision zero asks the Worker to compare the immutable record pointer.
        row = {k: v for k, v in item.items() if k != "page"}
        pages.setdefault(page, []).append(dict(row, cut=0, rev=0))
        changed = True
    if changed:
        for rows in pages.values():
            rows.sort(key=lambda row: (row.get("line_id") or "", row["id"]))
        yield key, data


def corpus_books(plan):
    """Attach to the filed volume and, for a shared scan, to the volume the page opens."""
    maps, changes = {}, {}
    for book, cuts in plan.items():
        for item in cuts:
            page = item["page"]
            shard = fnv1a_shard(page)
            if shard not in maps:
                maps[shard] = read(f"corpus-pages/map/{shard}")
            home = maps[shard].get(page)
            if not home or unlisted.stem(home) != unlisted.stem(book) or page.startswith("corpus:"):
                raise ValueError(f"{page} does not open in {book}")
            changes.setdefault(book, []).append(("units", item))
            if home != book:
                changes.setdefault(home, []).append(("others", item))
    for book, entries in changes.items():
        check_key(book)
        key = f"{CORPUS}/{book}"
        data = read(key)
        pages = {p["id"]: p for p in data["pages"]}
        if data["document"] != book or len(pages) != len(data["pages"]):
            raise ValueError(f"invalid list for {book}")
        listed = {row[0]: (pid, field, row[1:5]) for pid, p in pages.items()
                  for field in ("units", "others") for row in p.get(field, [])}
        changed = False
        for field, item in entries:
            page, cid = item["page"], item["id"]
            scan = pages[page]
            box = check_scan(scan, item)
            if cid in listed:
                if listed[cid] != (page, field, box):
                    raise ValueError(f"conflicting entry for {cid} on {page}")
                continue
            row = [cid, *box, item["line_id"]]
            if item.get("role") or item.get("source_damage"):
                row.append(item.get("role"))
            if item.get("source_damage"):
                row.append(item["source_damage"])
            scan.setdefault(field, []).append(row)
            changed = True
        if changed:
            yield key, data


def update(plan, run, upload=None):
    try:
        corpus = {}
        for book, entry in plan.items():
            check_key(book)
            if entry["mixed"]:
                for key, data in mixed_book(book, entry["cuts"]):
                    if upload:
                        send(run, key, data, upload)
            else:
                corpus[book] = entry["cuts"]
        for key, data in corpus_books(corpus):
            if upload:
                send(run, key, data, upload)
    except (OSError, EOFError, zlib.error, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        action = "repair the list and rerun --finish" if upload else "prepare the page list first, nothing published"
        raise SystemExit(f"cannot attach cuts to their scans: {exc}, {action}") from exc


def send(run, key, data, upload):
    path = run / f"{key}.json.gz"
    write(path, data)
    upload([path], f"v3/{key.rsplit('/', 1)[0]}/")
    if read(key) != data:
        raise ValueError(f"page list changed during delivery of {key}")


def prepare(run: Path, ids, allocated, records, page_facts):
    if not records or not allocated:
        return
    plan, scans = {}, {}
    for uid, record in records.items():
        row = ids.execute("SELECT id FROM ids WHERE text=?", (uid,)).fetchone()
        if not row or row[0] not in allocated:
            continue
        cid = row[0]
        book, bid = ids.execute("SELECT b.key,b.id FROM pages p JOIN books b ON b.id=p.book WHERE p.id=?",
                                (cid >> 24,)).fetchone()
        if record["uid"] != uid or record["document"] != book:
            raise SystemExit(f"wrong record or book for {uid}, nothing published")
        if book not in plan:
            mixed = ids.execute("SELECT 1 FROM pages WHERE book=? AND key NOT LIKE 'corpus:%' LIMIT 1", (bid,)).fetchone()
            plan[book] = {"mixed": bool(mixed), "cuts": []}
        item = {k: v for k, v in record.items() if k not in ("uid", "document")}
        item["id"] = cid
        if plan[book]["mixed"]:
            page = item["page"]
            if page not in scans:
                pid = ids.execute("SELECT id FROM pages WHERE book=? AND key=? AND key NOT LIKE 'corpus:%'", (bid, page)).fetchone()
                scans[page] = pid and page_facts(pid[0])
            scan = scans[page]
            if not scan or scan["id"] != page or scan["document"] != book:
                raise SystemExit(f"missing physical page {page} in {book}, nothing published")
            try:
                check_scan(scan, item)
            except (ValueError, KeyError, TypeError) as exc:
                raise SystemExit(f"{page}: {exc}, nothing published") from exc
        plan[book]["cuts"].append(item)
    if plan:
        update(plan, run)
        (run / "page-cuts.json").write_text(json.dumps(plan, ensure_ascii=False))


def deliver(run: Path, upload):
    update(json.loads((run / "page-cuts.json").read_text()), run, upload)
