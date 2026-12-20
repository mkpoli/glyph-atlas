"""Import the Daijiten (上田万年等編『大字典』, 啓成社, 1917) headword dataset from HNG `daijiten-data`.

The clone holds `daijiten_DB.txt` (TSV: 字種コード, 大字典番号, 部首番号, 文字, x0208, 包摂・備考,
UCS, 大漢和番号), `daijiten_page_number.csv` (mapping Daijiten page numbers and printed pages to
大字典番号 ranges), and `glyphs/` with one headword crop per five-digit 大字典番号 (`00001`–`14924`).

Every numbered glyph file in `glyphs/` becomes a unit with no page and no box, its `crop` the file
at the pinned commit of `HNG/daijiten-data` and `crop_sha256` the checksum of the file in the clone.
Where several extensions exist for one number (such as `02730.png`, `.gif`, `.jpeg`), PNG is taken
before GIF and JPEG. Non-headword backup files whose stem contains non-digits (such as
`02357_02349.gif`, `02730_04730.gif`, `04055_orig.gif`) are skipped and counted under
`skipped_non_headword`. Numbered glyph files absent from `daijiten_DB.txt` are kept unlabelled
(`Classification.UNIDENTIFIED`) per the keep-every-cut policy and counted under `unindexed`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import yaml

from .. import net, rights, tables
from ..registry import SOURCES
from ..schema import (
    Classification,
    Dating,
    Document,
    Licence,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitKind,
)
from .honkoku_data import cache_root, clone_revision

#: The source id of `data/sources/daijiten.yaml`.
SOURCE = "daijiten"
SOURCE_FILE = SOURCES / f"{SOURCE}.yaml"
DOCUMENT_ID = "daijiten:1917"

INDEX = "daijiten_DB.txt"
PAGES = "daijiten_page_number.csv"
GLYPHS_DIR = "glyphs"

#: Extension preference when several files share one headword number.
EXT_RANK = {".png": 0, ".gif": 1, ".jpeg": 2, ".jpg": 3, ".bmp": 4}


class RevisionError(ValueError):
    """The clone is not at the commit the source file pins."""


@dataclass(frozen=True)
class Crop:
    """One headword glyph crop and its metadata from `daijiten_DB.txt` and `daijiten_page_number.csv`."""

    number: str
    path: str
    in_db: bool
    char_codes: tuple[str, ...] = ()
    radical: str = ""
    headword: str = ""
    x0208: str = ""
    note: str = ""
    ucs: str = ""
    ucs_source: str = ""
    daikanwa: str = ""
    daijiten_page: str = ""
    printed_page: str = ""


def source_file() -> dict:
    """`data/sources/daijiten.yaml`: the licence, pinned commit, and access templates."""
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def default_clone() -> Path:
    """`cache/daijiten-data`, the clone `atlas import daijiten` reads without `--clone`."""
    return cache_root() / "daijiten-data"


def default_manifest() -> Path:
    """`cache/daijiten-950498-manifest.json`, cached NDL IIIF manifest for *Daijiten*."""
    return cache_root() / "daijiten-950498-manifest.json"


def default_unihan() -> Path | None:
    """Locate a cached Unihan archive or `Unihan_DictionaryIndices.txt` for `kMorohashi` lookups."""
    root = cache_root()
    for rel in (
        "vi-hani/Unihan-18.0.0.zip",
        "variants/Unihan.zip",
        "ucd/unihan/Unihan_DictionaryIndices.txt",
    ):
        candidate = root / rel
        if candidate.is_file():
            return candidate
    return None


def read_morohashi(unihan: Path | None) -> dict[str, str]:
    """Map unambiguous Daikanwa numbers (`"17"` -> `"20004"`) from Unihan `kMorohashi`.

    Excludes prime/double-prime/colon variants (`'`, `:`) and any Daikanwa number that maps to
    more than one Unicode code point.
    """
    if unihan is None or not Path(unihan).is_file():
        return {}
    path = Path(unihan)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.endswith("Unihan_DictionaryIndices.txt")]
            if not names:
                return {}
            lines = archive.read(names[0]).decode("utf-8").splitlines()
    else:
        lines = path.read_text(encoding="utf-8").splitlines()

    by_num: dict[str, set[str]] = defaultdict(set)
    for line in lines:
        if "\tkMorohashi\t" not in line:
            continue
        cp, _, val = line.split("\t", 2)
        if not cp.startswith("U+"):
            continue
        hex_cp = cp[2:].strip().upper()
        for part in val.split():
            if "'" in part or ":" in part:
                continue
            num = part.lstrip("0") or "0"
            if num.isdigit():
                by_num[num].add(hex_cp)
    return {num: next(iter(cps)) for num, cps in by_num.items() if len(cps) == 1}


def pages_of(manifest_data: dict[str, Any]) -> list[Page]:
    """Build `Page` records from NDL `info:ndljp/pid/950498` IIIF manifest canvases."""
    sequences = manifest_data.get("sequences") or []
    canvases = sequences[0].get("canvases") if sequences and isinstance(sequences[0], dict) else []
    pages: list[Page] = []
    for seq, canvas in enumerate(canvases or []):
        images_list = canvas.get("images") or []
        resource = images_list[0].get("resource") if images_list and isinstance(images_list[0], dict) else {}
        image_url = str(resource.get("@id") or "").strip()
        if not image_url:
            continue
        width = int(canvas.get("width") or 0)
        height = int(canvas.get("height") or 0)
        service = resource.get("service") if isinstance(resource, dict) else None
        service_id = str(service.get("@id") or "").strip() if isinstance(service, dict) else ""
        meta: dict[str, Any] = {"ndl_frame": seq + 1}
        if service_id:
            meta["iiif_service"] = service_id
        pages.append(
            Page(
                id=f"{DOCUMENT_ID}:{seq + 1:04d}",
                document_id=DOCUMENT_ID,
                seq=seq,
                image=image_url,
                width=width if width > 0 else 1,
                height=height if height > 0 else 1,
                meta=meta,
            )
        )
    return pages


def _load_manifest(manifest: Path | None, raw: dict[str, Any], *, fetch_manifest: bool) -> dict[str, Any] | None:
    path = Path(manifest) if manifest is not None else default_manifest()
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    if not fetch_manifest:
        return None
    url = str((raw.get("access") or {}).get("manifest") or "").strip()
    if not url:
        return None
    try:
        data = json.loads(net.fetch(url).decode("utf-8"))
    except (OSError, ValueError, httpx.HTTPError):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def rights_of(raw: dict) -> Rights:
    """Public domain (1917 print, expired in Japan 2012-12-31; NDL PDM)."""
    return Rights(
        licence=Licence(raw["licence"]),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )


def document_of(raw: dict) -> Document:
    """The single document for the 1917 Keiseisha *Daijiten*."""
    record_rights = rights_of(raw)
    return Document(
        id=DOCUMENT_ID,
        title="大字典",
        origin="japan",
        source_refs={SOURCE: "1917", "ndl": "info:ndljp/pid/950498"},
        holder=raw["holder"],
        production="printed",
        genre=["dictionary"],
        text_register=Register.KANBUN,
        dating=[
            Dating(
                literal="大正6年（1917）",
                start=1917,
                end=1917,
                kind="publication",
                evidence=raw["access"]["ndl"],
            )
        ],
        image_rights=record_rights,
        text_rights=record_rights,
        meta={
            "publisher": raw["publisher"],
            "ndl_pid": "950498",
            "manifest": raw["access"]["manifest"],
        },
    )


def read_db(clone: Path) -> dict[str, dict[str, object]]:
    """Aggregate `daijiten_DB.txt` rows by `大字典番号`."""
    grouped: dict[str, list[list[str]]] = defaultdict(list)
    with (clone / INDEX).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        next(reader, None)
        for row in reader:
            if len(row) < 2:
                continue
            cells = [cell.strip() for cell in row]
            number = cells[1]
            if number:
                grouped[number].append(cells)

    records: dict[str, dict[str, object]] = {}
    for number, rows in grouped.items():
        char_codes = tuple(dict.fromkeys(r[0] for r in rows if r[0]))
        records[number] = {
            "char_codes": char_codes,
            "radical": _first(rows, 2),
            "headword": _first(rows, 3),
            "x0208": _first(rows, 4),
            "note": _first(rows, 5),
            "ucs": _first(rows, 6),
            "daikanwa": _first(rows, 7),
        }
    return records


def _first(rows: list[list[str]], index: int) -> str:
    for row in rows:
        if len(row) > index and row[index]:
            return row[index]
    return ""


def read_pages(clone: Path) -> dict[str, tuple[str, str]]:
    """Map five-digit `大字典番号` to `(daijiten_page, printed_page)` from `daijiten_page_number.csv`."""
    path = clone / PAGES
    if not path.is_file():
        return {}
    mapping: dict[str, tuple[str, str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for row in reader:
            if len(row) < 3:
                continue
            daijiten_page, printed_page, ranges = row[0].strip(), row[1].strip(), row[2].strip()
            if not ranges:
                continue
            for part in ranges.split(","):
                part = part.strip()
                if m := re.fullmatch(r"(\d+)-(\d+)", part):
                    for n in range(int(m[1]), int(m[2]) + 1):
                        mapping.setdefault(f"{n:05d}", (daijiten_page, printed_page))
                elif re.fullmatch(r"\d+", part):
                    mapping.setdefault(f"{int(part):05d}", (daijiten_page, printed_page))
    return mapping


def _glyph_files(clone: Path, counts: Counter[str]) -> dict[str, Path]:
    """Select one canonical image file per purely numeric headword stem in `glyphs/`."""
    folder = clone / GLYPHS_DIR
    if not folder.is_dir():
        return {}
    by_stem: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        if not path.stem.isascii() or not path.stem.isdigit():
            counts["skipped_non_headword"] += 1
            continue
        if path.suffix.lower() not in EXT_RANK:
            counts["skipped_non_headword"] += 1
            continue
        by_stem[path.stem].append(path)
    return {
        stem: min(paths, key=lambda p: (EXT_RANK[p.suffix.lower()], p.name))
        for stem, paths in sorted(by_stem.items())
    }


def crops_of(
    clone: Path,
    counts: Counter[str],
    *,
    morohashi: dict[str, str] | None = None,
) -> Iterator[Crop]:
    """Yield one `Crop` per numbered glyph file in `glyphs/`, keeping unindexed files unlabelled."""
    db = read_db(clone)
    pages = read_pages(clone)
    glyphs = _glyph_files(clone, counts)
    morohashi = morohashi or {}
    for number, path in glyphs.items():
        row = db.get(number)
        daijiten_page, printed_page = pages.get(number, ("", ""))
        rel = f"{GLYPHS_DIR}/{path.name}"
        if row is None:
            counts["unindexed"] += 1
            yield Crop(
                number=number,
                path=rel,
                in_db=False,
                daijiten_page=daijiten_page,
                printed_page=printed_page,
            )
            continue
        ucs = str(row["ucs"])
        ucs_source = ""
        daikanwa = str(row["daikanwa"])
        if not ucs and daikanwa.startswith("M") and daikanwa[1:].isdigit():
            m_num = daikanwa[1:].lstrip("0") or "0"
            if resolved := morohashi.get(m_num):
                ucs = resolved
                ucs_source = "unihan-kMorohashi"
                counts["resolved_morohashi"] += 1
        yield Crop(
            number=number,
            path=rel,
            in_db=True,
            char_codes=row["char_codes"],  # type: ignore[arg-type]
            radical=str(row["radical"]),
            headword=str(row["headword"]),
            x0208=str(row["x0208"]),
            note=str(row["note"]),
            ucs=ucs,
            ucs_source=ucs_source,
            daikanwa=daikanwa,
            daijiten_page=daijiten_page,
            printed_page=printed_page,
        )


def unit_of(crop: Crop, raw: dict, revision: str, sha256: str | None) -> Unit:
    """Convert one headword crop to a `Unit`."""
    ucs = crop.ucs.strip().upper()
    code_point = f"U+{ucs}" if re.fullmatch(r"[0-9A-F]{4,6}", ucs) else None
    if code_point is not None:
        classification = Classification.IDENTIFIED
        text_source = crop.headword or chr(int(ucs, 16))
    elif crop.in_db:
        classification = Classification.UNENCODED
        text_source = crop.headword or None
    else:
        classification = Classification.UNIDENTIFIED
        text_source = None

    upstream: dict[str, str] = {
        "source": SOURCE,
        "ref": f"DJT-{crop.number}",
        "daijiten_number": crop.number,
    }
    if crop.char_codes:
        upstream["char_codes"] = ",".join(crop.char_codes)
    for key, value in (
        ("radical", crop.radical),
        ("headword", crop.headword),
        ("x0208", crop.x0208),
        ("note", crop.note),
        ("ucs_source", crop.ucs_source),
        ("daikanwa", crop.daikanwa),
        ("daijiten_page", crop.daijiten_page),
        ("printed_page", crop.printed_page),
    ):
        if value:
            upstream[key] = value

    return Unit(
        id=f"daijiten:{crop.number}",
        document_id=DOCUMENT_ID,
        page_id=None,
        crop=raw["access"]["crop"].format(revision=revision, path=quote(crop.path)),
        crop_sha256=sha256,
        kind=UnitKind.CHAR,
        granularity="char",
        text_source=text_source,
        unicode=code_point,
        classification=classification,
        script=Script.HAN,
        method="import",
        review=ReviewState.TRANSCRIBER,
        upstream=upstream,
    )


def import_all(
    out: Path,
    *,
    clone: Path | None = None,
    manifest: Path | None = None,
    fetch_manifest: bool = False,
    unihan: Path | None = None,
    use_unihan: bool = True,
    limit: int | None = None,
) -> dict[str, int]:
    """Import the `daijiten-data` clone into `out` and return row counts.

    Writes `documents.parquet`, `units.parquet`, and (when the NDL IIIF manifest is cached or
    `fetch_manifest` is true) `pages.parquet`. When `use_unihan` is true and a Unihan archive or
    `Unihan_DictionaryIndices.txt` is available, resolves `daijiten_DB.txt` entries lacking `UCS`
    via unambiguous 1-to-1 `kMorohashi` mappings. Raises `RevisionError` when the clone is a git
    checkout at another commit than `data/sources/daijiten.yaml` pins.
    """
    out, clone = Path(out), Path(clone) if clone is not None else default_clone()
    raw = source_file()
    revision = raw["revision"]
    found = clone_revision(clone)
    if found is not None and found != revision:
        raise RevisionError(f"{clone} is at {found}; {SOURCE_FILE.name} pins {revision}")
    unihan_path = unihan if unihan is not None else (default_unihan() if use_unihan else None)
    morohashi = read_morohashi(unihan_path) if use_unihan else {}
    counts: Counter[str] = Counter(skipped_non_headword=0, unindexed=0, resolved_morohashi=0)
    units: list[Unit] = []
    for crop in crops_of(clone, counts, morohashi=morohashi):
        if limit is not None and len(units) >= limit:
            break
        units.append(unit_of(crop, raw, revision, _sha256(clone / crop.path)))
    documents = [document_of(raw)]
    manifest_data = _load_manifest(manifest, raw, fetch_manifest=fetch_manifest)
    pages = pages_of(manifest_data) if manifest_data else []
    tables.write(out / "documents.parquet", documents, Document)
    if pages:
        tables.write(out / "pages.parquet", pages, Page)
    tables.write(out / "units.parquet", units, Unit)
    counts.update(tables.Dataset(out).merge([], out, command=_command(limit)))
    counts["code_points"] = len({unit.unicode for unit in units if unit.unicode})
    counts["unencoded"] = sum(1 for unit in units if unit.classification == Classification.UNENCODED)
    counts["unidentified"] = sum(1 for unit in units if unit.classification == Classification.UNIDENTIFIED)
    return dict(sorted(counts.items()))


def _command(limit: int | None) -> str:
    parts = ["atlas import daijiten"]
    if limit is not None:
        parts.append(f"--limit {limit}")
    return " ".join(parts)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
