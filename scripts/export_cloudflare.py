"""Publish a consistent, path-free catalogue snapshot for the Cloudflare viewer.

This writes deployment inputs only. It never changes the review dataset or uploads
anything. Review events collected on Cloudflare live in a separate D1 journal.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import export_character_variants
from catalogue_schema import schema
from PIL import Image

from glyph_atlas import (
    ainu_geometry,
    export_lock,
    images,
    ngrams,
    page_sources,
    refs,
    registry,
    style,
    tone,
    withdrawn,
)
from glyph_atlas.corpus.api import PROXYABLE, CorpusAPI
from glyph_atlas.credit_line import credit_line
from glyph_atlas.page_cut import page_frame
from glyph_atlas.review import atlas, characters, collection, corpus_source, ledger
from glyph_atlas.review.context_suggestions import context_guesses
from glyph_atlas.review.media import MediaCache
from glyph_atlas.review.request_cache import lookup_scope
from glyph_atlas.review.store import Store

#: The columns a publication writes into `units`, by name: the table has columns no publication fills.
UNIT_COLUMNS = ("id,origin,character,family,visual_group,production,category,state,revision,quiz,priority,shuffle,"
                "data,snapshot,context,visual,document,style")


#: What a crop's record holds about its cut: kept from an earlier run of a resumed export while the
#: crop's image is the same, since the images they describe are already packed. `tone` and `image_size`
#: (`glyph_atlas.tone`) are what the site paints in the crop's place until its image arrives.
CUT_KEYS = ("context_image", "context", "context_box", "context_basis", "line", "source_scale", "crop_editable", "crop_box",
            "tone", "image_size")


def encoded(value):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if re.search(r"/home/[^/\s\"]+", text):
        raise ValueError("A public snapshot contains a local home path")
    return text


class Packs:
    """Immutable image packs let publication upload thousands of crops in a few PUTs."""
    def __init__(self, output, db):
        self.output, self.db = output, db
        self.file = None
        # Numbered past every pack the catalogue names, on disk or not: an earlier run's packs may be
        # deleted once published, and a new pack under one of their names would put new bytes under
        # the rows still pointing into it.
        names = {p.name for p in output.glob("pack-*.bin")} | {o for o, in db.execute("SELECT DISTINCT object FROM media")}
        self.index = max([int(m[1]) for n in names if (m := re.fullmatch(r"pack-(\d+)\.bin", n))], default=0)
        # A run killed after committing rows whose bytes never reached the pack leaves them past its end;
        # they go, so their images are packed again. A pack gone from disk was published and deleted, and
        # its rows stay.
        for name, in db.execute("SELECT DISTINCT object FROM media").fetchall():
            if (output / name).exists():
                db.execute("DELETE FROM media WHERE object=? AND offset+size>?", (name, (output / name).stat().st_size))
        db.commit()
        self.seen = {r[0] for r in db.execute("SELECT key FROM media")}

    def add(self, key, path, content_type="image/webp"):
        if key in self.seen:
            return
        if self.file is None or self.file.tell() >= 32 * 1024**2:
            if self.file:
                self.file.close()
            self.index += 1
            self.name = f"pack-{self.index:04}.bin"
            self.file = (self.output / self.name).open("wb")
        # The row goes in only once the bytes are in the pack. A copy that fails partway is cut off the
        # pack, so the next image starts where this one did and no row points at bytes it lacks.
        offset = self.file.tell()
        try:
            with path.open("rb") as source:
                shutil.copyfileobj(source, self.file, 1024 * 1024)
        except BaseException:
            self.file.seek(offset)
            self.file.truncate()
            raise
        self.db.execute("INSERT INTO media VALUES(?,?,?,?,?)",
                        (key, self.name, offset, self.file.tell() - offset, content_type))
        self.seen.add(key)

    def read(self, key):
        """The bytes of a packed image, or None when its pack is no longer in the export."""
        row = self.db.execute("SELECT object,offset,size FROM media WHERE key=?", (key,)).fetchone()
        path = self.output / row[0] if row else None
        if path is None or not path.exists():
            return None
        if self.file and not self.file.closed:
            self.file.flush()
        with path.open("rb") as handle:
            handle.seek(row[1])
            data = handle.read(row[2])
        return data if len(data) == row[2] else None

    def sync(self):
        """Put the open pack's bytes on disk. Call it before committing rows that point into the pack."""
        if self.file and not self.file.closed:
            self.file.flush()
            os.fsync(self.file.fileno())

    def close(self):
        if self.file:
            self.sync()
            self.file.close()


def image_tone(packs, media, url):
    """The crop's `tone` and `image_size` (`glyph_atlas.tone`), read from the image as the export packed
    it, or cut again when its pack has gone."""
    key = url.rsplit("/", 1)[-1].removesuffix(".webp")
    packed = packs.read(key)
    return tone.crop_tone(io.BytesIO(packed) if packed is not None else media.materialize(key))


#: Crops an export reads on the GPU without a store; more than this and a missing store is a mistake.
UNSTORED_READS = 1000


def main_checkout(root: Path = images.REPO_ROOT) -> Path:
    """The checkout a worktree belongs to, which holds the caches and models git ignores, or `root` itself."""
    link = root / ".git"
    if link.is_file():
        # A worktree's .git file names <main checkout>/.git/worktrees/<name>.
        held = (root / link.read_text(encoding="utf-8").removeprefix("gitdir:").strip()).resolve()
        if held.parent.name == "worktrees" and held.parents[1].name == ".git":
            return held.parents[2]
    return root


def share_main_checkout(root: Path = images.REPO_ROOT) -> None:
    """Point a worktree's export at the main checkout's cache, and at its models where the worktree has
    none. A variable already set is kept."""
    main = main_checkout(root)
    if main == root:
        return
    if not os.environ.get(images.ENV_CACHE):
        os.environ[images.ENV_CACHE] = str(main / "cache")
    for name, path in (("ATLAS_OCR_MODEL_DIR", "cache/models/ndlkotenocr-lite"),
                       ("ATLAS_CLASSIFIER_MODEL", "models/classifier/artifacts/classifier.onnx")):
        if not os.environ.get(name) and not (root / path).exists():
            os.environ[name] = str(main / path)


def suggestion_cache() -> Path:
    """The folder of the suggestion stores: under `$GLYPH_ATLAS_CACHE`, or the main checkout's `cache/`."""
    cache = images.cache_root() if os.environ.get(images.ENV_CACHE) else main_checkout() / "cache"
    return cache / "cloudflare-suggestions"


def open_readings(path: Path) -> sqlite3.Connection:
    """The store of one model signature's readings, a row an image, made if it is absent. Each write
    commits by itself, so exports running at once share it and one stopped midway keeps what it wrote."""
    path.parent.mkdir(parents=True, exist_ok=True)
    readings = sqlite3.connect(path, timeout=60, isolation_level=None)
    # Switching a new file to WAL ignores the timeout when another export is switching it too.
    for attempt in range(100):
        try:
            readings.execute("PRAGMA journal_mode=WAL")
            break
        except sqlite3.OperationalError:
            if attempt == 99:
                raise
            time.sleep(0.05)
    readings.execute("PRAGMA synchronous=NORMAL")
    readings.execute("CREATE TABLE IF NOT EXISTS readings (key TEXT PRIMARY KEY, result TEXT NOT NULL)")
    return readings


def read_crops(db, media, new_store=False):
    """Store image-only OCR for every crop; a publication never ships a crop unread.

    A crop read by other models than the current ones is read again, so one publication never
    mixes models. Results are cached per image and model signature. Every result, stored or
    cached, is put in the current `rank` order. Without a store for the current models, more than
    `UNSTORED_READS` crops are read only with `new_store`.
    """
    from glyph_atlas.review.suggestions import Recognizer, rank, supports_script

    model = Recognizer()
    if not model.engines or any(engine["provider"] != "CUDAExecutionProvider" for engine in model.engines):
        raise RuntimeError("Reading crops for publication requires the configured CUDA models")
    current = encoded(model.engines)
    unavailable = encoded({"status": "unavailable", "candidates": []})
    rows = []
    for identity, raw, visual, category in db.execute("SELECT id,data,visual,category FROM units WHERE origin='local'").fetchall():
        data = json.loads(raw)
        stored = json.loads(visual)
        raw_script = data.get("script")
        script = raw_script if raw_script and raw_script != "unknown" else category
        if not supports_script(script):
            if stored.get("status") != "unavailable" or stored.get("candidates"):
                db.execute("UPDATE units SET visual=? WHERE id=?", (unavailable, identity))
            continue
        if stored.get("status") != "ready" or encoded(stored.get("engines")) != current:
            rows.append((identity, raw))
        elif (ranked := rank(stored["candidates"], stored.get("votes", []))) != stored["candidates"]:
            db.execute("UPDATE units SET visual=? WHERE id=?", (encoded({**stored, "candidates": ranked}), identity))
    db.commit()
    if not rows:
        return
    signature = hashlib.sha256(json.dumps(model.engines, sort_keys=True).encode()).hexdigest()[:16]
    store = suggestion_cache() / f"{signature}.sqlite"
    if not store.is_file() and len(rows) > UNSTORED_READS and not new_store:
        raise SystemExit(f"no saved suggestions at {store}: {len(rows)} crops would be read on the GPU. Point "
                         f"{images.ENV_CACHE} at the cache that holds them, or, if the models are new, pass "
                         "--new-store. Go on with this export with --resume, leaving out --pages")
    readings = open_readings(store)
    print(encoded({"stage": "image-suggestions", "total": len(rows)}), flush=True)
    for index, (identity, raw) in enumerate(rows):
        image = json.loads(raw)["image"]
        key = image.rsplit("/", 1)[-1].removesuffix(".webp")
        saved = readings.execute("SELECT result FROM readings WHERE key=?", (key,)).fetchone()
        if saved:
            result = json.loads(saved[0])
            result["candidates"] = rank(result["candidates"], result.get("votes", []))
        else:
            with Image.open(media.materialize(key)) as picture:
                result = model.read(picture.convert("RGB"))
            result.update(input_image=image, verified=False)
            readings.execute("INSERT OR REPLACE INTO readings VALUES (?,?)", (key, encoded(result)))
        db.execute("UPDATE units SET visual=? WHERE id=?", (encoded(result), identity))
        if index % 500 == 0:
            db.commit()
            print(encoded({"stage": "image-suggestions", "done": index}), flush=True)
    readings.close()
    db.commit()


PRIVATE_STATUS = frozenset({"root", "output", "path", "disk_free_bytes", "error", "errors"})


def public_status(value):
    """What the site may show of a collector's status: no local paths, disk space or error text, and
    `status` as a publication snapshot, never a stale claim that a collector is running."""
    if isinstance(value, dict):
        return {k: ("snapshot" if k == "status" else public_status(v)) for k, v in value.items()
                if k not in PRIVATE_STATUS}
    if isinstance(value, list):
        return [public_status(v) for v in value]
    return value


def page_fields(page) -> dict:
    """What a crop shows of its page: the page number, seq + 1, and the page's 0-based position."""
    return {"page_number": page.seq + 1 if page else None, "page_index": page.seq if page else None}


#: The longer side of a hosted page photograph, the size the page view asks an IIIF service for
#: (`PAGE_IMAGE` in the Worker's `routes/crop.ts`), and its WebP quality: the holders' files are JPEGs
#: already, and at 80 a 2390 x 2000 page is about 0.7 MB where 90 gives 1.2 MB.
PAGE_PHOTO_EDGE = 3000
PAGE_PHOTO_QUALITY = 80


def page_record(page, doc, crops, catalogue=None, photo=None) -> dict:
    """A page as the page view shows it (0078): its book, number and size in the page pixels boxes are
    given in, its IIIF image service, where it can be opened at its source (`page_sources`), its
    credit and the ids of its crops in reading order. `photo` is the site's own copy of the page image,
    which a page no service serves is shown from; a page without one has no such field. The pages
    before and after it are the publisher's to name, which knows every page of the book the site holds
    (`atlas3/publish.py`)."""
    rights = doc.image_rights if doc else None
    service = images.service_of(page.image or "")
    return {"id": page.id, "document": page.document_id, "title": doc.title if doc else None,
            "page_number": page.seq + 1, "width": page.width, "height": page.height, "service": service,
            **page_sources.page_sources(doc.source_refs if doc else None, page.canvas, service, catalogue),
            "holder": doc.holder if doc else None, "licence": str(rights.licence) if rights else None,
            "attribution": credit_line(rights.attribution) if rights else None, "rights_url": rights.evidence if rights else None,
            **({"photo": photo} if photo else {}),
            "crops": crops}


def page_file(page) -> Path | None:
    """The cached file of a page image: the one its checksum names, else the one held under its URL."""
    if page.sha256:
        for candidate in sorted((images.images_root() / page.sha256[:2]).glob(f"{page.sha256}.*")):
            if candidate.is_file():
                return candidate
    return images.path_for(page.image) if page.image else None


class PagePhotos:
    """What gives a page its hosted photograph: the URL of the whole page image as the site serves it,
    packed with the crops, or None.

    A page has one when its document is not opted out (`host_pages: false` or `unhosted_pages`), its
    document's image licence lets the site serve crops of it, and the file is in the image cache.
    Pages whose image is not cached fall back to their IIIF service when one is recorded.
    """

    def __init__(self, media, packs, unhosted=None, unhosted_sources=None):
        self.media, self.packs = media, packs
        self.unhosted = registry.unhosted_documents() if unhosted is None else frozenset(unhosted)
        self.unhosted_sources = registry.unhosted_sources() if unhosted_sources is None else frozenset(unhosted_sources)
        self._eligible = {}

    def eligible(self, page, doc) -> bool:
        """Whether `page` receives a hosted page photograph in this export."""
        if (page is None
                or doc is None
                or registry.is_page_hosting_opted_out(
                    page.document_id,
                    unhosted=self.unhosted,
                    unhosted_source_ids=self.unhosted_sources,
                )
                or not doc.image_rights
                or str(doc.image_rights.licence) not in PROXYABLE):
            return False
        cache_key = (page.id, page.document_id, page.sha256, page.image)
        if cache_key not in self._eligible:
            self._eligible[cache_key] = page_file(page) is not None
        return self._eligible[cache_key]

    def __call__(self, page, doc):
        if not self.eligible(page, doc):
            return None
        path = page_file(page)
        if path is None:
            return None
        # The key names the document, so withdrawing one document never takes the photograph of another
        # that was photographed from the same file.
        url = self.media.local(path, edge=PAGE_PHOTO_EDGE, quality=PAGE_PHOTO_QUALITY, scope=page.document_id)
        key = url.rsplit("/", 1)[-1].removesuffix(".webp")
        self.packs.add(key, self.media.materialize(key))
        return url

    def sync(self):
        """Put the photographs' bytes on disk, before the rows that name them are committed."""
        self.packs.sync()


def anchor_precut(cut, page, box) -> None:
    """Anchor a separately stored thumbnail to its hosted scan in full-page coordinates."""
    cut.pop("context_basis", None)
    cut.pop("crop_box", None)
    cut.update(context=False, crop_editable=False, context_image=None, context_box=None, source_scale=[1, 1])
    if (box is None or box.x < 0 or box.y < 0 or box.w <= 0 or box.h <= 0
            or box.x + box.w > page.width or box.y + box.h > page.height):
        return
    cut.update(context=True, crop_editable=True, context_basis="page_photo", crop_box=box.model_dump())


def page_rows(db, published, units, pages, documents, photo=None, alone=()):
    """Rewrite `pages` from the ids of the crops `published`: a page appears once one of its crops does.
    `photo` gives a page its hosted photograph (`PagePhotos`). The pages named in `alone` appear without a
    crop, for their picture; a page of them that holds none is marked `page_only`."""
    held = defaultdict(list, {page_id: [] for page_id in alone})
    for identity in published:
        unit = units.get(identity)
        if unit is not None and unit.page_id in pages:
            held[unit.page_id].append(unit)
    db.execute("DELETE FROM pages")
    catalogue = page_sources.catalogue_urls((d, doc.source_refs, doc.meta) for d, doc in documents.items())
    for page_id, own in held.items():
        page = pages[page_id]
        crops = [u.id for u in sorted(own, key=lambda u: (u.line_id or "", u.seq if u.seq is not None else -1, u.id))]
        doc = documents.get(page.document_id)
        record = page_record(page, doc, crops, catalogue.get(page.document_id), photo(page, doc) if photo else None)
        if not crops:
            record["page_only"] = True
        db.execute("INSERT INTO pages VALUES (?,?,?)", (page.id, page.document_id, encoded(record)))
    if photo:
        photo.sync()
    db.commit()


#: The store's tables whose rows belong to a page, a line or a unit; the others are copied whole.
PAGED = ("units", "lines", "events", "revisions", "revision_bases", "imported_records")


def freeze_pages(source: Path, target: Path, pages: set[str]) -> None:
    """Copy the store at `source` to `target` with the units, lines and reviews of `pages` alone.

    The copy is a store of its own: the same tables, the rows of the chosen pages with their revisions
    and review events, their imported page records and every imported document record (a book's link
    to its holder's catalogue depends on which other books share it). It is read in one transaction,
    so a store that is being written gives one consistent state, and it takes its name only when it is
    whole. A page the store has nothing of stops the export.
    """
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    dst = sqlite3.connect(part.resolve().as_uri(), uri=True, isolation_level=None)
    try:
        dst.execute("ATTACH ? AS src", (source.resolve().as_uri() + "?mode=ro",))
        dst.execute("BEGIN")
        for name, sql in dst.execute("SELECT name, sql FROM src.sqlite_master WHERE type='table' "
                                     "AND name NOT LIKE 'sqlite_%'").fetchall():
            dst.execute(sql)
            if name not in PAGED:
                dst.execute(f"INSERT INTO main.{name} SELECT * FROM src.{name}")
        dst.execute("CREATE TEMP TABLE chosen(id TEXT PRIMARY KEY)")
        dst.executemany("INSERT OR IGNORE INTO chosen VALUES(?)", ((page,) for page in pages))
        for name in ("lines", "units"):
            dst.execute(f"INSERT INTO main.{name} SELECT * FROM src.{name} WHERE page_id IN (SELECT id FROM chosen)")
        dst.execute("INSERT INTO main.imported_records SELECT * FROM src.imported_records "
                    "WHERE table_name='pages' AND id IN (SELECT id FROM chosen)")
        documents = {json.loads(data)["document_id"] for data, in dst.execute(
            "SELECT data FROM main.imported_records WHERE table_name='pages'")}
        documents |= {d for d, in dst.execute("SELECT DISTINCT document_id FROM main.units WHERE document_id IS NOT NULL")}
        dst.execute("CREATE TEMP TABLE targets(id TEXT PRIMARY KEY)")
        dst.execute("INSERT INTO targets SELECT id FROM chosen")
        dst.executemany("INSERT OR IGNORE INTO targets VALUES(?)", ((document,) for document in documents))
        for name in ("lines", "units"):
            dst.execute(f"INSERT OR IGNORE INTO targets SELECT id FROM main.{name}")
            dst.execute("INSERT INTO main.imported_records SELECT * FROM src.imported_records "
                        f"WHERE table_name='{name}' AND id IN (SELECT id FROM main.{name})")
        dst.execute("INSERT INTO main.imported_records SELECT * FROM src.imported_records WHERE table_name='documents'")
        found = {page for page, in dst.execute("SELECT page_id FROM main.units UNION SELECT page_id FROM main.lines "
                                               "UNION SELECT id FROM main.imported_records WHERE table_name='pages'")}
        if pages - found:
            raise SystemExit(f"{len(pages - found)} of the {len(pages)} pages are not in {source}, "
                             f"for example {min(pages - found)}; nothing exported")
        for name in ("events", "revisions", "revision_bases"):
            dst.execute(f"INSERT INTO main.{name} SELECT * FROM src.{name} WHERE target_id IN (SELECT id FROM targets)")
        for sql, in dst.execute("SELECT sql FROM src.sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall():
            dst.execute(sql)
        dst.execute("COMMIT")
    finally:
        dst.close()
    part.replace(target)


def freeze(dataset: Path, frozen: Path, pages: set[str] | None = None) -> None:
    """Copy what the export reads of `dataset` to `frozen`, so the dataset can change while it runs.

    With `pages`, the review store is copied for those pages alone (`freeze_pages`), and the export
    publishes their crops and nothing else of the dataset.
    """
    # SQLite backup includes the WAL atomically; readers never copy a live WAL piecemeal.
    if pages is not None and not (dataset / "review.sqlite").exists():
        raise SystemExit(f"{dataset} has no review store to take pages from; nothing exported")
    for name in ("review.sqlite", "feedback-receipts.sqlite"):
        if not (dataset / name).exists():
            continue
        if pages is not None and name == "review.sqlite":
            freeze_pages(dataset / name, frozen / name, pages)
            continue
        with sqlite3.connect(dataset / name) as src, sqlite3.connect(frozen / name) as dst:
            src.backup(dst)
    # The crop geometry flags (`glyph_atlas.ainu_geometry`) are read beside the tables they describe.
    for path in [*dataset.glob("*.parquet"), *dataset.glob(ainu_geometry.FILE)]:
        shutil.copy2(path, frozen / path.name)


def character_layer(db, corpus):
    """Write the character reference (`characters`, `aliases`), over a gigabyte whatever the crops."""
    # Keyed as the character layer keys a row, so a sequence it holds (𛂞 + U+3099) is counted too.
    counts = Counter({refs.to_code_point(char): n for char, n in db.execute(
        "SELECT character,count(*) FROM units GROUP BY character") if char})
    print(encoded({"stage": "characters"}), flush=True)
    live_counts = {row["char"]: corpus._count_row(row["char"], row) for row in corpus.index.characters()}
    # The derived forms reach the site through export_character_variants.py, never through a collection.
    export_character_variants.fill(db, derived=False)
    db.execute("DELETE FROM characters")
    db.execute("DELETE FROM aliases")
    exported = {row.code_point for row in refs.characters()}
    rows = refs.characters() + [
        row for code_point in sorted(counts, key=refs._point_order)
        if code_point not in exported and (row := refs.character(code_point)) is not None
    ]
    for row in rows:
        info = characters._row(row, counts)
        info["origin"] = refs.origin_of(row.code_point)
        info["candidates"] = characters.candidate_summary(row.char, live=live_counts.get(row.char),
                                                           local=counts.get(row.code_point, 0))
        info["kind"] = characters.kind_of(row)
        info["default_scope"] = "grapheme" if info["candidates"].get("requires_family_scope") else info["default_scope"]
        detail = {**info, "alias": row.alias, "category": row.category,
                  "confusables": [characters.to_row(refs.character(cp)) for cp in row.confusables],
                  "characters": [characters.form_row(r, counts) for cp in characters._forms(row.code_point)
                                 if (r := refs.character(cp))],
                  "derived": [characters._row(r, counts) for cp in refs.derived(row.char)
                              if (r := refs.character(cp))],
                  "expansions": characters._expansions(row, counts, expand="none"),
                  "visual_analysis": characters.visual_families.family_analysis(row.code_point)}
        db.execute("INSERT INTO characters VALUES (?,?,?,?,?)",
                   (row.code_point, row.char, row.name or "", encoded(info), encoded(detail)))
        aliases = {row.char: 0, row.code_point.lower(): 0}
        # A hiragana is found by the kanji it is the cursive of (の by 乃); a katakana is written from
        # part of a kanji (ミ from 三), which a reader searching 三 is not asking for.
        cursive = [e["char"] for e in info["origin"] if e["field"] == "平仮名字源"]
        for value in [*row.readings, *row.jibo, *cursive]:
            aliases.setdefault(refs.to_hiragana(value), 4)
        if row.ligature:
            for value in [row.ligature.reading, refs.from_code_points(row.ligature.components)]:
                if value:
                    aliases[refs.to_hiragana(value)] = 1
        for value, rank in aliases.items():
            db.execute("INSERT OR REPLACE INTO aliases VALUES (?,?,?)", (value, row.code_point, rank))


def drop_reference(db, output):
    """Leave no character reference or catalogue.sql of an earlier full export beside crops written since."""
    db.execute("DELETE FROM characters")
    db.execute("DELETE FROM aliases")
    (output / "catalogue.sql").unlink(missing_ok=True)


def in_page_order(items, units):
    """`items` page by page. The listing shuffles its crops, and only a few decoded page images are held
    at once, so cutting in its order decodes a whole page again for almost every crop."""
    return sorted(items, key=lambda item: units[item["id"]].page_id or "")


def export(dataset: Path, output: Path, *, resume=False, pages: set[str] | None = None,
           provenance: dict[str, str] | None = None, crops_only=True,
           new_store=False):
    output.mkdir(parents=True, exist_ok=resume)
    lock = export_lock.hold(output)  # noqa: F841 -- held while the export writes
    frozen = output / "source"
    fresh = not frozen.exists()
    frozen.mkdir(exist_ok=resume)
    if fresh:
        freeze(dataset, frozen, pages)
    elif pages is not None:
        raise SystemExit(f"{frozen} is already copied; --pages chooses what a new export copies")
    if (dataset / "review.sqlite").exists() and not (frozen / "review.sqlite").exists():
        raise SystemExit(f"the copy in {frozen} was never finished; delete {output} and start again")
    store = Store(frozen, exporting=True)
    media = MediaCache(corpus_root=Path("work"))
    corpus = CorpusAPI("work", "work/corpus-index", autobuild=False)
    corpus_source.connect(corpus)
    api = atlas.router(store, media=media)
    endpoints = {r.path: r.endpoint for r in api.routes if "GET" in r.methods}
    db = sqlite3.connect(output / "catalogue.sqlite")
    schema(db)
    packs = Packs(output, db)
    page_photos = PagePhotos(media, packs)
    with lookup_scope():
        existing = {r[0] for r in db.execute("SELECT id FROM units")}
        listing = endpoints["/atlas"](limit=10**7)
        units = {unit.id: unit for unit, revision in store.unit_snapshot()}
        if pages is not None and (stray := {unit.page_id for unit in units.values()} - pages):
            raise SystemExit(f"the copy holds units of {len(stray)} pages that were not chosen, for example "
                             f"{min(map(str, stray))}; nothing exported")
        neighbors = defaultdict(list)
        for unit in units.values():
            if unit.line_id:
                neighbors[unit.line_id].append(unit)
        pages = store.pages()
        documents = {d.id: d for d in store.documents()}
        lines = {}
        counts = Counter()
        print(encoded({"stage": "local-crops", "total": len(listing["items"])}), flush=True)
        for i, item in enumerate(in_page_order(listing["items"], units)):
            # A crop's form is the site's ledger's, which the Worker adds to the record it serves.
            item = dict(item)
            item.pop("form", None)
            unit = units[item["id"]]
            page = pages.get(unit.page_id)
            doc = documents.get(unit.document_id or (page.document_id if page else None))
            if (not doc or doc.id in withdrawn.documents() or not doc.image_rights
                    or str(doc.image_rights.licence) not in PROXYABLE):
                db.execute("DELETE FROM units WHERE id=?", (item["id"],))
                continue
            # A crop an earlier run wrote keeps what was cut for it (its images, their boxes, its reading
            # by the crop models) while its image is unchanged; the rest of its record is written anew,
            # so a resumed export publishes the same record a fresh one would.
            cut = visual = None
            if item["id"] in existing:
                data, stored = db.execute("SELECT data,visual FROM units WHERE id=?", (item["id"],)).fetchone()
                earlier = json.loads(data)
                if earlier.get("image") == item["image"]:
                    # If a previously kept crop relied on a hosted page photo (no per-crop cutout) and its
                    # page is no longer eligible for page hosting, recut so it receives a cutout.
                    if earlier.get("context_image") is not None or page_photos.eligible(page, doc):
                        cut = {key: earlier[key] for key in CUT_KEYS if key in earlier}
                    visual = json.loads(stored)
                else:
                    # A crop whose box moved since the earlier run (a reviewer redrew it) is cut again from
                    # its new box, which is a new image and a new crop version.
                    db.execute("DELETE FROM units WHERE id=?", (item["id"],))
                    existing.discard(item["id"])
            if unit.line_id not in lines:
                lines[unit.line_id] = store.line(unit.line_id) if unit.line_id else None
            line = lines[unit.line_id]
            key = item["image"].rsplit("/", 1)[-1].removesuffix(".webp")
            hosted_page = page_photos.eligible(page, doc)
            spec = None
            if cut is None:
                spec = media.descriptor(key)
                path = media.roots[spec["source"]] / spec["path"]
                box = spec["box"]
                if box and page:
                    page_frame({"id": page.id, "width": page.width, "height": page.height})
                # Hosted pages serve their single packed page photograph as the crop's context view,
                # avoiding ~25-50x duplicated 960x1280 context cutouts per dense page. Unhosted pages
                # keep per-crop context cutouts.
                cut = {"context_image": None if hosted_page else media.local(path, box, context=True),
                       "context": bool(box), "context_box": None,
                       **({"context_basis": "page_photo"} if hosted_page and box else {}),
                       "line": None, "source_scale": [1, 1], "crop_editable": bool(box)}
                if box:
                    if not hosted_page:
                        with Image.open(path) as picture:
                            left, top, right, bottom = atlas.crop_bounds(picture, box, context=True)
                        cut["context_box"] = {"x": left, "y": top, "w": right-left, "h": bottom-top}
                    cut["crop_box"] = dict(zip(("x", "y", "w", "h"), box, strict=True))
                    cut["source_scale"] = [box[2]/unit.box.w, box[3]/unit.box.h]
                for url in {u for u in (item["image"], cut["context_image"]) if u}:
                    media_key = url.rsplit("/", 1)[-1].removesuffix(".webp")
                    packs.add(media_key, media.materialize(media_key))
            # A resumed export can reuse the thumbnail even when its placement has changed.
            if hosted_page and unit.crop_sha256 and not (spec or media.descriptor(key))["box"]:
                anchor_precut(cut, page, unit.box)
            if "tone" not in cut:
                cut.update(image_tone(packs, media, item["image"]))
            detail = {**item, "source": doc.title if doc else "", "text": line.text if line else "",
                      "page_number": page_fields(page)["page_number"], **cut}
            detail["licence"] = str(doc.image_rights.licence) if doc and doc.image_rights else None
            detail["holder"] = doc.holder if doc else None
            detail["attribution"] = credit_line(doc.image_rights.attribution)
            detail["rights_url"] = doc.image_rights.evidence
            # Full-resolution pages remain separate; the viewer can pan the hosted context
            # immediately without trying a local full-page endpoint.
            detail["full_page_available"] = False
            snapshot = {"character": item, "source_refs": doc.source_refs if doc else {},
                        "canvas": page.canvas if page else None,
                        "page_index": page_fields(page)["page_index"], "image_sha256": item["image_sha256"]}
            context = context_guesses(unit, line, neighbors.get(unit.line_id, []))
            # Filled by read_crops below, which also reads a kept crop again when its models changed.
            visual = visual or {"status": "unavailable", "candidates": []}
            cp = refs.to_code_point(item["label"])
            counts[cp] += 1
            # A label with no family is its own grapheme, so every named crop is one `family` lookup.
            family = atlas.grapheme_of(item["label"])
            db.execute(f"INSERT OR REPLACE INTO units({UNIT_COLUMNS}) VALUES ({','.join('?' * (UNIT_COLUMNS.count(',') + 1))})", (
                item["id"], "local", item["label"], family, None,
                item["production"], atlas.character_group(unit), item["state"], item["revision"],
                int(not atlas.repair_withheld(unit) and not ainu_geometry.out_of_quiz(item.get("geometry"))), atlas.review_priority(unit),
                int(hashlib.sha256(item["id"].encode()).hexdigest()[:7], 16),
                encoded(detail), encoded(snapshot), encoded(context), encoded(visual), doc.id,
                style.style_of(unit, page, doc)))
            if i % 500 == 0:
                packs.sync()
                db.commit()
                print(encoded({"stage": "local-crops", "done": i}), flush=True)
        packs.sync()
        page_rows(db, [i for i, in db.execute("SELECT id FROM units WHERE origin='local'")], units, pages, documents,
                  page_photos)
        # The claims made here, and those an action here names, go to the site's ledger, but none about a
        # crop of a withdrawn document; the site resolves their slots once they are there (`seal_cloudflare`).
        gone = withdrawn.documents()
        ranges = [withdrawn.corpus_range(document) for document in gone]

        def kept(subject):
            unit = units.get(subject)
            if unit is not None:
                page = pages.get(unit.page_id)
                return (unit.document_id or (page.document_id if page else None)) not in gone
            return not any(low <= subject < high for low, high in ranges)

        with store._connection() as source:
            ledger.copy_published(source, db, kept)
        db.commit()
        # Only runs whose crops were all published above are recorded.
        db.execute("DELETE FROM unit_ngrams")
        published = {i: ngrams.Written(*rest) for i, *rest in db.execute(
            "SELECT id,character,document,hand_order,shuffle FROM units WHERE origin='local'")}
        ngrams.record_runs(db, ngrams.adjacent_ngrams(units.values(), store.horizontal_lines()), published)
        db.commit()
        read_crops(db, media, new_store)
        if crops_only:
            drop_reference(db, output)
        else:
            character_layer(db, corpus)
        meta = {"catalogue": {k: v for k, v in listing.items() if k != "items"},
                "published_at": datetime.now(UTC).isoformat(),
                "corpus_index": json.loads(Path("work/corpus-index/index.json").read_text()),
                "collection": collection.status(Path("work").resolve()), "review_epoch": store.review_epoch()}
        for key, value in meta.items():
            db.execute("INSERT OR REPLACE INTO metadata VALUES (?,?)", (key, encoded(public_status(value))))
        if provenance:
            from glyph_atlas.field_locks import write_catalogue_provenance
            write_catalogue_provenance(db, provenance, preserve_existing=resume)
        db.commit()
    packs.close()
    if not crops_only:
        with (output / "catalogue.sql").open("w") as handle:
            for line in db.iterdump():
                if line not in {"BEGIN TRANSACTION;", "COMMIT;"} and not line.startswith("CREATE TRIGGER"):
                    handle.write(line + "\n")
    db.close()
    # The source backup contains private ingestion state and is never an upload input.
    print(encoded({"stage": "complete", "units": len(listing["items"]), "images": len(packs.seen)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--pages", type=Path, help="a file of page ids, one a line: export the crops of these pages alone")
    parser.add_argument("--cutter-version", default=None, help="optional cutter provenance version stamped in the catalogue")
    parser.add_argument("--ocr-version", default=None, help="optional OCR provenance version stamped in the catalogue")
    parser.add_argument("--style-version", default=None, help="optional style provenance version stamped in the catalogue")
    parser.add_argument("--crops-only", action=argparse.BooleanOptionalAction, default=True,
                        help="leave out the character reference and catalogue.sql, over 2 GB whatever the crops; "
                             "only seal_cloudflare.py and export_graphemes.py --catalogue read the reference")
    parser.add_argument("--new-store", action="store_true",
                        help="start a suggestion store for models that have none, reading every crop on the GPU")
    args = parser.parse_args()
    pages = {line.strip() for line in args.pages.read_text(encoding="utf-8-sig").splitlines() if line.strip()} if args.pages else None
    if args.pages and not pages:
        parser.error(f"{args.pages} names no page")
    share_main_checkout()
    from glyph_atlas.field_locks import default_stage_version
    provenance = {
        stage: default_stage_version(
            stage,
            tool="export-cloudflare",
            version=ver,
            source="scripts/export_cloudflare.py",
        )
        for stage, ver in (("cutter", args.cutter_version), ("ocr", args.ocr_version), ("style", args.style_version))
    }
    export(args.dataset, args.output, resume=args.resume, pages=pages, provenance=provenance,
           crops_only=args.crops_only, new_store=args.new_store)
