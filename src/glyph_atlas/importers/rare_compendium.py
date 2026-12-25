"""Import sighting glyph crops from the Rare Character Compendium (珍字集覽, rare.glyphatlas.org).

Reads a Rare Character Compendium JSON export (`/api/export?format=json`), downloads each referenced
sighting image from `/media/v2/<image_key>` into `cache/rare-compendium/media/`, and cuts every
annotated bounding box `[[x, y, w, h], ...]` into a standalone single-character WebP crop under
`cache/rare-compendium/crops/`.

Every cut is kept per the keep-every-cut policy (寧濫毋缺):
- Unboxed sighting images (`box` is null/empty) are kept as standalone full-image crops flagged with
  `review=ReviewState.MACHINE` and `meta["unboxed"] = True` for on-site recutting.
- Entries lacking a Unicode code point and lacking an IDS are kept unlabelled
  (`Classification.UNIDENTIFIED`).
- Sightings whose source or via chain already originates from `glyphatlas.org` are skipped to avoid
  circular re-ingestion with the RCC Atlas-evidence sync cron.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import yaml
from PIL import Image

from .. import rights, style, tables
from ..registry import SOURCES
from ..representation import compose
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
from .honkoku_data import cache_root

#: The source id of `data/sources/rare-compendium.yaml`.
SOURCE = "rare-compendium"
SOURCE_FILE = SOURCES / f"{SOURCE}.yaml"
DOCUMENT_ID = "rare-compendium:sightings"

EXPORT_FILE = "export.json"
MEDIA_DIR = "media"
CROPS_DIR = "crops"

USER_AGENT = "glyph-atlas-importer/1.0 (+https://glyphatlas.org)"
ATLAS_HOSTS = frozenset({"glyphatlas.org", "www.glyphatlas.org"})
STYLE_MAP: dict[str, str] = {
    "regular": "regular",
    "semi_cursive": "running",
    "cursive": "cursive",
    "seal": "seal",
    "clerical": "clerical",
}
WEBP_QUALITY = 92
CODEPOINT_RE = re.compile(r"^(?:U\+)?([0-9A-Fa-f]{4,6})$")


@dataclass(frozen=True)
class SightingCrop:
    """One cut (or unboxed fallback) extracted from an RCC sighting media record."""

    unit_id: str
    rel_path: str
    entry_id: int
    rcc_code: str
    entry_status: str | None
    ids: str | None
    unicode: str | None
    sighting_id: int
    media_pos: int
    box_idx: int | None
    box: tuple[int, int, int, int] | None
    invalid_box: bool
    image_key: str
    style: str
    citation: dict[str, str]


def source_file() -> dict[str, Any]:
    """`data/sources/rare-compendium.yaml`: licence, URLs, and access templates."""
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def default_cache() -> Path:
    """`cache/rare-compendium`, the local cache directory for RCC export, media, and crops."""
    return cache_root() / SOURCE


def document_of(raw: dict[str, Any]) -> Document:
    """The single collection document representing Rare Character Compendium sighting crops."""
    image_rights = Rights(
        licence=Licence(raw["licence"]),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )
    text_licence = raw.get("text_licence", "CC-BY-SA-4.0")
    text_rights = Rights(
        licence=Licence(text_licence),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=text_licence, url=raw.get("licence_evidence")).checked,
    )
    return Document(
        id=DOCUMENT_ID,
        title="珍字集覽",
        origin="unknown",
        source_refs={SOURCE: "sightings"},
        holder=raw["holder"],
        production="unknown",
        genre=["dictionary"],
        image_rights=image_rights,
        text_rights=text_rights,
        meta={"url": raw["url"]},
    )


def _is_atlas_url(url: str | None) -> bool:
    """Whether `url` points at Glyph Atlas itself (excluding `rare.glyphatlas.org`)."""
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host in ATLAS_HOSTS


def is_atlas_sighting(evidence: dict[str, Any]) -> bool:
    """Return True when a sighting originates from Glyph Atlas and should not be re-imported."""
    if _is_atlas_url(evidence.get("url")) or _is_atlas_url(evidence.get("container")):
        return True
    for via in evidence.get("vias") or ():
        if isinstance(via, dict) and _is_atlas_url(via.get("url")):
            return True
    return False


def _parse_boxes(raw_box: Any) -> list[tuple[int, tuple[int, int, int, int] | None]]:
    """Parse RCC `sighting_media.box` into `(raw_index, box_or_none)` preserving original indices."""
    if not raw_box:
        return []
    parsed = raw_box
    if isinstance(raw_box, str):
        try:
            parsed = json.loads(raw_box)
        except ValueError:
            return []
    if not isinstance(parsed, list):
        return []
    boxes: list[tuple[int, tuple[int, int, int, int] | None]] = []
    for idx, item in enumerate(parsed):
        if (
            isinstance(item, (list, tuple))
            and len(item) == 4
            and all(isinstance(v, (int, float)) for v in item)
        ):
            x, y, w, h = (round(v) for v in item)
            if w > 0 and h > 0:
                boxes.append((idx, (x, y, w, h)))
            else:
                boxes.append((idx, None))
        else:
            boxes.append((idx, None))
    return boxes


def _crop_spec_hash(image_key: str, box: tuple[int, int, int, int] | None) -> str:
    payload = f"{image_key}:{box[0]},{box[1]},{box[2]},{box[3]}" if box is not None else f"{image_key}:full"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _encoded_unicode(entry: dict[str, Any]) -> str | None:
    """Return `U+XXXX` if an encoded RCC entry carries a single Unicode encoding claim."""
    if entry.get("status") != "encoded":
        return None
    for claim in entry.get("claims") or ():
        if not isinstance(claim, dict) or claim.get("kind") != "encoding":
            continue
        data = claim.get("data") or {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                data = {}
        charset = str(data.get("charset") or "").strip().lower() if isinstance(data, dict) else ""
        if charset != "unicode":
            continue
        value = str(claim.get("value") or "").strip()
        if not value:
            continue
        if len(value) == 1:
            return f"U+{ord(value):04X}"
        if match := CODEPOINT_RE.fullmatch(value):
            return f"U+{match.group(1).upper()}"
    return None


def _clean_ids(raw_ids: Any) -> str | None:
    if not isinstance(raw_ids, str):
        return None
    cleaned = compose(raw_ids).strip()
    return cleaned or None


def _citation_of(evidence: dict[str, Any]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for key in (
        "title",
        "author",
        "publisher",
        "original_date",
        "report_date",
        "page",
        "url",
        "container",
        "publication_kind",
        "volume",
        "number",
        "note",
    ):
        value = evidence.get(key)
        if value is not None and str(value).strip():
            fields[key] = str(value).strip()
    return fields


def iter_sighting_crops(export_data: dict[str, Any], counts: Counter[str]) -> Iterator[SightingCrop]:
    """Yield every cuttable box (or unboxed fallback) from an RCC JSON export."""
    for entry in export_data.get("entries") or ():
        if entry.get("hidden_at") or entry.get("merged_into"):
            continue
        entry_id = int(entry["id"])
        rcc_code = str(entry.get("code") or f"R+{entry_id:04X}")
        ids = _clean_ids(entry.get("ids"))
        code_point = _encoded_unicode(entry)
        entry_status = entry.get("status")

        for evidence in entry.get("evidence") or ():
            if evidence.get("hidden_at"):
                continue
            media_list = evidence.get("media") or ()
            if not media_list:
                continue
            if is_atlas_sighting(evidence):
                counts["skipped_atlas_loop"] += len(media_list)
                continue

            sighting_id = int(evidence["id"])
            mapped_style = STYLE_MAP.get(str(evidence.get("style") or "").strip().lower(), style.UNASSESSED)
            citation = _citation_of(evidence)

            for media_pos, media in enumerate(media_list):
                image_key = str(media.get("image_key") or "").strip()
                if not image_key:
                    continue
                boxes = _parse_boxes(media.get("box"))
                if boxes:
                    for box_idx, box in boxes:
                        unit_id = f"{SOURCE}:s{sighting_id}:m{media_pos}:b{box_idx}"
                        spec = _crop_spec_hash(image_key, box)
                        rel_path = f"{CROPS_DIR}/s{sighting_id}_m{media_pos}_b{box_idx}_{spec}.webp"
                        yield SightingCrop(
                            unit_id=unit_id,
                            rel_path=rel_path,
                            entry_id=entry_id,
                            rcc_code=rcc_code,
                            entry_status=entry_status,
                            ids=ids,
                            unicode=code_point,
                            sighting_id=sighting_id,
                            media_pos=media_pos,
                            box_idx=box_idx,
                            box=box,
                            invalid_box=box is None,
                            image_key=image_key,
                            style=mapped_style,
                            citation=citation,
                        )
                else:
                    counts["unboxed"] += 1
                    unit_id = f"{SOURCE}:s{sighting_id}:m{media_pos}:full"
                    spec = _crop_spec_hash(image_key, None)
                    rel_path = f"{CROPS_DIR}/s{sighting_id}_m{media_pos}_full_{spec}.webp"
                    yield SightingCrop(
                        unit_id=unit_id,
                        rel_path=rel_path,
                        entry_id=entry_id,
                        rcc_code=rcc_code,
                        entry_status=entry_status,
                        ids=ids,
                        unicode=code_point,
                        sighting_id=sighting_id,
                        media_pos=media_pos,
                        box_idx=None,
                        box=None,
                        invalid_box=False,
                        image_key=image_key,
                        style=mapped_style,
                        citation=citation,
                    )


def _download(url: str, dest: Path, *, timeout: float = 30.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if not data:
        raise ValueError(f"empty response from {url}")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return dest


def ensure_export(cache: Path, raw: dict[str, Any], *, refresh: bool = False) -> Path:
    """Return `cache/export.json`, fetching it from RCC when absent or when `refresh=True`."""
    path = cache / EXPORT_FILE
    if refresh or not path.is_file():
        _download(raw["access"]["export"], path, timeout=120.0)
    return path


def ensure_media(cache: Path, image_key: str, raw: dict[str, Any], *, offline: bool = False) -> Path | None:
    """Return local path to `cache/media/<image_key>`, downloading it unless `offline=True`."""
    safe_name = Path(image_key).name
    if safe_name != image_key or safe_name in ("", ".", ".."):
        return None
    dest = cache / MEDIA_DIR / safe_name
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    if offline:
        return None
    url = raw["access"]["media"].format(key=quote(image_key))
    try:
        return _download(url, dest, timeout=30.0)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def _on_white(image: Image.Image) -> Image.Image:
    """`image` as RGB, its transparent parts white. Dropping the transparency instead would show the colour stored
    under it, usually black, and black ink on a transparent ground would become a black square."""
    if "A" not in image.getbands() and "transparency" not in image.info:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    ground = Image.new("RGBA", rgba.size, "white")
    ground.alpha_composite(rgba)
    return ground.convert("RGB")


def _to_recut(path: Path) -> bool:
    """Whether a crop cut earlier still has transparent parts, or cannot be read; either is cut again."""
    try:
        with Image.open(path) as image:
            return "A" in image.getbands() and image.getchannel("A").getextrema()[0] < 255
    except OSError:
        return True


def materialize_crop(
    source_image: Path,
    dest: Path,
    box: tuple[int, int, int, int] | None,
) -> tuple[str, bool]:
    """Cut `box` (or full image when `box is None` or off-image) to WebP at `dest`.

    Returns `(sha256, off_image)` where `off_image` is True when a non-null box lay wholly outside
    the image bounds and fell back to the full image.
    """
    with Image.open(source_image) as image:
        width, height = image.size
        off_image = False
        crop_rect: tuple[int, int, int, int] | None = None
        if box is not None:
            x, y, w, h = box
            if x + w <= 0 or y + h <= 0 or x >= width or y >= height:
                off_image = True
            else:
                left = max(0, x)
                top = max(0, y)
                right = min(x + w, width)
                bottom = min(y + h, height)
                if right <= left or bottom <= top:
                    off_image = True
                else:
                    crop_rect = (left, top, right, bottom)
        if dest.is_file() and dest.stat().st_size > 0 and not _to_recut(dest):
            return _sha256(dest), off_image
        image.load()
        cropped = _on_white(image.crop(crop_rect) if crop_rect is not None else image)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".webp.part")
        cropped.save(tmp, format="WEBP", quality=WEBP_QUALITY, method=4)
        tmp.replace(dest)
    return _sha256(dest), off_image


def unit_of(item: SightingCrop, raw: dict[str, Any], sha256: str, *, invalid_box: bool = False) -> Unit:
    """Convert one materialized RCC sighting crop into a `Unit`."""
    if item.unicode is not None:
        classification = Classification.IDENTIFIED
        text_source = chr(int(item.unicode.removeprefix("U+"), 16))
    elif item.ids is not None:
        classification = Classification.UNENCODED
        text_source = item.ids
    else:
        classification = Classification.UNIDENTIFIED
        text_source = None

    upstream: dict[str, str] = {
        "source": SOURCE,
        "ref": f"{item.rcc_code}/s{item.sighting_id}",
        "rcc_code": item.rcc_code,
        "entry_id": str(item.entry_id),
        "sighting_id": str(item.sighting_id),
        "image_key": item.image_key,
        "rcc_url": raw["access"]["record"].format(code=quote(item.rcc_code)),
    }
    if item.entry_status:
        upstream["rcc_status"] = str(item.entry_status)
    if item.ids:
        upstream["ids"] = item.ids
    if item.box is not None:
        upstream["box"] = ",".join(str(v) for v in item.box)
    upstream.update(item.citation)

    bad_box = item.invalid_box or invalid_box
    meta: dict[str, Any] = {"rcc_code": item.rcc_code, "sighting_id": item.sighting_id}
    if item.box is None and not bad_box:
        meta["unboxed"] = True
    if bad_box:
        meta["invalid_box"] = True

    return Unit(
        id=item.unit_id,
        document_id=DOCUMENT_ID,
        page_id=None,
        crop=raw["access"]["crop"].format(path=quote(item.rel_path)),
        crop_sha256=sha256,
        kind=UnitKind.CHAR,
        granularity="char",
        text_source=text_source,
        unicode=item.unicode,
        classification=classification,
        script=Script.HAN,
        style=item.style,
        method="import",
        review=ReviewState.TRANSCRIBER if (item.box is not None and not bad_box) else ReviewState.MACHINE,
        upstream=upstream,
        meta=meta,
    )


def import_all(
    out: Path,
    *,
    cache: Path | None = None,
    export_path: Path | None = None,
    refresh: bool = False,
    offline: bool = False,
    limit: int | None = None,
) -> dict[str, int]:
    """Import RCC sighting crops into `out` (`documents.parquet`, `units.parquet`) and return counts."""
    out = Path(out)
    cache = Path(cache) if cache is not None else default_cache()
    raw = source_file()

    src_export = Path(export_path) if export_path is not None else ensure_export(cache, raw, refresh=refresh)
    export_data = json.loads(src_export.read_text(encoding="utf-8"))

    counts: Counter[str] = Counter(skipped_atlas_loop=0, unboxed=0, invalid_boxes=0, missing_media=0)
    units: list[Unit] = []
    seen_entries: set[int] = set()

    for item in iter_sighting_crops(export_data, counts):
        if limit is not None and len(units) >= limit:
            break
        media_path = ensure_media(cache, item.image_key, raw, offline=offline)
        if media_path is None:
            counts["missing_media"] += 1
            continue
        crop_dest = cache / item.rel_path
        try:
            sha256, off_image = materialize_crop(media_path, crop_dest, item.box)
        except OSError:
            counts["missing_media"] += 1
            continue
        if item.invalid_box or off_image:
            counts["invalid_boxes"] += 1
        units.append(unit_of(item, raw, sha256, invalid_box=off_image))
        seen_entries.add(item.entry_id)

    documents = [document_of(raw)]
    tables.write(out / "documents.parquet", documents, Document)
    tables.write(out / "units.parquet", units, Unit)
    counts.update(tables.Dataset(out).merge([], out, command=_command(limit, offline)))
    counts["rcc_entries"] = len(seen_entries)
    counts["code_points"] = len({u.unicode for u in units if u.unicode})
    counts["unencoded"] = sum(1 for u in units if u.classification == Classification.UNENCODED)
    counts["unidentified"] = sum(1 for u in units if u.classification == Classification.UNIDENTIFIED)
    return dict(sorted(counts.items()))


def _command(limit: int | None, offline: bool) -> str:
    parts = ["atlas import rare-compendium"]
    if offline:
        parts.append("--offline")
    if limit is not None:
        parts.append(f"--limit {limit}")
    return " ".join(parts)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
