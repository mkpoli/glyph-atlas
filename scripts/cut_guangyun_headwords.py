#!/usr/bin/env python3
"""Cut the headwords of the 澤存堂本 廣韻 from images of its openings, labelled by nk2028's tables.

    uv run scripts/cut_guangyun_headwords.py photographs work/guangyun-photographs --table cache/tshet-uinh-data \
        --images cache/tshet-uinh-images --report work/guangyun-photographs.report.json
    uv run scripts/cut_guangyun_headwords.py ioc work/guangyun-ioc --table cache/tshet-uinh-data \
        --images cache/commons/guangyun-ioc --report work/guangyun-ioc.report.json

`COPY` is one of the copies `data/sources/guangyun-zecuntang.yaml` lists. `--table` is a checkout of
the table's repository at the commit that file pins; `--images` is the copy's images: a checkout of
its repository at the pinned commit, or the folder holding its PDF files as Wikimedia Commons names
them. Each opening is enlarged as the copy asks, run through the character detector at the copy's
scale, split at its gutter, and each half-leaf's headwords placed by `glyph_atlas.leaf_text.place` from
the columns, positions and gloss lengths the tables give. The atlas classifier reads a headword
on its box when it is its first choice there, and refuses it when it is not among its first five;
where the classifier does not read it, NDLkotenOCR is asked, and its reading stands if it is the
headword. Their verdicts steer the pairing.

A detected headword box is labelled from the table when a reader reads it there, or no reader
judges it and its gaps to its paired neighbours fit the text within the copy's `fit` rows (for a
copy marked `anchored`, only in a column where a headword was read), and its half-leaf is borne
out: at least `CONFIRM` of its headwords judged, and `AGREED` of those read. Detected boxes that
fail any of these checks are kept unlabelled with the candidate character and reason recorded in
metadata rather than dropped (keep every cut / 寧濫毋缺). Labelled cuts take the character as
printed from the table, retaining the editors' corrections and any IDS used for the printed form.

An opening whose leaves the readers do not bear out is tried as the leaves next to them, as far
as the copy's `search` reaches, and read as those the readers read most of; the openings after it
follow from there, since a scan that skips or repeats an opening stays so far off. A headword the
scan shows twice is cut from the first opening that shows it.

`OUTPUT` becomes a dataset: one document per volume, a page per opening with a kept headword, a
line and a unit per headword, their boxes on the opening's image at its own size. `--volumes` and
`--openings` bound a run.

Before assigning labels, compare each placement with nearby table heads using the classifier's
visual features. A strong rival puts the whole printed column in review. Every affected unit keeps
its cut, with proposed text and witness in metadata. The report counts crops without usable comparisons.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import quote

import yaml
from PIL import Image

from glyph_atlas import align, guangyun, images, leaf_text, refs, tables
from glyph_atlas.classify import Classifier
from glyph_atlas.detect import Detector
from glyph_atlas.glossary import Glyph, agrees
from glyph_atlas.importers.honkoku_data import canvas_page, canvases, clone_revision, fetch_manifest
from glyph_atlas.neighbour_check import HanReader
from glyph_atlas.net import DownloadError
from glyph_atlas.registry import SOURCES, copy_image_rights
from glyph_atlas.review.suggestions import Recognizer, classifier_path, decode, preprocess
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
)

RUN = Path("models/align/runs/collection-v2.yaml")
SOURCE = "guangyun-zecuntang"
CORPUS = "guangyun"
COLUMNS = 10
#: A half-leaf is borne out when the readers judge at least this many of its headwords (a copy may ask for fewer) and read this share of them.
CONFIRM = 3
AGREED = 0.6
#: An opening is read as other leaves than its offset gives only when at least this many headwords are read there.
MOVED = 3
SEGMENTATION = ("columns found from the detector's headword-sized boxes; each column's headwords paired in order with "
                "its boxes by the gaps their gloss lengths predict, steered by the classifier and NDLkotenOCR")


def readers(classifier: Classifier, second: Recognizer):
    """A function giving, for one opening and its boxes, `reads(char, box)`: True, False or None."""
    codes = set(classifier.classes)
    alphabet = set(second.alphabet)
    wanted = second.sequence.get_inputs()[0]

    def forms(char: str) -> set[str]:
        return {form for form in refs.equivalents(char, "align-v1") if len(form) == 1} | {char}

    def of(image: Image.Image, boxes: list[Box], unit: float):
        large = [b for b in boxes if b.h >= leaf_text.WIDE * unit and b.w >= leaf_text.WIDE * unit]
        crops = {(b.x, b.y, b.w, b.h): image.crop((b.x, b.y, b.x + b.w, b.y + b.h)) for b in large}
        ranked = classifier.probabilities_many(list(crops.values())) if crops else []
        top = {key: [classifier.classes[int(i)] for i in row.argsort()[::-1][:5]] for key, row in zip(crops, ranked, strict=True)}
        text: dict[tuple[int, int, int, int], str] = {}

        def reads(char: str, box: Box) -> bool | None:
            key = (box.x, box.y, box.w, box.h)
            if key not in top or len(char) != 1:
                return None  # a box too small to judge, or a multi-character label
            glyph = Glyph(char)
            if agrees(glyph, top[key][:1], codes):
                return True
            # Among its next choices the classifier neither reads the headword nor refuses it: a headword's
            # neighbours share its phonetic (曝 瀑, 倭 委), and look as like it as it does.
            said = None if agrees(glyph, top[key], codes) else agrees(glyph, [], codes)
            written = forms(char)
            if not written & alphabet:
                return said
            if key not in text:
                pixels = preprocess(crops[key], (wanted.shape[3], wanted.shape[2]))
                decoded = decode(second.sequence.run(None, {wanted.name: pixels})[0], second.alphabet)
                text[key] = decoded[0]["text"] if decoded else ""
            if len(text[key]) == 1 and text[key] in written:
                return True
            return said

        return reads, top

    return of


def headwords(entries: dict, volumes: set[str] | None, reached: set | None = None) -> int:
    """How many headwords the table has in `volumes` (None for every volume), each counted once whatever
    pages a scan repeats or leaves out; with `reached`, those of these half-leaves alone."""
    return sum(len(column) for key, columns in entries.items()
               if (volumes is None or key[0] in volumes) and (reached is None or key in reached) for column in columns.values())


def settled(attempt, leaves: list[int]) -> tuple[int, dict]:
    """The leaf of `leaves` an opening is read as, and its outcome: the first, the one its volume's offset
    gives, unless fewer than `MOVED` headwords are read there and another leaf has that many and more. One
    chance reading neither moves a leaf nor holds an opening to a wrong one."""
    leaf = leaves[0]
    read, sides = attempt(leaf)
    if read < MOVED:
        for other in leaves[1:]:
            found_read, found_sides = attempt(other)
            if found_read >= MOVED and found_read > read:
                leaf, read, sides = other, found_read, found_sides
    return leaf, sides


def shrunk(box: Box, times: int) -> Box:
    """A box of the enlarged opening on the opening at its own size: the smallest box of whole pixels that holds it."""
    left, top = box.x // times, box.y // times
    right, bottom = -(-(box.x + box.w) // times), -(-(box.y + box.h) // times)
    return Box(x=left, y=top, w=right - left, h=bottom - top)


def document_of(source: dict, copy: dict, volume: dict) -> Document:
    printing = copy.get("printing", source["printing"])
    return Document(
        id=f"{CORPUS}-{copy['id']}:{volume['volume']}",
        title=f"{source['work']}{source['volumes'][volume['volume']]}（{printing}，{copy['of']}）",
        source_refs={SOURCE: volume["label"], "images": volume.get("url", copy["repository"])},
        holder=copy["holder"],
        shelfmark=copy.get("shelfmark"),
        production="printed/woodblock",
        origin="china",
        genre=["dictionary"],
        text_register=Register(source["register"]),
        image_kind=copy["image_kind"],
        dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                for d in [*copy.get("dating", []), *source["dating"]]],
        image_rights=copy_image_rights(copy),
        text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"],
                           attribution=source["attribution"], evidence=source["licence_evidence"]),
        meta={"volume": volume["label"], "edition": copy["title"], "copy": copy["id"]},
    )


def openings(copy: dict, volume: dict, root: Path | None) -> Iterator[tuple[int, str, str | None, Callable[[], Image.Image]]]:
    """A volume's openings in order: its number, the URL its image is cached under, its IIIF canvas
    id (if any), and a loader returning the image.

    A directory copy holds one photograph an opening, `p<number>.jpg`. A PDF copy holds one opening
    a page; the page's embedded scan is taken as it is and cached under the file's Commons URL with
    `#page=<number>`. An `ndl-iiif` copy reads the National Diet Library IIIF manifest for the
    volume's `pid` and fetches each needed frame into the image cache.
    """
    if copy["kind"] == "ndl-iiif":
        manifest = fetch_manifest(f"https://dl.ndl.go.jp/api/iiif/{volume['pid']}/manifest.json")
        for index, canvas in enumerate(canvases(manifest), 1):
            canvas_id, url, _, _ = canvas_page(canvas)

            def _load_ndl(url: str = url) -> Image.Image:
                path = images.path_for(url)
                if path is None:
                    images.fetch(url)
                    path = images.path_for(url)
                return Image.open(path).convert("RGB")

            yield index, url, canvas_id, _load_ndl
        return
    if root is None:
        raise SystemExit(f"--images is required for {copy['kind']!r} copies")
    if copy["kind"] == "directory":
        for path in sorted((root / copy["path"] / volume["files"]).glob("p*.jpg"), key=lambda path: int(path.stem[1:])):
            relative = path.relative_to(root).as_posix()
            url = f"{copy['repository'].replace('github.com', 'raw.githubusercontent.com')}/{copy['revision']}/{quote(relative)}"

            def _load_dir(path: Path = path, url: str = url) -> Image.Image:
                if images.path_for(url) is None:
                    images.register(path, url)
                return Image.open(path).convert("RGB")

            yield int(path.stem[1:]), url, None, _load_dir
        return
    import fitz

    name = volume["files"]
    document = fitz.open(root / name)
    for index in range(len(document)):
        url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(name.replace(' ', '_'))}#page={index + 1}"
        embedded = document[index].get_images(full=True)
        if len(embedded) != 1:
            continue

        def _load_pdf(index: int = index, xref: int = embedded[0][0], url: str = url) -> Image.Image:
            data = document.extract_image(xref)
            if images.path_for(url) is None:
                scratch = root / f".{index + 1}.{data['ext']}"
                scratch.write_bytes(data["image"])
                images.register(scratch, url)
                scratch.unlink()
            return Image.open(io.BytesIO(data["image"])).convert("RGB")

        yield index + 1, url, None, _load_pdf


def classify_cell_cut(
    verdict: bool | None,
    *,
    error: float,
    fit: float,
    anchored: bool,
    column_anchored: bool,
    side_confirmed: bool,
    neighbour_conflict: bool = False,
) -> tuple[bool, str | None]:
    """Decide whether a detected headword cut carries the table label or stays unlabelled.

    Per AGENTS.md (keep every cut / 寧濫毋缺), automated verification gates never drop a
    detected cut: doubtful cuts are kept with a blank label and their reason recorded in
    metadata for human review.
    """
    if neighbour_conflict:
        return False, "neighbour_conflict"
    if not side_confirmed:
        return False, "half_leaf_unconfirmed"
    if anchored and not column_anchored:
        return False, "unanchored_column"
    if verdict is False:
        return False, "reader_disagreed"
    if not verdict and error >= fit:
        return False, "high_gap_error"
    return True, None


def unlabelled_line_id(copy_id: str, volume: str, opening: int, box: Box, used: set[str]) -> str:
    """Return a unique page/box-based line ID for an unlabelled cut without claiming an entry_id."""
    base = f"gy-{copy_id}:u{volume}-{opening}-{box.x:04d}-{box.y:04d}-{box.w:03d}x{box.h:03d}"
    if base not in used:
        return base
    suffix = 2
    while f"{base}-{suffix}" in used:
        suffix += 1
    return f"{base}-{suffix}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("copy")
    parser.add_argument("output", type=Path)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--images", type=Path)
    parser.add_argument("--volumes", help="comma-separated volume numbers")
    parser.add_argument("--openings", help="comma-separated image numbers within the volumes")
    parser.add_argument("--enlarge", type=int, help="enlarge the openings this many times instead of the copy's own setting")
    parser.add_argument("--scale", type=float, help="the size the detector sees the enlarged opening at, instead of the copy's")
    parser.add_argument("--fit", type=float, help="the most a kept column's gaps may be off, in gloss rows, instead of the copy's")
    parser.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                        help="use glyph-cutter kyokaku border and gutter layout gating (default: on)")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--reference-dir", type=Path, help="fallback shape references named SHA256(UTF-8 text).png")
    args = parser.parse_args()

    source = yaml.safe_load((SOURCES / f"{SOURCE}.yaml").read_text(encoding="utf-8"))
    copy = next((c for c in source["copies"] if c["id"] == args.copy), None)
    if copy is None:
        raise SystemExit(f"{SOURCE}.yaml lists no copy {args.copy!r}")
    if copy["kind"] != "ndl-iiif" and args.images is None:
        raise SystemExit(f"--images is required for {copy['kind']!r} copies")
    pins = [(args.table, source["revision"])] + ([(args.images, copy["revision"])] if copy["kind"] == "directory" else [])
    for clone, pinned in pins:
        found = clone_revision(clone)
        if found != pinned:
            raise SystemExit(f"{clone} is at {found}; {SOURCE}.yaml pins {pinned}")
    entries = guangyun.read_entries(args.table)
    wanted = set(args.volumes.split(",")) if args.volumes else None
    only = {int(n) for n in args.openings.split(",")} if args.openings else None

    run = align.load_run(RUN)
    detector = Detector(run.detector, score=run.score, nms=run.nms, providers=["CUDAExecutionProvider"])
    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    guard = HanReader(
        ((entry.entry_id, (leaf, col), entry.head.char) for leaf, group in sorted(entries.items())
         for col, column in sorted(group.items()) for entry in column),
        classifier.features, sparse=True, references=args.reference_dir,
    )
    second = Recognizer()
    if second.sequence is None:
        raise SystemExit("NDLkotenOCR is not installed under cache/models/ndlkotenocr-lite")
    reader_of = readers(classifier, second)

    documents, pages, lines, units, report = [], [], [], [], {}
    cut: set[str] = set()
    totals = defaultdict(int)
    reached = set()  # the half-leaves the openings were read as
    enlarge = int(copy["enlarge"]) if args.enlarge is None else args.enlarge
    scale = float(copy["scale"]) if args.scale is None else args.scale
    fit = float(copy["fit"]) if args.fit is None else args.fit
    anchored = bool(copy.get("anchored"))
    confirm = int(copy.get("confirm", CONFIRM))
    search = int(copy.get("search", 0))
    bottom_cut = float(copy["bottom_cut"]) if copy.get("bottom_cut") else None
    prefix = f"{CORPUS}-{copy['id']}"
    for volume in copy["volumes"]:
        number = volume["volume"]
        if wanted is not None and number not in wanted:
            continue
        document = document_of(source, copy, volume)
        kept_in_volume = 0
        drift = 0  # how far the volume's leaves have run from its offset, as the openings so far showed
        stream = openings(copy, volume, args.images)
        while True:
            try:
                opening, url, canvas, load_image = next(stream)
            except StopIteration:
                break
            except DownloadError as exc:
                report[f"{prefix}:{number}"] = {"skipped": f"manifest download failed: {exc}"}
                print(json.dumps({"document": document.id, "kept": 0, "error": str(exc)}, ensure_ascii=False), flush=True)
                break
            if only is not None and opening not in only:
                continue
            base = opening - volume["offset"] + drift
            # The leaf the offset gives, then its neighbours either way: a scan may skip or repeat an opening.
            leaves = [base, *(base + sign * step for step in range(1, search + 1) for sign in (1, -1))]
            if not any(entries.get((number, leaf + turn, side)) for leaf in leaves for turn, side in ((0, "b"), (1, "a"))):
                continue
            try:
                image = load_image()
            except (DownloadError, images.ImageError) as exc:
                report[f"{prefix}:{number}:{opening}"] = {"skipped": f"download failed: {exc}"}
                print(json.dumps({"page": f"{prefix}:{number}:{opening}", "leaf": base, "kept": 0, "error": str(exc)}, ensure_ascii=False), flush=True)
                continue
            width, height = image.width, image.height
            raw_image = image
            # The detector and the readers see the opening enlarged; a kept box is written at the image's own size.
            if enlarge != 1:
                image = image.resize((image.width * enlarge, image.height * enlarge), Image.Resampling.LANCZOS)
            boxes = [box for box, _ in detector.boxes_at(image, scale)]
            layout_gutter: float | None = None
            if args.layout:
                try:
                    from glyph_atlas import layout_profile
                    page_layout, _ = layout_profile.analyze_for_source(raw_image, prefix)
                except ImportError:
                    page_layout = None
                if page_layout is not None:
                    boxes = layout_profile.filter_boxes_by_layout(boxes, page_layout, enlarge=enlarge)
                    layout_gutter = layout_profile.gutter_split_x(page_layout, image.width, enlarge=enlarge)
            if bottom_cut is not None:
                limit = image.height * bottom_cut
                boxes = [b for b in boxes if b.y + b.h <= limit]
            unit = leaf_text.side(boxes)
            found = leaf_text.axes(leaf_text.big(boxes, unit), unit) if boxes else []
            even = leaf_text.flat(found, COLUMNS, image.width) if copy.get("comb") else None
            middle = even[0] if even else (leaf_text.gutter(found, image.width, COLUMNS) if found else None)
            if middle is None and layout_gutter is not None:
                middle = layout_gutter
            halves = {}
            if middle is not None:
                for name in ("right", "left"):
                    half = leaf_text.bold(image, [b for b in boxes if (b.x + b.w / 2 > middle) == (name == "right")], unit)
                    halves[name] = (half, *reader_of(image, half, unit),
                                    leaf_text.ruled(middle, even[1], COLUMNS, name == "right") if even else None)

            def attempt(leaf: int, halves=halves, middle=middle, number=number) -> tuple[int, dict]:
                """The opening read as `leaf` verso and the next recto: how many headwords the readers read, and each side's outcome."""
                sides, read = {}, 0
                for name, key in (("right", (number, leaf, "b")), ("left", (number, leaf + 1, "a"))):
                    columns = {column: [entry.head for entry in rows] for column, rows in (entries.get(key) or {}).items()}
                    count = sum(len(heads) for heads in columns.values())
                    if not count:
                        continue
                    if middle is None:
                        sides[name] = (key, {"skipped": "no gutter found", "headwords": count}, None, None, None)
                        continue
                    half, reads, top, axes = halves[name]
                    placed = leaf_text.place(half, columns, COLUMNS, reads, axes)
                    if placed is None:
                        sides[name] = (key, {"skipped": "columns not found", "headwords": count}, None, None, None)
                        continue
                    verdicts = {(column, k): reads(cell.head.char, cell.box)
                                for column, (cells, _) in placed.items() for k, cell in enumerate(cells) if cell.detected}
                    judged = [v for v in verdicts.values() if v is not None]
                    counts = {"headwords": count, "detected": len(verdicts), "judged": len(judged), "read": sum(judged), "kept": 0}
                    if not (len(judged) >= confirm and sum(judged) / len(judged) >= AGREED):
                        counts["skipped"] = "not borne out by the readers"
                    else:
                        read += sum(judged)
                    sides[name] = (key, counts, placed, verdicts, top)
                return read, sides

            leaf, sides = settled(attempt, leaves)
            drift += leaf - base
            page = Page(id=f"{prefix}:{number}:{opening}", document_id=document.id, seq=opening - 1, canvas=canvas,
                        image=url, width=width, height=height, image_kind=copy["image_kind"],
                        transcription={"source": SOURCE, "entry": f"{number}:{leaf}b,{leaf + 1}a", "revision": source["revision"]})
            kept_here = 0
            report[page.id] = {}
            for key, counts, placed, verdicts, top in sides.values():
                reached.add(key)
                side_confirmed = "skipped" not in counts
                if placed is not None:
                    for column, (cells, _) in sorted(placed.items()):
                        column_anchored = any(verdicts.get((column, k)) for k in range(len(cells)))
                        holds = guard.check(raw_image, (
                            (entry.entry_id, column, shrunk(cell.box, enlarge))
                            for entry, cell in zip(entries[key][column], cells, strict=True) if cell.detected
                        ))
                        if holds:
                            counts["held_columns"] = counts.get("held_columns", 0) + 1
                        for entry, (k, cell) in zip(entries[key][column], enumerate(cells), strict=True):
                            if not cell.detected:
                                continue
                            verdict = verdicts.get((column, k))
                            labelled, reason = classify_cell_cut(
                                verdict,
                                error=cell.error,
                                fit=fit,
                                anchored=anchored,
                                column_anchored=column_anchored,
                                side_confirmed=side_confirmed,
                                neighbour_conflict=bool(holds),
                            )
                            box = shrunk(cell.box, enlarge)
                            if labelled:
                                line_id = f"gy-{copy['id']}:{entry.entry_id}"
                                if line_id in cut:
                                    counts["repeated"] = counts.get("repeated", 0) + 1
                                    continue  # the scan shows this leaf on an earlier opening too
                                cut.add(line_id)
                            else:
                                line_id = unlabelled_line_id(copy["id"], number, opening, box, cut)
                                cut.add(line_id)
                            row = entry.row
                            text_char = cell.head.char if labelled else ""
                            line_meta = (
                                {"source": SOURCE, "entry_id": entry.entry_id, "copy": copy["id"], "volume": number,
                                 "小韻號": row.get("小韻號", ""), "反切": row.get("反切", ""),
                                 "音韻地位": row.get("音韻地位", "")}
                                if labelled
                                else {"source": SOURCE, "copy": copy["id"], "volume": number,
                                      "candidate_entry_id": entry.entry_id}
                            )
                            lines.append(Line(id=line_id, page_id=page.id, seq=kept_here + counts["kept"], vertical=True, box=box,
                                              text_raw=text_char, text=text_char, match_method="leaf-text",
                                              meta=line_meta))
                            meta = {"segmentation": SEGMENTATION, "read": verdict, "gap_error": round(min(cell.error, 99.0), 3),
                                    "classifier_top5": top.get((cell.box.x, cell.box.y, cell.box.w, cell.box.h))}
                            if labelled:
                                if entry.corrected:
                                    meta["standard_form"] = entry.corrected
                                upstream = {"source": SOURCE, "entry_id": entry.entry_id, "copy": copy["id"]}
                            else:
                                if holds:
                                    meta["neighbour_conflict"] = holds[column]
                                meta["candidate_char"] = cell.head.char
                                meta["candidate_entry_id"] = entry.entry_id
                                meta["unlabelled_reason"] = reason
                                upstream = {"source": SOURCE, "copy": copy["id"]}
                                counts["unlabelled"] = counts.get("unlabelled", 0) + 1
                            units.append(Unit(
                                id=f"{line_id}:0", document_id=document.id, page_id=page.id, line_id=line_id, seq=0,
                                box=box, text_source=cell.head.char if labelled else None,
                                unicode=f"U+{ord(cell.head.char):04X}" if (labelled and entry.encoded) else None,
                                classification=Classification.IDENTIFIED if (labelled and entry.encoded) else Classification.UNIDENTIFIED,
                                script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
                                upstream=upstream, meta=meta))
                            counts["kept"] += 1
                if not side_confirmed and counts.get("kept"):
                    counts["unconfirmed"] = counts.pop("skipped")
                report[page.id][f"{key[1]}{key[2]}"] = counts
                kept_here += counts.get("kept", 0)
                totals["unlabelled"] += counts.get("unlabelled", 0)
            if kept_here:
                pages.append(page)
                kept_in_volume += kept_here
            totals["kept"] += kept_here
            print(json.dumps({"page": page.id, "leaf": leaf, "kept": kept_here}, ensure_ascii=False), flush=True)
        if kept_in_volume:
            documents.append(document)

    totals["headwords"] = headwords(entries, wanted, None if only is None else reached)
    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_guangyun_headwords.py", *sys.argv[1:]])
    from glyph_atlas import cutter_meta

    stamped_docs = cutter_meta.stamp_documents(
        documents,
        cutter_meta.build_cutter_meta(
            "cut_guangyun_headwords",
            segmentation=SEGMENTATION,
            layout=args.layout,
            features=("paper-sheet", "gutter") if args.layout else (),
        ),
    )
    tables.write(args.output / "documents.parquet", stamped_docs, Document)
    tables.write(args.output / "pages.parquet", pages, Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    if args.report:
        args.report.write_text(json.dumps({"neighbours": guard.report(), "totals": dict(totals), "pages": report}, ensure_ascii=False, indent=1))
    print(json.dumps({"neighbours": guard.report(), "pages": len(pages), "units": len(units), **totals}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
