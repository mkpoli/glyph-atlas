"""Import NIJL「日本古典籍体現系オープンデータセット」(`gitlab.nijl.ac.jp/Kokusho`) as documents, pages, and lines.

Each repository `<BID>_text` under `gitlab.nijl.ac.jp/Kokusho` holds NDL Kotenseki OCR v3 output for
one 国書データベース item:

- `kotenocr3bid/<BID>/json/<NNNNN>.json`: `{imginfo: {img_width, img_height, img_name}, contents: [[x1, y1, x2, y2, text], ...]}`
- `kotenocr3bid/corresp_<BID>.csv`: maps `<BID>/<NNNNN>.jpg` to the Kokusho IIIF image URI.

One repository becomes one `Document` (`nijl-kokusho:<BID>`), each historical page JSON becomes one
`Page` (`nijl-kokusho:<BID>:<stem>`) — skipping NIJL's prepended A4 library catalog card when
identified — and each OCR line becomes one `Line` (`nijl-kokusho:<BID>:<stem>:<seq>`).
Degenerate boxes (`x2 <= x1` or `y2 <= y1`) keep `box=None` and preserve the raw coordinates in `meta`.
"""

from __future__ import annotations

import csv
import json
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import yaml

from .. import net, rights, tables
from ..registry import SOURCES
from ..schema import Box, Document, Licence, Line, Page, Rights
from .honkoku_data import cache_root

SOURCE = "nijl-kokusho"
SOURCE_FILE = SOURCES / f"{SOURCE}.yaml"
PREFIX = "nijl-kokusho"
METHOD = "ndlkotenocr-v3"
_BID_REPO = re.compile(r"^(?P<bid>\d+)_text$")
_CATALOG_CARD_URI = re.compile(r"[-_]00000\.(?:tif|tiff|jp2|jpg|jpeg|png)(?:[/?#]|$)", re.IGNORECASE)
_A4_ASPECT_MIN = 0.68
_A4_ASPECT_MAX = 0.74


def is_catalog_card(image_url: str, width: int, height: int, *, page_index: int = 0) -> bool:
    """Return True for NIJL's prepended portrait-A4 frame-00000 library catalog card."""
    if page_index != 0 or width <= 0 or height <= 0:
        return False
    if not _CATALOG_CARD_URI.search(image_url):
        return False
    aspect = width / height
    return _A4_ASPECT_MIN <= aspect <= _A4_ASPECT_MAX


def source_file() -> dict[str, Any]:
    """`data/sources/nijl-kokusho.yaml`: licence, attribution, and upstream endpoints."""
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def default_cache() -> Path:
    """`cache/nijl-kokusho`, where `<BID>_text` clones and metadata caches live."""
    return cache_root() / SOURCE


def text_rights_of(raw: dict[str, Any]) -> Rights:
    """Public domain OCR text over pre-modern works, attributed to NIJL."""
    return Rights(
        licence=Licence(raw["licence"]),
        holder=raw["publisher"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )


def discover_bids(
    limit: int,
    *,
    raw: dict[str, Any] | None = None,
    cache: Path | None = None,
) -> list[str]:
    """List `<BID>_text` repository BIDs from `gitlab.nijl.ac.jp/Kokusho`."""
    raw = raw or source_file()
    base = raw["access"]["group_api"]
    bids: list[str] = []
    page = 1
    per_page = min(100, limit) if limit > 0 else 100
    with tempfile.TemporaryDirectory() as tmp:
        page_dir = (cache / "_pages") if cache is not None else Path(tmp)
        while True:
            url = f"{base}?per_page={per_page}&page={page}&simple=true"
            dest = page_dir / f"projects_{per_page}_p{page}.json"
            net.download(url, dest, expected="json", refresh=True)
            payload = json.loads(dest.read_text(encoding="utf-8"))
            if not payload:
                break
            for project in payload:
                match = _BID_REPO.match(str(project.get("path") or ""))
                if match:
                    bids.append(match["bid"])
                    if limit > 0 and len(bids) >= limit:
                        return bids
            if len(payload) < per_page:
                break
            page += 1
    return bids


def ensure_repo(bid: str, cache: Path, *, offline: bool = False, raw: dict[str, Any] | None = None) -> Path:
    """Return the local `<cache>/<BID>_text` directory, shallow-cloning if absent and not offline."""
    raw = raw or source_file()
    repo_dir = cache / f"{bid}_text"
    if repo_dir.is_dir():
        return repo_dir
    if offline:
        raise FileNotFoundError(f"offline mode: {repo_dir} is not cached")
    cache.mkdir(parents=True, exist_ok=True)
    url = raw["access"]["repository"].format(bid=bid) + ".git"
    subprocess.run(
        ["git", "clone", "--depth", "1", "-q", url, str(repo_dir)],
        check=True,
    )
    return repo_dir


def read_corresp(repo_dir: Path, bid: str) -> dict[str, str]:
    """Map image filename (`00001.jpg`) to its Kokusho IIIF image URL from `corresp_<BID>.csv`."""
    path = repo_dir / "kotenocr3bid" / f"corresp_{bid}.csv"
    if not path.is_file():
        return {}
    mapping: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rel = (row.get("path") or "").strip()
            uri = (row.get("uri") or "").strip()
            if rel and uri:
                mapping[Path(rel).name] = uri
    return mapping


def _fetch_manifest_meta(bid: str, cache: Path, *, offline: bool, raw: dict[str, Any]) -> dict[str, Any]:
    """Read cached Kokusho IIIF manifest metadata (title, holder, licence), fetching once if online."""
    meta_path = cache / f"{bid}_manifest.json"
    if meta_path.is_file():
        return json.loads(meta_path.read_text(encoding="utf-8"))
    if offline:
        return {}
    url = raw["access"]["manifest"].format(bid=bid)
    try:
        net.download(url, meta_path, expected="json")
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, httpx.HTTPError, net.DownloadError):
        return {}


def _manifest_label(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for lang in ("ja", "none", "en"):
            vals = value.get(lang)
            if isinstance(vals, list) and vals:
                return str(vals[0]).strip()
        for vals in value.values():
            if isinstance(vals, list) and vals:
                return str(vals[0]).strip()
    if isinstance(value, list) and value:
        return _manifest_label(value[0])
    return ""


def _manifest_rights(manifest: dict[str, Any], raw: dict[str, Any], bid: str) -> tuple[str | None, Rights]:
    holder = _manifest_label(manifest.get("attribution")) or None
    if not holder:
        req = manifest.get("requiredStatement") or {}
        if isinstance(req, dict):
            holder = _manifest_label(req.get("value")) or None
    licence_url = str(manifest.get("license") or manifest.get("rights") or "").strip() or None
    resolved = rights.resolve(url=licence_url) if licence_url else None
    licence = resolved.licence if resolved and resolved.licence else Licence.PUBLIC_DOMAIN
    attribution = holder or f"国書データベース（https://kokusho.nijl.ac.jp/biblio/{bid}）"
    return holder, Rights(
        licence=licence,
        holder=holder,
        attribution=attribution,
        evidence=licence_url or raw.get("licence_evidence"),
        checked=resolved.checked if resolved else rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )


def import_book(
    bid: str,
    repo_dir: Path,
    raw: dict[str, Any],
    *,
    manifest: dict[str, Any] | None = None,
) -> tuple[Document, list[Page], list[Line], Counter[str]]:
    """Parse one `<BID>_text` repository into a `Document`, its `Page`s, and its `Line`s."""
    manifest = manifest or {}
    title = _manifest_label(manifest.get("label")) or f"国書 {bid}"
    holder, img_rights = _manifest_rights(manifest, raw, bid)
    txt_rights = text_rights_of(raw)

    doc_id = f"{PREFIX}:{bid}"
    doc = Document(
        id=doc_id,
        title=title,
        origin="japan",
        source_refs={
            SOURCE: bid,
            "kokusho": raw["access"]["biblio"].format(bid=bid),
            "iiif-manifest": raw["access"]["manifest"].format(bid=bid),
        },
        holder=holder,
        image_rights=img_rights,
        text_rights=txt_rights,
        meta={"kokusho_bid": bid, "repository": raw["access"]["repository"].format(bid=bid)},
    )

    corresp = read_corresp(repo_dir, bid)
    json_dir = repo_dir / "kotenocr3bid" / bid / "json"
    pages: list[Page] = []
    lines: list[Line] = []
    counts: Counter[str] = Counter(degenerate_boxes=0, missing_corresp=0, catalog_cards_skipped=0)

    if not json_dir.is_dir():
        return doc, pages, lines, counts

    for page_index, json_path in enumerate(sorted(json_dir.glob("*.json"))):
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        imginfo = payload.get("imginfo") or {}
        img_name = str(imginfo.get("img_name") or f"{json_path.stem}.jpg")
        width = int(imginfo.get("img_width") or 0)
        height = int(imginfo.get("img_height") or 0)
        corresp_url = corresp.get(img_name)
        if is_catalog_card(corresp_url or "", width, height, page_index=page_index):
            counts["catalog_cards_skipped"] += 1
            continue
        if corresp_url:
            image_url = corresp_url
        else:
            counts["missing_corresp"] += 1
            image_url = f"file:{bid}/{img_name}"

        page_id = f"{doc_id}:{json_path.stem}"
        pages.append(
            Page(
                id=page_id,
                document_id=doc_id,
                seq=len(pages),
                image=image_url,
                width=width if width > 0 else 1,
                height=height if height > 0 else 1,
                meta={"img_name": img_name},
            )
        )

        for line_seq, entry in enumerate(payload.get("contents") or []):
            if not isinstance(entry, list) or len(entry) < 5:
                continue
            x1, y1, x2, y2 = int(entry[0]), int(entry[1]), int(entry[2]), int(entry[3])
            text = str(entry[4] or "")
            w, h = x2 - x1, y2 - y1
            meta: dict[str, Any] = {}
            if w > 0 and h > 0 and x1 >= 0 and y1 >= 0:
                box: Box | None = Box(x=x1, y=y1, w=w, h=h)
            else:
                box = None
                counts["degenerate_boxes"] += 1
                meta["raw_box"] = [x1, y1, x2, y2]

            lines.append(
                Line(
                    id=f"{page_id}:{line_seq:04d}",
                    page_id=page_id,
                    seq=line_seq,
                    text_raw=text,
                    text=text,
                    box=box,
                    match_method=METHOD,
                    meta=meta,
                )
            )

    return doc, pages, lines, counts


def import_all(
    out: Path,
    *,
    bids: list[str] | None = None,
    limit: int = 10,
    cache: Path | None = None,
    offline: bool = False,
) -> dict[str, int]:
    """Import selected (or discovered) `gitlab.nijl.ac.jp/Kokusho` books into `out`."""
    out = Path(out)
    cache = Path(cache) if cache is not None else default_cache()
    raw = source_file()

    if bids:
        selected = [str(b).strip() for b in bids if str(b).strip()]
    elif offline:
        selected = sorted(
            m["bid"]
            for p in cache.iterdir()
            if p.is_dir() and (m := _BID_REPO.match(p.name))
        ) if cache.is_dir() else []
        if limit > 0:
            selected = selected[:limit]
    else:
        selected = discover_bids(limit, raw=raw, cache=cache)

    documents: list[Document] = []
    pages: list[Page] = []
    lines: list[Line] = []
    counts: Counter[str] = Counter(degenerate_boxes=0, missing_corresp=0, catalog_cards_skipped=0)

    for bid in selected:
        repo_dir = ensure_repo(bid, cache, offline=offline, raw=raw)
        manifest = _fetch_manifest_meta(bid, cache, offline=offline, raw=raw)
        doc, book_pages, book_lines, book_counts = import_book(bid, repo_dir, raw, manifest=manifest)
        documents.append(doc)
        pages.extend(book_pages)
        lines.extend(book_lines)
        counts.update(book_counts)

    tables.write(out / "documents.parquet", documents, Document)
    tables.write(out / "pages.parquet", pages, Page)
    tables.write(out / "lines.parquet", lines, Line)
    counts.update(tables.Dataset(out).merge([], out, command=_command(bids, limit)))
    return dict(sorted(counts.items()))


def _command(bids: list[str] | None, limit: int) -> str:
    parts = ["atlas import nijl-kokusho"]
    if bids:
        for bid in bids:
            parts.append(f"--bid {bid}")
    else:
        parts.append(f"--limit {limit}")
    return " ".join(parts)
