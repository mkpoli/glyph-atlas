"""Export a weekly full-atlas index (`tsv.gz` + `parquet`) across all published books.

    python3 scripts/export_atlas_index.py --source local --out out/datasets
    python3 scripts/export_atlas_index.py --source cloud --out out/datasets --publish-r2

Streams one page bundle at a time (O(1 page) memory) from either the local atlas-v3
mirror (`work/atlas-v3/out/`) or Cloudflare D1 + R2 directly (for zero-home-bandwidth
GitHub Actions runs). Overlays live D1 labels, grapheme heads, states, and redrawn boxes,
resolves corpus (`kind = 1`) pack records via coalesced R2 byte-range reads, and writes:

  - `atlas-index-<version>.tsv.gz`
  - `atlas-index-<version>.parquet` (Zstd, PyArrow streaming batches)
  - `manifest.json`, `README.md`, `LICENSE-DATA`
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import gzip
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
ATLAS3_DIR = Path(os.environ.get("ATLAS3_DIR", ROOT / "work" / "atlas-v3"))
D1_DATABASE_ID = os.environ.get("CLOUDFLARE_D1_DATABASE_ID", "0b475d45-dfe4-49a6-8c44-996289e82995")
R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
# Releases go to the store of new files; the index, replaced under its name, stays in R2 (docs/file-storage.md).
NEW_REMOTE = os.environ.get("ATLAS_NEW_REMOTE", "b2")
BOTH_REMOTE = os.environ.get("ATLAS_BOTH_REMOTE", "atlasfiles")
R2_BUCKET = os.environ.get("GLYPH_ATLAS_R2_BUCKET", "glyph-atlas")

from glyph_atlas.crop_ids import PAGE_SHIFT, SLOT_MASK, public_id
from publish_open_dataset import fetch_r2_index
PAGE_IMAGE_MAX = 3000
RECORD_MAX = 128 * 1024
RECORD_SPAN = 1024 * 1024
RECORD_GAP = 64 * 1024
PARQUET_BATCH_SIZE = 50_000
D1_PAGE_SIZE = 10_000
PAGE_PREFETCH_BATCH = 64
CLOUD_FETCH_WORKERS = 24
MAX_MISSING_RATIO = 0.05

VERSION_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:-[a-z0-9]{1,16})?$")
HOSTED_MEDIA_RE = re.compile(r"^/atlas/media/[a-f0-9]{64}\.webp$")
PAGE_NUM_RE = re.compile(r"^p?(\d+)$", re.IGNORECASE)

TSV_COLUMNS = (
    "id",
    "char",
    "head",
    "code_point",
    "book",
    "book_title",
    "script",
    "kind",
    "page_id",
    "page_number",
    "line_id",
    "x",
    "y",
    "w",
    "h",
    "state",
    "licence",
    "image",
    "page_image",
    "page_width",
    "page_height",
    "context_image",
    "bbox_status",
    "grapheme_status",
    "form_status",
    "style_status",
    "bbox_version",
    "grapheme_version",
    "form_version",
    "style_version",
)

PARQUET_SCHEMA = pa.schema(
    [
        ("id", pa.string()),
        ("char", pa.string()),
        ("head", pa.string()),
        ("code_point", pa.string()),
        ("book", pa.string()),
        ("book_title", pa.string()),
        ("script", pa.string()),
        ("kind", pa.string()),
        ("page_id", pa.string()),
        ("page_number", pa.int32()),
        ("line_id", pa.string()),
        ("x", pa.int32()),
        ("y", pa.int32()),
        ("w", pa.int32()),
        ("h", pa.int32()),
        ("state", pa.string()),
        ("licence", pa.string()),
        ("image", pa.string()),
        ("page_image", pa.string()),
        ("page_width", pa.int32()),
        ("page_height", pa.int32()),
        ("context_image", pa.string()),
        ("bbox_status", pa.string()),
        ("grapheme_status", pa.string()),
        ("form_status", pa.string()),
        ("style_status", pa.string()),
        ("bbox_version", pa.string()),
        ("grapheme_version", pa.string()),
        ("form_version", pa.string()),
        ("style_version", pa.string()),
    ]
)


def codepoints_str(text: str) -> str:
    return " ".join(f"U+{ord(ch):04X}" for ch in text) if text else ""


def extract_page_number(page_id: str) -> int | None:
    if not page_id:
        return None
    tail = page_id.rsplit(":", 1)[-1]
    m = PAGE_NUM_RE.match(tail)
    return int(m.group(1)) if m else None


def positive_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        n = int(val)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def page_image_url(page: dict[str, Any] | None) -> str:
    if not isinstance(page, dict):
        return ""
    service = page.get("service")
    if isinstance(service, str) and service:
        w = positive_int(page.get("width"))
        h = positive_int(page.get("height"))
        if not w or not h:
            return f"{service}/full/!{PAGE_IMAGE_MAX},{PAGE_IMAGE_MAX}/0/default.jpg"
        side = min(PAGE_IMAGE_MAX, max(w, h))
        return f"{service}/full/{f'{side},' if w >= h else f',{side}'}/0/default.jpg"
    photo = page.get("photo")
    return photo if isinstance(photo, str) and HOSTED_MEDIA_RE.match(photo) else ""


def context_image_url(val: Any) -> str:
    if not isinstance(val, str) or not val:
        return ""
    if HOSTED_MEDIA_RE.match(val) or val.startswith(("http://", "https://")):
        return val
    return ""


def tsv_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"[\t\r\n]+", " ", str(val))


def coalesce_ranges(pointers: list[tuple[str, int, int]]) -> list[tuple[str, int, int, list[tuple[str, int, int]]]]:
    """Coalesce nearby `(object, offset, size)` pack pointers into <=1 MiB byte ranges."""
    valid = sorted(
        (p for p in pointers if p[1] >= 0 and 0 < p[2] <= RECORD_MAX),
        key=lambda p: (p[0], p[1]),
    )
    ranges: list[list[Any]] = []
    for obj, offset, size in valid:
        if ranges:
            last = ranges[-1]
            if (
                last[0] == obj
                and offset - last[2] <= RECORD_GAP
                and (offset + size) - last[1] <= RECORD_SPAN
            ):
                last[2] = max(last[2], offset + size)
                last[3].append((obj, offset, size))
                continue
        ranges.append([obj, offset, offset + size, [(obj, offset, size)]])
    return [(r[0], r[1], r[2], r[3]) for r in ranges]


def select_retained_versions(versions: list[str], *, weekly_keep: int = 4, monthly_keep: int = 12) -> set[str]:
    """Keep the newest `weekly_keep` snapshots plus the first snapshot of each of the last `monthly_keep` months."""
    dated = sorted({v for v in versions if VERSION_RE.match(v)}, reverse=True)
    keep: set[str] = set(dated[:weekly_keep])
    by_month: dict[str, list[str]] = {}
    for v in dated:
        by_month.setdefault(v[:7], []).append(v)
    for month in sorted(by_month.keys(), reverse=True)[:monthly_keep]:
        keep.add(min(by_month[month]))
    return keep


def _sign_s3_headers(
    method: str,
    endpoint: str,
    bucket: str,
    key: str,
    access_key: str,
    secret_key: str,
    extra_headers: dict[str, str] | None = None,
    payload_hash: str = "UNSIGNED-PAYLOAD",
    region: str = "auto",
) -> tuple[str, dict[str, str]]:
    parsed = urllib.parse.urlparse(endpoint)
    host = parsed.netloc
    encoded_key = urllib.parse.quote(key.lstrip("/"), safe="/-_.~")
    canonical_uri = f"/{bucket}/{encoded_key}"
    url = f"{parsed.scheme}://{host}{canonical_uri}"

    now = dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    headers = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if extra_headers:
        for k, v in extra_headers.items():
            headers[k.lower()] = v

    signed_names = sorted(headers.keys())
    canonical_headers = "".join(f"{k}:{headers[k].strip()}\n" for k in signed_names)
    signed_headers = ";".join(signed_names)
    canonical_request = f"{method}\n{canonical_uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"

    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = (
        f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )

    def _hmac(k: bytes, msg: str) -> bytes:
        return hmac.new(k, msg.encode("utf-8"), hashlib.sha256).digest()

    signing_key = _hmac(_hmac(_hmac(_hmac(f"AWS4{secret_key}".encode("utf-8"), date_stamp), region), "s3"), "aws4_request")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out_headers = {k: v for k, v in headers.items() if k != "host"}
    out_headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={signature}"
    )
    return url, out_headers


B2_ENDPOINT, B2_REGION = "https://s3.us-west-004.backblazeb2.com", "us-west-004"


class R2Client:
    """Minimal SigV4 S3 client over persistent HTTP/2 httpx for fast bundle & range reads: R2, then B2
    for what R2 lacks when rclone's B2 keys are in the environment."""

    def __init__(self, account_id: str, bucket: str, access_key: str, secret_key: str):
        self.stores = [(f"https://{account_id}.r2.cloudflarestorage.com", access_key, secret_key, "auto")]
        b2_key, b2_secret = (os.environ.get(f"RCLONE_CONFIG_B2_{name}") for name in ("ACCESS_KEY_ID", "SECRET_ACCESS_KEY"))
        if b2_key and b2_secret:
            self.stores.append((B2_ENDPOINT, b2_key, b2_secret, B2_REGION))
        self.bucket = bucket
        self.http = httpx.Client(
            timeout=60.0,
            limits=httpx.Limits(max_connections=CLOUD_FETCH_WORKERS + 8, max_keepalive_connections=CLOUD_FETCH_WORKERS + 8),
        )

    def close(self) -> None:
        self.http.close()

    def get_bytes(self, key: str, *, start: int | None = None, end: int | None = None) -> bytes | None:
        for store in self.stores:
            if (found := self._get_from(store, key, start, end)) is not None:
                return found
        return None

    def _get_from(self, store: tuple[str, str, str, str], key: str, start: int | None, end: int | None) -> bytes | None:
        endpoint, access_key, secret_key, region = store
        extra = {"range": f"bytes={start}-{end}"} if start is not None and end is not None else None
        for attempt in range(5):
            url, headers = _sign_s3_headers("GET", endpoint, self.bucket, key, access_key, secret_key, extra, region=region)
            try:
                resp = self.http.get(url, headers=headers)
                if resp.status_code in (200, 206):
                    return resp.content
                if resp.status_code == 404:
                    return None
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(min(2.0 ** attempt, 15.0))
                    continue
                resp.raise_for_status()
            except httpx.HTTPError:
                if attempt < 4:
                    time.sleep(min(2.0 ** attempt, 15.0))
                    continue
                raise
        return None


class D1Client:
    """Cloudflare D1 REST API client with retry/backoff."""

    def __init__(self, account_id: str, api_token: str, database_id: str = D1_DATABASE_ID):
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database/{database_id}/query"
        self.headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
        self.http = httpx.Client(
            timeout=60.0,
            limits=httpx.Limits(max_connections=CLOUD_FETCH_WORKERS + 8, max_keepalive_connections=CLOUD_FETCH_WORKERS + 8),
        )

    def close(self) -> None:
        self.http.close()

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"sql": sql}
        if params:
            payload["params"] = params
        for attempt in range(5):
            try:
                resp = self.http.post(self.url, headers=self.headers, json=payload)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                    retry_after = resp.headers.get("retry-after")
                    wait = float(retry_after) if retry_after and retry_after.isdigit() else min(2.0 ** attempt, 20.0)
                    time.sleep(wait)
                    continue
                resp.raise_for_status()
                body = resp.json()
                if not body.get("success"):
                    raise RuntimeError(f"D1 query failed: {body.get('errors')}")
                result = body.get("result") or []
                return result[0].get("results", []) if result else []
            except (httpx.HTTPError, RuntimeError):
                if attempt < 4:
                    time.sleep(min(2.0 ** attempt, 20.0))
                    continue
                raise
        return []


class LocalSource:
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.db = sqlite3.connect(out_dir / "atlas.sqlite")
        self.db.row_factory = sqlite3.Row
        rec_path = out_dir / "records.sqlite"
        self.records_db = sqlite3.connect(rec_path) if rec_path.exists() else None

    def close(self) -> None:
        self.db.close()
        if self.records_db:
            self.records_db.close()

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        cur = self.db.execute(sql, params or [])
        return [dict(row) for row in cur.fetchall()]

    def fetch_bundle(self, page_id: int, rev: int) -> dict[str, Any] | None:
        path = self.out_dir / "pages" / f"{page_id}-{rev}.json.gz"
        if not path.exists():
            return None
        raw = path.read_bytes()
        return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)

    def fetch_pack_records(self, pointers: list[tuple[str, int, int]]) -> dict[tuple[str, int, int], dict[str, Any]]:
        found: dict[tuple[str, int, int], dict[str, Any]] = {}
        if not self.records_db or not pointers:
            return found
        for obj, offset, size in pointers:
            row = self.records_db.execute(
                "SELECT text FROM records WHERE object=? AND offset=? AND size=?",
                (obj, offset, size),
            ).fetchone()
            if row:
                try:
                    found[(obj, offset, size)] = json.loads(row[0])
                except json.JSONDecodeError:
                    pass
        return found


class CloudSource:
    def __init__(self, d1: D1Client, r2: R2Client):
        self.d1 = d1
        self.r2 = r2

    def close(self) -> None:
        self.d1.close()
        self.r2.close()

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        return self.d1.query(sql, params)

    def fetch_bundle(self, page_id: int, rev: int) -> dict[str, Any] | None:
        raw = self.r2.get_bytes(f"v3/pages/{page_id}-{rev}.json.gz")
        if raw is None:
            return None
        # R2 serves `v3/pages/*.json.gz` with Content-Encoding: gzip, which httpx auto-decompresses.
        return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)

    def fetch_pack_records(self, pointers: list[tuple[str, int, int]]) -> dict[tuple[str, int, int], dict[str, Any]]:
        found: dict[tuple[str, int, int], dict[str, Any]] = {}
        for obj, start, end_excl, members in coalesce_ranges(pointers):
            raw = self.r2.get_bytes(obj, start=start, end=end_excl - 1)
            if not raw:
                continue
            for ptr in members:
                _, offset, size = ptr
                rel = offset - start
                try:
                    found[ptr] = json.loads(raw[rel : rel + size].decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
        return found


def keyset_query(source: LocalSource | CloudSource, sql_template: str, id_col: str, page_size: int = 25_000) -> Iterator[dict[str, Any]]:
    last_id = -1
    while True:
        rows = source.query(sql_template, [last_id, page_size])
        if not rows:
            break
        for row in rows:
            yield row
        last_id = int(rows[-1][id_col])
        if len(rows) < page_size:
            break


def export_atlas_index(
    source: LocalSource | CloudSource,
    out_root: Path,
    version: str,
    *,
    max_crops: int | None = None,
    allow_missing: bool = False,
) -> Path:
    if not VERSION_RE.match(version):
        raise ValueError(f"Invalid version tag: {version}")

    release_dir = out_root / "atlas" / version
    release_dir.mkdir(parents=True, exist_ok=True)
    tsv_path = release_dir / f"atlas-index-{version}.tsv.gz"
    parquet_path = release_dir / f"atlas-index-{version}.parquet"

    # Load small lookup tables once to avoid per-crop joins in D1.
    books = {int(r["id"]): (str(r["key"]), str(r["title"] or "")) for r in source.query("SELECT id,key,title FROM books")}
    codes = {
        (str(r["field"]), int(r["code"])): str(r["key"])
        for r in source.query("SELECT field,code,key FROM codes WHERE field IN ('state','category')")
    }
    graphemes: dict[int, tuple[str, int | None]] = {}
    for r in keyset_query(source, "SELECT id,text,head FROM graphemes WHERE id>? ORDER BY id LIMIT ?", "id"):
        graphemes[int(r["id"])] = (str(r["text"]), int(r["head"]) if r["head"] is not None else None)
    pages: dict[int, tuple[str, int, int]] = {}
    for r in keyset_query(source, "SELECT id,key,book,rev FROM pages WHERE id>? ORDER BY id LIMIT ?", "id"):
        pages[int(r["id"])] = (str(r["key"]), int(r["book"]), int(r["rev"]))
    redrawn: dict[int, tuple[int, int, int, int]] = {}
    for r in keyset_query(source, "SELECT crop,x,y,w,h FROM reviews WHERE crop>? AND x IS NOT NULL ORDER BY crop LIMIT ?", "crop"):
        redrawn[int(r["crop"])] = (int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"]))

    # Optional field provenance & human locks (migration 0054); defaults to machine_predicted/legacy when absent.
    has_provenance = False
    run_versions: dict[int, str] = {}
    locked_fields: dict[int, set[int]] = {}
    try:
        cols = {str(r["name"]) for r in source.query("PRAGMA table_info(crops)")}
        if {"bbox_run", "grapheme_run", "form_run", "style_run"} <= cols:
            has_provenance = True
            for r in source.query(
                "SELECT pr.id, mv.version FROM pipeline_runs pr JOIN model_versions mv ON mv.id=pr.model_version"
            ):
                run_versions[int(r["id"])] = str(r["version"])
            last_crop, last_field = -1, -1
            while True:
                lock_rows = source.query(
                    "SELECT crop,field FROM crop_field_locks "
                    "WHERE crop>? OR (crop=? AND field>?) ORDER BY crop,field LIMIT ?",
                    [last_crop, last_crop, last_field, D1_PAGE_SIZE],
                )
                if not lock_rows:
                    break
                for r in lock_rows:
                    locked_fields.setdefault(int(r["crop"]), set()).add(int(r["field"]))
                last_crop = int(lock_rows[-1]["crop"])
                last_field = int(lock_rows[-1]["field"])
                if len(lock_rows) < D1_PAGE_SIZE:
                    break
    except (sqlite3.OperationalError, RuntimeError):
        has_provenance = False
        run_versions.clear()
        locked_fields.clear()

    started_at = time.monotonic()
    total_crops = 0
    checked_crops = 0
    distinct_chars: set[str] = set()
    distinct_books: set[str] = set()
    total_bundles = 0
    missing_bundles = 0
    missing_samples: list[str] = []
    content_hasher = hashlib.sha256()

    batch_cols: dict[str, list[Any]] = {name: [] for name in TSV_COLUMNS}
    pq_writer = pq.ParquetWriter(parquet_path, PARQUET_SCHEMA, compression="zstd")

    def flush_parquet_batch() -> None:
        if not batch_cols["id"]:
            return
        table = pa.table(batch_cols, schema=PARQUET_SCHEMA)
        pq_writer.write_table(table)
        for col in batch_cols.values():
            col.clear()

    def prefetch_page(item: tuple[int, list[dict[str, Any]]]) -> tuple[int, str | None, list[dict[str, Any]], dict[str, Any] | None, dict[tuple[str, int, int], dict[str, Any]]]:
        page_id, page_rows = item
        page_meta = pages.get(page_id)
        if not page_meta:
            return (page_id, None, page_rows, None, {})
        page_key, _, rev = page_meta
        bundle = source.fetch_bundle(page_id, rev)
        if bundle is None:
            # Re-check pages row once in case a publication bumped `rev` mid-run.
            refreshed = source.query("SELECT rev FROM pages WHERE id=?", [page_id])
            if refreshed and int(refreshed[0]["rev"]) != rev:
                rev = int(refreshed[0]["rev"])
                bundle = source.fetch_bundle(page_id, rev)
        pack_records: dict[tuple[str, int, int], dict[str, Any]] = {}
        if bundle is not None and page_key.startswith("corpus:"):
            by_slot = {int(c["slot"]): c for c in (bundle.get("crops") or []) if "slot" in c}
            if by_slot:
                ptrs: list[tuple[str, int, int]] = []
                for row in page_rows:
                    entry = by_slot.get(int(row["id"]) & SLOT_MASK)
                    rp = entry.get("record_place") if entry else None
                    if isinstance(rp, list) and len(rp) >= 3:
                        ptrs.append((str(rp[0]), int(rp[1]), int(rp[2])))
                if ptrs:
                    pack_records = source.fetch_pack_records(ptrs)
        return (page_id, page_key, page_rows, bundle, pack_records)

    with gzip.open(tsv_path, "wt", encoding="utf-8", newline="\n") as tsv_out:
        tsv_out.write("\t".join(TSV_COLUMNS) + "\n")

        def write_page(
            page_id: int,
            page_key: str | None,
            page_rows: list[dict[str, Any]],
            bundle: dict[str, Any] | None,
            pack_records: dict[tuple[str, int, int], dict[str, Any]],
        ) -> None:
            nonlocal total_crops, checked_crops, total_bundles, missing_bundles
            if page_key is None:
                missing_bundles += 1
                if len(missing_samples) < 10:
                    missing_samples.append(f"page:{page_id}")
                return
            total_bundles += 1
            if bundle is None:
                missing_bundles += 1
                if len(missing_samples) < 10:
                    missing_samples.append(page_key)
                by_slot: dict[int, dict[str, Any]] = {}
                page_obj: dict[str, Any] | None = None
            else:
                by_slot = {int(c["slot"]): c for c in (bundle.get("crops") or []) if "slot" in c}
                page_obj = bundle.get("page") if isinstance(bundle.get("page"), dict) else None

            is_corpus = page_key.startswith("corpus:")

            bundle_page_num = positive_int(page_obj.get("page_number")) if page_obj else None
            bundle_page_img = "" if is_corpus else page_image_url(page_obj)
            bundle_page_w = None if is_corpus or not page_obj else positive_int(page_obj.get("width"))
            bundle_page_h = None if is_corpus or not page_obj else positive_int(page_obj.get("height"))
            bundle_licence = str(page_obj.get("licence") or "") if page_obj else ""

            for row in page_rows:
                cid = int(row["id"])
                slot = cid & SLOT_MASK
                book_id = int(row["book"])
                book_key, book_title = books.get(book_id, (f"book:{book_id}", ""))
                entry = by_slot.get(slot)
                rec: dict[str, Any] | None = None
                if is_corpus and entry:
                    rp = entry.get("record_place")
                    if isinstance(rp, list) and len(rp) >= 3:
                        rec = pack_records.get((str(rp[0]), int(rp[1]), int(rp[2])))

                g_id = row.get("char")
                g_text, g_head_id = graphemes.get(int(g_id), ("", None)) if g_id is not None else ("", None)
                head_text = graphemes.get(g_head_id, ("", None))[0] if g_head_id is not None else ""

                if g_text:
                    char_val = g_text
                elif rec:
                    char_val = str(rec.get("written_character") or rec.get("char") or rec.get("label") or "")
                elif entry:
                    char_val = str(entry.get("label") or "")
                else:
                    char_val = ""
                head_val = head_text or char_val

                state_code = int(row["state"])
                state_raw = codes.get(("state", state_code), "pending")
                state_val = "pending" if state_raw in ("seen", "hard") else state_raw
                cat_id = row.get("category")
                script_val = codes.get(("category", int(cat_id)), "") if cat_id is not None else ""
                kind_val = "corpus" if int(row["kind"]) == 1 else "collected"

                if cid in redrawn:
                    bx, by, bw, bh = redrawn[cid]
                else:
                    raw_box = (rec.get("box") or rec.get("crop_box")) if rec else (entry.get("box") if entry else None)
                    if isinstance(raw_box, dict) and all(raw_box.get(k) is not None for k in ("x", "y", "w", "h")):
                        bx, by, bw, bh = int(raw_box["x"]), int(raw_box["y"]), int(raw_box["w"]), int(raw_box["h"])
                    else:
                        bx = by = bw = bh = None

                if is_corpus:
                    src = rec.get("source") if isinstance(rec, dict) and isinstance(rec.get("source"), dict) else {}
                    p_id = str(src.get("page_id") or "")
                    p_num = extract_page_number(p_id)
                    l_id = str(src.get("line_id") or (rec.get("line_id") if rec else "") or "")
                    img_val = str(rec.get("image") or "") if rec else ""
                    svc = str(src.get("image_service") or "")
                    p_img = f"{svc}/full/!{PAGE_IMAGE_MAX},{PAGE_IMAGE_MAX}/0/default.jpg" if svc else ""
                    p_w = p_h = None
                    ctx_img = context_image_url(rec.get("context_image") if rec else None)
                    lic = str(rec.get("licence") or "") if rec else ""
                else:
                    p_id = page_key
                    p_num = bundle_page_num if bundle_page_num is not None else extract_page_number(page_key)
                    l_id = str(entry.get("line_id") or "") if entry else ""
                    img_val = str(entry.get("image") or "") if entry else ""
                    p_img = bundle_page_img
                    p_w, p_h = bundle_page_w, bundle_page_h
                    ctx_img = context_image_url(entry.get("context_image") if entry else None)
                    lic = bundle_licence or (str(entry.get("licence") or "") if entry else "")

                pub_id = public_id(cid)
                cp_val = codepoints_str(char_val)
                crop_locks = locked_fields.get(cid, set())
                bbox_status = "human_verified" if 0 in crop_locks else "machine_predicted"
                grapheme_status = "human_verified" if 1 in crop_locks else "machine_predicted"
                form_status = "human_verified" if 2 in crop_locks else "machine_predicted"
                style_status = "human_verified" if 3 in crop_locks else "machine_predicted"
                bbox_version = run_versions.get(row.get("bbox_run"), "legacy") if row.get("bbox_run") is not None else "legacy"
                grapheme_version = run_versions.get(row.get("grapheme_run"), "legacy") if row.get("grapheme_run") is not None else "legacy"
                form_version = run_versions.get(row.get("form_run"), "legacy") if row.get("form_run") is not None else "legacy"
                style_version = run_versions.get(row.get("style_run"), "legacy") if row.get("style_run") is not None else "legacy"
                record_vals = (
                    pub_id, char_val, head_val, cp_val, book_key, book_title, script_val, kind_val,
                    p_id, p_num, l_id, bx, by, bw, bh, state_val, lic, img_val, p_img, p_w, p_h, ctx_img,
                    bbox_status, grapheme_status, form_status, style_status,
                    bbox_version, grapheme_version, form_version, style_version,
                )

                line = "\t".join(tsv_cell(v) for v in record_vals) + "\n"
                tsv_out.write(line)
                content_hasher.update(line.encode("utf-8"))

                for col_name, val in zip(TSV_COLUMNS, record_vals):
                    batch_cols[col_name].append(val)
                if len(batch_cols["id"]) >= PARQUET_BATCH_SIZE:
                    flush_parquet_batch()

                total_crops += 1
                if state_val in ("checked", "confirmed"):
                    checked_crops += 1
                if char_val:
                    distinct_chars.add(char_val)
                distinct_books.add(book_key)
            if total_bundles % 500 == 0:
                print(
                    f"Processed {total_bundles:,} bundles, {total_crops:,} crops ({time.monotonic() - started_at:.1f}s)...",
                    flush=True,
                )

        use_pool = isinstance(source, CloudSource)
        pool = ThreadPoolExecutor(max_workers=CLOUD_FETCH_WORKERS) if use_pool else None

        def flush_pages(pending: list[tuple[int, list[dict[str, Any]]]]) -> None:
            if not pending:
                return
            results = list(pool.map(prefetch_page, pending)) if pool else [prefetch_page(item) for item in pending]
            for page_id, page_key, page_rows, bundle, pack_records in results:
                write_page(page_id, page_key, page_rows, bundle, pack_records)
            pending.clear()

        try:
            current_page_id: int | None = None
            current_rows: list[dict[str, Any]] = []
            pending_pages: list[tuple[int, list[dict[str, Any]]]] = []
            seen_crops = 0
            crop_select = (
                "SELECT id,kind,book,char,category,state,bbox_run,grapheme_run,form_run,style_run "
                "FROM crops WHERE id>? AND kind<2 ORDER BY id LIMIT ?"
                if has_provenance
                else "SELECT id,kind,book,char,category,state FROM crops WHERE id>? AND kind<2 ORDER BY id LIMIT ?"
            )
            for row in keyset_query(
                source,
                crop_select,
                "id",
                page_size=D1_PAGE_SIZE,
            ):
                pid = int(row["id"]) >> PAGE_SHIFT
                if current_page_id is not None and pid != current_page_id:
                    pending_pages.append((current_page_id, current_rows))
                    current_rows = []
                    if len(pending_pages) >= PAGE_PREFETCH_BATCH:
                        flush_pages(pending_pages)
                current_page_id = pid
                current_rows.append(row)
                seen_crops += 1
                if max_crops is not None and seen_crops >= max_crops:
                    break
            if current_page_id is not None and current_rows:
                pending_pages.append((current_page_id, current_rows))
            flush_pages(pending_pages)
        finally:
            if pool:
                pool.shutdown(wait=True)

        flush_parquet_batch()
    pq_writer.close()

    if missing_bundles:
        print(
            f"Missing bundles: {missing_bundles}/{total_bundles} ({missing_bundles / max(1, total_bundles):.2%}); sample={missing_samples}",
            flush=True,
        )
    if not allow_missing and total_bundles > 0 and (missing_bundles / total_bundles) > MAX_MISSING_RATIO:
        raise RuntimeError(
            f"Too many missing bundles: {missing_bundles}/{total_bundles} ({missing_bundles / total_bundles:.2%})"
        )

    def file_entry(path: Path, kind: str) -> dict[str, Any]:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return {"name": path.name, "kind": kind, "bytes": path.stat().st_size, "sha256": h.hexdigest()}

    license_src = ROOT / "LICENSE-DATA"
    if license_src.exists():
        shutil.copy2(license_src, release_dir / "LICENSE-DATA")

    readme_path = release_dir / "README.md"
    readme_path.write_text(
        f"# Glyph Atlas Full Index ({version})\n\n"
        f"- Crops: {total_crops:,}\n"
        f"- Distinct characters: {len(distinct_chars):,}\n"
        f"- Books: {len(distinct_books):,}\n\n"
        f"Files:\n"
        f"- `{tsv_path.name}`: UTF-8 gzipped TSV index across all published books.\n"
        f"- `{parquet_path.name}`: Zstd-compressed Apache Parquet (supports HTTP Range queries via DuckDB).\n",
        encoding="utf-8",
    )

    files = [
        file_entry(tsv_path, "tsv"),
        file_entry(parquet_path, "parquet"),
        file_entry(readme_path, "meta"),
    ]
    if (release_dir / "LICENSE-DATA").exists():
        files.append(file_entry(release_dir / "LICENSE-DATA", "meta"))

    manifest = {
        "schema_version": 2,
        "script": "atlas",
        "title": "Full Atlas Index",
        "version": version,
        "created_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "content_sha256": content_hasher.hexdigest(),
        "counts": {
            "crops": total_crops,
            "checked": checked_crops,
            "distinct_chars": len(distinct_chars),
            "books": len(distinct_books),
            "bundles": total_bundles,
            "missing_bundles": missing_bundles,
        },
        "files": files,
    }
    (release_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return release_dir


def _rclone(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["rclone", *args], check=check, text=True, capture_output=True)


def publish_atlas_to_r2(release_dir: Path, *, skip_unchanged: bool = True, dry_run: bool = False) -> bool:
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    index_remote = f"{R2_REMOTE}:{R2_BUCKET}/datasets/index.json"

    index: dict[str, Any] = fetch_r2_index(R2_REMOTE, R2_BUCKET) or {
        "schema_version": 1,
        "updated_at": None,
        "datasets": {},
    }
    existing = index.setdefault("datasets", {}).get("atlas") or {}
    if skip_unchanged and existing.get("content_sha256") == manifest["content_sha256"]:
        print(f"Skipping unchanged atlas index ({manifest['content_sha256'][:12]}).")
        return False

    # A version sent again replaces the copy in R2 as well, which the site reads first.
    again = version in (existing.get("versions") or [])
    upload_files = [release_dir / f["name"] for f in manifest["files"]] + [release_dir / "manifest.json"]
    for remote in dict.fromkeys([NEW_REMOTE, R2_REMOTE] if again else [NEW_REMOTE]):
        remote_prefix = f"{remote}:{R2_BUCKET}/datasets/atlas/{version}"
        for path in upload_files:
            print(f"Upload {path.name} -> {remote_prefix}/{path.name}")
            if not dry_run:
                _rclone("copyto", str(path), f"{remote_prefix}/{path.name}")

    all_versions = sorted(set(existing.get("versions") or []) | {version}, reverse=True)
    retained = select_retained_versions(all_versions)
    pruned = [v for v in all_versions if v not in retained]
    for old in pruned:
        print(f"Prune old snapshot datasets/atlas/{old}/")
        if not dry_run:
            _rclone("purge", f"{BOTH_REMOTE}:{R2_BUCKET}/datasets/atlas/{old}", check=False)

    kept_versions = [v for v in all_versions if v in retained]
    index["updated_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index["datasets"]["atlas"] = {
        "script": "atlas",
        "title": manifest["title"],
        "latest": version,
        "versions": kept_versions,
        "content_sha256": manifest["content_sha256"],
        "counts": manifest["counts"],
        "files": manifest["files"],
    }

    index_tmp = release_dir / "index.json.tmp"
    index_tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Update {index_remote} (latest={version}, kept={len(kept_versions)}, pruned={len(pruned)})")
    if not dry_run:
        _rclone("copyto", str(index_tmp), index_remote)
    index_tmp.unlink(missing_ok=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Export full Glyph Atlas index (tsv.gz + parquet).")
    parser.add_argument("--source", choices=["local", "cloud"], default="local")
    parser.add_argument("--version", default=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "datasets")
    parser.add_argument("--max-crops", type=int, default=None)
    parser.add_argument("--allow-missing", action="store_true")
    parser.add_argument("--publish-r2", action="store_true")
    parser.add_argument("--skip-unchanged", action="store_true", default=True)
    parser.add_argument("--force", action="store_true", help="Publish even when content_sha256 matches latest")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.source == "local":
        source: LocalSource | CloudSource = LocalSource(ATLAS3_DIR / "out")
    else:
        account_id = os.environ["CLOUDFLARE_ACCOUNT_ID"]
        api_token = os.environ["CLOUDFLARE_API_TOKEN"]
        r2_key = os.environ["RCLONE_CONFIG_R2_ACCESS_KEY_ID"]
        r2_secret = os.environ["RCLONE_CONFIG_R2_SECRET_ACCESS_KEY"]
        source = CloudSource(
            D1Client(account_id, api_token),
            R2Client(account_id, R2_BUCKET, r2_key, r2_secret),
        )

    try:
        release_dir = export_atlas_index(
            source, args.out, args.version, max_crops=args.max_crops, allow_missing=args.allow_missing
        )
        print(f"Exported full atlas index to {release_dir}")
        if args.publish_r2:
            publish_atlas_to_r2(release_dir, skip_unchanged=not args.force and args.skip_unchanged, dry_run=args.dry_run)
    finally:
        source.close()


if __name__ == "__main__":
    main()
