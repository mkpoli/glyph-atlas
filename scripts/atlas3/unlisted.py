"""Published characters that no page of their book shows.

    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/unlisted.py             # every book
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/unlisted.py yupian-yuan # a book, all its volumes

A corpus book's pages come from its page list on R2 (`v3/corpus-pages/books/`, `corpus_pages.py`), and the corpus cuts of
a book with collected scans from `v3/mixed-pages/` (`mixed_pages.py`). Both are uploaded apart from the publication of the
crops. A crop in no list is live and countable, yet its page does not show it. publish.py runs this for the books it
touched. Read only: the published bundles here, the lists and a few records of each book with a gap from the stores.
"""

from __future__ import annotations

import gzip
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(os.environ.get("ATLAS3_DIR", str(Path(__file__).resolve().parents[2] / "work" / "atlas-v3"))).resolve()
OUT = HERE / "out"
BUCKET = os.environ.get("ATLAS3_BUCKET", "glyph-atlas")
# Page lists are replaced under their names, so they stay in R2; a record pack may be in either store (docs/file-storage.md).
LISTS = f"{os.environ.get('ATLAS3_R2_REMOTE', 'r2')}:{BUCKET}/v3"
PACKS = f"{os.environ.get('ATLAS_BOTH_REMOTE', 'atlasfiles')}:{BUCKET}"
KINDS = ("corpus-pages/books", "mixed-pages")
LOOKS = 8
WAIT = 120      # seconds; a publish holds its lock meanwhile


def stem(key: str) -> str:
    """A book's key without its volume: `yupian-yuan:14` belongs to `yupian-yuan`."""
    book, _, volume = key.rpartition(":")
    return book if book and volume.isdigit() else key


def rclone(*args: str) -> bytes:
    return subprocess.run(["rclone", *args], capture_output=True, check=True, timeout=WAIT).stdout


def fetch_lists(stems: set[str] | None, folder: Path) -> list[dict]:
    """The page lists of these books, or of every book. A book without a list is left out."""
    lists = []
    for kind in KINDS:
        names = rclone("lsf", f"{LISTS}/{kind}").decode().split("\n")
        wanted = [name for name in names if name.endswith(".json.gz") and (stems is None or stem(name.removesuffix(".json.gz")) in stems)]
        if wanted:
            (folder / "names").write_text("\n".join(wanted) + "\n")
            rclone("copy", f"{LISTS}/{kind}", str(folder / kind), "--files-from-raw", str(folder / "names"))
            lists += [json.loads(gzip.decompress((folder / kind / name).read_bytes())) for name in wanted]
    return lists


def numbers(book: dict) -> set[int]:
    """The crops a page list or a mixed book's index shows."""
    if isinstance(book["pages"], dict):
        return {item["id"] for items in book["pages"].values() for item in items}
    return {unit[0] for page in book["pages"] for unit in page["units"]}


def fetch_record(place: list) -> dict:
    name, offset, size = place
    # rclone prints nothing for an object the stores do not hold.
    return json.loads(rclone("cat", f"{PACKS}/{name}", "--offset", str(offset), "--count", str(size)) or b"{}")


def unlisted(atlas: sqlite3.Connection, bundles: Path, lists: Callable[[], Iterable[dict]], stems: set[str] | None = None,
             record: Callable[[list], dict] = fetch_record) -> dict[str, tuple[int, int, int, int]]:
    """By book: its published characters in no page list, all its published characters, and how many of the first were
    looked at and found cut from a page.

    A book whose looked-at characters are all loose pictures is left out: it has no page to show them on.
    """
    published: dict[str, dict[int, list]] = {}
    for page, rev, key in atlas.execute("SELECT p.id, p.rev, b.key FROM pages p JOIN books b ON b.id=p.book WHERE p.rev>0 ORDER BY p.id"):
        book = stem(key)
        if stems is not None and book not in stems:
            continue
        for entry in json.loads(gzip.decompress((bundles / f"{page}-{rev}.json.gz").read_bytes()))["crops"]:
            if entry.get("record_place") and not entry.get("retired"):
                published.setdefault(book, {})[(page << 24) + entry["slot"]] = entry["record_place"]
    if not published:
        return {}
    listed = set().union(*map(numbers, lists()))
    gaps = {}
    with ThreadPoolExecutor(8) as pool:
        for book, places in published.items():
            gap = [places[number] for number in places if number not in listed]
            looked = gap[::max(1, -(-len(gap) // LOOKS))]
            if found := sum(map(on_page, pool.map(record, looked))):
                gaps[book] = (len(gap), len(places), len(looked), found)
    return gaps


def on_page(record: dict) -> bool:
    return bool(record.get("box") and (record.get("source") or {}).get("page_id"))


def lines(gaps: dict[str, tuple[int, int, int, int]]) -> list[str]:
    return [f"{book}: {gap:,} of {total:,} published characters stand in no page list ({found} of {looked} looked at were cut from a page)"
            for book, (gap, total, looked, found) in sorted(gaps.items(), key=lambda row: -row[1][0])]


def survey(atlas: sqlite3.Connection, stems: set[str] | None = None) -> dict[str, tuple[int, int, int, int]]:
    with tempfile.TemporaryDirectory() as folder:
        return unlisted(atlas, OUT / "pages", lambda: fetch_lists(stems, Path(folder)), stems)


def warn(atlas: sqlite3.Connection, runs: Iterable[Path]) -> None:
    """After a publish, name the books it touched whose pages miss characters. It never fails the publish."""
    try:
        pages = sorted({int(file.name.partition("-")[0]) for run in runs for file in (run / "pages").glob("*.json.gz")})
        keys = {row[0] for page in pages for row in atlas.execute("SELECT b.key FROM pages p JOIN books b ON b.id=p.book WHERE p.id=?", (page,))}
        found = lines(survey(atlas, {stem(key) for key in keys})) if keys else []
    except Exception as error:  # noqa: BLE001 -- the publish is done; a check of it must not make it look failed
        print(f"WARNING: the page lists could not be checked ({error}); run scripts/atlas3/unlisted.py", flush=True)
        return
    for line in found:
        print(f"WARNING: {line}; build and upload its list (scripts/atlas3/corpus_pages.py, or mixed_pages.py for a book "
              "with collected scans)", flush=True)


def main() -> None:
    atlas = sqlite3.connect(f"file:{OUT / 'atlas.sqlite'}?mode=ro", uri=True)
    found = lines(survey(atlas, {stem(key) for key in sys.argv[1:]} or None))
    print("\n".join(found) or "every published character of a page stands in a page list")


if __name__ == "__main__":
    main()
