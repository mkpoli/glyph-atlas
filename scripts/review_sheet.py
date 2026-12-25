"""Draw a sheet of characters for someone to confirm, each with its place in the book.

    uv run python scripts/review_sheet.py items.json sheets/ [--per-sheet 12]

`items.json` is a list of
    {"n": "12", "now": "免", "to": "兔", "note": "...", "places": [
        {"page": "pianhai-npm-chenghua:223", "box": [x, y, w, h], "line": 15, "nth": 2, "id": "..."}]}

`page` is the page's key on the site and `box` is in that page's pixels. `to: null` proposes clearing the
label; leaving `to` out proposes nothing. Every place is drawn as the character, the text around it, and a
caption: book and 卷, page, then the line and which headword of the line it is, or the crop's id where the line
is not known. An item with neither is refused, because a reader could not find it in the book. `places.md`
lists the same places with a link to each page.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SITE = "https://glyphatlas.org"
PLACE_W, PICTURE_H, CAPTION_H, LABEL_W, COLUMNS = 470, 250, 118, 150, 2
FONTS = Path.home() / ".cache/ids-input/fonts"
PUNCTUATION = Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc")  # Jigmo has no full-width brackets


def split_title(title: str) -> tuple[str, str]:
    """The book with its 卷, and the edition without its holder: `書卷六（某年刊本，某館藏）` gives both."""
    found = re.match(r"^(.*[^（）])（((?:[^（）]|（[^（）]*）)*)）$", title)
    return (found[1], re.split(r"[，,]", found[2])[0]) if found else (title, "")


def caption(page: dict, place: dict) -> list[str]:
    """The lines under a picture. Raises when a reader could not find the character from them."""
    if not place.get("line") and not place.get("id"):
        raise ValueError(f"{place['page']}: give a line or a crop id, so the character can be found in the book")
    book, edition = split_title(page["document_title"])
    where = f"第{page['seq'] + 1}頁"
    if place.get("line"):
        where += f" 第{place['line']}行" + (f" 第{place['nth']}字頭" if place.get("nth") else "")
    else:
        where += f" {place['id']}"
    return [line for line in (book, edition, where) if line]


def around(box: list[int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The part of the page that shows the character with the text beside and below it."""
    x, y, w, h = box
    return (max(0, int(x - 1.1 * w)), max(0, int(y - 0.6 * h)),
            min(size[0], int(x + 2.1 * w)), min(size[1], int(y + 3.4 * h)))


def page_url(key: str) -> str:
    return f"{SITE}/pages/{urllib.parse.quote(key, safe='')}"


def fetch(path: str) -> bytes:
    request = urllib.request.Request(urllib.parse.urljoin(SITE, path), headers={"User-Agent": "glyph-atlas-review-sheet"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return reply.read()


class Pages:
    """Page records and pictures, each fetched once."""

    def __init__(self, get=fetch):
        self.get, self.records, self.pictures = get, {}, {}

    def record(self, key: str) -> dict:
        if key not in self.records:
            self.records[key] = json.loads(self.get(f"/atlas/pages/{urllib.parse.quote(key, safe='')}"))
        return self.records[key]

    def picture(self, key: str) -> Image.Image:
        if key not in self.pictures:
            page = self.record(key)
            if not page["image_url"]:
                raise ValueError(f"{key}: the site has no picture of this page")
            picture = Image.open(io.BytesIO(self.get(page["image_url"]))).convert("RGB")
            size = (page["width"] or picture.width, page["height"] or picture.height)
            if picture.size != size:
                picture = picture.resize(size, Image.Resampling.LANCZOS)
            self.pictures[key] = picture
        return self.pictures[key]


class Pen:
    """Writes text one character at a time in the first font that has it."""

    def __init__(self, files: list[Path]):
        from fontTools.ttLib import TTFont
        self.fonts = [(str(f), TTFont(f, fontNumber=0).getBestCmap()) for f in files]

    def width(self, text: str, size: int) -> int:
        return sum(size if ord(c) > 0x2E7F else size * 6 // 10 for c in text)

    def write(self, draw, at, text: str, size: int, fill: str) -> None:
        x, y = at
        for c in text:
            name = next((n for n, cmap in self.fonts if ord(c) in cmap), None)
            if name is None:
                raise ValueError(f"no font has U+{ord(c):04X}")
            draw.text((x, y), c, font=ImageFont.truetype(name, size), fill=fill)
            x += self.width(c, size)


def fit(picture: Image.Image, w: int, h: int) -> Image.Image:
    scale = min(w / picture.width, h / picture.height)
    return picture.resize((max(1, int(picture.width * scale)), max(1, int(picture.height * scale))),
                          Image.Resampling.LANCZOS)


def draw_item(item: dict, pages: Pages, pen: Pen, places: int) -> Image.Image:
    tile = Image.new("RGB", (places * PLACE_W + LABEL_W, PICTURE_H + CAPTION_H), "white")
    draw = ImageDraw.Draw(tile)
    for i, place in enumerate(item["places"]):
        page, picture, left = pages.record(place["page"]), pages.picture(place["page"]), i * PLACE_W
        x, y, w, h = place["box"]
        pad = max(2, w // 20)
        close = (max(0, x - pad), max(0, y - pad), min(picture.width, x + w + pad), min(picture.height, y + h + pad))
        tile.paste(fit(picture.crop(close), 235, PICTURE_H - 12), (left + 8, 6))
        tile.paste(fit(picture.crop(around(place["box"], picture.size)), 210, PICTURE_H - 12), (left + 250, 6))
        for row, line in enumerate(caption(page, place)):
            size = 26
            while pen.width(line, size) > PLACE_W - 16 and size > 12:
                size -= 1
            pen.write(draw, (left + 8, PICTURE_H + 4 + row * 34), line, size, "#111" if row != 1 else "#555")
    left = places * PLACE_W
    pen.write(draw, (left + 8, 6), str(item["n"]), 34, "#0040c0")
    if item.get("now"):
        pen.write(draw, (left + 20, 56), item["now"], 88, "#b00000")
    if "to" in item:
        if item["to"]:
            pen.write(draw, (left + 20, 158), item["to"], 88, "#087030")
        else:
            pen.write(draw, (left + 28, 186), "未識", 34, "#777")
    draw.rectangle((0, 0, tile.width - 1, tile.height - 1), outline="#bbb")
    return tile


def sheets(items: list[dict], pages: Pages, pen: Pen, per_sheet: int) -> list[Image.Image]:
    places = max(len(item["places"]) for item in items)
    out = []
    for start in range(0, len(items), per_sheet):
        tiles = [draw_item(item, pages, pen, places) for item in items[start:start + per_sheet]]
        columns = min(COLUMNS, len(tiles))
        rows = -(-len(tiles) // columns)
        sheet = Image.new("RGB", (columns * tiles[0].width, rows * tiles[0].height), "white")
        for i, tile in enumerate(tiles):
            sheet.paste(tile, (i // rows * tile.width, i % rows * tile.height))
        out.append(sheet)
    return out


def places_list(items: list[dict], pages: Pages) -> str:
    lines = []
    for item in items:
        for place in item["places"]:
            lines.append(f"- {item['n']}: {' '.join(caption(pages.record(place['page']), place))} {page_url(place['page'])}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("items", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--per-sheet", type=int, default=12)
    parser.add_argument("--font", type=Path, action="append", help="a font file; repeat for fallbacks")
    args = parser.parse_args()
    items, pages = json.loads(args.items.read_text()), Pages()
    fonts = args.font or sorted(FONTS.glob("*Jigmo*.ttf"), key=lambda f: f.name)
    if not items or args.per_sheet < 1 or not fonts:
        parser.error("nothing to draw" if not items else "--per-sheet must be at least 1" if fonts else f"no Jigmo fonts in {FONTS}; pass --font")
    pen = Pen(fonts + [f for f in [PUNCTUATION] if f.exists()])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "places.md").write_text(places_list(items, pages))
    for i, sheet in enumerate(sheets(items, pages, pen, args.per_sheet), 1):
        sheet.save(args.out / f"sheet-{i}.png")
        print(args.out / f"sheet-{i}.png")


if __name__ == "__main__":
    main()
