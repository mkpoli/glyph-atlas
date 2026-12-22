#!/usr/bin/env python3
"""Cut a dictionary's headwords from a scan of one printing, labelled by a table that gives each headword's half-leaf.

    uv run scripts/cut_table_headwords.py longkan-shoujing song work/longkan-song --table cache/qingque-data --pdf <folder> \
        --fonts <serif CJK font>,cache/fonts/PlangothicP1-Regular.ttf,... --report work/longkan-song.report.json

`SOURCE` is a file of `data/sources` that names the table (`format.file`), the module of `glyph_atlas` that reads it
(`format.reader`: `read`, `paged`, `unsettled`, `kin`), the corpus and the prefix of the ids it cuts, and its copies;
`COPY` is one of them, with the sizes its print is fitted at. `--table` is a checkout of the table's repository at
the pinned commit, or its folder with the one CSV file; `--pdf` the folder with the copy's PDF under its Commons
name, whose SHA-1 the source pins. Each half-leaf's boxes are placed along its columns read as one tape
(`glyph_atlas.tape`), in the order the table gives, and the table page it shows is the one that fits best.

Every aligned headword on a matched half-leaf is kept, including blank and doubtful labels, with posterior
and similarity scores for review. A matched half-leaf costs `COST` a headword or less, beats the next page
by `MARGIN`, and runs in the volume's page order. The label is the table's headword; the print may show a variant.
The reader's `unsettled` checks flag doubtful labels in metadata. Of a run of headwords written with the same
character, a crop leads the run (`longkan.leads`) when it is at least `KIN_ALIKE` like the character and ahead
of every other aligned crop by `KIN_LEAD`. Other crops in the run have `label_scope` "grapheme", leaving
their written forms open for review.

`OUTPUT` becomes a dataset: one document per volume, a page per scan page with a kept headword, a line and a unit
per headword. `--report` says why each half-leaf was kept or not; `--leaves` bounds a run to these PDF pages.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from glyph_atlas import align, images, longkan, tables, tape
from glyph_atlas.classify import Classifier
from glyph_atlas.detect import Detector
from glyph_atlas.importers.honkoku_data import canvas_page, canvases, fetch_manifest
from glyph_atlas.net import DownloadError
from glyph_atlas.registry import SOURCES
from glyph_atlas.review.suggestions import classifier_path
from glyph_atlas.schema import (
    Box,
    Classification,
    Dating,
    Document,
    Licence,
    Line,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitRole,
)

RUN = Path("models/align/runs/collection-v2.yaml")
SEGMENTATION = "tape-anchors-v1"
#: Of a run of headwords written with one character, the crop kept as that character: how like it, and how far ahead.
KIN_ALIKE = 0.5
KIN_LEAD = 0.05
COST = 0.5
MARGIN = 0.05
#: The table pages searched either side of the one a half-leaf is expected to show.
REACH, WIDE_REACH = 12, 40
#: How many of the pages closest at first sight have their sizes fitted, and how much a page can gain by it: every
#: page the winner's margin does not outlast by this is fitted too (0.28 was the most in 250 fits on ten half-leaves).
CANDIDATES = 4
GAIN = 0.35


def document_of(source: dict, copy: dict, volume: str) -> Document:
    vol_override = (copy.get("volume_overrides") or {}).get(str(volume), {})
    printing = vol_override.get("printing", copy.get("printing", source["printing"]))
    copy_dating = vol_override["dating"] if "dating" in vol_override else copy.get("dating", [])
    return Document(
        id=f"{source['corpus']}-{copy['id']}:{volume}",
        title=f"{source['work']}{source['volumes'][volume]}（{printing}，{copy['of']}）",
        source_refs={source["id"]: source["volumes"][volume], "images": copy["repository"]},
        holder=copy["holder"],
        shelfmark=copy.get("shelfmark"),
        production=vol_override.get("production", copy.get("production", "printed/woodblock")),
        origin=copy.get("origin", "china"),
        genre=["dictionary"],
        text_register=Register(source["register"]),
        image_kind=copy["image_kind"],
        dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                for d in [*copy_dating, *source["dating"]]],
        image_rights=Rights(licence=Licence(copy["licence"]), holder=copy["holder"],
                            attribution=vol_override.get("attribution", copy["attribution"]),
                            evidence=copy["licence_evidence"]),
        text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"], attribution=source["attribution"],
                           evidence=source["licence_evidence"]),
        meta={"volume": source["volumes"][volume], "edition": vol_override.get("title", copy["title"]), "copy": copy["id"]},
    )


IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"})


def leaves(
    copy: dict,
    folder: Path | None,
    only: set[int] | None,
    *,
    images_dir: Path | None = None,
) -> Iterator[tuple[int, str, str | None, Image.Image | None]]:
    """The scan's pages in order: the page number, the URL its image is cached under, its IIIF canvas id
    (if any), and the image (or None when a remote fetch fails)."""
    if copy.get("kind") == "local-images":
        root = images_dir or folder
        if root is None:
            raise SystemExit("--images (or --pdf) is required for local-images copies")
        url_prefix = str(copy.get("url_prefix") or f"file://{root.resolve()}").rstrip("/")
        files = sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
        for index, path in enumerate(files, 1):
            if only is not None and index not in only:
                continue
            url = f"{url_prefix}/{path.name}"
            if images.path_for(url) is None:
                images.register(path, url)
            yield index, url, None, Image.open(path).convert("RGB")
        return
    if copy.get("kind") == "ndl-iiif":
        pids = [str(p) for p in copy["pids"]] if copy.get("pids") else [str(copy["pid"])]
        cache = images.images_root()
        # Direct index lookup avoids _held_files()'s per-row glob over all cached images.
        cached_rows = {r.url: r for r in images._read_index(cache) if r.superseded_by is None}
        index = 0
        for pid in pids:
            manifest = fetch_manifest(f"https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json")
            for canvas in canvases(manifest):
                index += 1
                if only is not None and index not in only:
                    continue
                canvas_id, url, _, _ = canvas_page(canvas)
                try:
                    row = cached_rows.get(url)
                    path = images._file_for(cache, row) if row is not None else None
                    if path is None or not path.is_file():
                        images.fetch(url)
                        path = images.path_for(url)
                    image = Image.open(path).convert("RGB")
                except (DownloadError, images.ImageError, OSError) as exc:
                    print(json.dumps({"leaf": index, "error": str(exc)}, ensure_ascii=False), flush=True)
                    yield index, url, canvas_id, None
                    continue
                yield index, url, canvas_id, image
        return
    if folder is None:
        raise SystemExit("--pdf is required for PDF copies")
    import pymupdf

    files = copy["files"] if "files" in copy else [copy["file"]]
    expected_sha = copy.get("sha1")
    leaf_no = 0
    for fname in files:
        path = folder / fname
        if expected_sha and hashlib.sha1(path.read_bytes()).hexdigest() != expected_sha:
            raise SystemExit(f"{path} is not the file its source pins")
        with pymupdf.open(path) as document:
            for index in range(len(document)):
                leaf_no += 1
                if only is not None and leaf_no not in only:
                    continue
                embedded = document[index].get_images(full=True)
                if len(embedded) == 1:
                    data = document.extract_image(embedded[0][0])
                elif len(embedded) > 1:
                    pix = document[index].get_pixmap(dpi=150)
                    data = {"image": pix.tobytes("jpeg"), "ext": "jpg"}
                else:
                    continue
                url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname.replace(' ', '_'))}#page={index + 1}"
                if images.path_for(url) is None:
                    scratch = folder / f".{leaf_no}.{data['ext']}"
                    scratch.write_bytes(data["image"])
                    try:
                        images.register(scratch, url)
                    finally:
                        scratch.unlink(missing_ok=True)
                yield leaf_no, url, None, Image.open(io.BytesIO(data["image"])).convert("RGB")


def halves(image: Image.Image, boxes: list[Box], *, gutter_x: float | None = None) -> list[tuple[str, list[Box]]]:
    """The boxes of each half-leaf of a scan page, the right half first."""
    if image.width <= image.height:
        return [("single", boxes)]
    split = gutter_x if gutter_x is not None and 0.25 * image.width <= gutter_x <= 0.75 * image.width else image.width / 2
    return [("right", [b for b in boxes if b.x + b.w / 2 > split]), ("left", [b for b in boxes if b.x + b.w / 2 <= split])]


def fitted(page: tape.Half, slots: list[tape.Slot], alike: np.ndarray, copy: dict) -> tuple[float, float, float]:
    """The cost a headword, and the sizes, a page fits best at: a headword's height and a gloss row in half-column
    pitches, of those the copy lists (`heads`, `rows`)."""
    best = min((tape.solve(slots, page, alike, h * page.pitch, r * page.pitch)[1], h, r) for h in copy["heads"] for r in copy["rows"])
    return best[0] / len(slots), best[1], best[2]


def native(box: Box, times: int) -> Box:
    """`box` on the image at its own size: every pixel it touches on the image enlarged `times`."""
    x0, y0 = box.x // times, box.y // times
    x1, y1 = -(-(box.x + box.w) // times), -(-(box.y + box.h) // times)
    return Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0)


def expected_centre(leaf: int, side: str, last: tuple[int, int] | None) -> tuple[int, int]:
    """The half-leaf's monotonic index and expected table page.

    Portrait single-half-leaf scans (`side == "single"`) advance by one table page per image;
    two-half-leaf spreads (`"right"` then `"left"`) advance by two per image.
    """
    if side == "single":
        index = leaf
        default_centre = leaf
    else:
        index = 2 * leaf + (side == "left")
        default_centre = 2 * leaf - (2 if side == "left" else 3)
    centre = last[1] + index - last[0] if last is not None else default_centre
    return index, centre


def ordered(found: list[tuple[int, int, bool] | tuple[int, int, bool, float]]) -> set[int]:
    """Which of the half-leaves run in the book's order: the longest run of strictly rising table pages.

    When multiple good half-leaves match the same table page (e.g. a duplicated scan leaf),
    keeps the lowest-cost match for that table page (tie-breaking by earliest index).
    """
    best_by_page: dict[int, tuple[float, int]] = {}
    for item in found:
        index, page, good = item[0], item[1], item[2]
        cost = float(item[3]) if len(item) > 3 else 0.0
        if not good:
            continue
        prev = best_by_page.get(page)
        if prev is None or cost < prev[0] or (cost == prev[0] and index < prev[1]):
            best_by_page[page] = (cost, index)
    winners = {idx for _, idx in best_by_page.values()}

    tails: list[int] = []
    chain: dict[int, tuple[int, int | None]] = {}
    last_of: list[int] = []
    for item in found:
        index, page, good = item[0], item[1], item[2]
        if not good or index not in winners:
            continue
        at = bisect_left(tails, page)
        chain[index] = (page, last_of[at - 1] if at else None)
        if at == len(tails):
            tails.append(page)
            last_of.append(index)
        else:
            tails[at], last_of[at] = page, index
    kept: set[int] = set()
    index = last_of[-1] if last_of else None
    while index is not None:
        kept.add(index)
        index = chain[index][1]
    return kept


def supplement_missing_pages(
    source: dict,
    copy: dict,
    entries: dict[int, list],
    documents: dict[str, Document],
    pages: dict[int | str, Page],
    lines: list[Line],
    units: list[Unit],
    matched_table_pages: set[int],
    fallback_dir: Path,
) -> tuple[int, int, list[dict]]:
    """Supply table pages missing from this copy using a same-edition fallback dataset, aligned strictly
    by table_page and entry_id (character order) rather than raw page numbers."""
    fb_pages = {p.id: p for p in tables.read(fallback_dir / "pages.parquet", Page)}
    fb_lines = tables.read(fallback_dir / "lines.parquet", Line)
    fb_units = tables.read(fallback_dir / "units.parquet", Unit)

    units_by_line: dict[str, list[Unit]] = {}
    for u in fb_units:
        units_by_line.setdefault(u.line_id, []).append(u)

    existing_entries = {
        (str((u.upstream or {}).get("entry_id", "")), u.line_id.rsplit("-", 1)[-1])
        for u in units
        if (u.upstream or {}).get("entry_id") is not None
    }

    lines_by_tp: dict[int, list[Line]] = {}
    for ln in fb_lines:
        tp = (ln.meta or {}).get("table_page")
        if isinstance(tp, int) and tp in entries and tp not in matched_table_pages:
            lines_by_tp.setdefault(tp, []).append(ln)

    supplied_pages = 0
    supplied_units = 0
    report_rows: list[dict] = []
    prefix = f"{source['prefix']}-{copy['id']}"
    corpus_copy = f"{source['corpus']}-{copy['id']}"
    fallback_label = fallback_dir.name

    for tp in sorted(lines_by_tp):
        tp_lines = lines_by_tp[tp]
        # Skip if every entry on this table page is already covered by the primary copy.
        new_pairs: list[tuple[Line, Unit]] = []
        for ln in tp_lines:
            sub = ln.id.rsplit("-", 1)[-1] if "-" in ln.id else "0"
            for u in units_by_line.get(ln.id, ()):
                eid = str((u.upstream or {}).get("entry_id", ""))
                if eid and (eid, sub) in existing_entries:
                    continue
                new_pairs.append((ln, u))
        if not new_pairs:
            continue

        first_ln, first_u = new_pairs[0]
        fb_page = fb_pages.get(first_ln.page_id)
        if fb_page is None:
            continue
        volume = first_u.document_id.rsplit(":", 1)[-1]
        if volume not in source["volumes"]:
            volume = entries[tp][0].volume
        documents.setdefault(volume, document_of(source, copy, volume))
        page_key = f"supp-{tp}"
        page_id = f"{corpus_copy}:{page_key}"
        pages[page_key] = Page(
            id=page_id,
            document_id=documents[volume].id,
            seq=len(pages),
            canvas=fb_page.canvas,
            image=fb_page.image,
            width=fb_page.width,
            height=fb_page.height,
            image_kind=fb_page.image_kind,
            transcription=fb_page.transcription,
            meta={**(fb_page.meta or {}), "supplied_from": fallback_label, "fallback_page_id": fb_page.id, "table_page": tp},
        )
        supplied_pages += 1
        page_units = 0
        for ln, u in new_pairs:
            suffix = ln.id.split(":", 1)[1] if ":" in ln.id else ln.id
            new_line_id = f"{prefix}:{suffix}"
            lines.append(Line(
                id=new_line_id,
                page_id=page_id,
                seq=len(lines),
                vertical=ln.vertical,
                box=ln.box,
                text_raw=ln.text_raw,
                text=ln.text,
                match_method=ln.match_method,
                match_confidence=ln.match_confidence,
                meta={**(ln.meta or {}), "supplied_from": fallback_label, "fallback_line_id": ln.id},
            ))
            units.append(Unit(
                id=f"{new_line_id}:0",
                document_id=documents[volume].id,
                page_id=page_id,
                line_id=new_line_id,
                seq=0,
                box=u.box,
                role=u.role,
                text_source=u.text_source,
                unicode=u.unicode,
                classification=u.classification,
                script=u.script,
                method=u.method,
                review=u.review,
                upstream={**(u.upstream or {}), "copy": copy["id"], "supplied_from": fallback_label},
                meta={**(u.meta or {}), "supplied_from": fallback_label, "fallback_unit_id": u.id},
            ))
            eid = str((u.upstream or {}).get("entry_id", ""))
            sub = ln.id.rsplit("-", 1)[-1] if "-" in ln.id else "0"
            if eid:
                existing_entries.add((eid, sub))
            supplied_units += 1
            page_units += 1
        report_rows.append({"table_page": tp, "supplied_from": fallback_label, "fallback_page_id": fb_page.id, "kept": page_units})

    return supplied_pages, supplied_units, report_rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("copy")
    parser.add_argument("output", type=Path)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--images", type=Path, help="folder of sorted local page images for local-images copies")
    parser.add_argument("--supplement-from", type=Path,
                        help="fallback dataset directory (same edition, e.g. work/yupian-jin) to supply missing table pages by character order")
    parser.add_argument("--fonts", required=True, help="comma-separated font files that draw the headwords, the first that has one used")
    parser.add_argument("--leaves", help="comma-separated page numbers or ranges (e.g. 107-217)")
    parser.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                        help="use glyph-cutter kyokaku border and gutter layout gating (default: on)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    source = yaml.safe_load((SOURCES / f"{args.source}.yaml").read_text(encoding="utf-8"))
    copy = next((c for c in source["copies"] if c["id"] == args.copy), None)
    if copy is None:
        raise SystemExit(f"{args.source}.yaml lists no copy {args.copy!r}")
    reader = importlib.import_module(f"glyph_atlas.{source['format']['reader']}")
    name = source["format"]["file"]
    table = args.table / name if (args.table / name).exists() else args.table / Path(name).name
    entries = reader.read(table, copy.get("edition", source["format"]["edition"]))
    if copy.get("volumes"):
        allowed = {str(v) for v in copy["volumes"]}
        entries = {p: [e for e in rows if e.volume in allowed] for p, rows in entries.items()}
        entries = {p: rows for p, rows in entries.items() if rows}
    only: set[int] | None = None
    if args.leaves:
        only = set()
        for part in args.leaves.split(","):
            if "-" in part:
                lo, hi = (int(x) for x in part.split("-", 1))
                only.update(range(lo, hi + 1))
            else:
                only.add(int(part))
    run = align.load_run(RUN)
    detector = Detector(run.detector, score=run.score, nms=run.nms, providers=["CUDAExecutionProvider"])
    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    if classifier.features(Image.new("L", (64, 64), 255)) is None:
        raise SystemExit("the classifier export has no features")
    anchors = tape.Anchors(args.fonts.split(","), classifier.features)
    slots_of = reader.paged(entries)
    unsettled, held = reader.unsettled(entries), reader.unsettled(entries, neighbours=False)
    kin = reader.kin(entries)
    first_head, first_row = copy["first"]

    top_cut = float(copy["top_cut"]) if copy.get("top_cut") else None
    bottom_cut = float(copy["bottom_cut"]) if copy.get("bottom_cut") else None
    found, last = [], None  # `last`: the half-leaf last borne out, as its monotonic index and its table page
    for leaf, url, canvas, image in leaves(copy, args.pdf, only, images_dir=args.images):
        if image is None:
            found.append({"leaf": leaf, "side": "both", "url": url, "skipped": "download failed"})
            continue
        enlarge = int(copy["enlarge"])
        big = image if enlarge == 1 else image.resize((image.width * enlarge, image.height * enlarge), Image.Resampling.LANCZOS)
        boxes = [box for box, _ in detector.boxes_at(big, float(copy["scale"]))]
        gutter_x: float | None = None
        if args.layout:
            try:
                from glyph_atlas import layout_profile
                page_layout, _ = layout_profile.analyze_for_source(image, f"{args.source}-{args.copy}")
            except ImportError:
                page_layout = None
            if page_layout is not None:
                boxes = layout_profile.filter_boxes_by_layout(boxes, page_layout, enlarge=enlarge)
                gutter_x = layout_profile.gutter_split_x(page_layout, big.width, enlarge=enlarge)
        if top_cut is not None:
            lo = big.height * top_cut
            boxes = [b for b in boxes if b.y >= lo]
        if bottom_cut is not None:
            hi = big.height * bottom_cut
            boxes = [b for b in boxes if b.y + b.h <= hi]
        for side, part in halves(big, boxes, gutter_x=gutter_x):
            page = tape.half(part, *copy["pitch"])
            if page is None or len(page.candidates) < 10:
                found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "skipped": "no grid"})
                continue
            page.candidates = tape.recut(big, page)
            crops = np.stack([classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for _, _, b in page.candidates])
            index, centre = expected_centre(leaf, side, last)
            for reach in (REACH, WIDE_REACH):
                costs = {}
                for number in range(centre - reach, centre + reach + 1):
                    if not slots_of.get(number):  # a page that prints no headword has nothing to fit
                        continue
                    alike = tape.similarity(slots_of[number], crops, anchors)
                    costs[number] = tape.solve(slots_of[number], page, alike, first_head * page.pitch, first_row * page.pitch)[1] / len(slots_of[number])
                if costs and min(costs.values()) <= COST:
                    break
            if not costs:
                found.append({"leaf": leaf, "side": side, "url": url, "size": image.size, "skipped": "no table page in reach"})
                continue
            # Sizes are fitted for the pages that came closest at first sight: one that fits best at other sizes is found.
            near = sorted(costs, key=costs.get)[:CANDIDATES]
            sized = {}
            for number in near:
                alike = tape.similarity(slots_of[number], crops, anchors)
                sized[number] = (*fitted(page, slots_of[number], alike, copy), alike)
            # A page left unfitted could still win if its first cost is less than a fitted one's and the most it may gain.
            while True:
                rest = [n for n in costs if n not in sized and costs[n] - GAIN < min(v[0] for v in sized.values()) + MARGIN]
                if not rest:
                    break
                number = min(rest, key=costs.get)
                alike = tape.similarity(slots_of[number], crops, anchors)
                sized[number] = (*fitted(page, slots_of[number], alike, copy), alike)
            number = min(sized, key=lambda n: sized[n][0])
            cost, head, row, alike = sized[number]
            # An unfitted page is as good as its first cost less the most it may gain.
            others = [sized[n][0] for n in sized if n != number] + [v - GAIN for n, v in costs.items() if n not in sized]
            margin = min(others) - cost if others else 0.0
            found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "table_page": number, "cost": cost, "margin": margin,
                          "page": page, "head": head, "row": row, "alike": alike, "good": cost <= COST and (not others or margin >= MARGIN)})
            if found[-1]["good"]:
                last = (index, number)
            print(json.dumps({"leaf": leaf, "side": side, "page": number, "cost": round(cost, 2), "margin": round(found[-1]["margin"], 2),
                              "good": found[-1]["good"]}), flush=True)
    in_order = ordered([(k, f["table_page"], f["good"], f["cost"]) for k, f in enumerate(found) if "table_page" in f])
    matched_table_pages = {found[k]["table_page"] for k in in_order}

    documents: dict[str, Document] = {}
    pages: dict[int | str, Page] = {}
    lines: list[Line] = []
    units: list[Unit] = []
    report = []

    def keep(f: dict, slot: tape.Slot, j: int, chance: float, alike: float, scope: str | None = None,
             doubtful: bool = False) -> bool:
        """Add the headword `slot` as box `j` of half-leaf `f`, paired at `chance` and `alike` its character; whether it was added."""
        entry = next(e for e in entries[f["table_page"]] if e.row == slot.entry)
        box = native(f["page"].candidates[j][2], copy["enlarge"])
        volume = entry.volume
        documents.setdefault(volume, document_of(source, copy, volume))
        page_id = f"{source['corpus']}-{copy['id']}:{f['leaf']}"
        if f["leaf"] in pages and pages[f["leaf"]].document_id != documents[volume].id:
            return False  # a scan page that a volume ends on belongs to the first of its two volumes
        if f["leaf"] not in pages:
            pages[f["leaf"]] = Page(id=page_id, document_id=documents[volume].id, seq=f["leaf"] - 1, canvas=f.get("canvas"), image=f["url"],
                                    width=f["size"][0], height=f["size"][1], image_kind=copy["image_kind"],
                                    transcription={"source": source["id"], "entry": str(f["table_page"]), "revision": source["revision"]})
        char = slot.char
        line_id = f"{source['prefix']}-{copy['id']}:{slot.entry}-{slot.sub}"
        lines.append(Line(id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box, text_raw=entry.field, text=char or entry.field, match_method="tape",
                          match_confidence=float(min(chance, 1.0)),
                          meta={"source": source["id"], "row": slot.entry, "table_page": f["table_page"], "leaf": f["leaf"], "side": f["side"],
                                "section": entry.section, "tone": entry.tone}))
        one = len(char or "") == 1
        units.append(Unit(id=f"{line_id}:0", document_id=documents[volume].id, page_id=page_id, line_id=line_id, seq=0, box=box,
                          role=UnitRole.HEADWORD, text_source=char,
                          unicode=f"U+{ord(char):04X}" if one else None,
                          classification=Classification.IDENTIFIED if one else Classification.UNIDENTIFIED, script=Script.HAN,
                          method="detect-align", review=ReviewState.MACHINE, upstream={"source": source["id"], "entry_id": str(slot.entry), "copy": copy["id"]},
                          meta={"segmentation": SEGMENTATION, "posterior": round(float(chance), 4), "similarity": round(alike, 3),
                                "page_cost": round(float(f["cost"]), 3), "label": "table headword",
                                **({"unsettled": True} if doubtful else {}),
                                **({"label_scope": scope} if scope else {})}))
        return True

    # The headwords are kept in a second pass, in reading order: one held only for a neighbour of its character is
    # set against every crop of its run, wherever on the book's pages that was placed.
    placed: dict[tuple[int, int], float] = {}
    chosen: list[tuple[dict, dict, tape.Slot, int, float, float, bool]] = []
    for k, f in enumerate(found):
        row = {key: f[key] for key in ("leaf", "side", "skipped", "table_page", "cost", "margin") if key in f}
        if k in in_order:
            slots = slots_of[f["table_page"]]
            chance = tape.posterior(slots, f["page"], f["alike"], f["head"] * f["page"].pitch, f["row"] * f["page"].pitch)
            best = tape.solve(slots, f["page"], f["alike"], f["head"] * f["page"].pitch, f["row"] * f["page"].pitch)[0]
            row["kept"] = row["unsettled"] = 0
            for n, slot in enumerate(slots):
                j = best.get(n)
                if j is None or slot.entry < 0:
                    continue
                sim_val = 0.0 if np.isnan(f["alike"][n, j]) else float(f["alike"][n, j])
                spot = (slot.entry, slot.sub)
                placed[spot] = sim_val
                chosen.append((f, row, slot, j, float(chance[n, j]), sim_val, spot in unsettled or spot in held))
        else:
            if not f.get("good"):
                reason = "page not borne out"
            elif f.get("table_page") in matched_table_pages:
                reason = "duplicate table page"
            else:
                reason = "out of order"
            row.setdefault("skipped", reason)
        report.append(row)
    for f, row, slot, j, chance, alike, by_kin in chosen:
        spot = (slot.entry, slot.sub)
        if not by_kin or longkan.leads(spot, kin, placed, KIN_ALIKE, KIN_LEAD):
            if keep(f, slot, j, chance, alike, doubtful=by_kin):
                row["kept"] += 1
                if by_kin:
                    row["kin"] = row.get("kin", 0) + 1
        else:
            scope = "grapheme" if spot in kin else None
            if keep(f, slot, j, chance, alike, scope=scope, doubtful=True):
                row["kept"] += 1
                row["unsettled"] += 1
                if scope:
                    row["variants"] = row.get("variants", 0) + 1

    supplied_pages = 0
    supplied_units = 0
    if args.supplement_from is not None:
        supplied_pages, supplied_units, supp_rows = supplement_missing_pages(
            source, copy, entries, documents, pages, lines, units, matched_table_pages, args.supplement_from,
        )
        report.extend(supp_rows)

    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_table_headwords.py", *sys.argv[1:]])
    order = sorted(documents, key=lambda volume: (len(volume), volume))  # "2" before "10"
    from glyph_atlas import cutter_meta

    stamped_docs = cutter_meta.stamp_documents(
        [documents[v] for v in order],
        cutter_meta.build_cutter_meta(
            "cut_table_headwords",
            segmentation=SEGMENTATION,
            layout=args.layout,
            features=("paper-sheet", "gutter") if args.layout else (),
        ),
    )
    tables.write(args.output / "documents.parquet", stamped_docs, Document)
    page_order = sorted(pages, key=lambda key: (0, key) if isinstance(key, int) else (1, str(key)))
    tables.write(args.output / "pages.parquet", [pages[key] for key in page_order], Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    totals = {"half_leaves": len(found), "used": len(in_order), "kept": len(units), "unsettled": sum(r.get("unsettled", 0) for r in report),
              "kin": sum(r.get("kin", 0) for r in report), "variants": sum(r.get("variants", 0) for r in report),
              "headwords": sum(1 for k in in_order for s in slots_of[found[k]["table_page"]] if s.entry >= 0),
              "supplied_pages": supplied_pages, "supplied_units": supplied_units,
              "skipped": dict(Counter(r["skipped"] for r in report if "skipped" in r))}
    if args.report:
        fonts = {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in args.fonts.split(",")}
        args.report.write_text(json.dumps({"totals": totals, "fonts": fonts, "pages": report}, ensure_ascii=False, indent=1))
    print(json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
