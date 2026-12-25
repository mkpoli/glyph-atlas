#!/usr/bin/env python3
"""Ingest 玄晖allen's 《篇海》 cut-box packages and revision patches into Glyph Atlas datasets.

Subcommands:
  neifu   Build the `pianhai-npm-neifu` dataset from `篇海成化内府本原书与切框数据` (.zip or dir).
  jin     Build the `pianhai-npm-jin` dataset from `篇海金刊本原书与切框数据`, its 2026-12-23 revision and
          the 2026-12-23 table pairing it with 成化丁亥本, joined with the crops already published.
  patch   Apply `篇海成化丁亥本与正德本切框及对应修订-2026-12-21` (.zip or dir) to existing
          `pianhai-npm-chenghua` and `pianhai-zinbun-zhengde` datasets without mutating inputs.
  revise  Apply a later revision package to the datasets it names, without mutating inputs:
          `篇海成化内府本切框及与丁亥本对应修订-2026-12-22` (內府本) or
          `篇海切框、字头编号及版本对应修订-2026-12-24` (成化丁亥本, 正德本, 內府本 correspondences).
  front   Build the 卷前, 卷一 and 背篇 pages of all four printings from
          `篇海四版卷前、卷一及背篇切框与字头对应数据`, which carries boxes but no scans: the scans come
          from the printings' own packages, the document records from their datasets.

A unit is named after the head id allen first delivered it under, and keeps that name. Since
2026-12-23 allen's own head ids are positions (scan, column, place in the column) and move when a
head is inserted, so a current id can name another head here: match on `原库编号`, or on
`column` and `at` in the unit's metadata, which `revise` keeps current.

Every headword cut is retained (寧濫毋缺); doubtful or reference-only correspondences are stored
in unit metadata while keeping crops unlabelled (`classification='unassessed'`).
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
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pymupdf
from PIL import Image

from glyph_atlas import images, tables
from glyph_atlas.schema import Box, Dating, Document, Line, Page, Rights, Unit

NEIFU_BOOK = "pianhai-npm-neifu"
NEIFU_PREFIX = "ph-npm-neifu"
NEIFU_COPY = "npm-neifu"
NEIFU_PACKAGE = "篇海成化内府本原书与切框数据"
NEIFU_RECEIVED = "2026-12-21"

JIN_BOOK = "pianhai-npm-jin"
JIN_PREFIX = "ph-npm-jin"
JIN_COPY = "npm-jin"
JIN_PACKAGE = "篇海金刊本原书与切框数据"
JIN_REVISION = "篇海金刊本切框与对应修订-2026-12-23"

PATCH_PACKAGE = "篇海成化丁亥本与正德本切框及对应修订-2026-12-21"
PATCH_DATE = "2026-12-21"

NEIFU_REVISION = "2026-12-22"
FOUR_EDITION_REVISION = "2026-12-24"

CHENGHUA_BOOK = "pianhai-npm-chenghua"
CHENGHUA_PREFIX = "ph-npm-chenghua"
CHENGHUA_COPY = "npm-chenghua"

ZHENGDE_BOOK = "pianhai-zinbun-zhengde"
ZHENGDE_PREFIX = "ph-zinbun-zhengde"
ZHENGDE_COPY = "zinbun-zhengde"

_NUMERALS = "一二三四五六七八九十"


def volume_label(vol: int | str) -> str:
    """Format a volume integer (1..19) as 卷一..卷十五."""
    n = int(vol)
    if n <= 10:
        return f"卷{_NUMERALS[n - 1]}"
    return f"卷十{_NUMERALS[n - 11]}"


def box_iom(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection-over-minimum-area between two (left, top, right, bottom) boxes."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    denom = min(area_a, area_b)
    return inter / denom if denom > 0 else 0.0


class PackageSource:
    """Uniform read-only reader over an extracted directory or a `.zip` archive."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._zip: zipfile.ZipFile | None = None
        self._prefix = ""
        if path.is_file() and path.suffix.lower() == ".zip":
            self._zip = zipfile.ZipFile(path)
            names = [n for n in self._zip.namelist() if not n.endswith("/")]
            top_dirs = {n.split("/", 1)[0] if "/" in n else "" for n in names}
            if len(top_dirs) == 1 and "" not in top_dirs:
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

    def read_bytes(self, relpath: str) -> bytes:
        rel = relpath.lstrip("/")
        if self._zip is not None:
            return self._zip.read(f"{self._prefix}{rel}")
        return (self.path / rel).read_bytes()

    def has(self, relpath: str) -> bool:
        if self._zip is not None:
            return f"{self._prefix}{relpath}" in self._zip.namelist()
        return (self.path / relpath).is_file()

    def read_csv(self, relpath: str) -> list[dict[str, str]]:
        text = self.read_bytes(relpath).decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(text)))

    def materialize_file(self, relpath: str, tmp_dir: Path) -> Path:
        rel = relpath.lstrip("/")
        if self._zip is None:
            return self.path / rel
        target = tmp_dir / Path(rel).name
        if not target.exists():
            with self._zip.open(f"{self._prefix}{rel}") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return target


def _stage_jpeg_bytes(
    data: bytes,
    url: str,
    width: int,
    height: int,
    cache_root: Path,
    staged: list[images.ImageRecord],
) -> images.ImageRecord:
    digest = hashlib.sha256(data).hexdigest()
    target = cache_root / digest[:2] / f"{digest}.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    needs_write = not (target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest)
    if needs_write:
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{digest}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    rec = images.ImageRecord(
        url=url,
        service=images.service_of(url),
        sha256=digest,
        bytes=len(data),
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


def _combined_pdf_url(scan: dict[str, str]) -> str:
    return f"https://rarebooks-maps.npm.edu.tw/#file={quote(Path(scan['原书路径']).name)}&page={int(scan['PDF页序'])}"


def _jin_scan_url(scan: dict[str, str]) -> str:
    """The fascicle PDF and its page: how the published 金刊本 pages name their scans."""
    fascicle = 4076 + int(scan["册序"])
    return f"https://rarebooks-maps.npm.edu.tw/#file=NPM-K3A00{fascicle}.pdf&page={int(scan['册内图序'])}"


@dataclass(frozen=True)
class Edition:
    """One printing allen delivered as a package of scans and boxes."""

    book: str
    prefix: str
    copy: str
    folder: str  # the printing's folder in the package
    package: str
    received: str
    repository: str
    shelfmark: str
    edition: str
    title: str  # with {volume}
    dating: Dating
    attribution: str
    scan_url: Callable[[dict[str, str]], str]
    revisions: tuple[str, ...] = ()


NEIFU = Edition(
    book=NEIFU_BOOK,
    prefix=NEIFU_PREFIX,
    copy=NEIFU_COPY,
    folder="成化内府本",
    package=NEIFU_PACKAGE,
    received=NEIFU_RECEIVED,
    repository="https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf",
    shelfmark="故善012362-012371",
    edition="改併五音類聚四聲篇 十五卷（明成化內府刊本，國立故宮博物院藏，十冊）",
    title="改併五音類聚四聲篇海{volume}（明成化內府刊本（十冊），國立故宮博物院藏）",
    dating=Dating(
        literal="明成化內府刊本",
        start=1465,
        end=1487,
        kind="publication",
        evidence="國立故宮博物院善本古籍著錄（故善012362–012371，明成化內府刊本；參見 #3059）",
    ),
    attribution="國立故宮博物院藏明成化內府刊本《改併五音類聚四聲篇》（故善012362–012371）",
    scan_url=_combined_pdf_url,
)

JIN = Edition(
    book=JIN_BOOK,
    prefix=JIN_PREFIX,
    copy=JIN_COPY,
    folder="金刊本",
    package=JIN_PACKAGE,
    received="2026-12-22",
    repository="https://rarebooks-maps.npm.edu.tw/",
    shelfmark="故善004077-004086",
    edition="泰和五音新改併類聚四聲篇 十五卷（金崇慶間刊元修補本，國立故宮博物院藏，十冊）",
    title="改併五音類聚四聲篇海{volume}（金崇慶間刊元修補本（十冊），國立故宮博物院藏）",
    dating=Dating(
        literal="金崇慶間刊元修補本",
        start=1212,
        end=1213,
        kind="publication",
        evidence="國立故宮博物院善本古籍著錄（故善004077–004086，金崇慶間刊元修補本）",
    ),
    attribution="國立故宮博物院藏金崇慶間刊元修補本《泰和五音新改併類聚四聲篇》（故善004077–004086）",
    scan_url=_jin_scan_url,
    revisions=(JIN_REVISION,),
)


def _build_document(edition: Edition, vol: str, *, volume_title: str | None = None) -> Document:
    vlabel = volume_label(vol)
    boxes: dict[str, Any] = {"source": "allen", "package": edition.package, "received": edition.received}
    if edition.revisions:
        boxes["revisions"] = list(edition.revisions)
    meta: dict[str, Any] = {"copy": edition.copy, "edition": edition.edition, "volume": vlabel, "boxes": boxes}
    if volume_title:
        meta["volume_title"] = volume_title
    return Document(
        id=f"{edition.book}:{vol}",
        title=edition.title.format(volume=vlabel),
        source_refs={"images": edition.repository, "boxes": "allen"},
        holder="國立故宮博物院",
        shelfmark=edition.shelfmark,
        production="printed/woodblock",
        origin="china",
        style="unassessed",
        genre=["dictionary"],
        text_register="kanbun",
        dating=[
            edition.dating,
            Dating(
                literal="金泰和戊辰（1208）韓道昭改併序",
                start=1208,
                end=1208,
                kind="composition",
                evidence="韓道昭《改併五音類聚四聲篇海》序（泰和八年戊辰）",
            ),
        ],
        hands=[],
        image_kind="flat-reproduction",
        image_rights=Rights(
            licence="PD",
            holder="國立故宮博物院",
            attribution=edition.attribution,
            evidence=edition.repository,
            checked=date(2026, 12, 21),
        ),
        text_rights=Rights(
            licence="unknown",
            holder="玄晖allen",
            attribution=f"玄晖allen《{edition.package}》（{edition.received}）",
        ),
        meta=meta,
    )


def _correspondence_meta(row: dict[str, str]) -> dict[str, Any]:
    corr: dict[str, Any] = {"relation": row["关系"]}
    if row.get("丁亥字头ID"):
        corr["chenghua_head"] = row["丁亥字头ID"]
    if row.get("丁亥条ID"):
        corr["chenghua_entry"] = row["丁亥条ID"]
    if row.get("内府后锚ID"):
        corr["neifu_anchor"] = row["内府后锚ID"]
    if row.get("丁亥后锚ID"):
        corr["chenghua_anchor"] = row["丁亥后锚ID"]
    if row.get("人工确认记录"):
        corr["confirmed"] = row["人工确认记录"]
    if row.get("内府单侧参照状况"):
        corr["note"] = row["内府单侧参照状况"]
    return corr


@dataclass
class Plan:
    """What goes into a dataset beside the package's own tables."""

    heads: list[dict[str, str]]
    correspondence: dict[str, dict[str, Any]]
    counts: dict[str, int]
    published: list[Unit] = field(default_factory=list)
    published_lines: list[Line] = field(default_factory=list)


def _neifu_plan(src: PackageSource) -> Plan:
    pairs = src.read_csv("两版字头对应.csv")
    correspondence: dict[str, dict[str, Any]] = {}
    for row in pairs:
        nid = row.get("内府字头ID", "").strip()
        if nid:
            if nid in correspondence:
                raise ValueError(f"Duplicate 内府字头ID in 两版字头对应.csv: {nid}")
            correspondence[nid] = _correspondence_meta(row)
    counts = collections.Counter(row["关系"] for row in pairs)
    return Plan(src.read_csv(f"{NEIFU.folder}/字头框.csv"), correspondence, dict(counts))


def _first_ids(renumbering: PackageSource, table: str) -> dict[str, str]:
    """allen's 2026-12-23 head id -> the id the head was first delivered under, which names our unit."""
    return {row["新字头ID"]: row["旧字头ID"] for row in renumbering.read_csv(table) if row["旧字头ID"]}


def _jin_plan(
    src: PackageSource, revision: PackageSource, pairs: PackageSource, renumbering: PackageSource, later: PackageSource
) -> Plan:
    """The 金刊本 heads as of 2026-12-24, each with the 成化丁亥本 and 內府本 heads allen pairs it with."""
    # Heads are keyed by 全书字序: the revision moves ids within two scans.
    heads = {row["全书字序"]: row for row in src.read_csv(f"{JIN.folder}/字头框.csv")}
    for row in revision.read_csv("字头框修订.csv"):
        if (row["操作"] == "新增") == (row["全书字序"] in heads):
            raise ValueError(f"字头框修订.csv does not fit the package at 全书字序 {row['全书字序']}")
        heads[row["全书字序"]] = row

    first_chenghua = _first_ids(renumbering, "成化丁亥本字头ID替换表.csv")
    first_neifu = _first_ids(renumbering, "成化内府本字头ID替换表.csv")
    correspondence: dict[str, dict[str, Any]] = {}
    counts: collections.Counter[str] = collections.Counter()
    for row in pairs.read_csv("金刊本与成化丁亥本逐字头对应.csv"):
        counts[row["关系"]] += 1
        hid = row["金刊字头ID"]
        if not hid:
            continue
        if hid in correspondence:
            raise ValueError(f"Duplicate 金刊字头ID in the 丁亥 table: {hid}")
        entry = {"relation": row["关系"], "check": row["核查状态"]}
        if row["丁亥字头ID"]:
            entry["chenghua_head"] = first_chenghua.get(row["丁亥字头ID"], row["丁亥字头ID"])
            entry["chenghua_entry"] = row["丁亥条ID"]
        if row["金刊内府参照字头ID"]:
            entry["neifu_head"] = first_neifu.get(row["金刊内府参照字头ID"], row["金刊内府参照字头ID"])
        correspondence[hid] = entry
    # 2026-12-24 inserts 㴘 in 丁亥 427/9; the other rows of its table only follow allen's renumbering.
    inserted = {row["新字头ID"]: row["原库编号"] for row in later.read_csv("字头框与编号.csv") if row["操作"] == "补切"}
    for row in later.read_csv("对应修订.csv"):
        if row["对版"] == "金刊" and row["操作"] == "新增对应":
            entry = correspondence[row["新对版字头ID"]]
            counts[entry["relation"]] -= 1
            counts[row["现对应"]] += 1
            entry.update(relation=row["现对应"], chenghua_head=inserted[row["新丁亥字头ID"]], chenghua_entry=row["丁亥条ID"])
    return Plan(sorted(heads.values(), key=lambda r: (int(r["图号"]), int(r["栏"]), int(r["栏内字次"]))),
                correspondence, dict(counts))


def _match(head: Box, cut: Box) -> float:
    """How well a published cut shows a head: their IoU, or the cut's share inside the head when that is
    0.85 or more (a cut too tight around the right glyph). Under 0.5 they are not the same glyph."""
    w = min(head.x + head.w, cut.x + cut.w) - max(head.x, cut.x)
    h = min(head.y + head.h, cut.y + cut.h) - max(head.y, cut.y)
    if w <= 0 or h <= 0:
        return 0.0
    inside = w * h / (cut.w * cut.h)
    return inside if inside >= 0.85 else w * h / (head.w * head.h + cut.w * cut.h - w * h)


def join_published(units: list[Unit], published: list[Unit]) -> tuple[list[Unit], dict[str, int]]:
    """Put allen's heads beside the crops already on the site.

    A head and a published crop that match each other best (`_match`, 0.5 or more) are one glyph: the
    published unit keeps its id and label and takes allen's box. Every other published crop stays as it is.
    """
    on_page: dict[str, list[int]] = collections.defaultdict(list)
    for i, unit in enumerate(units):
        on_page[unit.page_id].append(i)
    best_head: dict[str, tuple[float, int]] = {}
    best_crop: dict[int, tuple[float, str]] = {}
    for old in published:
        for i in on_page.get(old.page_id, ()):
            score = _match(units[i].box, old.box)
            if score >= 0.5:
                best_head[old.id] = max(best_head.get(old.id, (0.0, -1)), (score, i))
                best_crop[i] = max(best_crop.get(i, (0.0, "")), (score, old.id))
    out = list(units)
    counts = {"redrawn": 0, "kept": 0}
    for old in published:
        i = best_head.get(old.id, (0.0, -1))[1]
        if i >= 0 and best_crop[i][1] == old.id:
            head = units[i]
            out[i] = old.model_copy(update={
                "document_id": head.document_id, "box": head.box, "meta": {**old.meta, **head.meta},
            })
            counts["redrawn"] += 1
        else:
            out.append(old)
            counts["kept"] += 1
    return out, counts


def ingest_package(
    edition: Edition,
    package: Path,
    out_dir: Path,
    *,
    make_plan: Callable[[PackageSource], Plan],
    verify_pdf: bool = True,
    stage_images: bool = False,
    cache_dir: Path | None = None,
    all_pages: bool = False,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Build one printing's validated Glyph Atlas dataset from its package."""
    if out_dir.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {out_dir}")
        shutil.rmtree(out_dir)

    with PackageSource(package) as src:
        books_rows = src.read_csv(f"{edition.folder}/书册.csv")
        vol_rows = src.read_csv(f"{edition.folder}/卷次.csv")
        scan_rows = src.read_csv(f"{edition.folder}/原图.csv")
        plan = make_plan(src)
        head_rows = plan.heads

        vol_titles = {r["卷"]: r["卷目"] for r in vol_rows if r.get("卷")}
        scans = {r["图号"]: r for r in scan_rows}
        vol_of_page: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
        for h in head_rows:
            vol_of_page[h["图号"]][h["卷"]] += 1

        if all_pages:
            target_scan_ids = [r["图号"] for r in scan_rows]
        else:
            target_scan_ids = sorted(vol_of_page.keys(), key=int)

        pdf_sha_expected = {
            r["文件或目录"]: r["合册PDF_SHA256"]
            for r in books_rows
            if r.get("文件或目录") and r.get("合册PDF_SHA256")
        }

        staged: list[images.ImageRecord] = []
        cache_root = images.images_root(cache_dir) if stage_images else None
        pages_by_id: dict[str, Page] = {}
        verified_jpegs = 0

        with tempfile.TemporaryDirectory(prefix="pianhai-allen-") as tmp_str:
            tmp_dir = Path(tmp_str)
            pdf_docs: dict[str, pymupdf.Document] = {}
            try:
                if verify_pdf or stage_images:
                    for rel_pdf, expected_sha in pdf_sha_expected.items():
                        pdf_path = src.materialize_file(f"{edition.folder}/{rel_pdf}", tmp_dir)
                        actual_sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
                        if actual_sha != expected_sha:
                            raise ValueError(
                                f"PDF SHA-256 mismatch for {rel_pdf}: expected {expected_sha}, got {actual_sha}"
                            )
                        pdf_docs[rel_pdf] = pymupdf.open(pdf_path)

                for scan_id in target_scan_ids:
                    s = scans[scan_id]
                    pdf_rel = s["原书路径"]
                    pdf_page = int(s["PDF页序"])
                    expected_w = int(s["宽"])
                    expected_h = int(s["高"])
                    expected_sha = s["原图JPEG_SHA256"]

                    if verify_pdf or stage_images:
                        doc = pdf_docs[pdf_rel]
                        page_obj = doc[pdf_page - 1]
                        imgs = page_obj.get_images()
                        if len(imgs) != 1:
                            raise ValueError(
                                f"Scan {scan_id} (PDF page {pdf_page}) expected 1 embedded image, found {len(imgs)}"
                            )
                        img_bytes = doc.extract_image(imgs[0][0])["image"]
                        actual_sha = hashlib.sha256(img_bytes).hexdigest()
                        if actual_sha != expected_sha:
                            raise ValueError(
                                f"JPEG SHA-256 mismatch on scan {scan_id}: expected {expected_sha}, got {actual_sha}"
                            )
                        with Image.open(io.BytesIO(img_bytes)) as im:
                            if im.size != (expected_w, expected_h):
                                raise ValueError(
                                    f"Image size mismatch on scan {scan_id}: expected {(expected_w, expected_h)}, got {im.size}"
                                )
                        verified_jpegs += 1
                    else:
                        img_bytes = None

                    url = edition.scan_url(s)
                    if stage_images and cache_root is not None and img_bytes is not None:
                        _stage_jpeg_bytes(img_bytes, url, expected_w, expected_h, cache_root, staged)

                    if scan_id in vol_of_page:
                        page_vol = vol_of_page[scan_id].most_common(1)[0][0]
                    else:
                        page_vol = s.get("校对卷") or "1"

                    pid = f"{edition.book}:{scan_id}"
                    page_meta: dict[str, Any] = {
                        "fascicle": int(s["册序"]),
                        "fascicle_page": int(s["册内图序"]),
                    }
                    pages_by_id[pid] = Page(
                        id=pid,
                        document_id=f"{edition.book}:{page_vol}",
                        seq=int(scan_id) - 1,
                        image=url,
                        width=expected_w,
                        height=expected_h,
                        sha256=expected_sha,
                        style="unassessed",
                        image_kind="flat-reproduction",
                        meta=page_meta,
                    )
            finally:
                for doc in pdf_docs.values():
                    doc.close()

        # Build every headword unit (寧濫毋缺: zero filtering).
        units: list[Unit] = []
        seen_head_ids: set[str] = set()
        condition_counts: collections.Counter[str] = collections.Counter()
        for h in head_rows:
            hid = h["字头ID"]
            if hid in seen_head_ids:
                raise ValueError(f"Duplicate 字头ID in 字头框.csv: {hid}")
            seen_head_ids.add(hid)

            scan_id = h["图号"]
            pid = f"{edition.book}:{scan_id}"
            page = pages_by_id[pid]
            left, top, right, bottom = int(h["左"]), int(h["上"]), int(h["右"]), int(h["下"])
            if not (0 <= left < right <= page.width and 0 <= top < bottom <= page.height):
                raise ValueError(
                    f"Out-of-bounds headword {hid} on scan {scan_id}: "
                    f"({left}, {top}, {right}, {bottom}) vs ({page.width}, {page.height})"
                )

            allen_meta: dict[str, Any] = {
                "head": hid,
                "seq": int(h["全书字序"]),
                "volume": int(h["卷"]),
                "radical_id": h["部ID"],
                "radical": h["部名"],
                "entry": h["条ID"],
                "entry_pos": int(h["条内字次"]),
                "entry_heads": int(h["同条头数"]),
                "column": int(h["栏"]),
                "at": int(h["栏内字次"]),
            }
            if h.get("余笔段"):
                allen_meta["strokes"] = h["余笔段"]
            if h.get("原印状况"):
                allen_meta["condition"] = h["原印状况"]
                condition_counts[h["原印状况"]] += 1
            if hid in plan.correspondence:
                allen_meta["correspondence"] = plan.correspondence[hid]

            units.append(
                Unit(
                    id=f"{edition.prefix}:allen-{hid}:0",
                    document_id=page.document_id,
                    page_id=pid,
                    box=Box(x=left, y=top, w=right - left, h=bottom - top),
                    kind="char",
                    role="headword",
                    granularity="char",
                    text_source=None,
                    unicode=None,
                    classification="unassessed",
                    script="han",
                    style="unassessed",
                    method="detect-align",
                    review="machine",
                    upstream={"copy": edition.copy, "source": f"allen-pianhai-{edition.copy.removeprefix('npm-')}-boxes"},
                    active=True,
                    meta={"boxes": "allen", "allen": allen_meta},
                )
            )

        units, joined = join_published(units, plan.published)
        used_vols = sorted({p.document_id.split(":", 1)[1] for p in pages_by_id.values()}, key=int)
        documents = [_build_document(edition, v, volume_title=vol_titles.get(v)) for v in used_vols]

        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = f"scripts/ingest_pianhai_allen.py {edition.copy.removeprefix('npm-')}"
        tables.write(out_dir / "documents.parquet", documents, Document, command=cmd)
        tables.write(out_dir / "pages.parquet", list(pages_by_id.values()), Page, command=cmd)
        tables.write(out_dir / "lines.parquet", plan.published_lines, Line, command=cmd)
        tables.write(out_dir / "units.parquet", units, Unit, command=cmd)

        errors = tables.Dataset(out_dir).validate()
        if errors:
            raise ValueError(f"Dataset validation failed with {len(errors)} errors: {errors[:5]}")

        staged_count = _commit_staged(cache_root, staged) if (stage_images and cache_root is not None) else 0

        report = {
            "book": edition.book,
            "package": edition.package,
            "received": edition.received,
            "documents": len(documents),
            "pages": len(pages_by_id),
            "units": len(units),
            "published": joined,
            "verified_jpegs": verified_jpegs,
            "staged_images": staged_count,
            "correspondence_counts": plan.counts,
            "condition_counts": dict(condition_counts),
            "validation_errors": len(errors),
        }
        (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report


def _copy_passthrough_tables(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in ("documents.parquet", "pages.parquet", "lines.parquet"):
        src_file = src_dir / name
        if src_file.exists():
            shutil.copyfile(src_file, dst_dir / name)


def _patch_edition_units(
    src_dir: Path,
    dst_dir: Path,
    *,
    book: str,
    prefix: str,
    copy_id: str,
    revised_rows: list[dict[str, str]],
    added_rows: list[dict[str, str]],
    patch_date: str = PATCH_DATE,
    head_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write `src_dir` to `dst_dir` with boxes revised, heads added and `meta.allen` fields updated.

    `head_meta` maps a head id to the `meta.allen` fields it now has, for added and existing heads.
    """
    head_meta = head_meta or {}
    _copy_passthrough_tables(src_dir, dst_dir)

    pages_by_id = {p["id"]: p for p in pq.read_table(src_dir / "pages.parquet").to_pylist()}
    raw_units = pq.read_table(src_dir / "units.parquet").to_pylist()
    units_by_id: dict[str, dict[str, Any]] = {u["id"]: u for u in raw_units}
    active_by_page: dict[str, list[tuple[str, tuple[int, int, int, int]]]] = collections.defaultdict(list)
    for u in raw_units:
        if u["active"] and u["box"]:
            b = u["box"]
            active_by_page[u["page_id"]].append((u["id"], (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])))

    revised_applied: list[dict[str, Any]] = []
    revised_skipped: list[dict[str, Any]] = []
    entry_seg_notes: list[dict[str, Any]] = []

    for r in revised_rows:
        if r["对象"] != "字头":
            entry_seg_notes.append(
                {
                    "object": r["对象"],
                    "entry_id": r["条ID"],
                    "page": int(r["图号"]),
                    "column": int(r["栏"]),
                    "old_box": [int(r["原包左"]), int(r["原包上"]), int(r["原包右"]), int(r["原包下"])],
                    "new_box": [int(r["修订左"]), int(r["修订上"]), int(r["修订右"]), int(r["修订下"])],
                }
            )
            continue

        hid = r["字头ID"]
        uid = f"{prefix}:allen-{hid}:0"
        old_box = (int(r["原包左"]), int(r["原包上"]), int(r["原包右"]), int(r["原包下"]))
        new_box = (int(r["修订左"]), int(r["修订上"]), int(r["修订右"]), int(r["修订下"]))

        u = units_by_id.get(uid)
        if u is None:
            revised_skipped.append({"head": hid, "unit_id": uid, "reason": "not_found"})
            continue

        page = pages_by_id[u["page_id"]]
        if not (0 <= new_box[0] < new_box[2] <= page["width"] and 0 <= new_box[1] < new_box[3] <= page["height"]):
            raise ValueError(
                f"Revised box out of bounds for {uid}: {new_box} vs ({page['width']}, {page['height']})"
            )

        b = u["box"]
        cur_box = (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])
        meta = json.loads(u["meta"]) if isinstance(u["meta"], str) and u["meta"] else {}
        box_allen = tuple(meta["box_allen"]) if isinstance(meta.get("box_allen"), list) else None

        if cur_box == new_box:
            revised_skipped.append({"head": hid, "unit_id": uid, "reason": "already_revised"})
            continue
        if cur_box != old_box and box_allen != old_box:
            revised_skipped.append(
                {
                    "head": hid,
                    "unit_id": uid,
                    "reason": "local_box_differs",
                    "current_box": list(cur_box),
                    "expected_old_box": list(old_box),
                }
            )
            continue

        meta["box_prev"] = list(cur_box)
        meta["box_allen"] = list(new_box)
        meta["allen_revision"] = patch_date
        u["box"] = {"x": new_box[0], "y": new_box[1], "w": new_box[2] - new_box[0], "h": new_box[3] - new_box[1]}
        u["meta"] = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
        revised_applied.append(
            {
                "head": hid,
                "unit_id": uid,
                "prev_box": list(cur_box),
                "new_box": list(new_box),
            }
        )

    added_applied: list[dict[str, Any]] = []
    added_skipped: list[dict[str, Any]] = []

    for r in added_rows:
        hid = r["字头ID"]
        uid = f"{prefix}:allen-{hid}:0"
        scan_id = r["图号"]
        pid = f"{book}:{scan_id}"
        new_box = (int(r["左"]), int(r["上"]), int(r["右"]), int(r["下"]))

        if uid in units_by_id:
            added_skipped.append({"head": hid, "unit_id": uid, "reason": "id_exists"})
            continue
        page = pages_by_id.get(pid)
        if page is None:
            raise ValueError(f"Page {pid} not found in {src_dir / 'pages.parquet'} for supplemented head {hid}")
        if not (0 <= new_box[0] < new_box[2] <= page["width"] and 0 <= new_box[1] < new_box[3] <= page["height"]):
            raise ValueError(
                f"Supplemented box out of bounds for {uid}: {new_box} vs ({page['width']}, {page['height']})"
            )

        overlaps = [existing_id for existing_id, eb in active_by_page.get(pid, ()) if box_iom(new_box, eb) > 0.5]
        if overlaps:
            added_skipped.append({"head": hid, "unit_id": uid, "reason": "overlap_exists", "overlaps": overlaps})
            continue

        allen_meta: dict[str, Any] = {
            "head": hid,
            "volume": int(r["卷"]),
            "radical": r["部名"],
            "entry": r["本次条ID"],
            "entry_pos": int(r["条内字次"]),
            "column": int(r["栏"]),
            "patch": patch_date,
        }
        if r.get("补切方式"):
            allen_meta["patch_mode"] = r["补切方式"]
        if r.get("前一字头参考ID"):
            allen_meta["prev_head"] = r["前一字头参考ID"]
        allen_meta.update(head_meta.get(hid, {}))
        if r.get("余笔段"):
            allen_meta["strokes"] = r["余笔段"]

        unit = Unit(
            id=uid,
            document_id=page["document_id"],
            page_id=pid,
            box=Box(x=new_box[0], y=new_box[1], w=new_box[2] - new_box[0], h=new_box[3] - new_box[1]),
            kind="char",
            role="headword",
            granularity="char",
            text_source=None,
            unicode=None,
            classification="unassessed",
            script="han",
            style="unassessed",
            method="detect-align",
            review="machine",
            upstream={"copy": copy_id, "source": f"allen-pianhai-boxes-patch-{patch_date}"},
            active=True,
            meta={"boxes": "allen", "allen": allen_meta},
        )
        raw_row = tables._json_row(unit, Unit)
        raw_units.append(raw_row)
        units_by_id[uid] = raw_row
        active_by_page[pid].append((uid, new_box))
        added_applied.append({"head": hid, "unit_id": uid, "page_id": pid, "box": list(new_box)})

    added_ids = {a["unit_id"] for a in added_applied}
    meta_applied: list[str] = []
    meta_missing: list[str] = []
    for hid, fields in head_meta.items():
        uid = f"{prefix}:allen-{hid}:0"
        u = units_by_id.get(uid)
        if u is None:
            meta_missing.append(hid)
            continue
        if uid in added_ids:
            continue
        meta = json.loads(u["meta"]) if isinstance(u["meta"], str) and u["meta"] else {}
        allen = meta.setdefault("allen", {})
        if all(allen.get(k) == v for k, v in fields.items()):
            continue
        allen.update(fields)
        u["meta"] = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
        meta_applied.append(hid)

    # Validate and write using canonical tables.write.
    unit_models = [Unit.model_validate(_decode_unit_row(row)) for row in raw_units]
    tables.write(
        dst_dir / "units.parquet",
        unit_models,
        Unit,
        command="scripts/ingest_pianhai_allen.py patch",
    )
    errors = tables.Dataset(dst_dir).validate()
    if errors:
        raise ValueError(f"Patched dataset {book} validation failed: {errors[:5]}")

    return {
        "book": book,
        "units_before": len(raw_units) - len(added_applied),
        "units_after": len(raw_units),
        "revised_applied": revised_applied,
        "revised_skipped": revised_skipped,
        "added_applied": added_applied,
        "added_skipped": added_skipped,
        "meta_applied": meta_applied,
        "meta_missing": meta_missing,
        "entry_segment_revisions": entry_seg_notes,
        "validation_errors": len(errors),
    }


def _decode_unit_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for name in ("upstream", "meta"):
        val = out.get(name)
        if isinstance(val, str):
            out[name] = json.loads(val) if val else {}
    return out


def apply_revision_patch(
    patch_package: Path,
    chenghua_in: Path,
    zhengde_in: Path,
    out_dir: Path,
    *,
    collation_path: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Apply `篇海成化丁亥本与正德本切框及对应修订-2026-12-21` to both edition datasets."""
    if out_dir.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {out_dir}")
        shutil.rmtree(out_dir)

    with PackageSource(patch_package) as src:
        ch_rev = src.read_csv("成化本/已有框修订对照.csv")
        ch_add = src.read_csv("成化本/补切字头.csv")
        zd_add = src.read_csv("正德本/补切字头.csv")
        pair_rev = src.read_csv("补切相关对应.csv")

    ch_report = _patch_edition_units(
        chenghua_in,
        out_dir / CHENGHUA_BOOK,
        book=CHENGHUA_BOOK,
        prefix=CHENGHUA_PREFIX,
        copy_id=CHENGHUA_COPY,
        revised_rows=ch_rev,
        added_rows=ch_add,
    )
    zd_report = _patch_edition_units(
        zhengde_in,
        out_dir / ZHENGDE_BOOK,
        book=ZHENGDE_BOOK,
        prefix=ZHENGDE_PREFIX,
        copy_id=ZHENGDE_COPY,
        revised_rows=[],
        added_rows=zd_add,
    )

    # Audit collation against the corrected pairs (notably 酉部 c0529-17 / z0555-17).
    corrected_by_c: dict[str, str] = {}
    corrected_by_z: dict[str, str] = {}
    for row in pair_rev:
        c_id = row["成化字头ID"].strip()
        z_id = row["正德字头ID"].strip()
        if c_id and z_id:
            corrected_by_c[c_id] = z_id
            corrected_by_z[z_id] = c_id

    collation_conflicts: list[dict[str, Any]] = []
    if collation_path is not None and collation_path.is_file():
        collation_data = json.loads(collation_path.read_text(encoding="utf-8"))
        for item in collation_data.get("items", []):
            ch_heads = item.get("ch") or []
            zh_heads = item.get("zh") or []
            for ch in ch_heads:
                expected_z = corrected_by_c.get(ch)
                if expected_z and expected_z not in zh_heads:
                    collation_conflicts.append(
                        {
                            "pair_id": item["id"],
                            "cls": item.get("cls"),
                            "chenghua_head": ch,
                            "current_zhengde_heads": zh_heads,
                            "expected_zhengde_head": expected_z,
                        }
                    )

    report = {
        "package": PATCH_PACKAGE,
        "patch_date": PATCH_DATE,
        "chenghua": ch_report,
        "zhengde": zd_report,
        "correspondence_rows": len(pair_rev),
        "collation_conflicts": collation_conflicts,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "patch-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def _place_meta(row: dict[str, str], at_key: str = "栏内字次") -> dict[str, Any]:
    return {
        "entry": row["条ID"],
        "entry_pos": int(row["条内字次"]),
        "entry_heads": int(row["同条头数"]),
        "column": int(row["栏"]),
        "at": int(row[at_key]),
    }


def _neifu_revision(src: PackageSource) -> dict[str, dict[str, Any]]:
    """2026-12-22: 補切 heads, re-drawn boxes and changed 丁亥 correspondences of the 內府本."""
    added = src.read_csv("成化内府本/补切字头.csv")
    head_meta: dict[str, dict[str, Any]] = {}
    for row in added + src.read_csv("成化内府本/原有字头字次更新.csv"):
        head_meta[row["字头ID"]] = _place_meta(row)
    for row in added:
        fields = head_meta[row["字头ID"]]
        fields["radical_id"] = row["部ID"]
        if row.get("原印状况"):
            fields["condition"] = row["原印状况"]
    for row in src.read_csv("两版字头对应.csv"):
        if row["内府字头ID"]:
            head_meta.setdefault(row["内府字头ID"], {})["correspondence"] = _correspondence_meta(row)
    revised = [
        {"对象": "字头", **row, **{f"原包{side}": row[f"原{side}"] for side in "左上右下"},
         **{f"修订{side}": row[side] for side in "左上右下"}}
        for row in src.read_csv("成化内府本/字头框修订.csv")
    ]
    return {
        NEIFU_BOOK: {
            "revised_rows": revised,
            "added_rows": [{**row, "本次条ID": row["条ID"]} for row in added],
            "head_meta": head_meta,
        }
    }


def _four_edition_revision(src: PackageSource) -> dict[str, dict[str, Any]]:
    """2026-12-24: one 補切 head each in 成化丁亥本 and 正德本, and the 內府本 pair it completes."""
    books = {"丁亥": CHENGHUA_BOOK, "正德": ZHENGDE_BOOK}
    out: dict[str, dict[str, Any]] = {
        book: {"revised_rows": [], "added_rows": [], "head_meta": {}}
        for book in (CHENGHUA_BOOK, ZHENGDE_BOOK, NEIFU_BOOK)
    }
    first_id: dict[str, str] = {}  # allen's current 丁亥 id -> the id its unit is named after
    for row in src.read_csv("字头框与编号.csv"):
        plan = out[books[row["版本"]]]
        hid = row["原库编号"]
        if row["版本"] == "丁亥":
            first_id[row["新字头ID"]] = hid
        fields = _place_meta(row, "新栏内字次")
        if row["操作"] == "补切":
            fields["radical_id"] = row["部ID"]
            plan["added_rows"].append({**row, "字头ID": hid, "本次条ID": row["条ID"]})
        plan["head_meta"][hid] = fields
    # Existing 丁亥 heads keep their unit names, so only a pair that is new changes a correspondence.
    for row in src.read_csv("对应修订.csv"):
        if row["操作"] == "新增对应" and row["对版"] == "内府":
            out[NEIFU_BOOK]["head_meta"][row["原对版字头ID"]] = {
                "correspondence": {
                    "relation": row["现对应"],
                    "chenghua_head": first_id[row["新丁亥字头ID"]],
                    "chenghua_entry": row["丁亥条ID"],
                }
            }
    return out


def _write_pages_subset(src_dir: Path, dst_dir: Path, page_ids: set[str]) -> None:
    """The part of a dataset on the given pages: what a publish of those pages exports."""
    dst_dir.mkdir(parents=True)
    pages = pq.read_table(src_dir / "pages.parquet")
    pages = pages.filter(pc.is_in(pages["id"], value_set=pa.array(sorted(page_ids))))
    docs = pq.read_table(src_dir / "documents.parquet")
    units = pq.read_table(src_dir / "units.parquet")
    pq.write_table(pages, dst_dir / "pages.parquet")
    pq.write_table(docs.filter(pc.is_in(docs["id"], value_set=pages["document_id"].unique())), dst_dir / "documents.parquet")
    pq.write_table(units.filter(pc.is_in(units["page_id"], value_set=pages["id"])), dst_dir / "units.parquet")
    shutil.copyfile(src_dir / "lines.parquet", dst_dir / "lines.parquet")


def apply_later_revision(
    package: Path, datasets: dict[str, Path], out_dir: Path, *, overwrite: bool = False
) -> dict[str, Any]:
    """Apply a 2026-12-22 or 2026-12-24 revision package to every dataset it names.

    Writes `<out>/<book>` and, where a crop is new or re-cut, `<out>/<book>-changed` with those pages.
    """
    with PackageSource(package) as src:
        if src.has("字头框与编号.csv"):
            patch_date, plans = FOUR_EDITION_REVISION, _four_edition_revision(src)
        elif src.has("成化内府本/字头框修订.csv"):
            patch_date, plans = NEIFU_REVISION, _neifu_revision(src)
        else:
            raise ValueError(f"Not a known revision package: {package}")
    missing = sorted(set(plans) - set(datasets))
    if missing:
        raise ValueError(f"The {patch_date} revision also needs --dataset for {', '.join(missing)}")
    if out_dir.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {out_dir}")
        shutil.rmtree(out_dir)

    editions = {NEIFU_BOOK: (NEIFU_PREFIX, NEIFU_COPY), CHENGHUA_BOOK: (CHENGHUA_PREFIX, CHENGHUA_COPY),
                ZHENGDE_BOOK: (ZHENGDE_PREFIX, ZHENGDE_COPY)}
    report: dict[str, Any] = {"package": package.name, "patch_date": patch_date, "books": {}}
    for book, plan in plans.items():
        prefix, copy_id = editions[book]
        result = _patch_edition_units(
            datasets[book], out_dir / book, book=book, prefix=prefix, copy_id=copy_id, patch_date=patch_date, **plan
        )
        changed = {a["unit_id"] for a in result["revised_applied"] + result["added_applied"]}
        units = pq.read_table(out_dir / book / "units.parquet", columns=["id", "page_id"]).to_pylist()
        pages = {u["page_id"] for u in units if u["id"] in changed}
        result["changed_pages"] = sorted(pages, key=lambda p: int(p.rsplit(":", 1)[1]))
        if pages:
            _write_pages_subset(out_dir / book, out_dir / f"{book}-changed", pages)
        report["books"][book] = result
    (out_dir / "patch-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report

FRONT_PACKAGE = "篇海四版卷前、卷一及背篇切框与字头对应数据"
FRONT_RECEIVED = "2026-12-24"


@dataclass(frozen=True)
class FrontEdition:
    """A printing as the front-matter package names it."""

    book: str
    prefix: str
    copy: str
    folder: str  # its folder in the front-matter package
    scan_folder: str  # its folder in the package its scans came in
    short: str  # its name in the pair tables' columns
    scan_url: Callable[[dict[str, str]], str]


def _chenghua_scan_url(scan: dict[str, str]) -> str:
    return f"https://rarebooks-maps.npm.edu.tw/#file=NPM-K3A01237{int(scan['册序']) + 1}.pdf&page={int(scan['册内图序'])}"


def _zhengde_scan_url(scan: dict[str, str]) -> str:
    return f"http://kanji.zinbun.kyoto-u.ac.jp/db-machine/toho/L/{Path(scan['原书路径']).name}"


FRONT_EDITIONS = (
    FrontEdition(CHENGHUA_BOOK, CHENGHUA_PREFIX, CHENGHUA_COPY, "成化丁亥本", "成化本", "丁亥", _chenghua_scan_url),
    FrontEdition(ZHENGDE_BOOK, ZHENGDE_PREFIX, ZHENGDE_COPY, "正德本", "正德本", "正德", _zhengde_scan_url),
    FrontEdition(NEIFU_BOOK, NEIFU_PREFIX, NEIFU_COPY, "成化内府本", "成化内府本", "内府", _combined_pdf_url),
    FrontEdition(JIN_BOOK, JIN_PREFIX, JIN_COPY, "金刊本", "金刊本", "金刊", _jin_scan_url),
)
#: Pair table -> the two printings it reads against each other.
FRONT_PAIRS = {
    "字头对应/成化丁亥本与正德本卷一逐字头对应.csv": ("丁亥", "正德"),
    "字头对应/成化内府本与丁亥本卷前卷一及背篇逐字头对应.csv": ("内府", "丁亥"),
    "字头对应/金刊本与成化丁亥本卷前卷一及背篇逐字头对应.csv": ("金刊", "丁亥"),
    "字头对应/金刊本与成化内府本卷前卷一及背篇逐字头对应.csv": ("金刊", "内府"),
}


def front_pairs(src: PackageSource) -> dict[str, list[dict[str, Any]]]:
    """Head id -> what allen's tables say of it against each other printing.

    `head` is the paired head, or null where the other printing has none. The tables were read directly
    against each other, so no pair is inferred through a third printing.
    """
    copies = {e.short: e.copy for e in FRONT_EDITIONS}
    out: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for table, names in FRONT_PAIRS.items():
        seen: set[str] = set()
        for row in src.read_csv(table):
            for own, other in (names, names[::-1]):
                hid = row[f"{own}字头ID"]
                if not hid:
                    continue
                if hid in seen:
                    raise ValueError(f"{table} lists {hid} twice")
                seen.add(hid)
                entry = {"with": copies[other], "head": row[f"{other}字头ID"] or None,
                         "relation": row.get("关系") or row["字序"], "order": row["字序"] or None, "note": row["备注"] or None}
                out[hid].append({k: v for k, v in entry.items() if v is not None or k == "head"})
    return dict(out)


def _front_document(template: Document, book: str, vol: str) -> Document:
    """The printing's document record for a part no earlier package covered."""
    old, new = template.meta["volume"], "卷前" if vol == "0" else volume_label(vol)
    title = template.title.replace(f"篇海{old}（", f"篇海{new}（")
    if title == template.title:
        raise ValueError(f"No volume {old} to replace in the title {title!r}")
    meta = {k: v for k, v in template.meta.items() if k != "volume_title"}
    meta.update(volume=new, boxes={"source": "allen", "package": FRONT_PACKAGE, "received": FRONT_RECEIVED})
    rights = template.text_rights.model_copy(update={"attribution": f"玄晖allen《{FRONT_PACKAGE}》（{FRONT_RECEIVED}）"})
    return template.model_copy(update={"id": f"{book}:{vol}", "title": title, "meta": meta, "text_rights": rights})


def _front_scan(edition: FrontEdition, scans: PackageSource, scan: dict[str, str], index: dict[str, str],
                pdfs: dict[str, pymupdf.Document], tmp: Path) -> bytes:
    """A scan's JPEG from the printing's own package, checked against both packages' digests."""
    rel = f"{edition.scan_folder}/{scan['原书路径']}"
    if rel.lower().endswith(".pdf"):
        if rel not in pdfs:
            pdfs[rel] = pymupdf.open(scans.materialize_file(rel, tmp))
        doc = pdfs[rel]
        found = doc[int(scan["PDF页序"]) - 1].get_images()
        if len(found) != 1:
            raise ValueError(f"{edition.book}:{scan['图号']} expected 1 embedded image, found {len(found)}")
        data = doc.extract_image(found[0][0])["image"]
    else:
        data = scans.read_bytes(rel)
    digest = hashlib.sha256(data).hexdigest()
    if not digest == scan["原图JPEG_SHA256"] == index["原图JPEG_SHA256"]:
        raise ValueError(f"JPEG SHA-256 mismatch on {edition.book}:{scan['图号']}")
    with Image.open(io.BytesIO(data)) as im:
        if im.size != (int(index["宽"]), int(index["高"])):
            raise ValueError(f"Image size mismatch on {edition.book}:{scan['图号']}: {im.size}")
    return data


def ingest_front(
    package: Path,
    scan_packages: list[Path],
    datasets: dict[str, Path],
    out_dir: Path,
    *,
    stage_images: bool = False,
    cache_dir: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Write `<out>/<book>` for each printing: the package's pages, with every crop they hold.

    A page the printing already has (內府本 409 and 410 share a scan with 日部) keeps its record and its
    crops, so exporting it does not drop them.
    """
    if out_dir.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {out_dir}")
        shutil.rmtree(out_dir)
    missing = sorted({e.book for e in FRONT_EDITIONS} - set(datasets))
    if missing:
        raise ValueError(f"front also needs --dataset for {', '.join(missing)}")

    report: dict[str, Any] = {"package": FRONT_PACKAGE, "received": FRONT_RECEIVED, "books": {}}
    staged: list[images.ImageRecord] = []
    cache_root = images.images_root(cache_dir) if stage_images else None
    with PackageSource(package) as src, tempfile.TemporaryDirectory(prefix="pianhai-front-") as tmp:
        pairs = front_pairs(src)
        for edition in FRONT_EDITIONS:
            base = datasets[edition.book]
            holder = next((p for p in scan_packages if _has_table(p, f"{edition.scan_folder}/原图.csv")), None)
            if holder is None:
                raise ValueError(f"No scan package holds {edition.scan_folder}/原图.csv")
            heads = src.read_csv(f"{edition.folder}/字头.csv")
            index = {r["图号"]: r for r in src.read_csv(f"{edition.folder}/原图索引.csv")}
            numbers = sorted({h["图号"] for h in heads}, key=int)
            wanted = {f"{edition.book}:{n}" for n in numbers}
            pages = {p.id: p for p in tables.read(base / "pages.parquet", Page) if p.id in wanted}
            on_pages = pq.read_table(base / "units.parquet", filters=[("page_id", "in", wanted)]).to_pylist()
            kept = [Unit.model_validate(_decode_unit_row(row)) for row in on_pages]
            docs = {d.id: d for d in tables.read(base / "documents.parquet", Document)}
            template = min(docs.values(), key=lambda d: int(d.id.split(":")[1]))
            volume_of = {h["图号"]: "0" if h["卷"] == "卷前" else h["卷"] for h in heads}

            pdfs: dict[str, pymupdf.Document] = {}
            with PackageSource(holder) as scans:
                try:
                    rows = {r["图号"]: r for r in scans.read_csv(f"{edition.scan_folder}/原图.csv")}
                    for n in numbers:
                        pid, scan = f"{edition.book}:{n}", rows[n]
                        data = _front_scan(edition, scans, scan, index[n], pdfs, Path(tmp))
                        if pid in pages:
                            if pages[pid].sha256 != index[n]["原图JPEG_SHA256"]:
                                raise ValueError(f"{pid} is published from another scan")
                            continue
                        url, width, height = edition.scan_url(scan), int(index[n]["宽"]), int(index[n]["高"])
                        if cache_root is not None:
                            _stage_jpeg_bytes(data, url, width, height, cache_root, staged)
                        document = f"{edition.book}:{volume_of[n]}"
                        if document not in docs:
                            docs[document] = _front_document(template, edition.book, volume_of[n])
                        pages[pid] = Page(
                            id=pid, document_id=document, seq=int(n) - 1, image=url, width=width, height=height,
                            sha256=index[n]["原图JPEG_SHA256"], style="unassessed", image_kind="flat-reproduction",
                            meta={"fascicle": int(scan["册序"]), "fascicle_page": int(scan["册内图序"])},
                        )
                finally:
                    for doc in pdfs.values():
                        doc.close()

            names = set(pq.read_table(base / "units.parquet", columns=["id"]).column("id").to_pylist())
            drawn = collections.defaultdict(list)
            for u in kept:
                if u.active and u.box:
                    drawn[u.page_id].append((u.box.x, u.box.y, u.box.x + u.box.w, u.box.y + u.box.h))
            units = []
            for h in heads:
                hid, pid = h["字头ID"], f"{edition.book}:{h['图号']}"
                uid, page = f"{edition.prefix}:allen-{hid}:0", pages[pid]
                box = tuple(int(h[side]) for side in "左上右下")
                if uid in names:
                    raise ValueError(f"{uid} is already in the dataset")
                names.add(uid)
                if not (0 <= box[0] < box[2] <= page.width and 0 <= box[1] < box[3] <= page.height):
                    raise ValueError(f"Out-of-bounds headword {hid}: {box}")
                if any(box_iom(box, other) > 0.5 for other in drawn[pid]):
                    raise ValueError(f"{uid} covers a crop already on {pid}")
                allen = {"head": hid, "volume": h["卷"], "part": h["部分"], "group": h["分组"], "entry": h["条ID"],
                         "entry_pos": int(h["条内字次"]), "column": int(h["栏"]), "at": int(h["栏内字次"])}
                if hid in pairs:
                    allen["pairs"] = pairs[hid]
                units.append(Unit(
                    id=uid, document_id=page.document_id, page_id=pid,
                    box=Box(x=box[0], y=box[1], w=box[2] - box[0], h=box[3] - box[1]),
                    kind="char", role="headword", granularity="char", text_source=None, unicode=None,
                    classification="unassessed", script="han", style="unassessed", method="detect-align", review="machine",
                    upstream={"copy": edition.copy, "source": "allen-pianhai-front-boxes"}, active=True,
                    meta={"boxes": "allen", "allen": allen},
                ))

            target = out_dir / edition.book
            target.mkdir(parents=True)
            used = {p.document_id for p in pages.values()}
            for name, model, records in (
                ("documents", Document, [d for d in docs.values() if d.id in used]),
                ("pages", Page, sorted(pages.values(), key=lambda p: p.seq)),
                ("lines", Line, [line for line in tables.read(base / "lines.parquet", Line) if line.page_id in wanted]),
                ("units", Unit, kept + units),
            ):
                tables.write(target / f"{name}.parquet", records, model, command="scripts/ingest_pianhai_allen.py front")
            errors = tables.Dataset(target).validate()
            if errors:
                raise ValueError(f"{edition.book} validation failed: {errors[:5]}")
            report["books"][edition.book] = {
                "documents": sorted(used), "pages": len(pages), "added": len(units), "kept": len(kept),
                "parts": dict(collections.Counter(h["部分"] for h in heads)),
                "paired": sum(any(p["head"] for p in pairs.get(h["字头ID"], [])) for h in heads),
            }
    if cache_root is not None:
        report["staged_images"] = _commit_staged(cache_root, staged)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _datasets_by_book(paths: list[Path]) -> dict[str, Path]:
    """Dataset directories keyed by the book their documents belong to."""
    first = {path: pq.read_table(path / "documents.parquet", columns=["id"]).column("id")[0].as_py() for path in paths}
    return {document.split(":", 1)[0]: path for path, document in first.items()}


def _has_table(package: Path, relpath: str) -> bool:
    with PackageSource(package) as src:
        return src.has(relpath)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_neifu = sub.add_parser("neifu", help="Ingest 成化内府本 cut-box package into pianhai-npm-neifu dataset.")
    p_neifu.add_argument("package", type=Path, help="Path to 篇海成化内府本原书与切框数据 (.zip or directory)")
    p_neifu.add_argument("--out", type=Path, required=True, help="Output dataset directory")
    p_neifu.add_argument("--skip-pdf-verify", action="store_true", help="Skip PDF/JPEG SHA-256 verification")
    p_neifu.add_argument("--stage-images", action="store_true", help="Stage extracted JPEGs into Glyph Atlas image cache")
    p_neifu.add_argument("--cache-dir", type=Path, default=None, help="Override image cache directory")
    p_neifu.add_argument("--all-pages", action="store_true", help="Include unannotated scans (all 411) in pages.parquet")
    p_neifu.add_argument("--overwrite", action="store_true", help="Overwrite existing output directory")

    p_jin = sub.add_parser("jin", help="Build the 金刊本 dataset from its package and the tables that revise it.")
    p_jin.add_argument("package", type=Path, help="Path to 篇海金刊本原书与切框数据 (.zip or directory)")
    p_jin.add_argument("--revision", type=Path, required=True, help="篇海金刊本切框与对应修订-2026-12-23")
    p_jin.add_argument("--pairs", type=Path, required=True, help="篇海金刊本与成化丁亥本字头对应-2026-12-23")
    p_jin.add_argument("--renumbering", type=Path, required=True, help="篇海丁亥内府金刊字头ID修订-2026-12-23")
    p_jin.add_argument("--later", type=Path, required=True, help="篇海切框、字头编号及版本对应修订-2026-12-24")
    p_jin.add_argument("--published", type=Path, help="Dataset of the 金刊本 crops already on the site")
    p_jin.add_argument("--out", type=Path, required=True, help="Output dataset directory")
    p_jin.add_argument("--stage-images", action="store_true", help="Stage extracted JPEGs into Glyph Atlas image cache")
    p_jin.add_argument("--cache-dir", type=Path, default=None, help="Override image cache directory")
    p_jin.add_argument("--overwrite", action="store_true", help="Overwrite existing output directory")

    p_patch = sub.add_parser("patch", help="Apply 2026-12-21 成化丁亥/正德 revision patch to datasets.")
    p_patch.add_argument("package", type=Path, help="Path to 篇海成化丁亥本与正德本切框及对应修订-2026-12-21 (.zip or dir)")
    p_patch.add_argument("--chenghua", type=Path, required=True, help="Input pianhai-npm-chenghua dataset directory")
    p_patch.add_argument("--zhengde", type=Path, required=True, help="Input pianhai-zinbun-zhengde dataset directory")
    p_patch.add_argument("--out", type=Path, required=True, help="Output directory for patched datasets and report")
    p_patch.add_argument(
        "--collation",
        type=Path,
        default=Path("apps/review/static/data/pianhai-collation.json"),
        help="Optional pianhai-collation.json to audit for stale pairings",
    )
    p_patch.add_argument("--overwrite", action="store_true", help="Overwrite existing output directory")

    p_revise = sub.add_parser("revise", help="Apply a 2026-12-22 or 2026-12-24 revision package.")
    p_revise.add_argument("package", type=Path, help="Path to the revision package (.zip or dir)")
    p_revise.add_argument(
        "--dataset",
        type=Path,
        action="append",
        required=True,
        help="Input dataset directory (repeat for each book the package revises)",
    )
    p_revise.add_argument("--out", type=Path, required=True, help="Output directory for revised datasets and report")
    p_revise.add_argument("--overwrite", action="store_true", help="Overwrite existing output directory")

    p_front = sub.add_parser("front", help="Build the 卷前, 卷一 and 背篇 pages of all four printings.")
    p_front.add_argument("package", type=Path, help=f"Path to {FRONT_PACKAGE} (.zip or directory)")
    p_front.add_argument("--scans", type=Path, action="append", required=True,
                         help="A package holding the printings' scans (repeat until all four are covered)")
    p_front.add_argument("--dataset", type=Path, action="append", required=True,
                         help="Current dataset directory of a printing (repeat for all four)")
    p_front.add_argument("--out", type=Path, required=True, help="Output directory for the four datasets and the report")
    p_front.add_argument("--stage-images", action="store_true", help="Stage extracted JPEGs into Glyph Atlas image cache")
    p_front.add_argument("--cache-dir", type=Path, default=None, help="Override image cache directory")
    p_front.add_argument("--overwrite", action="store_true", help="Overwrite existing output directory")

    args = parser.parse_args(argv)
    if args.command == "front":
        report = ingest_front(args.package, args.scans, _datasets_by_book(args.dataset), args.out,
                              stage_images=args.stage_images, cache_dir=args.cache_dir, overwrite=args.overwrite)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    if args.command == "revise":
        report = apply_later_revision(args.package, _datasets_by_book(args.dataset), args.out, overwrite=args.overwrite)
        print(json.dumps({book: {k: len(v) if isinstance(v, list) else v for k, v in r.items()}
                          for book, r in report["books"].items()}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "jin":
        with (
            PackageSource(args.revision) as revision,
            PackageSource(args.pairs) as pairs,
            PackageSource(args.renumbering) as renumbering,
            PackageSource(args.later) as later,
        ):

            def jin_plan(src: PackageSource) -> Plan:
                plan = _jin_plan(src, revision, pairs, renumbering, later)
                if args.published:
                    plan.published = tables.read(args.published / "units.parquet", Unit)
                    plan.published_lines = tables.read(args.published / "lines.parquet", Line)
                return plan

            report = ingest_package(
                JIN,
                args.package,
                args.out,
                make_plan=jin_plan,
                stage_images=args.stage_images,
                cache_dir=args.cache_dir,
                overwrite=args.overwrite,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    if args.command == "neifu":
        report = ingest_package(
            NEIFU,
            args.package,
            args.out,
            make_plan=_neifu_plan,
            verify_pdf=not args.skip_pdf_verify,
            stage_images=args.stage_images,
            cache_dir=args.cache_dir,
            all_pages=args.all_pages,
            overwrite=args.overwrite,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    report = apply_revision_patch(
        args.package,
        args.chenghua,
        args.zhengde,
        args.out,
        collation_path=args.collation if args.collation and args.collation.exists() else None,
        overwrite=args.overwrite,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
