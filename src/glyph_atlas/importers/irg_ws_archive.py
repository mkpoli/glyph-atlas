"""Import evidence glyph crops from archived IRG Working Sets (WS2017 & WS2021) via IRG ORT.

Reads `irg-ws-archive.tsv` (`ws`, `serial`, `ids`, `radical`, `strokes`, `sources`, `status`,
`unifiedTo`), fetches per-serial `data-evidence` metadata from the IRG Online Review Tool
(`https://hc.jsecs.org/irg/<ws>/app/index.php?id=<serial>`), downloads the referenced evidence
images/PDFs into `cache/irg-ws-archive/evidence/`, and cuts target characters into standalone WebP
crops using the shared `irg_ws2024` red-box detector and PDF rasterizer.

Supports both ORT evidence payload layouts:
- **WS2021**: `payload["evidence"][].path` resolved against `https://hc.jsecs.org/irg/ws2021/data<path>`.
- **WS2017**: `payload["data"]` filename keys (`G file name of evidence image`, `UK PNG Image`,
  `T File name of evidence image`, etc.) resolved per `ws2017/app/component-ws-evidences.js`.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import yaml

from .. import rights, style, tables
from ..registry import SOURCES
from ..schema import (
    Classification,
    Document,
    Licence,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitKind,
)
from . import irg_ws2024
from .honkoku_data import cache_root

#: The source id of `data/sources/irg-ws-archive.yaml`.
SOURCE = "irg-ws-archive"
SOURCE_FILE = SOURCES / f"{SOURCE}.yaml"
DOCUMENT_ID = "irg-ws-archive:evidence"

TSV_FILE = "irg-ws-archive.tsv"
ORT_DIR = "ort"
EVIDENCE_DIR = "evidence"
BITMAPS_DIR = "bitmaps"
CROPS_DIR = "crops"

USER_AGENT = irg_ws2024.USER_AGENT
UCS_RE = re.compile(r"^U\+([0-9A-Fa-f]{4,6})$")
WS_REF_RE = re.compile(r"^(WS20\d{2})-(\d{5})$", re.IGNORECASE)
SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9._-]+")

WS2017_FILENAME_KEYS = (
    "G file name of evidence image",
    "K file name of evidence image",
    "UK PNG Image",
    "File name of evidence image",
    "T File name of evidence image",
    "V Evidence File",
)
WS2017_DESC_KEYS = (
    "G Ref. to Evidence doc",
    "G Optional Information",
    "K Ref. to Evidence document",
    "UK Title and Year",
    "UK Page No.",
    "SAT References to evidence documents",
    "SAT optional information",
    "T References to evidence documents A",
    "T References to evidence documents B",
    "UTC References to evidence documents",
    "V Evidence",
    "V Reading",
)
WS2015_RAW_BASE = "https://raw.githubusercontent.com/hfhchan/irg-ws2015/5d22fba4/data"


@dataclass(frozen=True)
class ArchiveRow:
    """One row of `irg-ws-archive.tsv`."""

    ws: str
    serial: str
    ids: str
    radical: str
    strokes: str
    sources: tuple[str, ...]
    status: str
    unified_to: str


@dataclass(frozen=True)
class ArchiveEvidence:
    """One evidence file attached to an archived WS2017/WS2021 source reference."""

    ws: str
    serial: str
    source_ref: str
    region: str
    evidence_no: str
    url: str
    cache_key: str
    description: str
    ids: str | None
    unicode: str | None
    status: str
    unified_to: str


def source_file() -> dict[str, Any]:
    """`data/sources/irg-ws-archive.yaml`: licence, URLs, and access templates."""
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def default_cache() -> Path:
    """`cache/irg-ws-archive`, the local cache directory for TSV, ORT JSON, evidence, and crops."""
    return cache_root() / SOURCE


def document_of(raw: dict[str, Any]) -> Document:
    """The single collection document representing archived IRG WS2017/WS2021 evidence crops."""
    image_rights = Rights(
        licence=Licence(raw["licence"]),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )
    text_licence = raw.get("text_licence", "CC0-1.0")
    text_rights = Rights(
        licence=Licence(text_licence),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=text_licence, url=raw.get("licence_evidence")).checked,
    )
    return Document(
        id=DOCUMENT_ID,
        title="IRG Working Sets Archive (WS2017 & WS2021)",
        origin="unknown",
        source_refs={SOURCE: "ws2017-ws2021"},
        holder=raw["holder"],
        production="unknown",
        genre=["dictionary"],
        image_rights=image_rights,
        text_rights=text_rights,
        meta={"url": raw["url"]},
    )


def parse_tsv(text: str) -> dict[tuple[str, str], ArchiveRow]:
    """Parse `irg-ws-archive.tsv` into `{(ws, serial): ArchiveRow}`."""
    rows: dict[tuple[str, str], ArchiveRow] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        ws = parts[0].strip().lower()
        serial = parts[1].strip().zfill(5)
        ids = unicodedata.normalize("NFC", parts[2].strip())
        radical = parts[3].strip()
        strokes = parts[4].strip()
        sources = tuple(s for s in parts[5].strip().split() if s)
        status = parts[6].strip().lower()
        unified_to = parts[7].strip() if len(parts) > 7 else ""
        rows[(ws, serial)] = ArchiveRow(
            ws=ws,
            serial=serial,
            ids=ids,
            radical=radical,
            strokes=strokes,
            sources=sources,
            status=status,
            unified_to=unified_to,
        )
    return rows


def resolve_unified_ucs(key: tuple[str, str], rows: dict[tuple[str, str], ArchiveRow]) -> str | None:
    """Follow `unifiedTo` chains (`WS2017-xxxxx` / `WS2021-xxxxx` -> `U+XXXX`) with loop detection."""
    seen: set[tuple[str, str]] = set()
    current: tuple[str, str] | None = key
    while current and current not in seen:
        seen.add(current)
        row = rows.get(current)
        if row is None or not row.unified_to:
            return None
        target = row.unified_to.strip()
        if m := UCS_RE.fullmatch(target):
            return f"U+{m.group(1).upper()}"
        if m := WS_REF_RE.fullmatch(target):
            current = (m.group(1).lower(), m.group(2))
            continue
        return None
    return None


def _ws2017_evidence_urls(region: str, data: dict[str, Any]) -> list[str]:
    """Resolve WS2017 evidence file URLs from `data` per `ws2017/app/component-ws-evidences.js`.

    Even entries marked Deleted in `K Revised information` keep their evidence URLs per keep-every-cut.
    """
    raw_field = next((str(data[k]).strip() for k in WS2017_FILENAME_KEYS if data.get(k)), "")
    if not raw_field:
        return []
    sep = "\n" if region == "T" else ";"
    urls: list[str] = []
    for token in raw_field.split(sep):
        entry = token.strip()
        if not entry:
            continue
        if entry.startswith("TCA_CJK_2015"):
            parts = entry.split()
            if len(parts) >= 3:
                page_no = parts[2].zfill(3)
                urls.append(f"{WS2015_RAW_BASE}/t-evidence/IRGN2128A4Evidences-{page_no}.png")
            continue
        if entry.startswith("1292"):
            parts = entry.split()
            if len(parts) >= 3:
                urls.append(
                    f"{WS2015_RAW_BASE}/g-evidence/IRGN2115_Appendix7_1268_Zhuang_Evidences_page1268_image{parts[2]}.jpg"
                )
            continue
        if entry.startswith(("https://", "http://")):
            urls.append(entry)
        else:
            reg_slug = region.lower() if region else "g"
            urls.append(f"https://hc.jsecs.org/irg/ws2017/data/{reg_slug}-evidence/{quote(entry, safe='/')}")
    return urls


def _ws2017_description(data: dict[str, Any]) -> str:
    parts = [str(data[k]).strip() for k in WS2017_DESC_KEYS if data.get(k) and str(data[k]).strip()]
    k_rev = str(data.get("K Revised information (2018.03.16)") or "").strip()
    if k_rev:
        parts.append(f"K Revised: {k_rev}")
    return " ".join(parts)


def ensure_reference_glyph(
    cache: Path,
    ws: str,
    region: str,
    source_ref: str,
    *,
    offline: bool = False,
) -> Any:
    """Return the ORT reference glyph image for an archived WS2017/WS2021 source reference."""
    safe = _safe_token(source_ref)
    for ext in (".png", ".svg"):
        existing = cache / BITMAPS_DIR / ws / f"{safe}{ext}"
        if existing.is_file() and existing.stat().st_size > 0:
            loaded = irg_ws2024.load_reference_glyph(existing)
            if loaded is not None:
                return loaded
    if offline:
        return None
    candidates: list[tuple[str, str]]
    if ws == "ws2017":
        reg = region.lower() if region else "g"
        candidates = [(f"https://hc.jsecs.org/irg/ws2017/data/{reg}-bitmap/{quote(source_ref)}.png", ".png")]
    else:
        candidates = [
            (f"https://hc.jsecs.org/irg/{quote(ws)}/data/bitmaps/{quote(source_ref)}.svg", ".svg"),
            (f"https://hc.jsecs.org/irg/{quote(ws)}/data/bitmaps/{quote(source_ref)}.png", ".png"),
        ]
    for url, ext in candidates:
        dest = cache / BITMAPS_DIR / ws / f"{safe}{ext}"
        try:
            _download(url, dest, timeout=20.0)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            continue
        img = irg_ws2024.load_reference_glyph(dest)
        if img is not None:
            return img
    return None


def _download(url: str, dest: Path, *, timeout: float = 30.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        blob = resp.read()
    if not blob:
        raise ValueError(f"empty response from {url}")
    tmp.write_bytes(blob)
    tmp.replace(dest)
    return dest


def ensure_tsv(cache: Path, raw: dict[str, Any], *, refresh: bool = False, offline: bool = False) -> Path:
    path = cache / TSV_FILE
    if path.is_file() and (offline or not refresh):
        return path
    if offline:
        raise FileNotFoundError(f"{path} is missing and offline=True")
    _download(raw["access"]["tsv"], path, timeout=60.0)
    return path


def ensure_ort_evidence(
    cache: Path,
    ws: str,
    serial: str,
    raw: dict[str, Any],
    *,
    offline: bool = False,
    refresh: bool = False,
) -> dict[str, Any]:
    dest = cache / ORT_DIR / ws / f"{serial}.json"
    if not refresh and dest.is_file():
        try:
            return json.loads(dest.read_text(encoding="utf-8"))
        except ValueError:
            pass
    if offline:
        return {}
    url = raw["access"]["ort_page"].format(ws=quote(ws), serial=quote(serial))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            page_html = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return {}
    parsed = irg_ws2024.parse_ort_evidence(page_html)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".json.part")
    tmp.write_text(json.dumps(parsed, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dest)
    return parsed


def _evidence_cache_path(cache: Path, cache_key: str) -> Path | None:
    norm = cache_key.lstrip("/")
    if not norm or ".." in Path(norm).parts:
        return None
    return cache / EVIDENCE_DIR / norm


def ensure_evidence_file(
    cache: Path,
    url: str,
    cache_key: str,
    *,
    offline: bool = False,
) -> Path | None:
    dest = _evidence_cache_path(cache, cache_key)
    if dest is None:
        return None
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    if offline:
        return None
    try:
        return _download(url, dest, timeout=30.0)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def _cache_key_for_url(ws: str, url: str) -> str:
    parsed = urlparse(url)
    name = Path(parsed.path).name or "evidence.bin"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    safe = SAFE_TOKEN_RE.sub("_", name)
    return f"{ws}/{digest}_{safe}"


def iter_evidence_items(
    rows: dict[tuple[str, str], ArchiveRow],
    cache: Path,
    raw: dict[str, Any],
    *,
    sets: set[str] | None = None,
    offline: bool = False,
    refresh_ort: bool = False,
) -> Iterator[ArchiveEvidence]:
    """Yield every `ArchiveEvidence` listed in ORT `data-evidence` for archived WS2017/WS2021 rows."""
    for key in sorted(rows):
        ws, serial = key
        if sets is not None and ws not in sets:
            continue
        row = rows[key]
        ev_map = ensure_ort_evidence(cache, ws, serial, raw, offline=offline, refresh=refresh_ort)
        if not ev_map:
            continue
        code_point = resolve_unified_ucs(key, rows)
        tsv_ids = irg_ws2024.primary_ids(row.ids)

        for source_ref, payload in sorted(ev_map.items()):
            if not isinstance(payload, dict):
                continue
            ev_list = payload.get("evidence")
            if isinstance(ev_list, list) and ev_list:
                # WS2021 layout (same as WS2024)
                info_data = (payload.get("info") or {}).get("data") or {}
                ids = tsv_ids or irg_ws2024.primary_ids(str(info_data.get("IDS") or ""))
                for idx, ev in enumerate(ev_list):
                    if not isinstance(ev, dict):
                        continue
                    ev_path = str(ev.get("path") or "").strip()
                    if not ev_path:
                        continue
                    norm_path = "/" + ev_path.lstrip("/")
                    url = raw["access"]["evidence"].format(ws=quote(ws), path=quote(norm_path, safe="/"))
                    yield ArchiveEvidence(
                        ws=ws,
                        serial=serial,
                        source_ref=str(ev.get("source_reference") or source_ref),
                        region=str(ev.get("region") or ""),
                        evidence_no=str(ev.get("evidence_no") if ev.get("evidence_no") is not None else idx),
                        url=url,
                        cache_key=f"{ws}/{ev_path.lstrip('/')}",
                        description=str(ev.get("description") or "").strip(),
                        ids=ids,
                        unicode=code_point,
                        status=row.status,
                        unified_to=row.unified_to,
                    )
            elif isinstance(payload.get("data"), dict):
                # WS2017 layout
                region = str(payload.get("region") or "").strip()
                data = payload["data"]
                urls = _ws2017_evidence_urls(region, data)
                desc = _ws2017_description(data)
                ids = tsv_ids or irg_ws2024.primary_ids(str(data.get("IDS") or ""))
                for idx, url in enumerate(urls):
                    yield ArchiveEvidence(
                        ws=ws,
                        serial=serial,
                        source_ref=str(payload.get("source_identifier") or source_ref),
                        region=region,
                        evidence_no=str(idx),
                        url=url,
                        cache_key=_cache_key_for_url(ws, url),
                        description=desc,
                        ids=ids,
                        unicode=code_point,
                        status=row.status,
                        unified_to=row.unified_to,
                    )


def _safe_token(value: str) -> str:
    return SAFE_TOKEN_RE.sub("_", value.strip()) or "item"


def _crop_spec_hash(cache_key: str, page_idx: int, box: tuple[int, int, int, int] | None) -> str:
    tail = f"{box[0]},{box[1]},{box[2]},{box[3]}" if box is not None else "full"
    return hashlib.sha256(f"{cache_key}:p{page_idx}:{tail}".encode()).hexdigest()[:12]


def unit_of(
    item: ArchiveEvidence,
    raw: dict[str, Any],
    *,
    page_idx: int,
    box_idx: int | None,
    box: tuple[int, int, int, int] | None,
    rel_path: str,
    sha256: str,
    ambiguous_multi_box: bool = False,
    ref_ncc: float | None = None,
) -> Unit:
    """Convert one materialized archived WS2017/WS2021 evidence cut into a `Unit`."""
    if ambiguous_multi_box:
        classification = Classification.UNIDENTIFIED
        text_source = None
        code_point = None
    elif item.unicode is not None:
        classification = Classification.IDENTIFIED
        text_source = chr(int(item.unicode.removeprefix("U+"), 16))
        code_point = item.unicode
    elif item.ids is not None:
        classification = Classification.UNENCODED
        text_source = item.ids
        code_point = None
    else:
        classification = Classification.UNIDENTIFIED
        text_source = None
        code_point = None

    ws_code = f"{item.ws.upper()}-{item.serial}"
    suffix = f"b{box_idx}" if box_idx is not None else "full"
    unit_id = f"{SOURCE}:{item.ws}:{item.serial}:{item.source_ref}:e{item.evidence_no}:p{page_idx}:{suffix}"

    upstream: dict[str, str] = {
        "source": SOURCE,
        "ref": f"{ws_code}/{item.source_ref}",
        "irg_ws": item.ws,
        "irg_serial": item.serial,
        "irg_code": ws_code,
        "source_reference": item.source_ref,
        "evidence_no": item.evidence_no,
        "irg_status": item.status,
        "ort_url": raw["access"]["ort_page"].format(ws=quote(item.ws), serial=quote(item.serial)),
        "evidence_url": item.url,
    }
    if item.region:
        upstream["region"] = item.region
    if item.ids:
        upstream["candidate_ids" if ambiguous_multi_box else "ids"] = item.ids
    if ambiguous_multi_box and item.unicode:
        upstream["candidate_unicode"] = item.unicode
    if item.unified_to:
        upstream["unified_to"] = item.unified_to
    if item.description:
        upstream["description"] = item.description
    if box is not None:
        upstream["box"] = ",".join(str(v) for v in box)

    meta: dict[str, Any] = {
        "irg_ws": item.ws,
        "irg_serial": item.serial,
        "source_reference": item.source_ref,
        "box_method": "red_box" if box is not None else "fallback",
    }
    if box is None:
        meta["unboxed"] = True
    if ambiguous_multi_box:
        meta["ambiguous_multi_box"] = True
    if ref_ncc is not None:
        meta["ref_ncc"] = round(ref_ncc, 3)
        if not ambiguous_multi_box and box is not None:
            meta["box_method"] = "red_box_ref"

    return Unit(
        id=unit_id,
        document_id=DOCUMENT_ID,
        page_id=None,
        crop=raw["access"]["crop"].format(path=quote(rel_path)),
        crop_sha256=sha256,
        kind=UnitKind.CHAR,
        granularity="char",
        text_source=text_source,
        unicode=code_point,
        classification=classification,
        script=Script.HAN,
        style=style.UNASSESSED,
        method="detect" if box is not None else "import",
        review=ReviewState.MACHINE,
        upstream=upstream,
        meta=meta,
    )


def import_all(
    out: Path,
    *,
    cache: Path | None = None,
    tsv_path: Path | None = None,
    sets: set[str] | None = None,
    refresh: bool = False,
    offline: bool = False,
    limit: int | None = None,
) -> dict[str, int]:
    """Import archived IRG WS2017/WS2021 evidence crops into `out` (`documents.parquet`, `units.parquet`)."""
    out = Path(out)
    cache = Path(cache) if cache is not None else default_cache()
    raw = source_file()

    src_tsv = Path(tsv_path) if tsv_path is not None else ensure_tsv(cache, raw, refresh=refresh, offline=offline)
    rows = parse_tsv(src_tsv.read_text(encoding="utf-8"))

    counts: Counter[str] = Counter(
        red_box=0,
        ref_disambiguated=0,
        ambiguous_multi_box=0,
        fallback_full=0,
        missing_evidence=0,
    )
    units: list[Unit] = []
    seen_keys: set[tuple[str, str]] = set()

    for item in iter_evidence_items(
        rows,
        cache,
        raw,
        sets=sets,
        offline=offline,
        refresh_ort=refresh,
    ):
        if limit is not None and len(units) >= limit:
            break
        ev_file = ensure_evidence_file(cache, item.url, item.cache_key, offline=offline)
        if ev_file is None:
            counts["missing_evidence"] += 1
            continue
        try:
            pages = irg_ws2024.rasterize_evidence(ev_file)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            counts["missing_evidence"] += 1
            continue

        for page_idx, page_img in enumerate(pages):
            if limit is not None and len(units) >= limit:
                break
            boxes = irg_ws2024.detect_red_boxes(page_img)
            if boxes:
                ref_scores: list[float] | None = None
                matched_indices: set[int] = set()
                if len(boxes) > 1:
                    ref_img = ensure_reference_glyph(cache, item.ws, item.region, item.source_ref, offline=offline)
                    if ref_img is not None:
                        ref_scores = irg_ws2024.score_boxes_against_reference(page_img, boxes, ref_img)
                        matched_indices = irg_ws2024.select_matching_boxes(ref_scores)
                for box_idx, box in enumerate(boxes):
                    if limit is not None and len(units) >= limit:
                        break
                    ambiguous = len(boxes) > 1 and box_idx not in matched_indices
                    score = ref_scores[box_idx] if ref_scores is not None else None
                    spec = _crop_spec_hash(item.cache_key, page_idx, box)
                    fname = (
                        f"{item.ws}_{item.serial}_{_safe_token(item.source_ref)}"
                        f"_e{item.evidence_no}_p{page_idx}_b{box_idx}_{spec}.webp"
                    )
                    rel_path = f"{CROPS_DIR}/{fname}"
                    sha256 = irg_ws2024.materialize_crop(page_img, cache / rel_path, box)
                    units.append(
                        unit_of(
                            item,
                            raw,
                            page_idx=page_idx,
                            box_idx=box_idx,
                            box=box,
                            rel_path=rel_path,
                            sha256=sha256,
                            ambiguous_multi_box=ambiguous,
                            ref_ncc=score,
                        )
                    )
                    counts["red_box"] += 1
                    if ambiguous:
                        counts["ambiguous_multi_box"] += 1
                    elif len(boxes) > 1:
                        counts["ref_disambiguated"] += 1
                    seen_keys.add((item.ws, item.serial))
            else:
                spec = _crop_spec_hash(item.cache_key, page_idx, None)
                fname = (
                    f"{item.ws}_{item.serial}_{_safe_token(item.source_ref)}"
                    f"_e{item.evidence_no}_p{page_idx}_full_{spec}.webp"
                )
                rel_path = f"{CROPS_DIR}/{fname}"
                sha256 = irg_ws2024.materialize_crop(page_img, cache / rel_path, None)
                units.append(
                    unit_of(
                        item,
                        raw,
                        page_idx=page_idx,
                        box_idx=None,
                        box=None,
                        rel_path=rel_path,
                        sha256=sha256,
                    )
                )
                counts["fallback_full"] += 1
                seen_keys.add((item.ws, item.serial))

    documents = [document_of(raw)]
    tables.write(out / "documents.parquet", documents, Document)
    tables.write(out / "units.parquet", units, Unit)
    counts.update(tables.Dataset(out).merge([], out, command=_command(limit, offline)))
    counts["archive_entries"] = len(seen_keys)
    counts["code_points"] = len({u.unicode for u in units if u.unicode})
    counts["unencoded"] = sum(1 for u in units if u.classification == Classification.UNENCODED)
    counts["unidentified"] = sum(1 for u in units if u.classification == Classification.UNIDENTIFIED)
    return dict(sorted(counts.items()))


def _command(limit: int | None, offline: bool) -> str:
    parts = ["atlas import irg-ws-archive"]
    if offline:
        parts.append("--offline")
    if limit is not None:
        parts.append(f"--limit {limit}")
    return " ".join(parts)
