"""Import the character boxes of Open Guji's own transcriptions (`open-guji/book-text`, CC BY-SA 4.0).

Each book's `is_original` version holds, per volume, a `NNN.char.json` (the character settled for
every cell, keyed by the cell address `page:column:cell[lane]` and a permanent number `u`) and a
`NNN.cord.json` (the pixel box of every cell on the page image whose sha256 it records). The page
image is fetched from Open Guji's content-addressed store by that sha256, so the boxes need no
transform. The formats are guji-format specs 01 (cord) and 02 (char).

Every cell with a box becomes a unit (keep-all-cuts). A single encoded Han character becomes an
identified label; review is `transcriber` for a proofed volume and `machine` for one still in
proofing. A lacuna becomes source damage; figure cells, `unk` cells, `zi` approximations of unencoded
characters, `guess` cells and private-use code points stay without a character, with the upstream
fields in `meta`; printed marks (○ and the like) import as punctuation (see `read_cell`).
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .. import refs, tables
from ..schema import (
    Box,
    Classification,
    Confidence,
    Document,
    Licence,
    Line,
    LineRole,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitKind,
)
from .nom_ocr_data import is_pua, is_standard_cjk

REPO_URL = "https://github.com/open-guji/book-text"
IMAGE_BASE = "https://blob.open-guji.com/sha256"
LACUNA = "\u25a1"
#: Lane of a cell, from its explicit `lane` or the `a`/`b` suffix of its address (guji-format 02).
LANE_ROLES = {"main": LineRole.MAIN, "solo": LineRole.NOTE, "jz_r": LineRole.WARIGAKI, "jz_l": LineRole.WARIGAKI}
LANE_ORDER = {"main": 0, "jz_r": 1, "jz_l": 2, "solo": 3}
CELL_SUFFIX = re.compile(r"^-?\d+([a-z]*)$")
#: Placeholders that stand for an unread character, never for a written one.
PLACEHOLDERS = frozenset({"\u3013"})


@dataclass(frozen=True)
class Volume:
    """One chapter entry of a version's `index.json` that has a cord file."""

    n: int
    title: str
    char_path: Path
    cord_path: Path
    proofing: bool
    text_version: str


def image_url(sha256: str, base: str = IMAGE_BASE) -> str:
    """Open Guji's content-addressed URL of a page image."""
    return f"{base}/{sha256[:2]}/{sha256}.png"


def lane_of(cell: dict[str, Any]) -> str:
    """The lane a cell sits in: `main`, `solo` or one of the two double-line note lanes.

    The first letter after the cell number names the lane; a nested note (`5ba`) stays in its outer lane.
    """
    lane = cell.get("lane")
    if lane:
        return str(lane)
    match = CELL_SUFFIX.match(str(cell.get("a") or "").rsplit(":", 1)[-1])
    suffix = match.group(1) if match else ""
    if suffix.startswith("a"):
        return "jz_r"
    if suffix.startswith("b"):
        return "jz_l"
    return "main"


def segments(cells: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """A column's cells as runs in reading order: each main-text run, then each note's lanes.

    A note ends where main text resumes, so two notes in one column never share a line.
    """
    out: list[tuple[str, list[dict[str, Any]]]] = []
    note: dict[str, list[dict[str, Any]]] = {}

    def close_note() -> None:
        for lane in sorted(note, key=lambda k: LANE_ORDER.get(k, 9)):
            out.append((lane, note[lane]))
        note.clear()

    for cell in cells:
        lane = lane_of(cell)
        if lane == "main":
            close_note()
            if out and out[-1][0] == "main" and not note:
                out[-1][1].append(cell)
            else:
                out.append(("main", [cell]))
        else:
            note.setdefault(lane, []).append(cell)
    close_note()
    return out


def book_dirs(repo: Path) -> dict[str, Path]:
    """Every book in a book-text checkout, by id, mapped to its entry directory."""
    out: dict[str, Path] = {}
    for manifest in sorted(repo.glob("Book/*/*/*/*/manifest.json")):
        out[manifest.parent.name] = manifest.parent
    return out


def original_version(entry: Path) -> tuple[dict[str, Any], Path]:
    """The manifest's `is_original` version and its directory."""
    manifest = json.loads((entry / "manifest.json").read_text(encoding="utf-8"))
    for version in manifest.get("versions") or []:
        if version.get("is_original"):
            return version, entry / str(version["key"])
    raise ValueError(f"{entry}: no is_original version")


def volumes_of(version_dir: Path) -> list[Volume]:
    """The chapters of an original version that carry boxes."""
    index = json.loads((version_dir / "index.json").read_text(encoding="utf-8"))
    out = []
    for chapter in index.get("chapters") or []:
        if not chapter.get("cord_file") or not chapter.get("char_file"):
            continue
        out.append(
            Volume(
                n=int(chapter["n"]),
                title=str(chapter.get("title") or ""),
                char_path=version_dir / str(chapter["char_file"]),
                cord_path=version_dir / str(chapter["cord_file"]),
                proofing=bool(chapter.get("proofing")),
                text_version=str(chapter.get("text_version") or ""),
            )
        )
    return sorted(out, key=lambda v: v.n)


@dataclass(frozen=True)
class Reading:
    """What a cell contributes to its unit."""

    unicode: str | None
    classification: Classification
    text: str | None
    kind: UnitKind
    meta: dict[str, Any]


def read_cell(cell: dict[str, Any]) -> Reading:
    """The label, written text, kind and upstream notes of one char.json cell.

    Only an encoded Han character with no flag is a label. A lacuna becomes source damage, so it is
    published as a cut whose character is lost. Figures, `unk` cells, `zi` approximations, `guess`
    readings, private-use code points and 〓 keep no text: their `c` is not what the page shows. A
    printed mark (○, □ and the like) keeps its text as punctuation.
    """
    char = str(cell.get("c") or "")
    meta: dict[str, Any] = {}
    for key in ("lacuna", "guess", "guess_c", "fig", "unk", "zi"):
        if cell.get(key) not in (None, False, ""):
            meta[f"og_{key}"] = cell[key]
    if char:
        meta["og_c"] = char
    if cell.get("lacuna"):
        meta["source_damage"] = {"cause": "unknown", "unrecoverable": True, "attribution": "開源古籍 book-text（闕文）"}
        return Reading(None, Classification.UNIDENTIFIED, None, UnitKind.CHAR, meta)
    if is_pua(char):
        meta["og_pua"] = f"U+{ord(char):04X}"
    if len(meta) > 1 or not char or char in PLACEHOLDERS or is_pua(char):
        hinted = Classification.AMBIGUOUS if "og_zi" in meta or "og_guess" in meta else Classification.UNIDENTIFIED
        return Reading(None, hinted, None, UnitKind.CHAR, meta)
    if is_standard_cjk(char):
        return Reading(f"U+{ord(char):04X}", Classification.IDENTIFIED, char, UnitKind.CHAR, {})
    if len(char) == 1 and unicodedata.category(char)[0] in "PS":
        return Reading(None, Classification.UNIDENTIFIED, char, UnitKind.PUNCTUATION, {})
    return Reading(None, Classification.AMBIGUOUS, None, UnitKind.CHAR, meta)


def _clip(box: list[Any], width: int, height: int) -> Box | None:
    x, y, w, h = (round(float(v)) for v in box)
    x1, y1 = max(0, min(width - 1, x)), max(0, min(height - 1, y))
    x2, y2 = max(0, min(width, x + w)), max(0, min(height, y + h))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)


def import_open_guji(
    repo: Path,
    source_yaml: Path,
    output_dir: Path,
    *,
    books: list[str] | None = None,
    volumes: dict[str, set[int]] | None = None,
) -> dict[str, int]:
    """Write the corpus tables for the books named in `source_yaml` (or `books`, a subset of them).

    `volumes` limits a book to some volume numbers, for a trial import.
    """
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    prefix = str(source.get("prefix") or "og")
    base = str(source.get("image_base") or IMAGE_BASE)
    catalogue: dict[str, dict[str, Any]] = dict(source.get("books") or {})
    wanted = books or list(catalogue)
    unknown = [b for b in wanted if b not in catalogue]
    if unknown:
        raise ValueError(f"books not in {source_yaml}: {', '.join(unknown)}")
    entries = book_dirs(repo)

    text_rights = Rights(
        licence=Licence(str(source.get("licence") or "CC-BY-SA-4.0")),
        holder=str(source.get("publisher") or ""),
        attribution=" ".join(str(source.get("attribution") or "").split()),
        evidence=str(source.get("licence_evidence") or "") or None,
    )

    documents: list[Document] = []
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    stats: Counter[str] = Counter()

    for book_id in wanted:
        meta = catalogue[book_id]
        if book_id not in entries:
            raise ValueError(f"{repo}: book {book_id} is not checked out")
        version, version_dir = original_version(entries[book_id])
        short = str(meta["short_id"])
        doc_id = f"{source_id}:{short}"
        holder = str(meta.get("holder") or "")
        documents.append(
            Document(
                id=doc_id,
                title=str(meta["title"]),
                source_refs={source_id: book_id, "book-text": f"{REPO_URL}/tree/dev/{version_dir.relative_to(repo)}"},
                holder=holder or None,
                production=str(meta.get("production") or "unknown"),
                origin=str(meta.get("origin") or source.get("origin") or "china"),
                genre=list(meta.get("genre") or ["other"]),
                text_register=Register(str(meta.get("register") or source.get("register") or "kanbun")),
                image_kind="flat-reproduction",
                image_rights=Rights(
                    licence=Licence.PUBLIC_DOMAIN,
                    holder=holder or None,
                    attribution=f"{holder}；開源古籍切頁",
                    evidence=str(source.get("image_rights_evidence") or "") or None,
                ),
                text_rights=text_rights,
                meta={
                    "work": str(meta.get("work") or meta["title"]),
                    "open_guji_book": book_id,
                    "open_guji_version": str(version.get("key")),
                    "open_guji_quality": str(version.get("quality") or ""),
                    "open_guji_source_name": str(version.get("source_name") or ""),
                },
            )
        )

        keep = (volumes or {}).get(book_id)
        seq = 0
        for volume in volumes_of(version_dir):
            if keep is not None and volume.n not in keep:
                continue
            char_doc = json.loads(volume.char_path.read_text(encoding="utf-8"))
            cord_doc = json.loads(volume.cord_path.read_text(encoding="utf-8"))
            chars_by_page = {int(p["page"]): p for p in char_doc.get("pages") or []}
            review = ReviewState.MACHINE if volume.proofing else ReviewState.TRANSCRIBER
            vol = f"{volume.n:02d}"
            for cord_page in cord_doc.get("pages") or []:
                page_no = int(cord_page["page"])
                image = cord_page.get("image") or {}
                sha = str(image.get("sha256") or "")
                width, height = int(image.get("width") or 0), int(image.get("height") or 0)
                boxes = {str(c["a"]): c["box"] for c in cord_page.get("cells") or [] if c.get("box")}
                char_page = chars_by_page.get(page_no) or {}
                columns = char_page.get("columns") or []
                if not sha or not width or not height:
                    stats["pages_without_image"] += 1
                    continue
                page_id = f"{source_id}:{short}:{vol}:p{page_no:04d}"
                pages.append(
                    Page(
                        id=page_id,
                        document_id=doc_id,
                        seq=seq,
                        canvas=(cord_page.get("canvas") or {}).get("id"),
                        image=image_url(sha, base),
                        width=width,
                        height=height,
                        sha256=sha,
                        transcription={"source": source_id, "entry": f"{book_id}/{vol}", "revision": volume.text_version},
                        image_kind="flat-reproduction",
                        meta={
                            "open_guji_volume": volume.n,
                            "open_guji_page": page_no,
                            "open_guji_volume_title": volume.title,
                            "open_guji_text_version": volume.text_version,
                            "open_guji_proofing": volume.proofing,
                        },
                    )
                )
                seq += 1
                stats["pages"] += 1
                line_seq = 0
                for column in columns:
                    col = int(column.get("col") or 0)
                    for run, (lane, run_cells) in enumerate(segments(column.get("cells") or [])):
                        placed: list[tuple[dict[str, Any], Box]] = []
                        for cell in run_cells:
                            raw = boxes.get(str(cell.get("a")))
                            box = _clip(raw, width, height) if raw else None
                            if box is None:
                                stats["cells_without_box"] += 1
                                continue
                            placed.append((cell, box))
                        if not placed:
                            continue
                        line_id = f"{prefix}:{short}:{vol}:p{page_no:04d}:c{col:02d}:{run:02d}" + ("" if lane == "main" else f":{lane}")
                        readings = [(cell, box, read_cell(cell)) for cell, box in placed]
                        text = "".join(r.text or "\u25a1" for _, _, r in readings)
                        x1 = min(b.x for _, b in placed)
                        y1 = min(b.y for _, b in placed)
                        x2 = max(b.x + b.w for _, b in placed)
                        y2 = max(b.y + b.h for _, b in placed)
                        role = LineRole.OTHER if column.get("kind") == "banxin" else LANE_ROLES.get(lane, LineRole.OTHER)
                        lines.append(
                            Line(
                                id=line_id,
                                page_id=page_id,
                                seq=line_seq,
                                box=Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1),
                                vertical=True,
                                role=role,
                                text_raw=text,
                                text=text,
                                match_method="open-guji-cord",
                                meta={"open_guji_col": col, "open_guji_lane": lane, "open_guji_kind": str(column.get("kind") or "body")},
                            )
                        )
                        line_seq += 1
                        for index, (cell, box, reading) in enumerate(readings):
                            if reading.unicode:
                                script = refs.script_of(reading.text or "")
                                stats["labelled"] += 1
                            else:
                                script = Script.HAN if reading.kind is UnitKind.CHAR else Script.UNKNOWN
                                stats["unlabelled" if reading.kind is UnitKind.CHAR else "marks"] += 1
                            for key in reading.meta:
                                if key.startswith("og_") and key != "og_c":
                                    stats[key] += 1
                            units.append(
                                Unit(
                                    id=f"{prefix}:{short}:{vol}:{cell['u']}",
                                    document_id=doc_id,
                                    page_id=page_id,
                                    line_id=line_id,
                                    seq=index,
                                    box=box,
                                    kind=reading.kind,
                                    granularity="char",
                                    text_source=reading.text,
                                    unicode=reading.unicode,
                                    classification=reading.classification,
                                    script=Script.HAN if reading.unicode and script is Script.UNKNOWN else script,
                                    method="import",
                                    confidence=Confidence(model="open-guji-cv"),
                                    review=review if reading.unicode else ReviewState.MACHINE,
                                    upstream={"source": source_id, "book": book_id, "volume": vol, "a": str(cell["a"]), "u": str(cell["u"]),
                                              "url": f"{REPO_URL}/blob/dev/{volume.char_path.relative_to(repo)}"},
                                    active=True,
                                    meta={"open_guji_a": str(cell["a"]), **reading.meta},
                                )
                            )
                            stats["units"] += 1

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", documents, Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {"documents": len(documents), "lines": len(lines), **stats}


def _volumes_arg(values: list[str]) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for value in values:
        book, _, numbers = value.partition(":")
        out.setdefault(book, set()).update(int(n) for n in numbers.split(",") if n)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import Open Guji book-text character boxes into a Glyph Atlas corpus.")
    parser.add_argument("--repo", type=Path, default=Path("cache/open-guji/book-text"), help="book-text checkout")
    parser.add_argument("--source-yaml", type=Path, default=Path("data/sources/open-guji.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("work/open-guji"))
    parser.add_argument("--book", action="append", default=[], help="book id to import (repeatable); default all")
    parser.add_argument("--volumes", action="append", default=[], help="BOOK:N[,N…] limits a book to these volumes")
    args = parser.parse_args(argv)
    stats = import_open_guji(
        args.repo,
        args.source_yaml,
        args.output_dir,
        books=args.book or None,
        volumes=_volumes_arg(args.volumes) or None,
    )
    print(json.dumps(stats, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
