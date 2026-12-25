"""Export a script's labeled glyph crops as an open training dataset.

    python3 scripts/export_open_dataset.py --script tangut --out out/datasets
    python3 scripts/export_open_dataset.py --script tangut --out out/datasets --offline

Reads the local atlas-v3 mirror (`work/atlas-v3/out/atlas.sqlite` and page bundles
`work/atlas-v3/out/pages/<page>-<rev>.json.gz`), optionally overlays live D1 review
states and corrections from `glyph-atlas-v3`, and resolves each crop's WebP bytes from
local pack files. A cloud export reads crops cut again since their pack from R2; the last resort is
`glyphatlas.org/atlas/media/`, which turns away scripted clients outside Japan.

Outputs a versioned release directory `<out>/<script>/<version>/`:
  - `data/train-00000-of-0000N.parquet` (Hugging Face Datasets compatible, embedded WebP bytes)
  - `<script>-<version>.tar.gz` (plain `images/` + `metadata.jsonl` + `metadata.tsv` + docs)
  - `manifest.json` (counts, books, checksums, sizes)
  - `README.md` (Hugging Face dataset card and download guide)
  - `ATTRIBUTION.md` (per-holder attribution and rights statements)
  - `LICENSE-DATA` (CC BY-SA 4.0 text)
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
CF_DIR = ROOT / "apps" / "cloudflare"
ATLAS3_DIR = Path(os.environ.get("ATLAS3_DIR", ROOT / "work" / "atlas-v3"))
SITE_ORIGIN = os.environ.get("GLYPH_ATLAS_ORIGIN", "https://glyphatlas.org").rstrip("/")
D1_DATABASE_ID = os.environ.get("CLOUDFLARE_D1_DATABASE_ID", "0b475d45-dfe4-49a6-8c44-996289e82995")
# Reads both of the site's stores (docs/file-storage.md).
R2_REMOTE = os.environ.get("ATLAS_BOTH_REMOTE", "atlasfiles")
R2_BUCKET = os.environ.get("GLYPH_ATLAS_R2_BUCKET", "glyph-atlas")

from glyph_atlas.crop_ids import PAGE_SHIFT, SLOT_MASK, public_id
SCRIPT_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
D1_ATTEMPTS = 5
MEDIA_URL_RE = re.compile(r"/atlas/media/([0-9a-f]{64})\.webp$")
VERSION_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:-[a-z0-9]{1,16})?$")

# Licences eligible for open-data redistribution (see docs/licensing.md).
# Flat reproductions of pre-modern works are recorded as "PD" with holder_terms kept separately;
# post-1900 restricted works and 3D photographs with unstated/restricted terms are excluded.
EXCLUDED_LICENCES = {"restricted", "unknown", "all-rights-reserved"}

SCRIPT_METADATA: dict[str, dict[str, Any]] = {
    "tangut": {
        "title": "Tangut",
        "language": ["txg"],
        "hf_repo": "mkpoli/glyph-atlas-tangut",
        "kaggle_dataset": "mkpoli/glyph-atlas-tangut",
        "description": "Historical Tangut (Western Xia) character crop image-label pairs from Glyph Atlas.",
    },
    "kanji": {
        "title": "Sinographs",
        "language": ["ja", "zh", "lzh", "ko", "vi"],
        "hf_repo": "mkpoli/glyph-atlas-kanji",
        "kaggle_dataset": "mkpoli/glyph-atlas-kanji",
        "description": "Historical Sinograph crop image-label pairs from Glyph Atlas.",
    },
    "kana": {
        "title": "Kana",
        "language": ["ja"],
        "hf_repo": "mkpoli/glyph-atlas-kana",
        "kaggle_dataset": "mkpoli/glyph-atlas-kana",
        "description": "Historical Japanese kana and hentaigana crop image-label pairs from Glyph Atlas.",
    },
    "hangul": {
        "title": "Hangul",
        "language": ["ko"],
        "hf_repo": "mkpoli/glyph-atlas-hangul",
        "kaggle_dataset": "mkpoli/glyph-atlas-hangul",
        "description": "Historical Hangul character crop image-label pairs from Glyph Atlas.",
    },
    "seal": {
        "title": "Small Seal",
        "language": ["lzh"],
        "hf_repo": "mkpoli/glyph-atlas-seal",
        "kaggle_dataset": "mkpoli/glyph-atlas-seal",
        "description": "Historical Small Seal character crop image-label pairs from Glyph Atlas.",
    },
}


def codepoints_str(text: str) -> str:
    """Format Unicode code points of a string, e.g. 'U+1781C'."""
    return " ".join(f"U+{ord(ch):04X}" for ch in text)


def size_category(n: int) -> str:
    """Hugging Face Hub size_categories tag for row count n."""
    if n < 1_000:
        return "n<1K"
    if n < 10_000:
        return "1K<n<10K"
    if n < 100_000:
        return "10K<n<100K"
    if n < 1_000_000:
        return "100K<n<1M"
    return "1M<n<10M"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def index_local_packs(work_dir: Path) -> dict[str, Path]:
    """Map pack object names (e.g. 'packs/<sha>.bin' and '<sha>.bin') to local paths."""
    found: dict[str, Path] = {}
    if not work_dir.exists():
        return found
    for pattern in ("*/packs/*.bin", "*/*/*.bin", "*/*.bin"):
        for p in work_dir.glob(pattern):
            if not p.is_file():
                continue
            name = p.name
            if name not in found:
                found[name] = p
                found[f"packs/{name}"] = p
    return found


def fetch_live_d1_overlay(category_code: int, *, database: str = "glyph-atlas-v3") -> dict[int, dict[str, Any]]:
    """Query live D1 for crops in category_code that have been reviewed, recut, or modified."""
    sql_with_prov = (
        "SELECT c.id, g.text AS char, c.state, c.flags, c.quiz, c.cut, c.revision, "
        "vb.version AS bbox_version, vg.version AS grapheme_version, "
        "vf.version AS form_version, vs.version AS style_version, "
        "(SELECT json_group_array(field) FROM crop_field_locks WHERE crop = c.id) AS locked_fields "
        "FROM crops c LEFT JOIN graphemes g ON g.id = c.char "
        "LEFT JOIN pipeline_runs rb ON rb.id = c.bbox_run LEFT JOIN model_versions vb ON vb.id = rb.model_version "
        "LEFT JOIN pipeline_runs rg ON rg.id = c.grapheme_run LEFT JOIN model_versions vg ON vg.id = rg.model_version "
        "LEFT JOIN pipeline_runs rf ON rf.id = c.form_run LEFT JOIN model_versions vf ON vf.id = rf.model_version "
        "LEFT JOIN pipeline_runs rs ON rs.id = c.style_run LEFT JOIN model_versions vs ON vs.id = rs.model_version "
        f"WHERE c.category = {int(category_code)} "
        "AND (c.revision > 0 OR c.state != 0 OR c.flags != 0 OR c.cut > 0 "
        "OR EXISTS (SELECT 1 FROM crop_field_locks l WHERE l.crop = c.id))"
    )
    sql_legacy = (
        "SELECT c.id, g.text AS char, c.state, c.flags, c.quiz, c.cut, c.revision "
        "FROM crops c LEFT JOIN graphemes g ON g.id = c.char "
        f"WHERE c.category = {int(category_code)} "
        "AND (c.revision > 0 OR c.state != 0 OR c.flags != 0 OR c.cut > 0)"
    )
    proc = subprocess.run(
        ["bunx", "wrangler", "d1", "execute", database, "--remote", "--json", "--command", sql_with_prov],
        cwd=CF_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 and "no such" in (proc.stderr + proc.stdout).lower():
        proc = subprocess.run(
            ["bunx", "wrangler", "d1", "execute", database, "--remote", "--json", "--command", sql_legacy],
            cwd=CF_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"wrangler d1 execute failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    payload = json.loads(proc.stdout)
    results = payload[0].get("results", []) if isinstance(payload, list) and payload else []
    return {int(row["id"]): row for row in results}


def query_d1_api(
    sql: str,
    params: list[Any] | None = None,
    *,
    account_id: str,
    api_token: str,
    database_id: str = D1_DATABASE_ID,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    """Execute one parameterized SQL statement against Cloudflare D1 HTTP API."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database/{database_id}/query"
    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    body: dict[str, Any] = {"sql": sql}
    if params:
        body["params"] = params
    own = client is None
    http = client or httpx.Client(timeout=60.0)
    try:
        for attempt in range(D1_ATTEMPTS):
            last = attempt == D1_ATTEMPTS - 1
            try:
                resp = http.post(url, headers=headers, json=body)
            except httpx.TransportError:
                if last:
                    raise
            else:
                if last or (resp.status_code != 429 and resp.status_code < 500):
                    break
            time.sleep(2.0**attempt)
        resp.raise_for_status()
        payload = resp.json()
    finally:
        if own:
            http.close()
    if not payload.get("success"):
        raise RuntimeError(f"D1 API query failed: {payload.get('errors')}")
    result = payload.get("result") or []
    return list(result[0].get("results") or []) if result else []


def rclone_fetch_files(remote: str, bucket: str, prefix: str, rel_files: list[str], dest: Path) -> None:
    """Download a specific list of keys under `prefix` from R2 into `dest` via `rclone copy --files-from`."""
    if not rel_files:
        return
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
        tf.write("\n".join(sorted(set(rel_files))) + "\n")
        list_path = Path(tf.name)
    try:
        src = f"{remote}:{bucket}/{prefix.strip('/')}" if prefix.strip("/") else f"{remote}:{bucket}"
        subprocess.run(
            ["rclone", "copy", src, str(dest), "--files-from", str(list_path), "--transfers", "16", "--checkers", "16"],
            check=True,
        )
    finally:
        list_path.unlink(missing_ok=True)


def fetch_cloud_mirror(
    script: str,
    staging_dir: Path,
    *,
    account_id: str,
    api_token: str,
    database_id: str = D1_DATABASE_ID,
    r2_remote: str = R2_REMOTE,
    r2_bucket: str = R2_BUCKET,
    page_size: int = 5_000,
) -> tuple[Path, Path]:
    """Populate a minimal atlas-v3 SQLite + page bundles + packs in `staging_dir` directly from D1 + R2."""
    atlas3_dir = staging_dir / "atlas-v3"
    out_dir = atlas3_dir / "out"
    pages_dir = out_dir / "pages"
    packs_root = staging_dir / "work" / "r2-packs" / "packs"
    pages_dir.mkdir(parents=True, exist_ok=True)
    packs_root.mkdir(parents=True, exist_ok=True)

    with httpx.Client(timeout=60.0) as client:
        q = lambda sql, params=None: query_d1_api(
            sql, params, account_id=account_id, api_token=api_token, database_id=database_id, client=client
        )
        codes = q("SELECT field, code, key FROM codes WHERE field IN ('category', 'state', 'production')")
        cat_matches = [int(r["code"]) for r in codes if r["field"] == "category" and r["key"] == script]
        if not cat_matches:
            available = sorted(r["key"] for r in codes if r["field"] == "category")
            raise ValueError(f"unknown script category {script!r}; available: {', '.join(available)}")
        cat_code = cat_matches[0]

        crop_col_names = {str(r["name"]) for r in q("PRAGMA table_info(crops)")}
        has_provenance = {"bbox_run", "grapheme_run", "form_run", "style_run"} <= crop_col_names
        prov_cols = ", c.bbox_run, c.grapheme_run, c.form_run, c.style_run" if has_provenance else ""

        crops: list[dict[str, Any]] = []
        last_id = -1
        while True:
            batch = q(
                f"SELECT c.id, c.kind, c.book, c.char, g.text AS char_text, c.production, "
                f"c.category, c.state, c.quiz, c.year, c.cut, c.flags{prov_cols} "
                "FROM crops c LEFT JOIN graphemes g ON g.id = c.char "
                "WHERE c.category = ? AND c.id > ? ORDER BY c.id LIMIT ?",
                [cat_code, last_id, page_size],
            )
            if not batch:
                break
            crops.extend(batch)
            last_id = int(batch[-1]["id"])
            if len(batch) < page_size:
                break

        model_versions_rows: list[dict[str, Any]] = []
        pipeline_runs_rows: list[dict[str, Any]] = []
        lock_rows: list[dict[str, Any]] = []
        if has_provenance:
            model_versions_rows = q("SELECT id, stage, version, artifact_sha256, created_at FROM model_versions")
            pipeline_runs_rows = q("SELECT id, model_version, recipe_hash, code_commit, source, started_at, finished_at FROM pipeline_runs")
            # Paging through every lock takes far fewer queries than asking for a large script's crops 90 at a time.
            crop_ids = {int(r["id"]) for r in crops}
            after = (-1, -1)
            while True:
                batch = q(
                    "SELECT crop, field FROM crop_field_locks WHERE (crop, field) > (?, ?) ORDER BY crop, field LIMIT ?",
                    [*after, page_size],
                )
                lock_rows.extend(r for r in batch if int(r["crop"]) in crop_ids)
                if len(batch) < page_size:
                    break
                after = (int(batch[-1]["crop"]), int(batch[-1]["field"]))

        book_ids = sorted({int(r["book"]) for r in crops})
        page_ids = sorted({int(r["id"]) >> PAGE_SHIFT for r in crops})
        books_rows: list[dict[str, Any]] = []
        # Cloudflare D1 caps bound parameters per query at 100.
        for i in range(0, len(book_ids), 90):
            chunk = book_ids[i : i + 90]
            marks = ",".join("?" * len(chunk))
            books_rows.extend(q(f"SELECT id, key, title FROM books WHERE id IN ({marks})", chunk))

        pages_rows: list[dict[str, Any]] = []
        for i in range(0, len(page_ids), 90):
            chunk = page_ids[i : i + 90]
            marks = ",".join("?" * len(chunk))
            pages_rows.extend(q(f"SELECT id, key, book, rev FROM pages WHERE id IN ({marks})", chunk))

    db_path = out_dir / "atlas.sqlite"
    con = sqlite3.connect(db_path)
    try:
        con.executescript(
            """
            CREATE TABLE codes(field TEXT NOT NULL, code INTEGER NOT NULL, key TEXT NOT NULL);
            CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, title TEXT);
            CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, book INTEGER NOT NULL, rev INTEGER NOT NULL);
            CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE);
            CREATE TABLE crops(
                id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, book INTEGER NOT NULL,
                char INTEGER, production INTEGER, category INTEGER, state INTEGER NOT NULL,
                quiz INTEGER NOT NULL, year INTEGER, cut INTEGER NOT NULL DEFAULT 0,
                flags INTEGER NOT NULL DEFAULT 0,
                bbox_run INTEGER, grapheme_run INTEGER, form_run INTEGER, style_run INTEGER
            );
            CREATE TABLE model_versions(
                id INTEGER PRIMARY KEY, stage TEXT NOT NULL, version TEXT NOT NULL,
                artifact_sha256 TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL
            );
            CREATE TABLE pipeline_runs(
                id INTEGER PRIMARY KEY, model_version INTEGER NOT NULL,
                recipe_hash TEXT NOT NULL DEFAULT '', code_commit TEXT NOT NULL DEFAULT '',
                source TEXT, started_at INTEGER NOT NULL, finished_at INTEGER
            );
            CREATE TABLE crop_field_locks(
                crop INTEGER NOT NULL, field INTEGER NOT NULL, PRIMARY KEY(crop, field)
            ) WITHOUT ROWID;
            """
        )
        con.executemany("INSERT INTO codes VALUES (?,?,?)", [(r["field"], int(r["code"]), r["key"]) for r in codes])
        con.executemany("INSERT INTO books VALUES (?,?,?)", [(int(r["id"]), r["key"], r["title"]) for r in books_rows])
        con.executemany(
            "INSERT INTO pages VALUES (?,?,?,?)",
            [(int(r["id"]), r["key"], int(r["book"]), int(r["rev"])) for r in pages_rows],
        )
        graphemes = {int(r["char"]): r["char_text"] for r in crops if r.get("char") is not None and r.get("char_text") is not None}
        con.executemany("INSERT INTO graphemes VALUES (?,?)", list(graphemes.items()))
        con.executemany(
            "INSERT INTO crops VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    int(r["id"]), int(r["kind"]), int(r["book"]),
                    int(r["char"]) if r.get("char") is not None else None,
                    int(r["production"]) if r.get("production") is not None else None,
                    int(r["category"]), int(r["state"]), int(r["quiz"]),
                    int(r["year"]) if r.get("year") is not None else None,
                    int(r["cut"]), int(r["flags"]),
                    int(r["bbox_run"]) if r.get("bbox_run") is not None else None,
                    int(r["grapheme_run"]) if r.get("grapheme_run") is not None else None,
                    int(r["form_run"]) if r.get("form_run") is not None else None,
                    int(r["style_run"]) if r.get("style_run") is not None else None,
                )
                for r in crops
            ],
        )
        if has_provenance:
            con.executemany(
                "INSERT INTO model_versions VALUES (?,?,?,?,?)",
                [(int(r["id"]), r["stage"], r["version"], r.get("artifact_sha256") or "", int(r["created_at"])) for r in model_versions_rows],
            )
            con.executemany(
                "INSERT INTO pipeline_runs VALUES (?,?,?,?,?,?,?)",
                [(int(r["id"]), int(r["model_version"]), r.get("recipe_hash") or "", r.get("code_commit") or "", r.get("source"), int(r["started_at"]), r.get("finished_at")) for r in pipeline_runs_rows],
            )
            con.executemany(
                "INSERT OR IGNORE INTO crop_field_locks VALUES (?,?)",
                [(int(r["crop"]), int(r["field"])) for r in lock_rows],
            )
        con.commit()
    finally:
        con.close()

    # Download only the page bundles referenced by this script's crops; packs are fetched in
    # bounded rolling batches during export so large scripts stay within runner disk limits.
    bundle_names = [f"{int(r['id'])}-{int(r['rev'])}.json.gz" for r in pages_rows]
    rclone_fetch_files(r2_remote, r2_bucket, "v3/pages", bundle_names, pages_dir)
    return atlas3_dir, staging_dir / "work"


class MediaStore:
    """Crop images read from R2 by their media key, through the key map the site itself reads.

    `v3/media/<first three hex digits>.json.gz` maps the rest of a key to [object index, offset, size].
    """

    WORKERS = 24

    def __init__(self, client: Any) -> None:
        self.client = client
        self._places: dict[str, tuple[str, int, int] | None] = {}

    def close(self) -> None:
        self.client.close()

    def _shard(self, prefix: str) -> dict[str, Any]:
        data = self.client.get_bytes(f"v3/media/{prefix}.json.gz")
        # The object is stored with `Content-Encoding: gzip`, which the client may already have undone.
        return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data) if data else {}

    def _places_under(self, prefix: str, keys: list[str]) -> dict[str, tuple[str, int, int] | None]:
        shard = self._shard(prefix)
        places: dict[str, tuple[str, int, int] | None] = {}
        for key in keys:
            place = (shard.get("keys") or {}).get(key[3:])
            places[key] = (shard["objects"][place[0]], place[1], place[2]) if place is not None else None
        return places

    def locate(self, image_urls: Iterable[str]) -> None:
        """Look up where these images are, reading each part of the key map once."""
        by_prefix: dict[str, list[str]] = defaultdict(list)
        for image_url in image_urls:
            match = MEDIA_URL_RE.search(image_url)
            if match is not None and match[1] not in self._places:
                by_prefix[match[1][:3]].append(match[1])
        with ThreadPoolExecutor(self.WORKERS) as pool:
            for places in pool.map(self._places_under, by_prefix.keys(), by_prefix.values()):
                self._places.update(places)

    def read(self, image_url: str) -> bytes | None:
        """The image at `/atlas/media/<key>.webp`, or None when the map does not hold it."""
        match = MEDIA_URL_RE.search(image_url)
        if match is None:
            return None
        if match[1] not in self._places:
            self.locate([image_url])
        place = self._places[match[1]]
        if place is None:
            return None
        name, offset, size = place
        data = self.client.get_bytes(name, start=offset, end=offset + size - 1)
        return data if data is not None and len(data) == size else None

    def read_many(self, image_urls: list[str]) -> list[bytes | None]:
        """The images at these addresses, read side by side and returned in order."""
        self.locate(image_urls)
        with ThreadPoolExecutor(self.WORKERS) as pool:
            return list(pool.map(self.read, image_urls))


def outside_packs(rec: dict[str, Any]) -> bool:
    """True when a record's image is read by its address: a recut crop, or one without a place in a pack."""
    place = rec["_entry"].get("image_place")
    return bool(rec["_entry"].get("image")) and (bool(rec["_recut"]) or not (isinstance(place, list) and len(place) >= 3))


class ImageLoader:
    """Resolve crop WebP bytes from local packs, then R2, falling back to site media URLs when allowed."""

    def __init__(self, pack_index: dict[str, Path], *, allow_http: bool = True, origin: str = SITE_ORIGIN,
                 media: MediaStore | None = None) -> None:
        self.pack_index = pack_index
        self.media = media
        self.allow_http = allow_http
        self.origin = origin
        self._handles: dict[Path, Any] = {}
        self._client: httpx.Client | None = None
        self.from_pack = 0
        self.from_http = 0
        self.from_media = 0

    def close(self) -> None:
        for f in self._handles.values():
            f.close()
        self._handles.clear()
        if self._client is not None:
            self._client.close()
            self._client = None

    def read_crop(self, entry: dict[str, Any], *, recut: bool = False) -> bytes:
        place = entry.get("image_place")
        if not recut and isinstance(place, list) and len(place) >= 3:
            obj_name, offset, size = str(place[0]), int(place[1]), int(place[2])
            path = self.pack_index.get(obj_name) or self.pack_index.get(Path(obj_name).name)
            if path is not None:
                fh = self._handles.get(path)
                if fh is None:
                    fh = path.open("rb")
                    self._handles[path] = fh
                fh.seek(offset)
                data = fh.read(size)
                if len(data) == size:
                    self.from_pack += 1
                    return data

        image_url = entry.get("image")
        if self.media is not None and image_url:
            stored = self.media.read(image_url)
            if stored is not None:
                self.from_media += 1
                return stored
        if not self.allow_http or not image_url:
            raise FileNotFoundError(f"crop image unavailable locally for {entry.get('id')} ({place})")
        if self._client is None:
            self._client = httpx.Client(timeout=30.0, follow_redirects=True)
        full_url = image_url if image_url.startswith("http") else f"{self.origin}{image_url}"
        resp = self._client.get(full_url)
        resp.raise_for_status()
        self.from_http += 1
        return resp.content


def with_images(loader: ImageLoader, records: list[dict[str, Any]], *, window: int = 2_000) -> Iterator[tuple[dict[str, Any], bytes]]:
    """Each record with its image, in order; images outside the packs are read side by side, `window` records at a time."""
    for i in range(0, len(records), window):
        chunk = records[i : i + window]
        stored: dict[str, bytes | None] = {}
        if loader.media is not None:
            urls = sorted({rec["_entry"]["image"] for rec in chunk if outside_packs(rec)})
            stored = dict(zip(urls, loader.media.read_many(urls), strict=True))
        for rec in chunk:
            image = stored.get(rec["_entry"].get("image")) if outside_packs(rec) else None
            if image is not None:
                loader.from_media += 1
            else:
                image = loader.read_crop(rec["_entry"], recut=rec["_recut"])
            yield rec, image


def r2_media_store(account_id: str, bucket: str) -> MediaStore | None:
    """The bucket's images, when the R2 keys rclone uses are in the environment."""
    access_key = os.environ.get("RCLONE_CONFIG_R2_ACCESS_KEY_ID")
    secret_key = os.environ.get("RCLONE_CONFIG_R2_SECRET_ACCESS_KEY")
    if not access_key or not secret_key:
        return None
    from export_atlas_index import R2Client

    return MediaStore(R2Client(account_id, bucket, access_key, secret_key))


def parquet_schema() -> pa.Schema:
    """Arrow schema with Hugging Face `Image` feature metadata on the `image` column."""
    fields = [
        pa.field("image", pa.struct([pa.field("bytes", pa.binary()), pa.field("path", pa.string())])),
        pa.field("id", pa.string()),
        pa.field("public_id", pa.string()),
        pa.field("char", pa.string()),
        pa.field("codepoint", pa.string()),
        pa.field("script", pa.string()),
        pa.field("book_id", pa.string()),
        pa.field("book_title", pa.string()),
        pa.field("page_id", pa.string()),
        pa.field("page_number", pa.int32()),
        pa.field("line_id", pa.string()),
        pa.field("box_x", pa.int32()),
        pa.field("box_y", pa.int32()),
        pa.field("box_w", pa.int32()),
        pa.field("box_h", pa.int32()),
        pa.field("image_w", pa.int32()),
        pa.field("image_h", pa.int32()),
        pa.field("production", pa.string()),
        pa.field("year", pa.int32()),
        pa.field("state", pa.string()),
        pa.field("licence", pa.string()),
        pa.field("holder", pa.string()),
        pa.field("holder_terms", pa.string()),
        pa.field("attribution", pa.string()),
        pa.field("rights_url", pa.string()),
        pa.field("image_sha256", pa.string()),
        pa.field("url", pa.string()),
        pa.field("bbox_status", pa.string()),
        pa.field("grapheme_status", pa.string()),
        pa.field("form_status", pa.string()),
        pa.field("style_status", pa.string()),
        pa.field("bbox_version", pa.string()),
        pa.field("grapheme_version", pa.string()),
        pa.field("form_version", pa.string()),
        pa.field("style_version", pa.string()),
    ]
    hf_features = {
        "image": {"_type": "Image"},
        "id": {"dtype": "string", "_type": "Value"},
        "public_id": {"dtype": "string", "_type": "Value"},
        "char": {"dtype": "string", "_type": "Value"},
        "codepoint": {"dtype": "string", "_type": "Value"},
        "script": {"dtype": "string", "_type": "Value"},
        "book_id": {"dtype": "string", "_type": "Value"},
        "book_title": {"dtype": "string", "_type": "Value"},
        "page_id": {"dtype": "string", "_type": "Value"},
        "page_number": {"dtype": "int32", "_type": "Value"},
        "line_id": {"dtype": "string", "_type": "Value"},
        "box_x": {"dtype": "int32", "_type": "Value"},
        "box_y": {"dtype": "int32", "_type": "Value"},
        "box_w": {"dtype": "int32", "_type": "Value"},
        "box_h": {"dtype": "int32", "_type": "Value"},
        "image_w": {"dtype": "int32", "_type": "Value"},
        "image_h": {"dtype": "int32", "_type": "Value"},
        "production": {"dtype": "string", "_type": "Value"},
        "year": {"dtype": "int32", "_type": "Value"},
        "state": {"dtype": "string", "_type": "Value"},
        "licence": {"dtype": "string", "_type": "Value"},
        "holder": {"dtype": "string", "_type": "Value"},
        "holder_terms": {"dtype": "string", "_type": "Value"},
        "attribution": {"dtype": "string", "_type": "Value"},
        "rights_url": {"dtype": "string", "_type": "Value"},
        "image_sha256": {"dtype": "string", "_type": "Value"},
        "url": {"dtype": "string", "_type": "Value"},
        "bbox_status": {"dtype": "string", "_type": "Value"},
        "grapheme_status": {"dtype": "string", "_type": "Value"},
        "form_status": {"dtype": "string", "_type": "Value"},
        "style_status": {"dtype": "string", "_type": "Value"},
        "bbox_version": {"dtype": "string", "_type": "Value"},
        "grapheme_version": {"dtype": "string", "_type": "Value"},
        "form_version": {"dtype": "string", "_type": "Value"},
        "style_version": {"dtype": "string", "_type": "Value"},
    }
    metadata = {b"huggingface": json.dumps({"info": {"features": hf_features}}).encode("utf-8")}
    return pa.schema(fields, metadata=metadata)


def render_attribution(books_summary: list[dict[str, Any]]) -> str:
    lines = [
        "# Attribution and rights",
        "",
        "Dataset compilation and annotations: Glyph Atlas (`https://glyphatlas.org`), CC BY-SA 4.0 (`LICENSE-DATA`).",
        "",
        "Each crop record carries its source image licence, holder, holder terms, rights URL, and attribution.",
        "",
        "| Book | ID | Crops | Image licence | Holder | Attribution | Rights URL |",
        "| --- | --- | ---: | --- | --- | --- | --- |",
    ]
    for b in books_summary:
        lines.append(
            f"| {b['title'] or ''} | `{b['id']}` | {b['crops']:,} | `{b['licence']}` | "
            f"{b['holder'] or ''} | {b['attribution'] or ''} | {b['rights_url'] or ''} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_readme(
    script: str,
    version: str,
    manifest: dict[str, Any],
    origin: str = SITE_ORIGIN,
) -> str:
    meta = SCRIPT_METADATA.get(script, {
        "title": script.capitalize(),
        "language": [],
        "hf_repo": f"mkpoli/glyph-atlas-{script}",
        "description": f"Historical {script} character crop image-label pairs from Glyph Atlas.",
    })
    counts = manifest["counts"]
    hf_repo = manifest["huggingface_repo"]
    archive_name = f"{script}-{version}.tar.gz"
    archive_url = f"{origin}/atlas/datasets/{script}/{version}/{archive_name}"
    lang_yaml = "\n".join(f"  - {code}" for code in meta["language"]) if meta["language"] else "  - mul"
    books_rows = "\n".join(
        f"| {b['title'] or ''} | `{b['id']}` | {b['crops']:,} | {b['distinct_chars']:,} | `{b['licence']}` |"
        for b in manifest["books"]
    )
    return f"""---
license: cc-by-sa-4.0
task_categories:
  - image-classification
  - image-to-text
language:
{lang_yaml}
tags:
  - ocr
  - historical-documents
  - paleography
  - glyph-atlas
  - {script}
size_categories:
  - {size_category(counts['crops'])}
pretty_name: Glyph Atlas — {meta['title']} ({version})
---

# Glyph Atlas — {meta['title']} ({version})

{meta['description']}

- **Version:** `{version}`
- **Crops:** {counts['crops']:,} ({counts['checked']:,} human-checked, {counts['pending']:,} pending)
- **Distinct characters:** {counts['distinct_chars']:,}
- **Books:** {counts['books']:,}
- **Source:** [{origin}]({origin})

## Quick start

### Hugging Face `datasets`

```python
from datasets import load_dataset

ds = load_dataset("{hf_repo}", split="train")
sample = ds[0]
print(sample["char"], sample["codepoint"], sample["book_title"])
sample["image"].show()
```

### Direct download (`tar.gz`)

```bash
curl -LO {archive_url}
tar -xzf {archive_name}
```

The archive contains `images/<public_id>.webp`, `metadata.jsonl`, `metadata.tsv`, `ATTRIBUTION.md`, and `LICENSE-DATA`.

## Books included

| Book | ID | Crops | Distinct chars | Image licence |
| --- | --- | ---: | ---: | --- |
{books_rows}

## Fields

| Field | Type | Description |
| --- | --- | --- |
| `image` | Image (WebP) | Character crop image |
| `id` | string | Canonical Glyph Atlas unit ID |
| `public_id` | string | Short Crockford base32 ID (`{origin}/crop/<public_id>`) |
| `char` | string | Unicode character label |
| `codepoint` | string | Unicode code point(s), e.g. `U+1781C` |
| `script` | string | Script group (`{script}`) |
| `book_id`, `book_title` | string | Source document ID and title |
| `page_id`, `page_number` | string / int | Page ID and number |
| `box_x`, `box_y`, `box_w`, `box_h` | int | Bounding box on the source page image |
| `image_w`, `image_h` | int | Crop image dimensions in pixels |
| `production`, `year` | string / int | Production type and witness year (when known) |
| `state` | string | Review state (`checked`, `pending`, `seen`) |
| `licence`, `holder`, `holder_terms`, `attribution`, `rights_url` | string | Per-record image rights and credit |
| `image_sha256` | string | SHA-256 of the crop image |
| `url` | string | Canonical crop page URL on Glyph Atlas |

## Licensing

Annotations and dataset compilation are released under **CC BY-SA 4.0** (`LICENSE-DATA`).
Upstream image licences and holder terms are recorded per crop; see `ATTRIBUTION.md` for full credits.
"""


def collect_records(
    atlas_db: Path,
    pages_dir: Path,
    script: str,
    *,
    labeled_only: bool = True,
    exclude_flagged: bool = True,
    exclude_withheld: bool = True,
    live_overlay: dict[int, dict[str, Any]] | None = None,
    origin: str = SITE_ORIGIN,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Read crop rows and page bundle metadata for `script`, applying filters and optional live overlay."""
    con = sqlite3.connect(atlas_db)
    con.row_factory = sqlite3.Row
    try:
        cat_row = con.execute(
            "SELECT code FROM codes WHERE field = 'category' AND key = ?",
            (script,),
        ).fetchone()
        if cat_row is None:
            available = [r[0] for r in con.execute("SELECT key FROM codes WHERE field = 'category' ORDER BY key")]
            raise ValueError(f"unknown script category {script!r}; available: {', '.join(available)}")
        cat_code = int(cat_row["code"])

        state_names = {
            int(r["code"]): str(r["key"])
            for r in con.execute("SELECT code, key FROM codes WHERE field = 'state'")
        }
        prod_names = {
            int(r["code"]): str(r["key"])
            for r in con.execute("SELECT code, key FROM codes WHERE field = 'production'")
        }
        books = {
            int(r["id"]): (str(r["key"]), r["title"])
            for r in con.execute("SELECT id, key, title FROM books")
        }
        pages = {
            int(r["id"]): (str(r["key"]), int(r["rev"]))
            for r in con.execute("SELECT id, key, rev FROM pages")
        }

        crop_cols = {row[1] for row in con.execute("PRAGMA table_info(crops)").fetchall()}
        has_provenance = {"bbox_run", "grapheme_run", "form_run", "style_run"} <= crop_cols
        run_versions: dict[int, str] = {}
        locked_fields: dict[int, set[int]] = defaultdict(set)
        if has_provenance:
            for r in con.execute(
                "SELECT pr.id, mv.version FROM pipeline_runs pr JOIN model_versions mv ON mv.id = pr.model_version"
            ).fetchall():
                run_versions[int(r[0])] = str(r[1])
            for r in con.execute("SELECT crop, field FROM crop_field_locks").fetchall():
                locked_fields[int(r[0])].add(int(r[1]))

        prov_select = ", c.bbox_run, c.grapheme_run, c.form_run, c.style_run" if has_provenance else ""
        query = f"""
            SELECT c.id, c.book, g.text AS char, c.production, c.state, c.quiz, c.year, c.cut, c.flags{prov_select}
            FROM crops c
            LEFT JOIN graphemes g ON g.id = c.char
            WHERE c.category = ?
            ORDER BY c.book, c.id
        """
        rows = con.execute(query, (cat_code,)).fetchall()
    finally:
        con.close()

    overlay = live_overlay or {}
    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    stats = {
        "scanned": 0,
        "skipped_unlabeled": 0,
        "skipped_flagged": 0,
        "skipped_withheld": 0,
        "skipped_licence": 0,
        "skipped_missing_bundle": 0,
        "overlay_applied": 0,
    }

    for row in rows:
        stats["scanned"] += 1
        cid = int(row["id"])
        char = row["char"]
        state_code = int(row["state"])
        quiz = int(row["quiz"])
        cut = int(row["cut"])
        if cid in overlay:
            ov = overlay[cid]
            char = ov.get("char", char)
            if ov.get("state") is not None:
                state_code = int(ov["state"])
            if ov.get("quiz") is not None:
                quiz = int(ov["quiz"])
            if ov.get("cut") is not None:
                cut = int(ov["cut"])
            stats["overlay_applied"] += 1

        state = state_names.get(state_code, str(state_code))
        if exclude_withheld and quiz == 0:
            stats["skipped_withheld"] += 1
            continue
        if exclude_flagged and state in ("flagged", "hard"):
            stats["skipped_flagged"] += 1
            continue
        if labeled_only and (not char or not str(char).strip()):
            stats["skipped_unlabeled"] += 1
            continue

        page_id = cid >> PAGE_SHIFT
        slot = cid & SLOT_MASK
        ov = overlay.get(cid)
        if ov is not None and "locked_fields" in ov:
            raw_locks = ov.get("locked_fields")
            if isinstance(raw_locks, str):
                try:
                    crop_locks = {int(f) for f in json.loads(raw_locks) if f is not None}
                except ValueError:
                    crop_locks = set()
            elif isinstance(raw_locks, list):
                crop_locks = {int(f) for f in raw_locks if f is not None}
            else:
                crop_locks = set()
        else:
            crop_locks = locked_fields.get(cid, set())
        bbox_ver = (ov.get("bbox_version") or "legacy") if (ov is not None and "bbox_version" in ov) else (
            run_versions.get(row["bbox_run"], "legacy") if has_provenance and row["bbox_run"] is not None else "legacy"
        )
        grapheme_ver = (ov.get("grapheme_version") or "legacy") if (ov is not None and "grapheme_version" in ov) else (
            run_versions.get(row["grapheme_run"], "legacy") if has_provenance and row["grapheme_run"] is not None else "legacy"
        )
        form_ver = (ov.get("form_version") or "legacy") if (ov is not None and "form_version" in ov) else (
            run_versions.get(row["form_run"], "legacy") if has_provenance and row["form_run"] is not None else "legacy"
        )
        style_ver = (ov.get("style_version") or "legacy") if (ov is not None and "style_version" in ov) else (
            run_versions.get(row["style_run"], "legacy") if has_provenance and row["style_run"] is not None else "legacy"
        )
        by_page[page_id].append({
            "crop_id": cid,
            "slot": slot,
            "book_num": int(row["book"]),
            "char": str(char) if char else "",
            "production": prod_names.get(int(row["production"]), None) if row["production"] is not None else None,
            "state": state,
            "year": int(row["year"]) if row["year"] is not None else None,
            "recut": cut > 0,
            "bbox_status": "human_verified" if 0 in crop_locks else "machine_predicted",
            "grapheme_status": "human_verified" if 1 in crop_locks else "machine_predicted",
            "form_status": "human_verified" if 2 in crop_locks else "machine_predicted",
            "style_status": "human_verified" if 3 in crop_locks else "machine_predicted",
            "bbox_version": bbox_ver,
            "grapheme_version": grapheme_ver,
            "form_version": form_ver,
            "style_version": style_ver,
        })

    records: list[dict[str, Any]] = []
    for page_id, page_crops in sorted(by_page.items()):
        page_info = pages.get(page_id)
        if page_info is None:
            stats["skipped_missing_bundle"] += len(page_crops)
            continue
        page_key, page_rev = page_info
        bundle_path = pages_dir / f"{page_id}-{page_rev}.json.gz"
        if not bundle_path.exists():
            stats["skipped_missing_bundle"] += len(page_crops)
            continue
        bundle = json.loads(gzip.decompress(bundle_path.read_bytes()))
        page_meta = bundle.get("page") or {}
        by_slot = {int(entry["slot"]): entry for entry in bundle.get("crops", []) if "slot" in entry}

        for item in page_crops:
            entry = by_slot.get(item["slot"])
            if entry is None:
                stats["skipped_missing_bundle"] += 1
                continue
            licence = str(entry.get("licence") or page_meta.get("licence") or "unknown")
            if licence.lower() in EXCLUDED_LICENCES:
                stats["skipped_licence"] += 1
                continue

            book_key, book_title = books.get(item["book_num"], (str(page_meta.get("document") or ""), entry.get("source") or ""))
            box = entry.get("box") or {}
            img_size = entry.get("image_size") or [None, None]
            pid = public_id(item["crop_id"])
            char = item["char"]
            records.append({
                "id": str(entry.get("id") or pid),
                "public_id": pid,
                "char": char,
                "codepoint": codepoints_str(char) if char else "",
                "script": script,
                "book_id": book_key,
                "book_title": book_title or str(entry.get("source") or ""),
                "page_id": page_key,
                "page_number": entry.get("page_number") if entry.get("page_number") is not None else page_meta.get("page_number"),
                "line_id": entry.get("line_id"),
                "box_x": int(box["x"]) if "x" in box and box["x"] is not None else None,
                "box_y": int(box["y"]) if "y" in box and box["y"] is not None else None,
                "box_w": int(box["w"]) if "w" in box and box["w"] is not None else None,
                "box_h": int(box["h"]) if "h" in box and box["h"] is not None else None,
                "image_w": int(img_size[0]) if len(img_size) >= 2 and img_size[0] is not None else None,
                "image_h": int(img_size[1]) if len(img_size) >= 2 and img_size[1] is not None else None,
                "production": item["production"] or entry.get("production_label"),
                "year": item["year"],
                "state": item["state"],
                "licence": licence,
                "holder": entry.get("holder") or page_meta.get("holder"),
                "holder_terms": entry.get("holder_terms") or page_meta.get("holder_terms"),
                "attribution": entry.get("attribution") or page_meta.get("attribution"),
                "rights_url": entry.get("rights_url") or page_meta.get("rights_url"),
                "image_sha256": entry.get("image_sha256"),
                "url": f"{origin}/crop/{pid}",
                "bbox_status": item["bbox_status"],
                "grapheme_status": item["grapheme_status"],
                "form_status": item["form_status"],
                "style_status": item["style_status"],
                "bbox_version": item["bbox_version"],
                "grapheme_version": item["grapheme_version"],
                "form_version": item["form_version"],
                "style_version": item["style_version"],
                "_entry": entry,
                "_recut": item["recut"],
            })

    records.sort(key=lambda r: (r["book_id"], r["page_id"], r["id"]))
    return records, stats


def export_dataset(
    script: str,
    out_root: Path,
    *,
    version: str | None = None,
    atlas3_dir: Path = ATLAS3_DIR,
    work_dir: Path = ROOT / "work",
    labeled_only: bool = True,
    exclude_flagged: bool = True,
    exclude_withheld: bool = True,
    offline: bool = False,
    shard_rows: int = 50_000,
    hf_repo: str | None = None,
    kaggle_dataset: str | None = None,
    origin: str = SITE_ORIGIN,
    live_overlay: dict[int, dict[str, Any]] | None = None,
    r2_pack_source: tuple[str, str] | None = None,
    media: MediaStore | None = None,
    pack_batch_size: int = 24,
) -> Path:
    """Build a versioned open-data release directory and return its path."""
    if not SCRIPT_RE.match(script):
        raise ValueError(f"invalid script name: {script!r}")
    version = version or dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    if not VERSION_RE.match(version):
        raise ValueError(f"invalid version tag (expected YYYY-MM-DD or YYYY-MM-DD-suffix): {version!r}")
    atlas_db = atlas3_dir / "out" / "atlas.sqlite"
    pages_dir = atlas3_dir / "out" / "pages"
    if not atlas_db.exists():
        raise FileNotFoundError(f"atlas.sqlite not found at {atlas_db}")

    if live_overlay is None and not offline:
        con = sqlite3.connect(atlas_db)
        try:
            row = con.execute("SELECT code FROM codes WHERE field = 'category' AND key = ?", (script,)).fetchone()
            if row is None:
                raise ValueError(f"unknown script category {script!r}")
            cat_code = int(row[0])
        finally:
            con.close()
        live_overlay = fetch_live_d1_overlay(cat_code)

    records, stats = collect_records(
        atlas_db,
        pages_dir,
        script,
        labeled_only=labeled_only,
        exclude_flagged=exclude_flagged,
        exclude_withheld=exclude_withheld,
        live_overlay=live_overlay,
        origin=origin,
    )
    if not records:
        raise RuntimeError(f"no eligible crops found for script {script!r} (stats={stats})")

    out_resolved = out_root.resolve()
    release_dir = (out_resolved / script / version).resolve()
    if not release_dir.is_relative_to(out_resolved):
        raise ValueError(f"release path escapes output root: {release_dir}")
    data_dir = release_dir / "data"
    if release_dir.exists():
        shutil.rmtree(release_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    pack_index = index_local_packs(work_dir)
    loader = ImageLoader(pack_index, allow_http=not offline, origin=origin, media=media)

    if media is not None:
        media.locate(rec["_entry"]["image"] for rec in records if outside_packs(rec))

    book_stats: dict[str, dict[str, Any]] = {}
    state_counts: dict[str, int] = defaultdict(int)
    distinct_chars: set[str] = set()

    def _pack_key(rec: dict[str, Any]) -> str:
        place = rec["_entry"].get("image_place")
        if isinstance(place, list) and len(place) >= 3:
            return Path(str(place[0])).name
        return ""

    # In cloud mode, group records by pack so each pack is fetched once in small rolling batches
    # and deleted immediately after its crops are read, keeping peak disk usage under ~1 GiB.
    if r2_pack_source is not None:
        records.sort(key=lambda r: (_pack_key(r), r["book_id"], r["page_id"], r["id"]))

    total = len(records)
    num_shards = max(1, (total + shard_rows - 1) // shard_rows)
    schema = parquet_schema()

    archive_name = f"{script}-{version}.tar.gz"
    archive_path = release_dir / archive_name

    jsonl_buf = io.StringIO()
    tsv_buf = io.StringIO()
    tsv_columns = [
        "file_name", "id", "public_id", "char", "codepoint", "script",
        "book_id", "book_title", "page_id", "page_number", "line_id",
        "box_x", "box_y", "box_w", "box_h", "image_w", "image_h",
        "production", "year", "state", "licence", "holder", "holder_terms",
        "attribution", "rights_url", "image_sha256", "url",
        "bbox_status", "grapheme_status", "form_status", "style_status",
        "bbox_version", "grapheme_version", "form_version", "style_version",
    ]
    tsv_writer = csv.DictWriter(tsv_buf, fieldnames=tsv_columns, delimiter="\t", lineterminator="\n")
    tsv_writer.writeheader()

    parquet_files: list[Path] = []
    cols: dict[str, list[Any]] = {field.name: [] for field in schema}
    shard_idx = 0

    def _flush_shard() -> None:
        nonlocal shard_idx, cols
        if not cols["id"]:
            return
        shard_path = data_dir / f"train-{shard_idx:05d}-of-{num_shards:05d}.parquet"
        table = pa.table(cols, schema=schema)
        pq.write_table(table, shard_path, compression="zstd")
        parquet_files.append(shard_path)
        shard_idx += 1
        cols = {field.name: [] for field in schema}

    def _iter_batches() -> list[tuple[list[str], list[dict[str, Any]]]]:
        if r2_pack_source is None:
            return [([], records)]
        by_pack: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in records:
            by_pack[_pack_key(rec)].append(rec)
        pack_keys = sorted(by_pack)
        batches: list[tuple[list[str], list[dict[str, Any]]]] = []
        for i in range(0, len(pack_keys), pack_batch_size):
            pk_slice = pack_keys[i : i + pack_batch_size]
            batch_recs: list[dict[str, Any]] = []
            for pk in pk_slice:
                batch_recs.extend(by_pack[pk])
            batches.append(([pk for pk in pk_slice if pk], batch_recs))
        return batches

    try:
        with tarfile.open(archive_path, "w:gz") as tar:
            for batch_packs, batch_records in _iter_batches():
                batch_tmp: tempfile.TemporaryDirectory[str] | None = None
                if r2_pack_source is not None and batch_packs:
                    batch_tmp = tempfile.TemporaryDirectory(prefix="atlas-packs-")
                    batch_dir = Path(batch_tmp.name)
                    rclone_fetch_files(r2_pack_source[0], r2_pack_source[1], "packs", batch_packs, batch_dir)
                    for p in batch_dir.glob("*.bin"):
                        loader.pack_index[p.name] = p
                        loader.pack_index[f"packs/{p.name}"] = p
                try:
                    for rec, img_bytes in with_images(loader, batch_records):
                        rel_img = f"images/{rec['public_id']}.webp"

                        ti = tarfile.TarInfo(name=rel_img)
                        ti.size = len(img_bytes)
                        ti.mtime = 0
                        tar.addfile(ti, io.BytesIO(img_bytes))

                        cols["image"].append({"bytes": img_bytes, "path": rel_img})
                        for key, bucket in cols.items():
                            if key != "image":
                                bucket.append(rec[key])
                        if len(cols["id"]) >= shard_rows:
                            _flush_shard()

                        row_out = {"file_name": rel_img, **{k: rec[k] for k in tsv_columns if k != "file_name"}}
                        jsonl_buf.write(json.dumps(row_out, ensure_ascii=False) + "\n")
                        tsv_writer.writerow({k: ("" if v is None else v) for k, v in row_out.items()})

                        state_counts[rec["state"]] += 1
                        if rec["char"]:
                            distinct_chars.add(rec["char"])
                        b = book_stats.setdefault(
                            rec["book_id"],
                            {
                                "id": rec["book_id"],
                                "title": rec["book_title"],
                                "crops": 0,
                                "_chars": set(),
                                "licence": rec["licence"],
                                "holder": rec["holder"],
                                "holder_terms": rec["holder_terms"],
                                "attribution": rec["attribution"],
                                "rights_url": rec["rights_url"],
                            },
                        )
                        b["crops"] += 1
                        if rec["char"]:
                            b["_chars"].add(rec["char"])
                finally:
                    if batch_tmp is not None:
                        loader.close()
                        for pk in batch_packs:
                            loader.pack_index.pop(pk, None)
                            loader.pack_index.pop(f"packs/{pk}", None)
                        batch_tmp.cleanup()

            _flush_shard()

            # Compute summaries and docs before closing the archive so docs live inside the tarball too.
            books_summary = []
            for b in sorted(book_stats.values(), key=lambda x: (-x["crops"], x["id"])):
                books_summary.append({
                    "id": b["id"],
                    "title": b["title"],
                    "crops": b["crops"],
                    "distinct_chars": len(b["_chars"]),
                    "licence": b["licence"],
                    "holder": b["holder"],
                    "holder_terms": b["holder_terms"],
                    "attribution": b["attribution"],
                    "rights_url": b["rights_url"],
                })

            resolved_hf = hf_repo or SCRIPT_METADATA.get(script, {}).get("hf_repo") or f"mkpoli/glyph-atlas-{script}"
            resolved_kaggle = (
                kaggle_dataset
                or SCRIPT_METADATA.get(script, {}).get("kaggle_dataset")
                or f"mkpoli/glyph-atlas-{script}"
            )
            content_sha256 = hashlib.sha256(tsv_buf.getvalue().encode("utf-8")).hexdigest()
            manifest: dict[str, Any] = {
                "schema_version": 2,
                "script": script,
                "title": SCRIPT_METADATA.get(script, {}).get("title", script.capitalize()),
                "version": version,
                "generated_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "content_sha256": content_sha256,
                "counts": {
                    "crops": total,
                    "distinct_chars": len(distinct_chars),
                    "books": len(books_summary),
                    "checked": state_counts.get("checked", 0),
                    "pending": state_counts.get("pending", 0),
                    "seen": state_counts.get("seen", 0),
                },
                "filters": {
                    "labeled_only": labeled_only,
                    "exclude_flagged": exclude_flagged,
                    "exclude_withheld": exclude_withheld,
                },
                "huggingface_repo": resolved_hf,
                "kaggle_dataset": resolved_kaggle,
                "books": books_summary,
                "files": [],
            }

            attribution_text = render_attribution(books_summary)
            readme_text = render_readme(script, version, manifest, origin=origin)
            (release_dir / "ATTRIBUTION.md").write_text(attribution_text, encoding="utf-8")
            (release_dir / "README.md").write_text(readme_text, encoding="utf-8")
            license_src = ROOT / "LICENSE-DATA"
            if license_src.exists():
                shutil.copy2(license_src, release_dir / "LICENSE-DATA")

            for name, content in (
                ("metadata.jsonl", jsonl_buf.getvalue().encode("utf-8")),
                ("metadata.tsv", tsv_buf.getvalue().encode("utf-8")),
                ("README.md", readme_text.encode("utf-8")),
                ("ATTRIBUTION.md", attribution_text.encode("utf-8")),
            ):
                ti = tarfile.TarInfo(name=name)
                ti.size = len(content)
                ti.mtime = 0
                tar.addfile(ti, io.BytesIO(content))
            if license_src.exists():
                lic_bytes = license_src.read_bytes()
                ti = tarfile.TarInfo(name="LICENSE-DATA")
                ti.size = len(lic_bytes)
                ti.mtime = 0
                tar.addfile(ti, io.BytesIO(lic_bytes))
    finally:
        loader.close()

    # Record final file sizes and checksums in manifest.json.
    file_entries: list[dict[str, Any]] = [
        {
            "name": archive_name,
            "kind": "archive",
            "bytes": archive_path.stat().st_size,
            "sha256": sha256_file(archive_path),
        }
    ]
    for p in parquet_files:
        rel = p.relative_to(release_dir).as_posix()
        file_entries.append({
            "name": rel,
            "kind": "parquet",
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        })
    for rel, kind in (("README.md", "readme"), ("ATTRIBUTION.md", "attribution"), ("LICENSE-DATA", "license")):
        p = release_dir / rel
        if p.exists():
            file_entries.append({
                "name": rel,
                "kind": kind,
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            })
    manifest["files"] = file_entries
    manifest["stats"] = {
        **stats,
        "images_from_pack": loader.from_pack,
        "images_from_http": loader.from_http,
        "images_from_media": loader.from_media,
    }
    (release_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return release_dir


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--script", required=True, help="Script category to export (e.g. tangut, kanji, kana, hangul, seal)")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "datasets", help="Output root directory")
    parser.add_argument("--version", default=None, help="Release version tag (default: UTC YYYY-MM-DD)")
    parser.add_argument("--source", choices=("local", "cloud"), default="local", help="Read from local work/atlas-v3 mirror or directly from Cloudflare D1 + R2")
    parser.add_argument("--r2-remote", default=R2_REMOTE, help="rclone remote that reads the site's files (cloud mode)")
    parser.add_argument("--r2-bucket", default=R2_BUCKET, help="R2 bucket name (cloud mode)")
    parser.add_argument("--atlas3-dir", type=Path, default=ATLAS3_DIR, help="Path to work/atlas-v3 mirror")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "work", help="Directory searched for local packs/*.bin")
    parser.add_argument("--include-unlabeled", action="store_true", help="Include crops without a character label")
    parser.add_argument("--include-flagged", action="store_true", help="Include flagged/hard crops")
    parser.add_argument("--include-withheld", action="store_true", help="Include withheld (quiz=0) crops")
    parser.add_argument("--offline", action="store_true", help="Skip live D1 overlay and HTTP image fallback")
    parser.add_argument("--shard-rows", type=int, default=50_000, help="Max rows per Parquet shard")
    parser.add_argument("--hf-repo", default=None, help="Override Hugging Face dataset repo ID")
    parser.add_argument("--kaggle-dataset", default=None, help="Override Kaggle dataset slug (<owner>/<slug>)")
    args = parser.parse_args(argv)

    if args.source == "cloud":
        account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("R2_ACCOUNT_ID")
        api_token = os.environ.get("CLOUDFLARE_API_TOKEN")
        if not account_id or not api_token:
            raise SystemExit("CLOUDFLARE_ACCOUNT_ID (or R2_ACCOUNT_ID) and CLOUDFLARE_API_TOKEN are required for --source cloud")
        media = r2_media_store(account_id, args.r2_bucket)
        with tempfile.TemporaryDirectory(prefix=f"atlas-export-{args.script}-") as tmp:
            atlas3_dir, work_dir = fetch_cloud_mirror(
                args.script,
                Path(tmp),
                account_id=account_id,
                api_token=api_token,
                r2_remote=args.r2_remote,
                r2_bucket=args.r2_bucket,
            )
            release_dir = export_dataset(
                args.script,
                args.out,
                version=args.version,
                atlas3_dir=atlas3_dir,
                work_dir=work_dir,
                labeled_only=not args.include_unlabeled,
                exclude_flagged=not args.include_flagged,
                exclude_withheld=not args.include_withheld,
                offline=args.offline,
                shard_rows=args.shard_rows,
                hf_repo=args.hf_repo,
                kaggle_dataset=args.kaggle_dataset,
                live_overlay={},
                r2_pack_source=(args.r2_remote, args.r2_bucket),
                media=media,
            )
            if media is not None:
                media.close()
    else:
        release_dir = export_dataset(
            args.script,
            args.out,
            version=args.version,
            atlas3_dir=args.atlas3_dir,
            work_dir=args.work_dir,
            labeled_only=not args.include_unlabeled,
            exclude_flagged=not args.include_flagged,
            exclude_withheld=not args.include_withheld,
            offline=args.offline,
            shard_rows=args.shard_rows,
            hf_repo=args.hf_repo,
            kaggle_dataset=args.kaggle_dataset,
        )
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    c = manifest["counts"]
    print(
        f"Exported {manifest['script']} {manifest['version']} -> {release_dir} "
        f"({c['crops']:,} crops, {c['distinct_chars']:,} distinct chars, {c['books']} books)",
        flush=True,
    )
    for f in manifest["files"]:
        print(f"  {f['name']} ({f['bytes'] / (1024 * 1024):.2f} MiB, sha256={f['sha256'][:12]}...)", flush=True)


if __name__ == "__main__":
    main()
