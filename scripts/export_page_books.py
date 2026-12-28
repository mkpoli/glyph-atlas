"""Write the catalogue of books shown by their page pictures alone, with no crop cut from them.

    python scripts/export_page_books.py OUT DATASET

DATASET holds `documents` and `pages` (`glyph_atlas.tables`), its page images in the image cache. OUT
takes `catalogue.sqlite`, one `page_only` record for every page, and the packs of their photographs,
named by content, as `scripts/atlas3/publish.py` reads them. A page that would be shown without a
picture stops the export. Crops cut later join the same pages by their page ids.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "atlas3")]
from address_packs import address
from cloudflare_schema import schema
from export_cloudflare import Packs, PagePhotos, page_rows

from glyph_atlas import tables, withdrawn
from glyph_atlas.review.media import MediaCache


def export(output: Path, dataset: Path, media=None) -> int:
    """Write the catalogue of `dataset`'s pages to `output`, a new folder, and return how many it holds."""
    documents, pages = ({row.id: row for row in tables.read(dataset / f"{name}.parquet", tables.TABLES[name])}
                        for name in ("documents", "pages"))
    if stray := [page.id for page in pages.values() if page.document_id not in documents]:
        raise SystemExit(f"{len(stray)} pages name no document of the dataset, for example {stray[0]}")
    if gone := withdrawn.documents() & documents.keys():
        raise SystemExit(f"{min(gone)} is withdrawn; nothing written")
    output.mkdir(parents=True)
    with sqlite3.connect(output / "catalogue.sqlite") as db:
        schema(db)
        photos = PagePhotos(media or MediaCache(), Packs(output, db))
        if bare := [page.id for page in pages.values() if not photos.eligible(page, documents[page.document_id])]:
            raise SystemExit(f"{len(bare)} pages have no picture to show, for example {bare[0]}")
        page_rows(db, [], {}, pages, documents, photos, alone=pages)
    if missing := address(output / "catalogue.sqlite")["missing"]:
        raise SystemExit(f"{len(missing)} packs are missing, for example {missing[0]}")
    return len(pages)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    print(f"{export(args.out, args.dataset)} pages written")


if __name__ == "__main__":
    main()
