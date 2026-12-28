"""Cut published crops again in the boxes they have, for crops whose stored image is not their box.

    python scripts/atlas3/recut.py CROPS.json --out DIR [--rectangles | --redrawn | --joined]

CROPS.json lists crop ids. Each crop's stored image is compared with its box on the hosted page photo or
context cutout, scaled to the size that picture is stored at (`glyph_atlas.page_cut`):

- an image that is another part of the page is cut again, from the holder's image service where that gives the
  same picture at the page's full size, else from the hosted picture;
- an image that is right is left alone. With `--rectangles`, its record is written too where its `crop_box`
  or `image_size` is not the image's.

With `--redrawn`, each crop is cut in the box a reviewer drew on the site, which D1 holds until it is cut
(`publish.pending_boxes`); a crop with no such box is left alone. `publish.py` then settles the redraw: a lock
set on an earlier cut is released, one set with the new box stays.

With `--joined`, CROPS.json lists the pieces of characters that were cut apart, `{"keep": id, "retire": [ids]}`
each: the kept crop is cut in the box around all its pieces, and the others are retired and redirect to it. A
character is left alone when a piece is on another page, waits for a redrawn box, or is named twice, and when
the joined box covers the middle of a crop that is not a piece of it.

DIR gets `recut.sqlite`, the catalogue of crops cut again, with their images in `packs/`, `rectangles.sqlite`
with `--rectangles`, and `report.json`, a line per crop. The catalogues hold every crop at a revision below
any it can have, so they never speak for a label, a state, a style or a flag. Each names the crop and page
revisions it was made from (`based_on`), so `publish.py` refuses it once either has moved: after one is
published, make the other again. Nothing is sent: `publish.py` takes a catalogue, first with `--dry-run`.
Fetched pictures stay in `DIR/pictures`, so a stopped or repeated run reads them there.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

import httpx
from PIL import Image, ImageChops, ImageStat

from glyph_atlas.page_cut import cut, page_frame, scale_of
from glyph_atlas.tone import crop_tone

SITE = "https://glyphatlas.org"
OUT = Path(os.environ.get("ATLAS3_DIR") or Path(__file__).resolve().parents[2] / "work" / "atlas-v3") / "out"
PAGE = 1 << 24
#: Mean difference per channel under which two pictures are the same cut, stored twice.
SAME = 6
#: The difference from which they are different cuts. Between the two, blur from a reduced picture may be all of it.
OTHER = 15
#: The same between a holder's scan and the site's copy of it, whose colours and sharpness differ a little.
ALIKE = 25
UNITS = ("id", "origin", "character", "visual_group", "production", "category", "state", "revision", "quiz", "document",
         "style", "data")
#: Below every revision a crop can have: a catalogue at it speaks for nothing a review decides.
SILENT = -1
#: Fields a publication gives an entry itself.
OWN = ("slot", "cuts", "cut_at", "box_pending", "retired", "withdrawn")


def difference(a: Image.Image, b: Image.Image) -> float:
    b = b.convert("RGB").resize(a.size, Image.Resampling.BOX if b.width >= a.width else Image.Resampling.BICUBIC)
    return sum(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b)).mean) / 3


def inside(box, frame):
    return (box["x"] >= frame[0] and box["y"] >= frame[1] and box["x"] + box["w"] <= frame[0] + frame[2]
            and box["y"] + box["h"] <= frame[1] + frame[3])


def source_hash(entry, others, moved=False):
    """The checksum of the page image a crop is cut from, which its record names as `image_sha256`: one an
    earlier cut of the crop shares with another crop of the page. None for a crop that came as a file of its
    own, and for one whose record names the page image already, since `publish.py` tells a re-cut in the same
    box by another checksum; a crop `moved` to another box keeps that one."""
    shared = {e.get("image_sha256") for e in others if e["slot"] != entry["slot"] and not e.get("retired")}
    if entry.get("image_sha256") in shared:
        return entry["image_sha256"] if moved else None
    return next((h for c in reversed(entry.get("cuts") or ()) if (h := c.get("image_sha256")) and h in shared), None)


def picture_of(entry, page):
    """The hosted picture a crop can be cut from, and the part of the page it shows."""
    context = entry.get("context_box")
    if entry.get("context_image") and context:
        # A context box is in the source picture's pixels, which `source_scale` takes to the page's.
        sx, sy = entry.get("source_scale") or (1, 1)
        frame = (context["x"] / sx, context["y"] / sy, context["w"] / sx, context["h"] / sy)
        if inside(entry["box"], frame):
            return entry["context_image"], frame
    if page.get("photo"):
        return page["photo"], page_frame(page)
    raise ValueError("no hosted picture holds the box")


class Pictures:
    def __init__(self, folder):
        self.folder, self.last, self.silent = folder, defaultdict(float), set()
        folder.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "glyph-atlas-recut"})

    def read(self, url, suffix="webp"):
        path = self.folder / f"{hashlib.sha256(url.encode()).hexdigest()}.{suffix}"
        if path.exists():
            return path.read_bytes()
        host, error = httpx.URL(url).host, ""
        if host in self.silent:
            raise ValueError(f"{host} did not answer")
        for attempt in range(4):
            # Four pictures a second from the site, one a second from a holder.
            time.sleep(max(0, self.last[host] + (0.25 if url.startswith(SITE) else 1) - time.monotonic()))
            self.last[host] = time.monotonic()
            try:
                answer = self.client.get(url)
            except httpx.HTTPError as exc:
                error = f"{type(exc).__name__} from {host}"
            else:
                if answer.status_code == 200:
                    path.write_bytes(answer.content)
                    return answer.content
                error = f"{answer.status_code} from {host}"
                if answer.status_code not in (429, 500, 502, 503, 504):
                    break
            time.sleep(5 * (attempt + 1))
        else:
            # A host that failed every attempt is not asked again in this run.
            self.silent.add(host)
        raise ValueError(error)

    def image(self, url):
        return Image.open(io.BytesIO(self.read(url))).convert("RGB")

    def from_holder(self, page, box, hosted):
        """The box from the holder's image service at its full size, when that shows the hosted picture's
        glyph; else None and why not."""
        if not page.get("service"):
            return None, "no image service"
        service = page["service"].rstrip("/")
        try:
            info = json.loads(self.read(f"{service}/info.json", "json"))
            sx, sy = scale_of((info["width"], info["height"]), page_frame(page))
            # The margin comes with the region, as `cut` would take it from the whole page.
            size = max(box["w"], box["h"]) * 0.08
            left, top = max(0, int((box["x"] - size) * sx)), max(0, int((box["y"] - size) * sy))
            right = min(info["width"], int((box["x"] + box["w"] + size) * sx))
            bottom = min(info["height"], int((box["y"] + box["h"] + size) * sy))
            image = self.image(f"{service}/{left},{top},{right - left},{bottom - top}/full/0/default.jpg")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            return None, str(exc)[:120]
        if (far := difference(hosted, image)) > ALIKE:
            return None, f"differs from the hosted picture by {far:.0f}"
        return image, None


def joined_box(entries):
    """The box around the pieces of one character."""
    x, y = (min(e["box"][k] for e in entries) for k in "xy")
    right, bottom = (max(e["box"][k] + e["box"][side] for e in entries) for k, side in ("xw", "yh"))
    return {"x": x, "y": y, "w": right - x, "h": bottom - y}


def joins(groups, crops, bundles):
    """The kept crops and their joined boxes, and what stands against each character left alone, by its kept crop.

    `crops` holds the integer id of each published crop, `bundles` its page."""
    boxes, refused, named = {}, {}, defaultdict(int)
    for group in groups:
        for text in (group["keep"], *group["retire"]):
            named[text] += 1
    for group in groups:
        keep, texts = group["keep"], [group["keep"], *group["retire"]]
        if not group["retire"]:
            refused[keep] = "nothing to join"
        elif any(named[t] > 1 for t in texts):
            refused[keep] = "a piece is named twice"
        elif missing := [t for t in texts if t not in crops]:
            refused[keep] = f"not published: {missing[0]}"
        elif len({crops[t] // PAGE for t in texts}) > 1:
            refused[keep] = "pieces on several pages"
        else:
            entries = {e["slot"]: e for e in bundles[crops[keep] // PAGE]["crops"]}
            pieces = [entries[crops[t] % PAGE] for t in texts]
            if any(p.get("box_pending") or not p.get("box") for p in pieces):
                refused[keep] = "a piece waits for a redrawn box or has none"
                continue
            box = joined_box(pieces)
            covered = [e["id"] for e in entries.values() if e.get("box") and not e.get("retired") and e["id"] not in texts
                       and inside({"x": e["box"]["x"] + e["box"]["w"] / 2, "y": e["box"]["y"] + e["box"]["h"] / 2, "w": 0, "h": 0},
                                  (box["x"], box["y"], box["w"], box["h"]))]
            if covered:
                refused[keep] = f"the joined box covers {covered[0]}"
            else:
                boxes[keep] = box
    return boxes, refused


def catalogue(path, rows, media, based, redirects=()):
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute(f"CREATE TABLE units({','.join(UNITS)})")
    db.execute("CREATE TABLE media(key TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, size INTEGER NOT NULL, "
               "content_type TEXT NOT NULL)")
    db.executemany(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})", rows)
    db.executemany("INSERT INTO media VALUES(?,?,?,?,'image/webp')", media)
    db.execute("CREATE TABLE based_on(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, page_rev INTEGER NOT NULL)")
    db.executemany("INSERT INTO based_on VALUES(?,?,?)", [(row[0], *based[row[0]]) for row in rows])
    if redirects:
        db.execute("CREATE TABLE unit_redirects(id TEXT PRIMARY KEY, target TEXT NOT NULL)")
        db.executemany("INSERT INTO unit_redirects VALUES(?,?)", redirects)
    db.commit()
    db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("crops", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rectangles", action="store_true")
    mode.add_argument("--redrawn", action="store_true")
    mode.add_argument("--joined", action="store_true")
    args = parser.parse_args()
    ids = sqlite3.connect(f"file:{OUT / 'mirror.sqlite'}?mode=ro", uri=True)
    atlas = sqlite3.connect(f"file:{OUT / 'atlas.sqlite'}?mode=ro", uri=True)
    atlas.row_factory = sqlite3.Row
    codes = {(f, c): k for f, c, k in atlas.execute("SELECT field, code, key FROM codes")}
    pictures = Pictures(args.out / "pictures")
    by_page = defaultdict(list)
    report, recut, rectangles, packed, places, based, retiring = [], [], [], bytearray(), {}, {}, defaultdict(list)

    def name(table, column, key):
        row = atlas.execute(f"SELECT {column} FROM {table} WHERE id=?", (key,)).fetchone()
        return row and row[0]

    asked = json.loads(args.crops.read_text())
    groups = asked if args.joined else []
    for text in dict.fromkeys(t for g in groups for t in (g["keep"], *g["retire"])) if args.joined else dict.fromkeys(asked):
        row = ids.execute("SELECT id FROM ids WHERE text=?", (text,)).fetchone()
        crop = row and atlas.execute("SELECT * FROM crops WHERE id=?", row).fetchone()
        if crop:
            by_page[crop["id"] // PAGE].append((text, crop))
        else:
            report.append({"id": text, "result": "not published"})
    # A crop taking a new box is cut whatever its picture shows.
    redraw, drawn = args.redrawn or args.joined, {}
    if args.redrawn:
        from publish import pending_boxes
        drawn = pending_boxes([crop["id"] for crops in by_page.values() for _, crop in crops])

    def bundle_of(pid):
        return json.loads(gzip.decompress((OUT / "pages" / f"{pid}-{name('pages', 'rev', pid)}.json.gz").read_bytes()))

    joined, refused, redirects = {}, {}, {}
    if args.joined:
        joined, refused = joins(groups, {t: crop["id"] for crops in by_page.values() for t, crop in crops},
                                {pid: bundle_of(pid) for pid in by_page})
        redirects = {t: g["keep"] for g in groups if g["keep"] in joined for t in g["retire"]}
        kept = {g["keep"] for g in groups}
        # A piece of a character left alone has no line of its own; the kept crop's line says why.
        by_page = {pid: rows for pid, crops in by_page.items() if (rows := [c for c in crops if c[0] in kept or c[0] in redirects])}
    for n, (pid, crops) in enumerate(sorted(by_page.items()), 1):
        rev = name("pages", "rev", pid)
        bundle = bundle_of(pid)
        page, entries = bundle["page"] or {}, {e["slot"]: e for e in bundle["crops"]}
        for text, crop in crops:
            entry, line, moved = entries[crop["id"] % PAGE], {"id": text, "crop": crop["id"], "page": bundle["key"]}, False
            report.append(line)
            if args.redrawn:
                if crop["id"] not in drawn:
                    line["result"] = "no redrawn box"
                    continue
                moved = entry.get("box") != drawn[crop["id"]]
                entry = {k: v for k, v in entry.items() if k != "box_pending"} | {"box": drawn[crop["id"]]}
            if text in refused:
                line["result"] = f"left alone: {refused[text]}"
                continue
            if text in redirects:
                # Written once its character has its picture.
                line |= {"result": "retired", "for": redirects[text]}
                based[text] = (crop["revision"], rev)
                retiring[redirects[text]].append((
                    text, "retired", None, None, None, None, None, crop["revision"], crop["quiz"], name("books", "key", crop["book"]),
                    None, json.dumps({"page_id": bundle["key"]}, ensure_ascii=False)))
                continue
            if args.joined:
                moved, entry = True, {**entry, "box": joined[text]}
            if entry.get("box_pending") or not entry.get("box"):
                line["result"] = "waits for a redrawn box" if entry.get("box") else "no box"
                continue
            try:
                url, frame = picture_of(entry, page)
                picture, stored = pictures.image(SITE + url), pictures.image(SITE + entry["image"])
                bare, framed = cut(picture, frame, entry["box"], (0, 0)), cut(picture, frame, entry["box"])
            except (ValueError, OSError) as exc:
                line["result"] = f"unreadable: {exc}"
                continue
            line["scale"] = round(scale_of(picture.size, frame)[0], 4)
            line["difference"] = round(min(difference(stored, bare), difference(stored, framed)), 1)
            scale = entry.get("source_scale") or [1, 1]
            data = {k: v for k, v in entry.items() if k not in OWN}
            data |= {"page_id": bundle["key"], "crop_box": {k: entry["box"][k] * scale[i % 2] for i, k in enumerate("xywh")}}
            if line["difference"] <= SAME and not redraw:
                line["result"] = "image right"
                data["image_size"] = list(stored.size)
                if not any(data[k] != entry.get(k) for k in ("crop_box", "image_size")):
                    continue
                target = rectangles
            elif line["difference"] < OTHER and not redraw:
                line["result"] = "unclear, left alone"
                continue
            else:
                image, why = pictures.from_holder(page, entry["box"], framed)
                line |= {"result": "cut again", "from": "holder" if image else "hosted picture", **({"why": why} if why else {})}
                out = io.BytesIO()
                (image or framed).save(out, "WEBP", quality=88, method=4)
                key = hashlib.sha256(out.getvalue()).hexdigest()
                if args.redrawn and not moved and entry["image"] == f"/atlas/media/{key}.webp":
                    line["result"] = "already cut in the redrawn box"
                    continue
                if key not in places:
                    places[key] = (len(packed), len(out.getvalue()))
                    packed += out.getvalue()
                data |= {"image": f"/atlas/media/{key}.webp", "image_sha256": source_hash(entry, bundle["crops"], moved) or key,
                         **crop_tone(io.BytesIO(out.getvalue()))}
                # `encodings` are other files of the image being replaced.
                for field in ("image_place", "encodings"):
                    data.pop(field, None)
                line |= {"was": entry["image"], "image": data["image"], "size": data["image_size"]}
                target = recut
            based[text] = (crop["revision"], rev)
            target.append((
                text, "local", name("graphemes", "text", crop["char"]), codes.get(("visual_group", crop["visual_group"])),
                name("productions", "key", crop["production"]), codes.get(("category", crop["category"])),
                codes.get(("state", crop["state"])), SILENT, crop["quiz"], name("books", "key", crop["book"]),
                codes.get(("style", crop["style"])), json.dumps(data, ensure_ascii=False)))
        if n % 25 == 0:
            print(f"{n} of {len(by_page)} pages", flush=True)
    pack = f"packs/{hashlib.sha256(packed).hexdigest()}.bin"
    if recut:
        (args.out / "packs").mkdir(exist_ok=True)
        (args.out / pack).write_bytes(packed)
    # A piece goes only when the character it belongs to was cut.
    done = {row[0] for row in recut}
    for line in report:
        if line.get("for") and line["for"] not in done:
            line["result"] = "left alone: its character could not be cut"
    recut += [row for keep in done for row in retiring[keep]]
    catalogue(args.out / "recut.sqlite", recut, [(k, pack, at, size) for k, (at, size) in places.items()], based,
              [(t, keep) for t, keep in redirects.items() if keep in done])
    if args.rectangles:
        catalogue(args.out / "rectangles.sqlite", rectangles, [], based)
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    counts = defaultdict(int)
    for line in report:
        counts[line["result"].split(":")[0] + (f" from the {line['from']}" if "from" in line else "")] += 1
    print(json.dumps(counts, ensure_ascii=False), f"{len(places)} images, {len(packed) / 1e6:.2f} MB;",
          f"{len(rectangles)} records with another rectangle")


if __name__ == "__main__":
    main()
