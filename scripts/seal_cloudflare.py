"""Seal public catalogue inputs into content-addressed objects and importable SQL."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

from catalogue_schema import require_reference
from cloudflare_schema import (
    CORPUS_COLUMNS,
    CORPUS_REFRESH,
    category_of,
    corpus_upsert,
    document_statements,
    page_upsert,
    schema,
)
from export_cloudflare import UNIT_COLUMNS, encoded

from glyph_atlas.ngrams import Run, ngram_statements
from glyph_atlas.review import ledger

IMMUTABLE = ("metadata", "characters", "aliases", "corpus_units", "media")
MEDIA_URL = re.compile(r"/atlas/media/([0-9a-f]{64})\.webp")


def crossing_packs(db, table="media") -> list[str]:
    """Packs in which two image rows share bytes. A pack written under the name of an earlier one
    that was deleted leaves both runs' rows pointing into it, and the earlier rows read the wrong bytes."""
    crossing, last = set(), (None, 0)
    for obj, offset, size in db.execute(f"SELECT object,offset,size FROM {table} ORDER BY object,offset"):
        if obj == last[0] and offset < last[1]:
            crossing.add(obj)
        last = (obj, max(offset + size, last[1]) if obj == last[0] else offset + size)
    return sorted(crossing)


def reviewed_baselines(db, corpus):
    """Carry reviewed identities and outstanding issues into the published baseline."""
    from glyph_atlas.corpus.api import CorpusAPI
    from glyph_atlas.review.corpus_reviews import CorpusReviews
    # Sealing reads the review journal and never creates one: with no journal there is nothing to carry.
    if not Path("work/corpus-index/reviews.sqlite").is_file():
        return {"applied": 0, "stale": 0}
    api = CorpusAPI("work", "work/corpus-index", autobuild=False)
    reviews = CorpusReviews(api)
    latest, baseline = reviews.latest(), reviews.baseline()
    applied, stale = 0, 0
    for identity in latest.keys() | baseline.keys():
        row = db.execute("SELECT object,offset,size,shuffle,style FROM corpus_units WHERE id=?", (identity,)).fetchone()
        if not row:
            continue
        with (corpus / row[0]).open("rb") as source:
            source.seek(row[1])
            original = json.loads(source.read(row[2]))
        current = reviews.overlay(original, latest.get(identity))
        if current["state"] == "stale":
            stale += 1
            continue
        written = current.get("written_character")
        if written:
            from glyph_atlas import refs
            # A character written with a mark is several code points; `grapheme` takes the whole sequence.
            own = " ".join(refs.to_code_points(written))
            current["grapheme"] = refs.grapheme(own) or own
        db.execute(f"INSERT OR REPLACE INTO units({UNIT_COLUMNS}) VALUES({','.join('?' * (UNIT_COLUMNS.count(',') + 1))})", (
            identity, "corpus", written, current.get("grapheme"),
            (current.get("visual_group") or {}).get("id"), current.get("production") or "unknown",
            category_of(current.get("label")),
            # Dealt in Quick review, as the Worker decides, when its image may be served and it names a character.
            current["state"], current["revision"], int(bool(current.get("proxyable") and written)), 1, row[3],
            encoded(current), encoded(original), "{}", "{}", None, row[4]))
        applied += 1
    return {"applied": applied, "stale": stale}


def seal(catalogue: Path, corpus: Path, output: Path, published: dict[str, tuple[str, int, int]] | None = None):
    """`published` holds the site's own row (object, offset, size) for image keys it already serves. An
    image whose pack is no longer on disk (deleted once uploaded) is published by reference to it, and
    one neither on disk nor among them is refused."""
    published = published or {}
    output.mkdir(parents=True, exist_ok=False)
    objects = output / "objects"
    objects.mkdir()
    db = sqlite3.connect(output / "atlas.sqlite")
    schema(db)
    db.execute("ATTACH DATABASE ? AS local_source", (str(catalogue / "catalogue.sqlite"),))
    db.execute("ATTACH DATABASE ? AS corpus_source", (str(corpus / "corpus.sqlite"),))
    for table in ("metadata", "characters", "aliases", "units"):
        # By name: `table_info` leaves out generated columns (`style_order`), which take no value.
        columns = ",".join(row[1] for row in db.execute(f"PRAGMA table_info({table})"))
        db.execute(f"INSERT INTO {table}({columns}) SELECT {columns} FROM local_source.{table}")
    # The pages the sealed crops were cut from (0078); an export made before them has none.
    if db.execute("SELECT 1 FROM local_source.sqlite_master WHERE name='pages'").fetchone():
        db.execute("INSERT INTO pages SELECT * FROM local_source.pages WHERE id IN "
                   "(SELECT json_extract(data,'$.page_id') FROM units WHERE origin='local')")
    # The ledger rows the export copied (`ledger.copy_published`); the site keeps them as they are. An
    # export made before the ledger has none.
    for table in (*ledger.FORM_TABLES, *ledger.TABLES):
        if db.execute("SELECT 1 FROM local_source.sqlite_master WHERE name=?", (table,)).fetchone():
            columns = ",".join(row[1] for row in db.execute(f"PRAGMA table_info({table})"))
            db.execute(f"INSERT INTO {table}({columns}) SELECT {columns} FROM local_source.{table}")
    db.execute("INSERT INTO media SELECT * FROM corpus_source.media")
    # Named columns: an export made before corpus rows carried their material is refused here.
    columns = "id,character,family,visual_group,shuffle,object,offset,size,production,style"
    # A glyph's document (0053) comes along where the export holds it; an older export's rows keep the
    # one the site holds (`corpus_upsert`).
    if any(row[1] == "document" for row in db.execute("PRAGMA corpus_source.table_info(corpus_units)")):
        columns += ",document"
    db.execute(f"INSERT INTO corpus_units({columns}) SELECT {columns} FROM corpus_source.corpus_units")
    # The titles of the documents the export read (0075), which `document_statements` writes with their
    # counts; an export made before them names none, and the site keeps its own.
    if db.execute("SELECT 1 FROM corpus_source.sqlite_master WHERE name='corpus_documents'").fetchone():
        db.execute("INSERT INTO corpus_documents(document,n,title) SELECT document,n,title FROM corpus_source.corpus_documents")
    # An export made while a corpus was still published as corpus glyphs holds rows the site now
    # publishes as its own crops, under the same ids; they are not sealed again.
    from export_cloudflare_corpus import drop_locally_published, locally_published_ids
    drop_locally_published(db, locally_published_ids())
    baselines = reviewed_baselines(db, corpus)
    # Earlier preparation may contain media for subsequently excluded sources.
    # Only references from the licence-filtered publication may enter its media index.
    referenced = set()
    for data, snapshot in db.execute("SELECT data,snapshot FROM units"):
        referenced.update(MEDIA_URL.findall(data + snapshot))
    db.executemany("INSERT OR IGNORE INTO media SELECT * FROM local_source.media WHERE key=?",
                   ((key,) for key in referenced))
    db.commit()
    manifest = []

    def finish(path):
        with path.open("rb") as handle:
            sha = hashlib.file_digest(handle, "sha256").hexdigest()
        name = sha + ".bin"
        path.rename(objects / name)
        manifest.append({"key": "packs/" + name, "file": "objects/" + name,
                         "sha256": sha, "bytes": (objects / name).stat().st_size})
        return "packs/" + name

    # Repack permitted media, removing both pointers and bytes for excluded crops.
    partial, target, part_index = None, None, 0
    updates = []
    all_media = db.execute("SELECT key,object,offset,size FROM media ORDER BY object,offset").fetchall()
    local = {}
    for key, original, offset, size in all_media:
        source = next((root / original for root in (corpus, catalogue) if (root / original).exists()), None)
        if source is None and key not in published:
            raise ValueError(f"image {key} is in {original}, which is neither on disk nor on the site")
        if source is None and published[key][2] != size:
            raise ValueError(f"image {key} is {size} bytes here and {published[key][2]} on the site")
        local[key] = source
    if crossing := [o for o in crossing_packs(db) if any((root / o).exists() for root in (corpus, catalogue))]:
        raise ValueError(f"packs hold images of two export runs under one name: {', '.join(crossing)}")
    # Already on the site: the row names the object the site serves, and no bytes are packed.
    db.executemany("UPDATE media SET object=?,offset=? WHERE key=?",
                   ((published[k][0], published[k][1], k) for k, source in local.items() if source is None))
    try:
        for key, original, offset, size in all_media:
            source = local[key]
            if source is None:
                continue
            if target is None or target.tell() >= 32 * 1024**2:
                if target:
                    target.close()
                    name = finish(partial)
                    db.executemany("UPDATE media SET object=?,offset=? WHERE key=?", ((name, o, k) for k, o in updates))
                part_index += 1
                partial = output / f"media-{part_index}.tmp"
                target, updates = partial.open("wb"), []
            with source.open("rb") as handle:
                handle.seek(offset)
                data = handle.read(size)
            if len(data) != size:
                raise ValueError("Incomplete media pack")
            updates.append((key, target.tell()))
            target.write(data)
        if target:
            target.close()
            name = finish(partial)
            db.executemany("UPDATE media SET object=?,offset=? WHERE key=?", ((name, o, k) for k, o in updates))
    finally:
        if target:
            target.close()
    # Record packs contain only public metadata. Content addressing prevents a later
    # publisher overwriting bytes still referenced by a reader's older revision.
    for original, extent in list(db.execute("SELECT object,max(offset+size) FROM corpus_units GROUP BY object")):
        source = corpus / original
        if source.stat().st_size < extent:
            raise ValueError("Incomplete corpus pack")
        partial = output / "records.tmp"
        os.link(source, partial)
        name = finish(partial)
        db.execute("UPDATE corpus_units SET object=? WHERE object=?", (name, original))
    db.commit()
    # Use SQLite's own SQL quoting. These imports cannot delete or overwrite the
    # online journal, and an already-reviewed unit survives repeated publication.
    max_statement = 0
    with (output / "catalogue.sql").open("w") as sql:
        for statement in db.iterdump():
            if not statement.startswith("INSERT INTO "):
                continue
            table = statement.split('"', 2)[1]
            if table == "corpus_units":
                continue
            if table in IMMUTABLE:
                statement = statement.replace("INSERT INTO", "INSERT OR REPLACE INTO", 1)
            elif table == "units":
                statement = statement.replace("INSERT INTO", "INSERT OR IGNORE INTO", 1)
            else:
                continue
            size = len(statement.encode())
            if size > 100_000:
                raise ValueError(f"D1 statement exceeds 100 KB in {table}")
            max_statement = max(max_statement, size)
            sql.write(statement + "\n")
        # Corpus rows keep the `named` flag D1 holds; see `corpus_upsert`.
        for row in db.execute(f"SELECT {','.join(CORPUS_COLUMNS)} FROM corpus_units ORDER BY id"):
            statement = corpus_upsert(row)
            max_statement = max(max_statement, len(statement.encode()))
            sql.write(statement + "\n")
        for row in db.execute("SELECT id,document,data FROM pages ORDER BY id"):
            statement = page_upsert(*row)
            max_statement = max(max_statement, len(statement.encode()))
            sql.write(statement + "\n")
        # After the units, since a run is recorded only once all of its crops are on the site. The
        # publication's units lose the runs an earlier one recorded for them first.
        ngrams = [Run(tuple(i for i in ids if i), bool(vertical)) for *ids, vertical in db.execute(
            "SELECT first,second,third,vertical FROM local_source.unit_ngrams ORDER BY first,size")] \
            if db.execute("SELECT 1 FROM local_source.sqlite_master WHERE name='unit_ngrams'").fetchone() else []
        for statement in ngram_statements((i for i, in db.execute("SELECT id FROM units WHERE origin='local'")), ngrams):
            max_statement = max(max_statement, len(statement.encode()))
            sql.write(statement + "\n")
        # The slots the publication's claims and actions fall in, resolved in D1 over everything its
        # ledger holds there, after the crops whose versions they stand on.
        slots = [tuple(row) for row in db.execute("SELECT DISTINCT subject,predicate,scope,slot FROM assertions ORDER BY 1,2,3,4")]
        rows = [statement for table in (*ledger.FORM_TABLES, *ledger.TABLES) for statement in ledger.insert_statements(db, table)]
        for statement in rows + ledger.d1_resolve_statements(slots):
            max_statement = max(max_statement, len(statement.encode()))
            sql.write(statement)
        # Counted in D1 from the rows it now holds, which may include rows earlier publications left.
        sql.write(CORPUS_REFRESH + "\n")
        for statement in document_statements(db):
            sql.write(statement + "\n")
    counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
              for table in ("units", "characters", "corpus_units", "media", "pages")}
    counts["unit_ngrams"] = len(ngrams)
    counts["assertions"] = db.execute("SELECT count(*) FROM assertions").fetchone()[0]
    counts["assertion_actions"] = db.execute("SELECT count(*) FROM assertion_actions").fetchone()[0]
    (output / "publication.json").write_text(encoded({"counts": counts, "objects": manifest, "review_baselines": baselines,
                                                     "max_statement_bytes": max_statement}) + "\n")
    db.close()
    print(encoded({"sealed": True, "counts": counts, "objects": len(manifest)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalogue", type=Path)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    require_reference(args.catalogue / "catalogue.sqlite")
    seal(args.catalogue, args.corpus, args.output)
