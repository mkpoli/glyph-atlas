"""Import the CC-BY-4.0 Hán-Nôm OCR Training Corpus (`Aerbote88/nom-ocr-data`).

The Hugging Face dataset (`pages/train-*.parquet`) bundles full-resolution page images from
historical Vietnamese Hán-Nôm woodblock prints (VNPF / National Library of Vietnam / Columbia
University Libraries, Digitizing Vietnam) alongside per-character bounding boxes seeded by
Kandianguji and Nôm Na Việt OCR and corrected by a human annotator.

Every character box on included works is preserved under the keep-all-cuts policy (寧濫毋缺):
- Standard single CJK Unified Ideographs (BMP and Extensions A–I, not marked `uncertain`) are
  emitted as `Classification.IDENTIFIED` with `ReviewState.TRANSCRIBER`.
- Private Use Area codepoints (VNPF/NomNaTong Plane 15), `uncertain=True` crops, punctuation,
  empty strings, and multi-character boxes are kept unlabelled (`unicode=None`) with the raw
  annotation, PUA codepoint, IDS decomposition, and labeler note preserved in `meta`.
- Works carrying restrictive third-party watermarks (e.g. `thanh-giao-yeu-ly-quoc-ngu-mtr7trnm`
  with Vatican Library ALL RIGHTS RESERVED watermarks) are excluded by default.
"""

from __future__ import annotations

import argparse
import io
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml
from PIL import Image

from .. import images, refs, tables
from ..schema import (
    Box,
    Classification,
    Confidence,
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
    UnitKind,
)
from .kandian import PUNCTUATION_CHARS
from .shadowscript import group_vertical_columns

DEFAULT_EXCLUDED_SLUGS = frozenset({"thanh-giao-yeu-ly-quoc-ngu-mtr7trnm"})
DATASET_URL = "https://huggingface.co/datasets/Aerbote88/nom-ocr-data"


@dataclass(frozen=True)
class NomChar:
    text: str
    confidence: float | None
    offset: int | None
    uncertain: bool
    ids: str
    note: str


def is_pua(ch: str) -> bool:
    """Return True if single character `ch` is in a Unicode Private Use Area."""
    if len(ch) != 1:
        return False
    cp = ord(ch)
    return (
        0xE000 <= cp <= 0xF8FF
        or 0xF0000 <= cp <= 0xFFFFD
        or 0x100000 <= cp <= 0x10FFFD
    )


def is_standard_cjk(ch: str) -> bool:
    """Return True if `ch` is a single standard CJK ideograph (including Extensions A–I)."""
    if len(ch) != 1 or ch in PUNCTUATION_CHARS or is_pua(ch):
        return False
    cp = ord(ch)
    return (
        0x3400 <= cp <= 0x4DBF  # Ext A
        or 0x4E00 <= cp <= 0x9FFF  # BMP
        or 0xF900 <= cp <= 0xFAFF  # Compatibility
        or 0x20000 <= cp <= 0x2A6DF  # Ext B
        or 0x2A700 <= cp <= 0x2EBEF  # Ext C–F
        or 0x2EBF0 <= cp <= 0x2EE5F  # Ext I
        or 0x2F800 <= cp <= 0x2FA1F  # Compatibility Supplement
        or 0x30000 <= cp <= 0x323AF  # Ext G–H
        or 0x323B0 <= cp <= 0x3347F  # Ext J
    )


def import_nom_ocr_data(
    parquet_path: Path,
    source_yaml: Path,
    image_dir: Path,
    output_dir: Path,
    *,
    cache_root: Path | None = None,
    register_images: bool = True,
    excluded_slugs: frozenset[str] | None = None,
) -> dict[str, int]:
    """Import `Aerbote88/nom-ocr-data` pages parquet into a Glyph Atlas corpus directory."""
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = str(source.get("prefix") or "nom-ocr")
    works_meta: dict[str, dict[str, Any]] = dict(source.get("works") or {})
    yaml_excluded = frozenset(source.get("excluded_slugs") or ())
    skip_slugs = DEFAULT_EXCLUDED_SLUGS | yaml_excluded if excluded_slugs is None else excluded_slugs

    image_rights = Rights(
        licence=Licence.PUBLIC_DOMAIN,
        attribution=(
            "Vietnamese Nôm Preservation Foundation (VNPF, 1999–2018) / National Library of Vietnam / "
            "Columbia University Libraries (Digitizing Vietnam)"
        ),
        url=DATASET_URL,
    )
    text_rights = Rights(
        licence=Licence(source.get("licence") or "CC-BY-4.0"),
        attribution=str(source.get("attribution") or "Albert Errickson (Aerbote88/nom-ocr-data, CC BY 4.0)"),
        url=DATASET_URL,
    )

    table = pq.read_table(
        parquet_path,
        columns=["slug", "page", "width", "height", "image", "chars"],
    )

    rows_by_slug: dict[str, list[int]] = defaultdict(list)
    for row_idx in range(table.num_rows):
        slug = str(table["slug"][row_idx].as_py())
        if slug in skip_slugs:
            continue
        rows_by_slug[slug].append(row_idx)

    documents: list[Document] = []
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    labelled = 0
    unlabelled = 0
    pua_count = 0
    uncertain_count = 0

    for slug in sorted(rows_by_slug):
        wmeta = works_meta.get(slug, {})
        short_id = str(wmeta.get("short_id") or slug)
        doc_id = f"{source_id}:{short_id}"
        title = str(wmeta.get("title") or short_id)
        dating = [Dating(**d) for d in (wmeta.get("dating") or [])]

        documents.append(
            Document(
                id=doc_id,
                title=title,
                source_refs={
                    source_id: slug,
                    "dataset": DATASET_URL,
                },
                holder=str(wmeta.get("holder") or source.get("holder") or ""),
                shelfmark=wmeta.get("shelfmark") or None,
                production=str(wmeta.get("production") or source.get("production") or "printed/woodblock"),
                origin=str(wmeta.get("origin") or source.get("origin") or "vietnam"),
                genre=list(wmeta.get("genre") or source.get("genre") or ["literature"]),
                text_register=Register(wmeta.get("register") or source.get("register") or "mixed"),
                dating=dating,
                image_kind="flat-reproduction",
                image_rights=image_rights,
                text_rights=text_rights,
                meta={"nom_ocr_slug": slug, "work": str(wmeta.get("work") or title)},
            )
        )

        slug_dir = image_dir / short_id
        slug_dir.mkdir(parents=True, exist_ok=True)

        row_entries = sorted(
            ((int(table["page"][idx].as_py()), idx) for idx in rows_by_slug[slug]),
            key=lambda pair: pair[0],
        )

        for seq, (page_no, row_idx) in enumerate(row_entries):
            img_struct = table["image"][row_idx].as_py()
            img_bytes = img_struct["bytes"] if isinstance(img_struct, dict) else img_struct
            img_path = slug_dir / f"p{page_no:04d}.jpg"
            with Image.open(io.BytesIO(img_bytes)) as im:
                iw, ih = im.size
                if not img_path.exists():
                    im.convert("RGB").save(img_path, format="JPEG", quality=92)

            page_url = f"{DATASET_URL}#{slug}/page={page_no}"
            if register_images:
                images.register(img_path, page_url, root=cache_root, width=iw, height=ih)

            page_id = f"{source_id}:{short_id}:p{page_no:04d}"
            pages.append(
                Page(
                    id=page_id,
                    document_id=doc_id,
                    seq=seq,
                    canvas=None,
                    image=page_url,
                    width=iw,
                    height=ih,
                    image_kind="flat-reproduction",
                    meta={"nom_ocr_slug": slug, "nom_ocr_page": page_no},
                )
            )

            raw_chars = table["chars"][row_idx].as_py() or []
            mapped_items: list[tuple[NomChar, Box]] = []
            for c in raw_chars:
                bbox = c.get("bbox_px") or []
                if len(bbox) != 4:
                    continue
                bx, by, bw, bh = (round(v) for v in bbox)
                x1 = max(0, min(iw - 1, bx))
                y1 = max(0, min(ih - 1, by))
                x2 = max(0, min(iw, bx + bw))
                y2 = max(0, min(ih, by + bh))
                if x2 - x1 < 4 or y2 - y1 < 4:
                    continue
                conf_raw = c.get("confidence")
                conf = float(conf_raw) if conf_raw is not None else None
                mapped_items.append(
                    (
                        NomChar(
                            text=(c.get("text") or "").strip(),
                            confidence=conf,
                            offset=int(c["offset"]) if c.get("offset") is not None else None,
                            uncertain=bool(c.get("uncertain")),
                            ids=(c.get("ids") or "").strip(),
                            note=(c.get("note") or "").strip(),
                        ),
                        Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1),
                    )
                )

            columns = group_vertical_columns(mapped_items)
            for col_idx, col in enumerate(columns):
                lx1 = min(b.x for _, b in col)
                ly1 = min(b.y for _, b in col)
                lx2 = max(b.x + b.w for _, b in col)
                ly2 = max(b.y + b.h for _, b in col)
                line_id = f"{unit_prefix}:{short_id}:p{page_no:04d}:l{col_idx:03d}"
                line_text = "".join(nc.text for nc, _ in col)
                line_units: list[Unit] = []

                for char_idx, (nc, box) in enumerate(col):
                    ch_str = nc.text
                    meta: dict[str, Any] = {"nom_ocr_slug": slug, "nom_ocr_page": page_no}
                    if nc.offset is not None:
                        meta["nom_ocr_offset"] = nc.offset
                    if nc.ids:
                        meta["nom_ocr_ids"] = nc.ids
                    if nc.note:
                        meta["nom_ocr_note"] = nc.note

                    if nc.uncertain:
                        uncertain_count += 1
                        unlabelled += 1
                        meta["uncertain"] = True
                        unicode_val: str | None = None
                        classification = Classification.AMBIGUOUS if ch_str else Classification.UNIDENTIFIED
                        script = Script.HAN
                        review = ReviewState.MACHINE
                    elif is_pua(ch_str):
                        pua_count += 1
                        unlabelled += 1
                        meta["nom_pua"] = f"U+{ord(ch_str):04X}"
                        unicode_val = None
                        classification = Classification.AMBIGUOUS
                        script = Script.HAN
                        review = ReviewState.TRANSCRIBER
                    elif is_standard_cjk(ch_str):
                        labelled += 1
                        unicode_val = f"U+{ord(ch_str):04X}"
                        classification = Classification.IDENTIFIED
                        script = refs.script_of(ch_str)
                        if script is Script.UNKNOWN:
                            script = Script.HAN
                        review = ReviewState.TRANSCRIBER
                    else:
                        unlabelled += 1
                        meta["low_confidence"] = True
                        unicode_val = None
                        classification = Classification.AMBIGUOUS if ch_str else Classification.UNIDENTIFIED
                        script = Script.HAN
                        review = ReviewState.MACHINE

                    line_units.append(
                        Unit(
                            id=f"{line_id}:{char_idx}",
                            document_id=doc_id,
                            page_id=page_id,
                            line_id=line_id,
                            seq=char_idx,
                            box=box,
                            kind=UnitKind.CHAR,
                            granularity="char",
                            text_source=ch_str or None,
                            unicode=unicode_val,
                            classification=classification,
                            script=script,
                            method="import",
                            confidence=Confidence(
                                score=nc.confidence,
                                model="kandian-ocr+nomnaviet+human",
                            ),
                            review=review,
                            upstream={"source": source_id, "slug": slug, "page": str(page_no)},
                            active=True,
                            meta=meta,
                        )
                    )

                if line_units:
                    lines.append(
                        Line(
                            id=line_id,
                            page_id=page_id,
                            seq=col_idx,
                            box=Box(x=lx1, y=ly1, w=lx2 - lx1, h=ly2 - ly1),
                            vertical=True,
                            role="main",
                            text_raw=line_text,
                            text=line_text,
                            match_method="nom-ocr-data",
                            meta={"nom_ocr_slug": slug, "nom_ocr_page": page_no},
                        )
                    )
                    units.extend(line_units)

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", documents, Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {
        "documents": len(documents),
        "pages": len(pages),
        "lines": len(lines),
        "units": len(units),
        "labelled": labelled,
        "unlabelled": unlabelled,
        "pua": pua_count,
        "uncertain": uncertain_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import Aerbote88/nom-ocr-data pages.parquet into a Glyph Atlas corpus."
    )
    parser.add_argument("--parquet", type=Path, required=True, help="Path to pages.parquet")
    parser.add_argument("--source-yaml", type=Path, default=Path("data/sources/nom-ocr-data.yaml"))
    parser.add_argument("--image-dir", type=Path, default=Path("cache/nom-ocr-data/pages"))
    parser.add_argument("--output-dir", type=Path, default=Path("work/nom-ocr-data"))
    parser.add_argument("--no-register", action="store_true", help="Skip registering images in cache/images")
    args = parser.parse_args(argv)
    stats = import_nom_ocr_data(
        parquet_path=args.parquet,
        source_yaml=args.source_yaml,
        image_dir=args.image_dir,
        output_dir=args.output_dir,
        register_images=not args.no_register,
    )
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
