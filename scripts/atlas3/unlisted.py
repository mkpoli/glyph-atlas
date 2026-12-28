"""Published characters that no page of their book shows.

    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/unlisted.py             # every book
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/unlisted.py yupian-yuan # a book, all its volumes

A corpus book's pages come from its page list on R2 (`v3/corpus-pages/books/`, `corpus_pages.py`), which is uploaded
apart from the publication of its crops. A crop in no list is live and countable, yet its page does not show it.
publish.py runs this for the books it touched. Read only: the published bundles here, the lists and one or two records
of each book with a gap from R2.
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
from pathlib import Path

HERE = Path(os.environ.get("ATLAS3_DIR", str(Path(__file__).resolve().parents[2] / "work" / "atlas-v3"))).resolve()
OUT = HERE / "out"
BUCKET = f"{os.environ.get('ATLAS3_R2_REMOTE', 'r2')}:{os.environ.get('ATLAS3_BUCKET', 'glyph-atlas')}"
LISTS = "v3/corpus-pages/books"


def stem(key: str) -> str:
    """A book's key without its volume: `yupian-yuan:14` belongs to `yupian-yuan`."""
    book, _, volume = key.rpartition(":")
    return book if book and volume.isdigit() else key


def fetch_lists(stems: set[str] | None, folder: Path) -> list[dict]:
    """The page lists of these books, or of every book. A book without a list is left out."""
    names = subprocess.run(["rclone", "lsf", f"{BUCKET}/{LISTS}"], capture_output=True, text=True, check=True).stdout.split("\n")
    wanted = [name for name in names if name.endswith(".json.gz") and (stems is None or stem(name.removesuffix(".json.gz")) in stems)]
    if not wanted:
        return []
    (folder / "names").write_text("\n".join(wanted) + "\n")
    subprocess.run(["rclone", "copy", f"{BUCKET}/{LISTS}", str(folder / "lists"), "--files-from-raw", str(folder / "names")],
                   check=True, capture_output=True)
    return [json.loads(gzip.decompress((folder / "lists" / name).read_bytes())) for name in wanted]


def fetch_record(place: list) -> dict:
    name, offset, size = place
    return json.loads(subprocess.run(["rclone", "cat", f"{BUCKET}/{name}", "--offset", str(offset), "--count", str(size)],
                                     capture_output=True, check=True).stdout)


def unlisted(atlas: sqlite3.Connection, bundles: Path, lists: Iterable[dict], stems: set[str] | None = None,
             record: Callable[[list], dict] = fetch_record) -> dict[str, tuple[int, int]]:
    """By book, how many of its published characters stand in no page list, and how many it has.

    Only characters cut from a page count: a collection of loose pictures has no page to show them on.
    """
    listed = {unit[0] for book in lists for page in book["pages"] for unit in page["units"]}
    total: dict[str, int] = {}
    missing: dict[str, list[dict]] = {}
    for page, rev, key in atlas.execute("SELECT p.id, p.rev, b.key FROM pages p JOIN books b ON b.id=p.book WHERE p.rev>0 ORDER BY p.id"):
        book = stem(key)
        if stems is not None and book not in stems:
            continue
        for entry in json.loads(gzip.decompress((bundles / f"{page}-{rev}.json.gz").read_bytes()))["crops"]:
            if entry.get("retired") or not entry.get("record_place"):
                continue
            total[book] = total.get(book, 0) + 1
            if (page << 24) + entry["slot"] not in listed:
                missing.setdefault(book, []).append(entry)
    return {book: (len(gap), total[book]) for book, gap in missing.items()
            if any(on_page(record(entry["record_place"])) for entry in (gap[0], gap[-1]))}


def on_page(record: dict) -> bool:
    return bool(record.get("box") and record.get("source", {}).get("page_id"))


def lines(gaps: dict[str, tuple[int, int]]) -> list[str]:
    return [f"{book}: {gap:,} of {total:,} published characters stand in no page list, so no page shows them"
            for book, (gap, total) in sorted(gaps.items(), key=lambda row: -row[1][0])]


def survey(atlas: sqlite3.Connection, stems: set[str] | None = None) -> dict[str, tuple[int, int]]:
    with tempfile.TemporaryDirectory() as folder:
        return unlisted(atlas, OUT / "pages", fetch_lists(stems, Path(folder)), stems)


def warn(atlas: sqlite3.Connection, runs: Iterable[Path]) -> None:
    """After a publish, name the books it touched whose pages miss characters. It never fails the publish."""
    pages = sorted({int(file.name.partition("-")[0]) for run in runs for file in (run / "pages").glob("*.json.gz")})
    keys = [row[0] for page in pages for row in atlas.execute("SELECT b.key FROM pages p JOIN books b ON b.id=p.book WHERE p.id=?", (page,))]
    if not keys:
        return
    try:
        found = lines(survey(atlas, {stem(key) for key in keys}))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"WARNING: the page lists could not be checked ({error}); run scripts/atlas3/unlisted.py", flush=True)
        return
    for line in found:
        print(f"WARNING: {line}; build and upload its list with scripts/atlas3/corpus_pages.py", flush=True)


def main() -> None:
    atlas = sqlite3.connect(f"file:{OUT / 'atlas.sqlite'}?mode=ro", uri=True)
    found = lines(survey(atlas, {stem(key) for key in sys.argv[1:]} or None))
    print("\n".join(found) or "every published character of a page stands in a page list")


if __name__ == "__main__":
    main()
