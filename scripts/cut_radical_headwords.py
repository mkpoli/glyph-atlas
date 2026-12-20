#!/usr/bin/env python3
"""Cut a radical-ordered dictionary's headwords when an edition rearranges entries within each radical.

Used for editions of *Daguangyi Hui Yupian* (e.g. 1315 Yuan and 1431 Ming prints) whose 542 radicals
follow the Songben Yupian order while entries inside each radical differ in order from `SYP.tsv`.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from glyph_atlas import align, images, tables, tape
from glyph_atlas.classify import Classifier
from glyph_atlas.detect import Detector
from glyph_atlas.importers.honkoku_data import canvas_page, canvases, fetch_manifest
from glyph_atlas.net import DownloadError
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
)

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data" / "sources"
RUN = Path("models/align/runs/collection-v2.yaml")
SEGMENTATION = "detector-0.25-radical-set"

MIN_SIM = 0.48
MIN_LEAD = 0.02
RAD_SIM = 0.72
MIN_RAD_HITS = 3
RAD_WINDOW_BACK = 2
RAD_WINDOW_FWD = 25


@dataclass(frozen=True)
class RadEntry:
    entry_id: str
    volume: str
    rad_key: str
    radical: str
    char: str
    encoded: bool


def read_syp_radicals(table: Path) -> tuple[list[str], dict[str, list[RadEntry]]]:
    """Read `SYP.tsv` grouped by ordered `SY_vol_radical` keys."""
    tsv = table / "SYP.tsv" if table.is_dir() else table
    order: list[str] = []
    by_rad: dict[str, list[RadEntry]] = {}
    seen_in_rad: dict[str, set[str]] = {}
    header: list[str] | None = None
    for line in tsv.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if header is None:
            header = parts
            continue
        row = dict(zip(header, parts, strict=False))
        entry_id = row.get("SYID", "").strip()
        char = row.get("Entry", "").strip()
        rad_key = row.get("SY_vol_radical", "").strip()
        radical = row.get("SY_radical", "").strip()
        if not entry_id or not char or not rad_key:
            continue
        m = re.match(r"v(\d+)#", rad_key)
        vol = m.group(1) if m else "1"
        one = len(char) == 1
        cp = ord(char) if one else 0
        pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
        if not (one and not pua):
            continue
        if rad_key not in by_rad:
            order.append(rad_key)
            by_rad[rad_key] = []
            seen_in_rad[rad_key] = set()
        if char in seen_in_rad[rad_key]:
            continue
        seen_in_rad[rad_key].add(char)
        by_rad[rad_key].append(RadEntry(
            entry_id=entry_id,
            volume=vol,
            rad_key=rad_key,
            radical=radical,
            char=char,
            encoded=True,
        ))
    return order, by_rad


def document_of(source: dict, copy: dict, volume: str) -> Document:
    corpus = source["corpus"]
    printing = copy.get("printing", source["printing"])
    copy_dating = copy.get("dating", [])
    return Document(
        id=f"{corpus}-{copy['id']}:{volume}",
        title=f"{source['work']}{source['volumes'][volume]}（{printing}，{copy['of']}）",
        source_refs={source["id"]: source["volumes"][volume], "images": copy["repository"]},
        holder=copy["holder"],
        shelfmark=copy.get("shelfmark"),
        production="printed/woodblock",
        origin=copy.get("origin", "china"),
        genre=["dictionary"],
        text_register=Register(source["register"]),
        image_kind=copy["image_kind"],
        dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                for d in [*copy_dating, *source["dating"]]],
        image_rights=Rights(licence=Licence(copy["licence"]), holder=copy["holder"], attribution=copy["attribution"],
                            evidence=copy.get("licence_evidence", copy["repository"])),
        text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"], attribution=source["attribution"],
                           evidence=source["licence_evidence"]),
        meta={"volume": source["volumes"][volume], "edition": copy["title"], "copy": copy["id"]},
    )


def leaves(copy: dict, folder: Path | None, only: set[int] | None, start_leaf: int = 1) -> Iterator[tuple[int, str, str | None, Image.Image | None]]:
    if copy.get("kind") == "ndl-iiif":
        pids = [str(p) for p in copy["pids"]] if copy.get("pids") else [str(copy["pid"])]
        cache = images.images_root()
        cached_rows = {r.url: r for r in images._read_index(cache) if r.superseded_by is None}
        index = 0
        for pid in pids:
            manifest = fetch_manifest(f"https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json")
            for canvas in canvases(manifest):
                index += 1
                if (only is not None and index not in only) or (only is None and index < start_leaf):
                    continue
                canvas_id, url, _, _ = canvas_page(canvas)
                try:
                    row = cached_rows.get(url)
                    path = images._file_for(cache, row) if row is not None else None
                    if path is None or not path.is_file():
                        images.fetch(url)
                        path = images.path_for(url)
                    if path is None:
                        raise images.ImageError(f"cached image missing for {url}")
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

    path = folder / copy["file"]
    if hashlib.sha1(path.read_bytes()).hexdigest() != copy["sha1"]:
        raise SystemExit(f"{path} is not the file its source pins")
    document = pymupdf.open(path)
    for index in range(len(document)):
        if (only is not None and index + 1 not in only) or (only is None and index + 1 < start_leaf):
            continue
        embedded = document[index].get_images(full=True)
        if len(embedded) != 1:
            continue
        url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(copy['file'].replace(' ', '_'))}#page={index + 1}"
        data = document.extract_image(embedded[0][0])
        yield index + 1, url, None, Image.open(io.BytesIO(data["image"])).convert("RGB")


def halves(image: Image.Image, boxes: list[Box], *, gutter_x: float | None = None) -> list[tuple[str, list[Box]]]:
    if image.width <= image.height:
        return [("single", boxes)]
    mid = gutter_x if gutter_x is not None and 0.25 * image.width <= gutter_x <= 0.75 * image.width else image.width / 2
    right = [b for b in boxes if b.x + b.w / 2 >= mid]
    left = [b for b in boxes if b.x + b.w / 2 < mid]
    return [("right", right), ("left", left)]


def big_headword_boxes(boxes: list[Box]) -> list[Box]:
    """Select headword-sized boxes, rejecting double-column small commentary characters."""
    if len(boxes) < 20:
        return []
    ws = np.array([b.w for b in boxes], dtype=np.float32)
    hs = np.array([b.h for b in boxes], dtype=np.float32)
    med_w = float(np.median(ws))
    med_h = float(np.median(hs))
    out: list[Box] = []
    for b in boxes:
        if b.w < 1.35 * med_w or b.h < 1.25 * med_h:
            continue
        ratio = b.w / max(b.h, 1)
        if not (0.55 <= ratio <= 1.85):
            continue
        out.append(b)
    # Sort right-to-left by coarse column, then top-to-bottom.
    out.sort(key=lambda b: (-round(b.x / max(med_w * 2, 1)), b.y))
    return out


def native(box: Box, enlarge: int) -> Box:
    if enlarge == 1:
        return box
    return Box(x=box.x // enlarge, y=box.y // enlarge, w=max(1, box.w // enlarge), h=max(1, box.h // enlarge))


def parse_leaves(spec: str | None) -> set[int] | None:
    if not spec:
        return None
    out: set[int] = set()
    for part in spec.split(","):
        if "-" in part:
            lo, hi = (int(x) for x in part.split("-", 1))
            out.update(range(lo, hi + 1))
        else:
            out.add(int(part))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("copy")
    parser.add_argument("output", type=Path)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--fonts", required=True)
    parser.add_argument("--leaves", help="comma-separated page numbers or ranges")
    parser.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                        help="use glyph-cutter kyokaku border and gutter layout gating (default: on)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    source = yaml.safe_load((SOURCES / f"{args.source}.yaml").read_text(encoding="utf-8"))
    copy = next((c for c in source["copies"] if c["id"] == args.copy), None)
    if copy is None:
        raise SystemExit(f"{args.source}.yaml lists no copy {args.copy!r}")

    rad_order, by_rad = read_syp_radicals(args.table)
    only = parse_leaves(args.leaves)

    run = align.load_run(RUN)
    detector = Detector(run.detector, score=run.score, nms=run.nms, providers=["CUDAExecutionProvider"])
    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    anchors = tape.Anchors(args.fonts.split(","), classifier.features)

    # Pre-embed each radical's entries on demand (cached per radical).
    rad_vecs_cache: dict[str, tuple[list[RadEntry], np.ndarray]] = {}

    def rad_vecs(rk: str) -> tuple[list[RadEntry], np.ndarray]:
        if rk not in rad_vecs_cache:
            ents = by_rad[rk]
            valid: list[RadEntry] = []
            vecs: list[np.ndarray] = []
            for e in ents:
                v = anchors(e.char)
                if v is not None:
                    valid.append(e)
                    vecs.append(v)
            mat = np.stack(vecs) if vecs else np.zeros((0, 0), dtype=np.float32)
            rad_vecs_cache[rk] = (valid, mat)
        return rad_vecs_cache[rk]

    enlarge = int(copy["enlarge"])
    scale = float(copy["scale"])
    top_cut = float(copy["top_cut"]) if copy.get("top_cut") else None
    bottom_cut = float(copy["bottom_cut"]) if copy.get("bottom_cut") else None
    start_leaf = int(copy.get("start_leaf", 1))
    corpus = source["corpus"]
    prefix = source["prefix"]

    cur_rad = 0
    best_for_entry: dict[str, tuple[float, int, str, str | None, tuple[int, int], Box, RadEntry, float]] = {}
    report: list[dict] = []

    for leaf, url, canvas, image in leaves(copy, args.pdf, only, start_leaf=start_leaf):
        if image is None:
            report.append({"leaf": leaf, "side": "both", "skipped": "download failed"})
            continue
        big = image if enlarge == 1 else image.resize((image.width * enlarge, image.height * enlarge), Image.Resampling.LANCZOS)
        boxes = [b for b, _ in detector.boxes_at(big, scale)]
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
            lo_y = big.height * top_cut
            boxes = [b for b in boxes if b.y >= lo_y]
        if bottom_cut is not None:
            hi_y = big.height * bottom_cut
            boxes = [b for b in boxes if b.y + b.h <= hi_y]

        for side, part in halves(big, boxes, gutter_x=gutter_x):
            bigs = big_headword_boxes(part)
            if len(bigs) < 5:
                report.append({"leaf": leaf, "side": side, "skipped": "too few headwords"})
                continue
            crops = np.stack([classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for b in bigs])

            # Locate active radical(s) in monotonic window, falling back to full scan if needed.
            lo_r = max(0, cur_rad - RAD_WINDOW_BACK)
            hi_r = min(len(rad_order), cur_rad + RAD_WINDOW_FWD)
            windows = [(lo_r, hi_r)] if only is None else [(0, len(rad_order))]
            if only is None:
                windows.append((0, len(rad_order)))

            chosen_rads: list[int] = []
            for w_lo, w_hi in windows:
                scores: list[tuple[int, float, int]] = []
                for ri in range(w_lo, w_hi):
                    ents, mat = rad_vecs(rad_order[ri])
                    if len(ents) == 0:
                        continue
                    sim = crops @ mat.T
                    best_per_crop = sim.max(axis=1)
                    hits = int((best_per_crop >= RAD_SIM).sum())
                    if hits >= MIN_RAD_HITS:
                        scores.append((hits, float(best_per_crop[best_per_crop >= RAD_SIM].sum()), ri))
                if scores:
                    scores.sort(reverse=True)
                    top_ri = scores[0][2]
                    # Include up to 2 adjacent radicals if they also have >= MIN_RAD_HITS.
                    chosen_rads = [ri for _, _, ri in scores[:3] if abs(ri - top_ri) <= 3]
                    chosen_rads.sort()
                    cur_rad = max(cur_rad, chosen_rads[-1])
                    break

            if not chosen_rads:
                report.append({"leaf": leaf, "side": side, "bigs": len(bigs), "skipped": "no radical match"})
                continue

            # Build union candidate set from chosen radicals (dedup by char).
            pool_ents: list[RadEntry] = []
            pool_vecs: list[np.ndarray] = []
            seen_chars: set[str] = set()
            for ri in chosen_rads:
                ents, mat = rad_vecs(rad_order[ri])
                for idx_e, e in enumerate(ents):
                    if e.char not in seen_chars:
                        seen_chars.add(e.char)
                        pool_ents.append(e)
                        pool_vecs.append(mat[idx_e])
            if len(pool_ents) < 2:
                report.append({"leaf": leaf, "side": side, "skipped": "tiny radical pool"})
                continue

            mat = np.stack(pool_vecs)
            sim = crops @ mat.T  # (n_crops, n_pool)
            best_c = sim.argmax(axis=1)
            best_s = sim[np.arange(len(bigs)), best_c]
            # Second best per crop
            part_top2 = np.partition(sim, -2, axis=1)[:, -2]
            best_box_for_c = sim.argmax(axis=0)

            kept = 0
            for j, b in enumerate(bigs):
                ci = int(best_c[j])
                s_val = float(best_s[j])
                lead = s_val - float(part_top2[j])
                if s_val < MIN_SIM or lead < MIN_LEAD:
                    continue
                if int(best_box_for_c[ci]) != j:
                    continue
                entry = pool_ents[ci]
                prev = best_for_entry.get(entry.entry_id)
                if prev is None or s_val > prev[0]:
                    best_for_entry[entry.entry_id] = (s_val, leaf, url, canvas, image.size, native(b, enlarge), entry, lead)
                    kept += 1

            rads_str = ",".join(rad_order[ri] for ri in chosen_rads)
            row = {"leaf": leaf, "side": side, "bigs": len(bigs), "rads": rads_str, "kept": kept}
            report.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)

    documents: dict[str, Document] = {}
    pages: dict[int, Page] = {}
    lines: list[Line] = []
    units: list[Unit] = []
    for sim_val, leaf, url, canvas, size, box, entry, lead in sorted(best_for_entry.values(), key=lambda x: (x[1], x[6].entry_id)):
        volume = entry.volume
        doc_id = f"{corpus}-{copy['id']}:{volume}"
        page_id = f"{corpus}-{copy['id']}:{leaf}"
        if leaf in pages and pages[leaf].document_id != doc_id:
            continue
        documents.setdefault(volume, document_of(source, copy, volume))
        if leaf not in pages:
            pages[leaf] = Page(
                id=page_id, document_id=doc_id, seq=leaf - 1, canvas=canvas, image=url,
                width=size[0], height=size[1], image_kind=copy["image_kind"],
                transcription={"source": source["id"], "entry": entry.rad_key, "revision": source["revision"]},
            )
        line_id = f"{prefix}-{copy['id']}:{entry.entry_id}"
        lines.append(Line(
            id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box,
            text_raw=entry.char, text=entry.char, match_method="radical-set",
            match_confidence=round(sim_val, 4),
            meta={"source": source["id"], "entry_id": entry.entry_id, "vol_radical": entry.rad_key, "radical": entry.radical},
        ))
        units.append(Unit(
            id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0, box=box,
            text_source=entry.char, unicode=f"U+{ord(entry.char):04X}",
            classification=Classification.IDENTIFIED, script=Script.HAN,
            method="detect-align", review=ReviewState.MACHINE,
            upstream={"source": source["id"], "entry_id": entry.entry_id, "copy": copy["id"]},
            meta={"segmentation": SEGMENTATION, "similarity": round(sim_val, 3), "lead": round(lead, 3), "label": "radical headword"},
        ))

    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_radical_headwords.py", *sys.argv[1:]])
    order = sorted(documents, key=lambda v: (len(v), v))
    from glyph_atlas import cutter_meta

    stamped_docs = cutter_meta.stamp_documents(
        [documents[v] for v in order],
        cutter_meta.build_cutter_meta(
            "cut_radical_headwords",
            segmentation=SEGMENTATION,
            layout=args.layout,
            features=("paper-sheet", "gutter") if args.layout else (),
        ),
    )
    tables.write(args.output / "documents.parquet", stamped_docs, Document)
    tables.write(args.output / "pages.parquet", [pages[l] for l in sorted(pages)], Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    totals = {
        "half_leaves": len(report),
        "kept": len(units),
        "skipped": dict(Counter(r["skipped"] for r in report if "skipped" in r)),
    }
    if args.report:
        args.report.write_text(json.dumps({"totals": totals, "pages": report}, ensure_ascii=False, indent=1))
    print(json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
