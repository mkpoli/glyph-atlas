"""Draw a sheet of characters for someone to confirm, each with its place in the book.

    uv run python scripts/review_sheet.py items.json sheets/ [--per-sheet 12]

`items.json` is a list of
    {"n": "88", "now": "免", "to": "兔", "found": "dot at the right leg in both prints", "places": [
        {"page": "pianhai-npm-chenghua:222", "box": [x, y, w, h], "line": 15, "nth": 2, "id": "...",
         "reading": "他故切", "gloss": "毛可為筆"}]}

One place is one picture. `page` is the page's key on the site and `box` is in that page's pixels. `line`
counts from the right and `nth` counts the headwords of the line, both from 1; `id` is the crop's id.
`reading` is the 反切 or 音 and `gloss` the rest of the entry, both as printed in that edition, because two
printings can differ. `to: null` proposes clearing the label; leaving `to` out proposes nothing. `found`
is what is known so far.

Under every picture stand the book with its 卷, the edition, the page, line and headword, the 反切, the 釋文
and the page's address. A place with neither a line nor a crop id, or with neither a reading nor a gloss, is
refused: a reader could not find or judge the character. An entry that has no text of its own says so in
`gloss`. `places.md` repeats all of it as text with links.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from glyph_atlas.net import download

SITE = "https://glyphatlas.org"
PLACE_W, PICTURE_H, LABEL_W, COLUMNS, LINE_H = 470, 250, 150, 2, 32
FONTS = Path.home() / ".cache/ids-input/fonts"
PUNCTUATION = Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc")  # Jigmo has no full-width brackets


def split_title(title: str) -> tuple[str, str]:
    """The book with its 卷, and the edition without its holder: `書卷六（某年刊本，某館藏）` gives both."""
    found = re.match(r"^(.*[^（）])（((?:[^（）]|（[^（）]*）)*)）$", title)
    return (found[1], re.split(r"[，,]", found[2])[0]) if found else (title, "")


def caption(page: dict, place: dict) -> list[str]:
    """The lines under a picture. Raises when a reader could not find or judge the character from them."""
    if not place.get("line") and not place.get("id"):
        raise ValueError(f"{place['page']}: give a line or a crop id, so the character can be found in the book")
    if not place.get("reading") and not place.get("gloss"):
        raise ValueError(f"{place['page']}: give the entry's 反切 or 釋文, so the character can be judged")
    book, edition = split_title(page["document_title"])
    where = f"第{page['seq'] + 1}頁"
    if place.get("line"):
        where += f" 第{place['line']}行" + (f" 第{place['nth']}字頭" if place.get("nth") else "")
    else:
        where += f" {place['id']}"
    text = (f"反切：{place['reading']}" if place.get("reading") else "", f"釋文：{place['gloss']}" if place.get("gloss") else "")
    return [line for line in (book, edition, where, *text, page_url(place["page"])) if line]


def wrap(line: str, size: int, width: int) -> list[str]:
    rows, row = [], ""
    for c in characters(line):
        if row and text_width(row + c, size) > width:
            rows, row = [*rows, row], ""
        row += c
    return [*rows, row]


def is_selector(c: str) -> bool:
    return "\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef"


def characters(text: str) -> list[str]:
    """The characters of a text, each with the variation selector that follows it."""
    out: list[str] = []
    for c in text:
        if out and is_selector(c):
            out[-1] += c
        else:
            out.append(c)
    return out


def text_width(text: str, size: int) -> int:
    return sum(size if ord(c[0]) > 0x2E7F else size * 11 // 20 for c in characters(text))


def around(box: list[int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The part of the page that shows the character with the text beside and below it."""
    x, y, w, h = box
    return (max(0, int(x - 1.1 * w)), max(0, int(y - 0.6 * h)),
            min(size[0], int(x + 2.1 * w)), min(size[1], int(y + 3.4 * h)))


def page_url(key: str) -> str:
    return f"{SITE}/pages/{urllib.parse.quote(key, safe=':')}"


def fetch(path: str) -> bytes:
    """What the site, or the holder a page's picture is linked from, answers; a holder is asked at its own pace."""
    url = urllib.parse.urljoin(SITE, path)
    with tempfile.TemporaryDirectory() as folder:
        return download(url, Path(folder) / "reply", pause=0 if url.startswith(f"{SITE}/") else None, timeout=60).read_bytes()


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
    """Writes text one character at a time in the first font that has it. A variation sequence needs a font that
    maps the sequence, and Pillow's Raqm layout to choose its glyph."""

    def __init__(self, files: list[Path]):
        from fontTools.ttLib import TTFont
        self.fonts = []
        for f in files:
            cmap = TTFont(f, fontNumber=0)["cmap"]
            sequences = {chr(base) + chr(selector) for table in cmap.tables if table.format == 14
                         for selector, pairs in table.uvsDict.items() for base, _ in pairs}
            self.fonts.append((str(f), {chr(point) for point in cmap.getBestCmap()} | sequences))

    def write(self, draw, at, text: str, size: int, fill: str) -> None:
        x, y = at
        for c in characters(text):
            name = next((n for n, held in self.fonts if c in held), None)
            if name is None:
                raise ValueError(f"no font has {' '.join(f'U+{ord(p):04X}' for p in c)}")
            if len(c) > 1 and not features.check("raqm"):
                raise ValueError("Pillow lacks Raqm, which a variation sequence needs")
            draw.text((x, y), c, font=ImageFont.truetype(name, size), fill=fill)
            x += text_width(c, size)


def fit(picture: Image.Image, w: int, h: int) -> Image.Image:
    scale = min(w / picture.width, h / picture.height)
    return picture.resize((max(1, int(picture.width * scale)), max(1, int(picture.height * scale))),
                          Image.Resampling.LANCZOS)


def rows_under(page: dict, place: dict) -> list[tuple[str, int]]:
    return [(row, size) for line in caption(page, place)
            for size in [15 if line.startswith(SITE) else 24] for row in wrap(line, size, PLACE_W - 20)]


def label(text: str) -> tuple[int, list[str]]:
    """The size and rows a label is written in: one character large, a description small enough for its column."""
    return (88, [text]) if len(characters(text)) == 1 else (40, wrap(text, 40, LABEL_W - 28))


def label_rows(item: dict) -> list[tuple[int, int, str, int, str]]:
    """Every row of the label column: left, top, text, size and colour. The new label starts below the old one."""
    out, top = [(8, 6, str(item["n"]), 34, "#0040c0")], 56
    if item.get("now"):
        size, rows = label(item["now"])
        out += [(20, top + i * (size + 4), row, size, "#b00000") for i, row in enumerate(rows)]
        top += len(rows) * (size + 4) + 10
    if item.get("to"):
        size, rows = label(item["to"])
        out += [(20, max(158, top) + i * (size + 4), row, size, "#087030") for i, row in enumerate(rows)]
    elif "to" in item:
        out.append((28, max(158, top) + 28, "未識", 34, "#777"))
    return out


def tile_height(item: dict, pages: Pages) -> int:
    under = max((len(rows_under(pages.record(p["page"]), p)) for p in item["places"]), default=0)
    return max(PICTURE_H + 12 + under * LINE_H, *(top + size + size // 3 for _, top, _, size, _ in label_rows(item)))


def draw_item(item: dict, pages: Pages, pen: Pen, places: int, height: int) -> Image.Image:
    tile = Image.new("RGB", (places * PLACE_W + LABEL_W, height), "white")
    draw = ImageDraw.Draw(tile)
    for i, place in enumerate(item["places"]):
        page, picture, left = pages.record(place["page"]), pages.picture(place["page"]), i * PLACE_W
        x, y, w, h = place["box"]
        pad = max(2, w // 20)
        close = (max(0, x - pad), max(0, y - pad), min(picture.width, x + w + pad), min(picture.height, y + h + pad))
        tile.paste(fit(picture.crop(close), 235, PICTURE_H - 12), (left + 8, 6))
        tile.paste(fit(picture.crop(around(place["box"], picture.size)), 210, PICTURE_H - 12), (left + 250, 6))
        for row, (line, size) in enumerate(rows_under(page, place)):
            pen.write(draw, (left + 8, PICTURE_H + 4 + row * LINE_H), line, size, "#111")
    left = places * PLACE_W
    for x, y, text, size, fill in label_rows(item):
        pen.write(draw, (left + x, y), text, size, fill)
    draw.rectangle((0, 0, tile.width - 1, tile.height - 1), outline="#bbb")
    return tile


def sheets(items: list[dict], pages: Pages, pen: Pen, per_sheet: int) -> list[Image.Image]:
    places = max(len(item["places"]) for item in items)
    out = []
    for start in range(0, len(items), per_sheet):
        chosen = items[start:start + per_sheet]
        height = max(tile_height(item, pages) for item in chosen)
        tiles = [draw_item(item, pages, pen, places, height) for item in chosen]
        columns = min(COLUMNS, len(tiles))
        rows = -(-len(tiles) // columns)
        sheet = Image.new("RGB", (columns * tiles[0].width, rows * tiles[0].height), "white")
        for i, tile in enumerate(tiles):
            sheet.paste(tile, (i // rows * tile.width, i % rows * tile.height))
        out.append(sheet)
    return out


def change(item: dict) -> str:
    """The label an item has and the one it proposes, as far as it names them."""
    parts = [item["now"]] if item.get("now") else []
    if "to" in item:
        parts.append(f"→ {item['to'] or '未識'}")
    return " ".join(parts)


def places_list(items: list[dict], pages: Pages) -> str:
    lines = []
    for item in items:
        lines.append(f"- {item['n']}: {change(item)}" if change(item) else f"- {item['n']}")
        if item.get("found"):
            lines.append(f"  - {item['found']}")
        lines += [f"  - {' · '.join(caption(pages.record(place['page']), place))}" for place in item["places"]]
    return "\n".join(lines) + "\n"


def save(out: Path, places: str, drawn: list[Image.Image]) -> list[Path]:
    """Write the list and its sheets, and remove the sheets a longer run left behind."""
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / f"sheet-{i}.png" for i in range(1, len(drawn) + 1)]
    for path, sheet in zip(paths, drawn, strict=True):
        sheet.save(path)
    (out / "places.md").write_text(places)
    for old in out.glob("sheet-*.png"):
        if re.fullmatch(r"sheet-\d+\.png", old.name) and old not in paths:
            old.unlink()
    return paths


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
    for path in save(args.out, places_list(items, pages), sheets(items, pages, pen, args.per_sheet)):
        print(path)


if __name__ == "__main__":
    main()
