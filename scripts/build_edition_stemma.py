#!/usr/bin/env python3
"""Build /stemma's data, `edition-stemma.json`, from the atlas as it stands.

Reads every headword crop (`kind = 1`) of every dictionary edition, from the local mirror or from D1,
and compares a sample of shared headwords glyph by glyph. Glyph vectors are cached by crop and
revision and cut, so a rebuild fetches and embeds only crops that are new or were redrawn since the last one.

  uv run python scripts/build_edition_stemma.py --source local
  python scripts/build_edition_stemma.py --source cloud --cache out/stemma/visual-cache.npz

`.github/workflows/stemma.yml` runs the cloud build daily and puts the result in R2 at
`stemma/edition-stemma.json`, which the Worker serves at /atlas/stemma/editions.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import edition_stemma as es

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO / "work/atlas-v3/out/atlas.sqlite"
DEFAULT_SOURCES = REPO / "data/sources"
DEFAULT_OUT = REPO / "out/stemma/edition-stemma.json"
DEFAULT_CACHE = REPO / "out/stemma/visual-cache.npz"
SITE = "https://glyphatlas.org"
MODEL = "convnext_tiny.dinov3_lvd1689m"
USER_AGENT = "glyph-atlas-stemma/1 (+https://github.com/mkpoli/glyph-atlas)"
SITE_RATE = 2.0  # requests a second to glyphatlas.org; this user agent is on the zone scraper watch's allow list
MAX_FETCH = 2400  # glyphs fetched per run, two requests each; the rest wait for the next run
SAVE_EVERY = 500  # fetched glyphs between cache saves, so a stopped run keeps its work
CHUNK = 2000
VOLUMES_PER_QUERY = 10  # Cloudflare's API takes 1,200 calls in 5 minutes per token


class Reader(Protocol):
    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]: ...


class LocalReader:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute(sql, params or [])]


def cloud_reader() -> Reader:
    from export_atlas_index import D1Client

    return D1Client(os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"])


def by_ids(reader: Reader, sql: str, ids: list[int]) -> list[dict[str, Any]]:
    """Run `sql` (with one `json_each(?)` list) over `ids` in chunks: D1 binds at most 100 parameters."""
    rows: list[dict[str, Any]] = []
    for k in range(0, len(ids), CHUNK):
        rows += reader.query(sql, [json.dumps(ids[k:k + CHUNK])])
    return rows


class Atlas:
    """Headword streams of every dictionary edition, as the site holds them now."""

    def __init__(self, reader: Reader, sources_dir: Path, log=print):
        books = reader.query("SELECT id, key FROM books")
        registry = es.edition_registry(sources_dir, {es.book_base(r["key"]) for r in books})
        ed_books: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for r in books:
            base = es.book_base(r["key"])
            if base in registry:
                ed_books[base].append((int(r["id"]), str(r["key"])))
        log(f"{len(registry)} editions in {sum(map(len, ed_books.values()))} volumes")

        crops: dict[int, list[tuple[int, int | None]]] = defaultdict(list)
        self.version: dict[int, str] = {}  # crop id -> "revision:cut", which changes when its image does
        started = time.monotonic()
        volumes = [bid for bs in ed_books.values() for bid, _ in bs]
        for k in range(0, len(volumes), VOLUMES_PER_QUERY):
            group = volumes[k:k + VOLUMES_PER_QUERY]
            for r in reader.query(
                "SELECT id, book, char, revision, cut FROM crops WHERE book IN (SELECT value FROM json_each(?)) AND kind < 2 AND kind = 1",
                [json.dumps(group)],
            ):
                cid = int(r["id"])
                crops[int(r["book"])].append((cid, None if r["char"] is None else int(r["char"])))
                self.version[cid] = f"{int(r['revision'])}:{int(r['cut'])}"
            if k // VOLUMES_PER_QUERY % 20 == 19:
                log(f"  {k + len(group)} volumes read ({time.monotonic() - started:.0f} s)")

        page_ids = sorted({cid >> es.PAGE_SHIFT for rows in crops.values() for cid, _ in rows})
        page_key = {int(r["id"]): str(r["key"]) for r in by_ids(reader, "SELECT id, key FROM pages WHERE id IN (SELECT value FROM json_each(?))", page_ids)}
        gids = sorted({g for rows in crops.values() for _, g in rows if g is not None})
        graphemes = {int(r["id"]): (str(r["text"]), r["head"]) for r in by_ids(reader, "SELECT id, text, head FROM graphemes WHERE id IN (SELECT value FROM json_each(?))", gids)}
        heads = sorted({int(h) for _, h in graphemes.values() if h is not None} - set(graphemes))
        graphemes |= {int(r["id"]): (str(r["text"]), r["head"]) for r in by_ids(reader, "SELECT id, text, head FROM graphemes WHERE id IN (SELECT value FROM json_each(?))", heads)}
        self.head = {text: graphemes[int(h)][0] for text, h in graphemes.values() if h is not None and int(h) in graphemes and graphemes[int(h)][0]}

        dates: dict[int, list[tuple[int, int | None, str, str]]] = defaultdict(list)
        bids = sorted(volumes)
        for r in by_ids(reader, "SELECT book, axis, start, end, label FROM book_dates WHERE book IN (SELECT value FROM json_each(?)) AND start IS NOT NULL", bids):
            dates[int(r["book"])].append((int(r["start"]), None if r["end"] is None else int(r["end"]), str(r["label"] or ""), str(r["axis"])))

        self.editions: list[es.EditionData] = []
        for ed, books_ in sorted(ed_books.items()):
            stream: list[tuple[tuple, es.Headword]] = []
            total = 0
            for bid, key in books_:
                vnum, vstr = es.volume_of(key)
                for cid, g in crops.get(bid, []):
                    total += 1
                    pid = cid >> es.PAGE_SHIFT
                    text = graphemes.get(g, ("", None))[0] if g is not None else ""
                    if text:
                        order = (vnum, es.page_seq(page_key.get(pid, "")), pid, cid & es.SLOT_MASK)
                        stream.append((order, es.Headword(cid, vstr, text)))
            if not total:
                continue
            stream.sort(key=lambda t: t[0])
            info = registry[ed]
            if info.dating:  # the copy's own dating in data/sources wins over the work-wide book dates
                y0, y1, label = info.dating
                witness = {"witness_year": y0, "witness_year_to": y1, "witness_label": label, "witness_kind": "witness"}
            else:
                witness = es.witness_of([d for bid, _ in books_ for d in dates.get(bid, [])])
            self.editions.append(es.EditionData(registry[ed], len(books_), [h for _, h in stream], total, witness))
        log(f"{sum(e.crops for e in self.editions):,} headword crops, {sum(len(e.stream) for e in self.editions):,} labelled")

    def head_of(self, ch: str) -> str:
        return self.head.get(ch, ch)


# ---------------------------------------------------------------------------------------------------
# Glyphs


def crop_box_from_context(im: Any, context_box: dict[str, Any], box: dict[str, Any]) -> Any | None:
    """The redrawn box cut out of the context image, scaled from page to image pixels."""
    cw, ch = float(context_box.get("w") or 0), float(context_box.get("h") or 0)
    bw, bh = float(box.get("w") or 0), float(box.get("h") or 0)
    if cw <= 0 or ch <= 0 or bw <= 0 or bh <= 0:
        return None
    cx, cy = float(context_box.get("x") or 0), float(context_box.get("y") or 0)
    bx, by = float(box.get("x") or 0), float(box.get("y") or 0)
    if bx < cx or by < cy or bx + bw > cx + cw or by + bh > cy + ch:
        return None
    sx, sy = im.width / cw, im.height / ch
    x0, y0 = max(0, round((bx - cx) * sx)), max(0, round((by - cy) * sy))
    x1, y1 = min(im.width, round((bx + bw - cx) * sx)), min(im.height, round((by + bh - cy) * sy))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return im.crop((x0, y0, x1, y1))


def ink_normalize(im: Any) -> tuple[Any, Any] | None:
    """A crop as dark ink on white, centred with a 12% margin: 224x224 RGB and an L2-normalised 64x64 ink map."""
    import numpy as np
    from PIL import Image

    arr = np.asarray(im.convert("L"), dtype=np.float32)
    if arr.size < 64:
        return None
    bg, fg = float(np.percentile(arr, 85)), float(np.percentile(arr, 5))
    if bg - fg < 12.0:
        bg, fg = float(arr.max()), float(arr.min())
        if bg - fg < 5.0:
            return None
    ink = np.clip((bg - arr) / (bg - fg), 0.0, 1.0)
    ink = np.clip((ink - 0.22) / 0.78, 0.0, 1.0)
    ys, xs = np.where(ink > 0.25)
    if len(ys) >= 10:
        ink = ink[int(ys.min()):int(ys.max()) + 1, int(xs.min()):int(xs.max()) + 1]
    h, w = ink.shape
    if h < 4 or w < 4:
        return None
    side = max(h, w)
    pad = max(2, round(side * 0.12))
    canvas = np.zeros((side + 2 * pad, side + 2 * pad), dtype=np.float32)
    yo, xo = (canvas.shape[0] - h) // 2, (canvas.shape[1] - w) // 2
    canvas[yo:yo + h, xo:xo + w] = ink
    rgb = Image.fromarray(((1.0 - canvas) * 255.0).astype(np.uint8), mode="L").resize((224, 224), Image.Resampling.BICUBIC).convert("RGB")
    v = np.asarray(Image.fromarray((canvas * 255.0).astype(np.uint8), mode="L").resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32).ravel() / 255.0
    norm = float(np.linalg.norm(v))
    return rgb, (v / norm if norm > 1e-6 else v)


class Site:
    """glyphatlas.org's public crop records and images, at SITE_RATE requests a second."""

    def __init__(self, base: str = SITE, rate: float = SITE_RATE):
        self.base = base.rstrip("/")
        self.http = httpx.Client(timeout=30.0, headers={"user-agent": USER_AGENT}, follow_redirects=True)
        self.gap = 1.0 / rate
        self.lock = threading.Lock()
        self.next = 0.0

    def get(self, path: str, accept: str) -> bytes | None:
        for attempt in range(4):
            with self.lock:
                wait = self.next - time.monotonic()
                self.next = max(self.next, time.monotonic()) + self.gap
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.http.get(path if path.startswith("http") else self.base + path, headers={"accept": accept})
            except httpx.HTTPError:
                time.sleep(2.0 ** attempt)
                continue
            if r.status_code == 200:
                return r.content
            if r.status_code in (429, 500, 502, 503, 504):
                after = r.headers.get("retry-after", "")
                time.sleep(min(float(after), 120.0) if after.replace(".", "", 1).isdigit() else 2.0 ** (attempt + 2))
                continue
            return None
        return None

    def glyph_image(self, crop: int) -> tuple[Any, str] | None:
        """(image as compared, its served URL) for a crop, or None when the site has no usable image."""
        from PIL import Image, UnidentifiedImageError

        raw = self.get(f"/atlas/characters/{es.public_id(crop)}", "application/json")
        if raw is None:
            return None
        try:
            meta = json.loads(raw)
        except ValueError:
            return None
        redrawn = (meta.get("revision") or 0) > 0 and meta.get("context_image") and meta.get("context_box") and meta.get("box")
        path = meta["context_image"] if redrawn else meta.get("image")
        if not path:
            return None
        body = self.get(path, "image/webp,image/*")
        if body is None:
            return None
        try:
            im = Image.open(io.BytesIO(body))
            im.load()
        except (UnidentifiedImageError, OSError):
            return None
        if redrawn:
            cut = crop_box_from_context(im, meta["context_box"], meta["box"])
            if cut is None:
                return None
            im = cut
        return im, str(meta.get("image") or path)


def stored(dino: Any, ink: Any, image: str) -> es.Glyph:
    """A glyph as the cache keeps it (float16 vector, 8-bit ink map), so fresh and cached glyphs compare alike."""
    import numpy as np

    d = np.asarray(dino, np.float32).astype(np.float16)
    peak = max(float(np.max(ink)), 1e-6)
    q = np.round(np.asarray(ink, np.float32) / peak * 255).astype(np.uint8)
    return glyph_from(d, q, image)


def glyph_from(dino16: Any, ink8: Any, image: str) -> es.Glyph:
    import numpy as np

    ink = ink8.astype(np.float32)
    norm = float(np.linalg.norm(ink))
    return es.Glyph(dino16.astype(np.float32), ink / norm if norm > 1e-6 else ink, image)


class GlyphCache:
    """Glyph vectors by `crop:revision:cut`, kept in one .npz between builds, with the keys the site had no image for."""

    def __init__(self, path: Path | None):
        self.path = path
        self.items: dict[str, es.Glyph] = {}
        self.raw: dict[str, tuple[Any, Any]] = {}
        self.failed: set[str] = set()
        self.dirty = False
        if path and path.exists():
            import numpy as np

            z = np.load(path, allow_pickle=False)
            for key, dino, ink, image in zip(z["keys"], z["dino"], z["ink"], z["image"]):
                self.raw[str(key)] = (dino, ink)
                self.items[str(key)] = glyph_from(dino, ink, str(image))
            if "failed" in z.files:
                self.failed = {str(k) for k in z["failed"]}

    def add(self, key: str, dino: Any, ink: Any, image: str) -> None:
        import numpy as np

        g = stored(dino, ink, image)
        peak = max(float(np.max(ink)), 1e-6)
        self.raw[key] = (np.asarray(dino, np.float32).astype(np.float16), np.round(np.asarray(ink, np.float32) / peak * 255).astype(np.uint8))
        self.items[key] = g
        self.dirty = True

    def fail(self, key: str) -> None:
        self.failed.add(key)
        self.dirty = True

    def prune(self, keep: set[str]) -> None:
        for key in [k for k in self.items if k not in keep]:
            del self.items[key], self.raw[key]
            self.dirty = True
        if self.failed - keep:
            self.failed &= keep
            self.dirty = True

    def save(self) -> None:
        """Write the cache when it changed; an unchanged cache keeps its file byte for byte."""
        import numpy as np

        if not self.path or not self.dirty:
            return
        keys = sorted(self.items)
        buf = io.BytesIO()
        np.savez_compressed(
            buf,
            keys=np.array(keys, dtype=str),
            dino=np.stack([self.raw[k][0] for k in keys]) if keys else np.zeros((0, 768), np.float16),
            ink=np.stack([self.raw[k][1] for k in keys]) if keys else np.zeros((0, 4096), np.uint8),
            image=np.array([self.items[k].image for k in keys], dtype=str),
            failed=np.array(sorted(self.failed), dtype=str),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(buf.getvalue())
        tmp.replace(self.path)
        self.dirty = False


def glyphs_for(requests: dict[str, dict[str, dict[str, int]]], atlas: Atlas, cache: GlyphCache, site: Site,
               max_fetch: int = MAX_FETCH, log=print) -> dict[int, es.Glyph]:
    """Vectors for every requested crop: cached ones as they are, up to `max_fetch` others fetched and embedded."""
    wanted: set[int] = set()
    for per_ed in requests.values():
        for chars in per_ed.values():
            wanted.update(chars.values())
    key = {cid: f"{cid}:{atlas.version.get(cid, '0:0')}" for cid in wanted}
    cache.prune(set(key.values()))
    missing = sorted(cid for cid in wanted if key[cid] not in cache.items and key[cid] not in cache.failed)
    log(f"{len(wanted):,} glyphs compared, {len(wanted) - len(missing):,} cached or without an image, {len(missing):,} to fetch")
    if len(missing) > max_fetch:
        log(f"  fetching {max_fetch:,} now; the rest wait for the next run")
        missing = missing[:max_fetch]
    if missing:
        import numpy as np
        import timm
        import torch

        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = timm.create_model(MODEL, pretrained=True, num_classes=0).to(device).eval()
        transform = timm.data.create_transform(**timm.data.resolve_model_data_config(model), is_training=False)
        started = time.monotonic()

        def one(cid: int) -> tuple[int, Any]:
            try:
                got = site.glyph_image(cid)
                normed = ink_normalize(got[0]) if got else None
            except Exception as exc:  # noqa: BLE001 -- one bad crop must not end the run
                log(f"  crop {es.public_id(cid)}: {exc!r}")
                return cid, None
            return cid, (normed[0], normed[1], got[1]) if normed else None

        def embed(batch: list[tuple[int, Any]]) -> None:
            with torch.no_grad():
                feats = model(torch.stack([transform(v[0]) for _, v in batch]).to(device)).float().cpu().numpy()
            feats /= np.maximum(np.linalg.norm(feats, axis=1, keepdims=True), 1e-6)
            for (cid, v), vec in zip(batch, feats):
                cache.add(key[cid], vec, v[1], v[2])

        pending: list[tuple[int, Any]] = []
        done = 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            for cid, value in pool.map(one, missing):
                done += 1
                if value is None:
                    cache.fail(key[cid])
                else:
                    pending.append((cid, value))
                if len(pending) >= 64:
                    embed(pending)
                    pending = []
                if done % SAVE_EVERY == 0:
                    if pending:
                        embed(pending)
                        pending = []
                    cache.save()
                    log(f"  {done:,} of {len(missing):,} fetched ({time.monotonic() - started:.0f} s)")
        if pending:
            embed(pending)
        log(f"  {len(missing) - sum(key[c] in cache.failed for c in missing):,} usable of {len(missing):,}")
    cache.save()
    return {cid: cache.items[key[cid]] for cid in wanted if key[cid] in cache.items}


# ---------------------------------------------------------------------------------------------------


def content_digest(doc: dict[str, Any]) -> str:
    body = {k: v for k, v in doc.items() if k != "generated_at"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def write_document(doc: dict[str, Any], out: Path) -> bool:
    """Write `doc`; an unchanged build keeps the earlier file byte for byte. True when the file changed."""
    doc = {**doc, "digest": content_digest(doc)}
    if out.exists():
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old = {}
        if old.get("digest") == doc["digest"]:
            return False
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["local", "cloud"], default="local", help="local mirror or D1 (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN)")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="atlas.sqlite for --source local")
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="edition-stemma.json; an existing one is kept when nothing changed")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="glyph vector cache (.npz)")
    ap.add_argument("--no-visual", action="store_true", help="skip the glyph comparison (stage 2)")
    ap.add_argument("--site", default=SITE)
    ap.add_argument("--max-fetch", type=int, default=MAX_FETCH, help="glyphs fetched in one run")
    args = ap.parse_args()

    started = time.monotonic()
    reader = LocalReader(args.db) if args.source == "local" else cloud_reader()
    atlas = Atlas(reader, args.sources)
    build = es.plan(atlas.editions)
    glyphs = {} if args.no_visual else glyphs_for(build.requests, atlas, GlyphCache(args.cache), Site(args.site), args.max_fetch)
    doc = {
        "generated_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        **es.assemble(build, atlas.editions, atlas.head_of, glyphs),
    }
    changed = write_document(doc, args.out)
    s1 = doc["stage1"]
    print(f"{'Wrote' if changed else 'Unchanged'} {args.out}: {len(s1['works'])} works, {len(s1['editions'])} editions, "
          f"{len(doc['stage3'])} multi-edition works, {len(doc['stage2'])} compared by glyph ({time.monotonic() - started:.0f} s)")


if __name__ == "__main__":
    main()
