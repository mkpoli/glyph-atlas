#!/usr/bin/env python3
"""Ingest 玄晖allen's Naikaku Bunko 《鉅宋廣韻》 cut-box package into a Glyph Atlas dataset.

Reads `0bf0c8fd-ef6b-4a57-8fab-c89c3d8f3b79-钜宋广韵.zip` (or an extracted directory)
containing:
  - `字头坐标.csv`: 25,333 headword bounding boxes + Unicode/IDS labels + notes
  - `字条坐标.csv`: 28,520 entry rectangular segments covering 25,232 entries
  - `原页/01..05/*.jpg`: 194 full-page National Archives of Japan scans

Every headword cut and entry segment is retained (寧濫毋缺). Single-character
headwords are recorded as `classification='identified'` with `unicode='U+XXXX'`;
IDS/multi-character headwords are recorded as `classification='unencoded'` with
their IDS preserved in `text_source` and `meta['ids']`.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote

from PIL import Image

from glyph_atlas import images, tables
from glyph_atlas.schema import Box, Dating, Document, Line, Page, Rights, Unit

BOOK = "guangyun-naj"
PREFIX = "gy-naj"
COPY = "naj"
PACKAGE_NAME = "0bf0c8fd-ef6b-4a57-8fab-c89c3d8f3b79-钜宋广韵.zip"
RECEIVED = "2026-12-20"
REPOSITORY = "https://www.digital.archives.go.jp/file/2324014"
HOLDER = "国立公文書館（内閣文庫）"
SHELFMARK = "重００３－０００３"
EDITION = "鉅宋廣韻 五卷 宋乾道五年（1169）建寧府黃三八郎刻本（內閣文庫藏完本）"

VOLUME_LABELS: dict[str, str] = {
    "1": "卷一\u3000上平聲",
    "2": "卷二\u3000下平聲",
    "3": "卷三\u3000上聲",
    "4": "卷四\u3000去聲",
    "5": "卷五\u3000入聲",
}


class PackageSource:
    """Uniform read-only reader over an extracted directory or a `.zip` archive."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._zip: zipfile.ZipFile | None = None
        self._prefix = ""
        if path.is_file() and path.suffix.lower() == ".zip":
            self._zip = zipfile.ZipFile(path)
            names = [n for n in self._zip.namelist() if not n.endswith("/")]
            top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
            if len(top_dirs) == 1 and not any("/" not in n for n in names):
                self._prefix = f"{next(iter(top_dirs))}/"
        elif not path.is_dir():
            raise FileNotFoundError(f"Package not found: {path}")

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()
            self._zip = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _member(self, rel: str) -> str:
        return f"{self._prefix}{rel}"

    def read_bytes(self, rel: str) -> bytes:
        if self._zip is not None:
            return self._zip.read(self._member(rel))
        return (self.path / rel).read_bytes()

    def read_csv(self, rel: str) -> list[dict[str, str]]:
        text = self.read_bytes(rel).decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(text)))


def _build_document(vol: str) -> Document:
    vlabel = VOLUME_LABELS.get(vol, f"卷{vol}")
    return Document(
        id=f"{BOOK}:{vol}",
        title=f"廣韻{vlabel}（宋乾道五年刻本，國立公文書館（內閣文庫）藏）",
        source_refs={
            "guangyun-zecuntang": vlabel,
            "images": REPOSITORY,
            "boxes": f"allen:{PACKAGE_NAME}",
        },
        holder=HOLDER,
        shelfmark=SHELFMARK,
        production="printed/woodblock",
        origin="china",
        style="unassessed",
        genre=["dictionary"],
        text_register="kanbun",
        dating=[
            Dating(
                literal="宋乾道五年建寧府黃三八郎刻本",
                start=1169,
                end=1169,
                kind="publication",
                evidence=REPOSITORY,
            ),
            Dating(
                literal="大中祥符元年六月五日勅",
                start=1008,
                end=1008,
                kind="composition",
                evidence="澤存堂本卷首 大中祥符元年六月五日牒（東京大學東洋文化研究所 倉石文庫10505）",
            ),
        ],
        hands=[],
        image_kind="flat-reproduction",
        image_rights=Rights(
            licence="PD",
            holder=HOLDER,
            attribution="国立公文書館デジタルアーカイブ（鉅宋広韻，重003-0003，宋乾道五年建寧府黃三八郎刻本）",
            evidence="https://www.digital.archives.go.jp/secondary-use",
            checked=date(2026, 12, 22),
        ),
        text_rights=Rights(
            licence="unknown",
            holder="玄晖allen",
            attribution=f"玄晖allen《鉅宋廣韻切框數據》（{RECEIVED}，{PACKAGE_NAME}）",
        ),
        meta={
            "copy": COPY,
            "edition": EDITION,
            "volume": vlabel,
            "boxes": "allen",
            "package": PACKAGE_NAME,
            "received": RECEIVED,
        },
    )


def _stage_jpeg_bytes(
    img_bytes: bytes,
    url: str,
    width: int,
    height: int,
    cache_root: Path,
    staged: list[images.ImageRecord],
) -> images.ImageRecord:
    digest = hashlib.sha256(img_bytes).hexdigest()
    target = cache_root / digest[:2] / f"{digest}.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    needs_write = not (target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest)
    if needs_write:
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{digest}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(img_bytes)
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    rec = images.ImageRecord(
        url=url,
        service=images.service_of(url),
        sha256=digest,
        bytes=len(img_bytes),
        fetched_at=datetime.now(UTC),
        width=width,
        height=height,
    )
    staged.append(rec)
    return rec


def _commit_staged(cache_root: Path, staged: list[images.ImageRecord]) -> int:
    if not staged:
        return 0
    new_by_url = {r.url: r for r in staged}
    with tables.locked(cache_root / "index.parquet"):
        rows: list[images.ImageRecord] = []
        for row in images._read_index(cache_root):
            if row.url in new_by_url and row.superseded_by is None:
                if row.sha256 == new_by_url[row.url].sha256:
                    continue
                row = row.model_copy(update={"superseded_by": new_by_url[row.url].sha256})
            rows.append(row)
        rows.extend(new_by_url.values())
        images._write_index(cache_root, rows)
    count = len(new_by_url)
    staged.clear()
    return count


def _page_id(vol: str, image_no: str) -> str:
    return f"{BOOK}:v{int(vol)}-{int(image_no):04d}"


def _classify_label(label: str) -> tuple[str | None, str, dict[str, Any]]:
    """Classify `字图归字或IDS` into (unicode_cp, classification, extra_meta)."""
    cleaned = label.strip()
    if not cleaned:
        return None, "unassessed", {}
    if len(cleaned) == 1:
        return f"U+{ord(cleaned):04X}", "identified", {}
    return None, "unencoded", {"ids": cleaned}


def ingest_guangyun_allen(
    package: Path,
    out_dir: Path,
    *,
    verify_images: bool = True,
    stage_images: bool = False,
    cache_dir: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Ingest 玄晖allen's `鉅宋廣韻` package into a validated Glyph Atlas dataset."""
    if out_dir.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {out_dir}")
        shutil.rmtree(out_dir)

    with PackageSource(package) as src:
        head_rows = src.read_csv("字头坐标.csv")
        entry_rows = src.read_csv("字条坐标.csv")

        # Collect all pages referenced by headwords or entry segments.
        page_specs: dict[tuple[int, int], tuple[str, int, int]] = {}
        for row in (*head_rows, *entry_rows):
            key = (int(row["卷"]), int(row["原图号"]))
            rel = row["原图路径"]
            w, h = int(row["原图宽"]), int(row["原图高"])
            prev = page_specs.get(key)
            if prev is not None and prev != (rel, w, h):
                raise ValueError(f"Conflicting page metadata for {key}: {prev} vs {(rel, w, h)}")
            page_specs[key] = (rel, w, h)

        staged: list[images.ImageRecord] = []
        cache_root = images.images_root(cache_dir) if stage_images else None
        pages_by_key: dict[tuple[int, int], Page] = {}
        verified_jpegs = 0

        for seq, key in enumerate(sorted(page_specs.keys())):
            vol_int, img_no = key
            rel, expected_w, expected_h = page_specs[key]
            sha256: str | None = None
            if verify_images or stage_images:
                img_bytes = src.read_bytes(rel)
                sha256 = hashlib.sha256(img_bytes).hexdigest()
                with Image.open(io.BytesIO(img_bytes)) as im:
                    if im.size != (expected_w, expected_h):
                        raise ValueError(
                            f"Image size mismatch for {rel}: expected {(expected_w, expected_h)}, got {im.size}"
                        )
                verified_jpegs += 1
            else:
                img_bytes = None

            url = f"{REPOSITORY}#file={quote(rel)}"
            if stage_images and cache_root is not None and img_bytes is not None:
                _stage_jpeg_bytes(img_bytes, url, expected_w, expected_h, cache_root, staged)

            pid = _page_id(str(vol_int), str(img_no))
            pages_by_key[key] = Page(
                id=pid,
                document_id=f"{BOOK}:{vol_int}",
                seq=seq,
                image=url,
                width=expected_w,
                height=expected_h,
                sha256=sha256,
                style="unassessed",
                image_kind="flat-reproduction",
                meta={
                    "volume": vol_int,
                    "image_no": img_no,
                    "source_relpath": rel,
                },
            )

        # Build headword text per entry for line transcriptions.
        heads_by_entry: dict[str, list[str]] = collections.defaultdict(list)
        for h in head_rows:
            heads_by_entry[h["字条编号"]].append(h["字图归字或IDS"].strip())

        # Build entry segments in lines.parquet (寧濫毋缺: zero filtering).
        lines: list[Line] = []
        seen_seg_ids: set[str] = set()
        line_by_entry_page: dict[tuple[str, str], str] = {}
        for idx, s in enumerate(entry_rows):
            eid = s["字条编号"]
            seg = int(s["段次"])
            seg_total = int(s["总段数"])
            lid = f"{PREFIX}:entry-{eid}:s{seg:02d}"
            if lid in seen_seg_ids:
                raise ValueError(f"Duplicate entry segment {lid} in 字条坐标.csv")
            seen_seg_ids.add(lid)

            key = (int(s["卷"]), int(s["原图号"]))
            page = pages_by_key[key]
            x0, y0, x1, y1 = int(s["x0"]), int(s["y0"]), int(s["x1"]), int(s["y1"])
            if not (0 <= x0 < x1 <= page.width and 0 <= y0 < y1 <= page.height):
                raise ValueError(
                    f"Out-of-bounds entry segment {lid} on {page.id}: "
                    f"({x0}, {y0}, {x1}, {y1}) vs ({page.width}, {page.height})"
                )

            label_text = "".join(heads_by_entry.get(eid, []))
            line_by_entry_page.setdefault((eid, page.id), lid)
            lines.append(
                Line(
                    id=lid,
                    page_id=page.id,
                    seq=idx,
                    box=Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0),
                    vertical=True,
                    role="main",
                    text_raw=label_text,
                    text=label_text,
                    match_method="contributor-box",
                    meta={
                        "boxes": "allen",
                        "entry": eid,
                        "volume": int(s["卷"]),
                        "rhyme_seq": int(s["韵序"]),
                        "rhyme": s["韵目"],
                        "entry_heads": int(s["字头数"]),
                        "segment": seg,
                        "segment_total": seg_total,
                        "column": int(s["右起栏号"]),
                    },
                )
            )

        # Build every headword unit (寧濫毋缺: zero filtering).
        units: list[Unit] = []
        seen_head_ids: set[str] = set()
        classification_counts: collections.Counter[str] = collections.Counter()
        note_count = 0
        for h in head_rows:
            hid = h["字头编号"]
            if hid in seen_head_ids:
                raise ValueError(f"Duplicate 字头编号 in 字头坐标.csv: {hid}")
            seen_head_ids.add(hid)

            key = (int(h["卷"]), int(h["原图号"]))
            page = pages_by_key[key]
            x0, y0, x1, y1 = int(h["x0"]), int(h["y0"]), int(h["x1"]), int(h["y1"])
            if not (0 <= x0 < x1 <= page.width and 0 <= y0 < y1 <= page.height):
                raise ValueError(
                    f"Out-of-bounds headword {hid} on {page.id}: "
                    f"({x0}, {y0}, {x1}, {y1}) vs ({page.width}, {page.height})"
                )

            raw_label = h["字图归字或IDS"].strip()
            unicode_cp, classification, extra_meta = _classify_label(raw_label)
            classification_counts[classification] += 1

            allen_meta: dict[str, Any] = {
                "head": hid,
                "volume": int(h["卷"]),
                "rhyme_seq": int(h["韵序"]),
                "rhyme": h["韵目"],
                "image_no": int(h["原图号"]),
                "column": int(h["右起栏号"]),
                "at": int(h["栏内字头序"]),
                "entry": h["字条编号"],
                "entry_pos": int(h["条内字次"]),
                "entry_heads": int(h["同条头数"]),
            }
            if h.get("备注", "").strip():
                allen_meta["note"] = h["备注"].strip()
                note_count += 1

            unit_meta: dict[str, Any] = {"boxes": "allen", "allen": allen_meta, **extra_meta}
            units.append(
                Unit(
                    id=f"{PREFIX}:allen-{hid}:0",
                    document_id=page.document_id,
                    page_id=page.id,
                    line_id=line_by_entry_page.get((h["字条编号"], page.id)),
                    seq=int(h["条内字次"]) - 1,
                    box=Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0),
                    kind="char",
                    role="headword",
                    granularity="char",
                    text_source=raw_label or None,
                    unicode=unicode_cp,
                    classification=classification,
                    script="han",
                    style="unassessed",
                    method="manual",
                    review="transcriber",
                    upstream={"copy": COPY, "source": "allen-guangyun-naj-boxes"},
                    active=True,
                    meta=unit_meta,
                )
            )

        used_vols = sorted({str(k[0]) for k in pages_by_key}, key=int)
        documents = [_build_document(v) for v in used_vols]

        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = "scripts/ingest_guangyun_allen.py"
        tables.write(out_dir / "documents.parquet", documents, Document, command=cmd)
        tables.write(out_dir / "pages.parquet", list(pages_by_key.values()), Page, command=cmd)
        tables.write(out_dir / "lines.parquet", lines, Line, command=cmd)
        tables.write(out_dir / "units.parquet", units, Unit, command=cmd)

        errors = tables.Dataset(out_dir).validate()
        if errors:
            raise ValueError(f"Dataset validation failed with {len(errors)} errors: {errors[:5]}")

        staged_count = _commit_staged(cache_root, staged) if (stage_images and cache_root is not None) else 0

        report = {
            "book": BOOK,
            "package": PACKAGE_NAME,
            "received": RECEIVED,
            "documents": len(documents),
            "pages": len(pages_by_key),
            "lines": len(lines),
            "entries": len({s["字条编号"] for s in entry_rows}),
            "units": len(units),
            "classifications": dict(classification_counts),
            "notes": note_count,
            "verified_jpegs": verified_jpegs,
            "staged_images": staged_count,
            "validation_errors": len(errors),
        }
        (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Path to 0bf0c8fd-...-钜宋广韵.zip or extracted directory")
    parser.add_argument("out_dir", type=Path, help="Output Glyph Atlas dataset directory")
    parser.add_argument("--no-verify-images", action="store_true", help="Skip reading/verifying JPEG dimensions & SHA-256")
    parser.add_argument("--stage-images", action="store_true", help="Stage JPEGs into the local image cache")
    parser.add_argument("--cache-dir", type=Path, default=None, help="Cache directory for --stage-images")
    parser.add_argument("--overwrite", action="store_true", help="Replace out_dir if it already exists")
    args = parser.parse_args(argv)

    report = ingest_guangyun_allen(
        args.package,
        args.out_dir,
        verify_images=not args.no_verify_images,
        stage_images=args.stage_images,
        cache_dir=args.cache_dir,
        overwrite=args.overwrite,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
