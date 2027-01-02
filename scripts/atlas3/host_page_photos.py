"""Give published pages the hosted photograph they lack, from the scans in the image cache.

    python3 scripts/atlas3/host_page_photos.py list
    python3 scripts/atlas3/host_page_photos.py make OUTPUT [--host NAME ...] [--page ID ...] [--limit N]
    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/publish.py OUTPUT/pages.sqlite --dry-run

A page published before photographs were hosted by default (2026-12-10) shows its crops in a cutout each
(`context_image`). `list` counts the live pages that have such cutouts and no photograph, and says why a page
can have none. `make` renders each photograph as the exporter does, packs them under `OUTPUT/packs/` and writes
`OUTPUT/pages.sqlite`, a catalogue of `media` and `pages` rows alone: every page with the facts it is published
with and its `photo`; and `OUTPUT/back.sqlite`, the same pages without it. Nothing is sent.

Publishing `back.sqlite` takes the photographs off again, as long as the cutouts are there. Once all is
checked, `reclaim_context_packs.py` takes the cutouts out of the bundles of these pages,
and the Worker shows the photograph. A photograph shows a crop in the wrong place when the scan is not the one the
boxes were measured on, so a page is passed over unless its crops name this very file and its size agrees.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import reclaim_context_packs as reclaim
from pack_corpus_images import AddressedPacks
from PIL import Image

from glyph_atlas import images, registry
from glyph_atlas.corpus.api import PROXYABLE
from glyph_atlas.review.media import MediaCache

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("ATLAS3_DIR", ROOT / "work/atlas-v3")) / "out"
#: As `export_cloudflare.py` renders a page's photograph.
EDGE, QUALITY = 3000, 80
#: The bundle's links to the pages beside it, which the publication sets anew.
LINKS = ("previous", "next")
#: Pixels by which a scan may differ from the size its page records.
SLACK = 2


@dataclass(frozen=True)
class Page:
    key: str
    facts: dict
    scan: str  # SHA-256 of the file the crops were cut from
    size: tuple[int, int] | None  # of that file, as the page's facts and the crops' scale give it; None is unknown
    cutouts: int


@cache
def opted_out(document: str) -> bool:
    return registry.is_page_hosting_opted_out(document, unhosted=unhosted()[0], unhosted_source_ids=unhosted()[1])


@cache
def unhosted() -> tuple[frozenset[str], frozenset[str]]:
    return frozenset(registry.unhosted_documents()), frozenset(registry.unhosted_sources())


def facts_of_crops(key: str, document: str, crops: list[dict], every: list[dict]) -> dict:
    """The record of a page published without one, from what its crops say of it; its size is still to come."""
    crop = crops[0]
    names = {"licence": "licence", "attribution": "attribution", "rights_url": "rights_url", "title": "source", "page_number": "page_number"}
    facts = {name: crop.get(field) for name, field in names.items()}
    return {"id": key, "document": document, **facts, "holder": crop.get("holder"), "service": None,
            "crops": sorted(c["id"] for c in every if not c.get("retired"))}


def wanting(bundle: dict, document: str) -> Page | str | None:
    """The page of a bundle that has cutouts and no photograph; why it cannot have one; or None."""
    facts = bundle.get("page")
    crops = [crop for crop in bundle.get("crops") or () if not crop.get("retired") and reclaim.media_key(crop.get("context_image"))]
    if not crops or (isinstance(facts, dict) and facts.get("photo")):
        return None
    unsized = not isinstance(facts, dict)
    if unsized:
        facts = facts_of_crops(bundle["key"], document, crops, bundle["crops"])
    elif not (facts.get("width") or 0) > 0 or not (facts.get("height") or 0) > 0:
        return "no size"
    document = facts.get("document") or document
    if opted_out(document):
        return "opted out"
    if facts.get("licence") not in PROXYABLE:
        return "licence"
    # The photograph is shown with every crop of the page, so those without a cutout count as well.
    crops = [crop for crop in bundle["crops"] if not crop.get("retired") and crop.get("crop_box")]
    if unsized and not all(crop.get("source_scale") for crop in crops):
        return "crops without a scale"
    # Some older crops carry the checksum of their own image in place of the scan's.
    cutouts = sum(1 for crop in crops if reclaim.media_key(crop.get("context_image")))
    scans = {crop.get("image_sha256") for crop in crops if crop.get("image_sha256") != reclaim.media_key(crop.get("image"))}
    scales = {tuple(crop.get("source_scale") or (1, 1)) for crop in crops}
    if len(scans) > 1 or len(scales) > 1:
        return "crops of several scans"
    if not scans or not (scan := scans.pop()):
        return "crops name no scan"
    across, down = scales.pop()
    if unsized:
        # Without the page's own size the scan gives it, when the crops' boxes are in the scan's pixels.
        return "crops of a scan of another size" if (across, down) != (1, 1) else Page(facts["id"], facts, scan, None, cutouts)
    size = round(facts["width"] * across), round(facts["height"] * down)
    return Page(facts["id"], {k: v for k, v in facts.items() if k not in LINKS}, scan, size, cutouts)


def pages(out: Path) -> Iterator[Page | str]:
    db = sqlite3.connect(f"file:{out / 'atlas.sqlite'}?mode=ro", uri=True)
    books = dict(db.execute("SELECT id, key FROM books"))
    db.close()
    for _pid, _rev, bundle in reclaim.iter_live_page_bundles(out / "atlas.sqlite", out / "pages"):
        if (found := wanting(bundle, books[bundle["book"]])) is not None:
            yield found


def scan_file(root: Path, scan: str) -> Path | None:
    return next((path for path in sorted((root / scan[:2]).glob(f"{scan}.*")) if path.is_file()), None)


def host(page: Page) -> str:
    """Whose server holds the page, for the list."""
    service = page.facts.get("service") or ""
    return service.split("/")[2] if "//" in service else "none"


def catalogue(file: Path, media: list[tuple], rows: list[tuple]) -> None:
    db = sqlite3.connect(file)
    db.execute("CREATE TABLE media(key TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, size INTEGER NOT NULL, content_type TEXT NOT NULL)")
    db.execute("CREATE TABLE pages(id TEXT PRIMARY KEY, document TEXT NOT NULL, data TEXT NOT NULL)")
    # Two pages of one document cut from one file share a photograph.
    db.executemany("INSERT OR IGNORE INTO media VALUES(?, ?, ?, ?, 'image/webp')", media)
    db.executemany("INSERT INTO pages VALUES(?, ?, ?)", rows)
    db.commit()
    db.close()


def make(found: list[Page], output: Path, root: Path) -> Counter:
    """Render and pack the photographs of these pages, and write the catalogue."""
    done: Counter = Counter()
    if (output / "pages.sqlite").exists():
        sys.exit(f"{output} holds a catalogue already: name a new folder")
    packs, rows, before = AddressedPacks(output), [], []
    with tempfile.TemporaryDirectory(prefix="page-photos-") as folder:
        media = MediaCache(directory=folder)
        media.roots = {"images": root.resolve()}
        for page in found:
            file = scan_file(root, page.scan)
            if file is None:
                done["no scan in the cache"] += 1
                continue
            with Image.open(file) as opened:
                size = opened.size
            facts = page.facts
            if page.size is None:
                facts = {**facts, "width": size[0], "height": size[1]}
            elif any(abs(a - b) > SLACK for a, b in zip(size, page.size, strict=True)):
                done["another size"] += 1
                print(f"{page.key}: the scan is {size}, the page {page.size}", flush=True)
                continue
            # The document is part of the key, as in an export: withdrawing one never takes another's photograph.
            photo = media.local(file, edge=EDGE, quality=QUALITY, scope=page.facts["document"])
            rendered = media.materialize(reclaim.media_key(photo))
            packs.add(reclaim.media_key(photo), rendered.read_bytes())
            done["photographs"] += 1
            done["bytes"] += rendered.stat().st_size
            done["cutouts"] += page.cutouts
            rendered.unlink()
            before.append((page.key, page.facts["document"], json.dumps(facts, ensure_ascii=False)))
            rows.append((page.key, page.facts["document"], json.dumps({**facts, "photo": photo}, ensure_ascii=False)))
    packs.flush()
    catalogue(output / "pages.sqlite", packs.rows, rows)
    # Publishing this one puts the pages back as they were, while their cutouts are kept.
    catalogue(output / "back.sqlite", [], before)
    return done


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    stages = parser.add_subparsers(dest="stage", required=True)
    stages.add_parser("list")
    build = stages.add_parser("make")
    build.add_argument("output", type=Path)
    build.add_argument("--page", action="append", default=[], help="this page only (repeatable)")
    build.add_argument("--host", action="append", default=[], help="pages of this server only, as `list` names it (repeatable)")
    build.add_argument("--limit", type=int)
    parser.add_argument("--out", type=Path, default=OUT, help="the local copy of the site")
    parser.add_argument("--images", type=Path, help="the image cache")
    args = parser.parse_args(argv)
    root = images.images_root(args.images)
    passed: Counter = Counter()
    found: list[Page] = []
    for page in pages(args.out):
        if isinstance(page, str):
            passed[page] += 1
        else:
            found.append(page)
    if args.stage == "list":
        hosts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for page in found:
            held = hosts[host(page)]
            held[0] += 1
            held[1] += page.cutouts
            held[2] += scan_file(root, page.scan) is None
        for name, (count, cutouts, lacking) in sorted(hosts.items(), key=lambda item: -item[1][0]):
            print(f"{count:6} pages {cutouts:8} cutouts {lacking:4} without a scan  {name}")
        print(json.dumps({"pages": len(found), "cutouts": sum(page.cutouts for page in found), "passed over": passed}))
        return
    if args.page:
        if missing := set(args.page) - {page.key for page in found}:
            sys.exit(f"not among the pages that want a photograph: {', '.join(sorted(missing))}")
        found = [page for page in found if page.key in args.page]
    if args.host:
        found = [page for page in found if host(page) in args.host]
    print(json.dumps(make(found[:args.limit], args.output, root)))


if __name__ == "__main__":
    main()
