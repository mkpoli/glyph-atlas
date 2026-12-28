"""Write the catalogue that gives published books the title, holder, credit and production their source entry
states now (`data/sources/<source>.yaml`), and the records of their corpus glyphs that carry them.

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/document_facts.py <folder> --documents KEY... --list   # the packs to fetch
    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/document_facts.py <folder> --documents KEY... --packs <dir>
    python3 scripts/atlas3/publish.py <folder>/records.sqlite --dry-run
    python3 scripts/atlas3/publish.py <folder>/records.sqlite --approve-productions N

A document's key is `<source>:<short_id>`. What its work entry states (`title`, `holder`, `attribution`,
`production`) comes before what its source states, and a fact neither states stays as published. The
production is the one `glyph_atlas.production` resolves, with its overrides.

A record is the published one with those facts, and nothing else changed: its digests stay, since a crop's
version names them and its reviews name that version. `document_facts` holds each document's title and
production, which the publish gives the book and its crops, `record_places` each rewritten record's new place,
and `document_glyphs` every glyph of the documents with its record's place, by which the publish refuses a
catalogue older than a glyph or record of its books.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import yaml
from record_credits import placed, write

from glyph_atlas.credit_line import credit_line
from glyph_atlas.production import production_info

SOURCES = Path(__file__).resolve().parents[2] / "data/sources"


def stated(document: str, sources: Path = SOURCES) -> dict:
    """The facts the source entry of `document` states, those of its work first."""
    name, _, short_id = document.partition(":")
    path = sources / f"{name}.yaml"
    if not path.is_file():
        sys.exit(f"{document}: no source entry {path.name}")
    source = yaml.safe_load(path.read_text(encoding="utf-8"))
    works = [w for w in (source.get("works") or {}).values() if w.get("short_id") == short_id]
    if len(works) != 1:
        sys.exit(f"{document}: {len(works)} works of {path.name} have this short_id")
    facts = {k: works[0].get(k) or source.get(k) for k in ("holder", "attribution", "production")}
    return {"title": works[0].get("title"), **facts}


def corrected(record: dict, document: str, facts: dict) -> dict | None:
    """`record` with the facts, or None where it has them."""
    source = record.get("source") or {}
    if source.get("document_id") != document:
        sys.exit(f"{record['id']} is a glyph of {source.get('document_id')}, not of {document}")
    new = {**record, "source": {**source, **{k: facts[k] for k in ("title", "holder") if facts[k]}}}
    if facts["attribution"]:
        new["attribution"] = credit_line(facts["attribution"])
    if facts["production"]:
        info = production_info({"id": document, "production": facts["production"]})
        if info["production"] != record.get("production"):
            new.update(info)
    return None if new == record else new


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    parser.add_argument("--documents", nargs="+", required=True, metavar="KEY", help="the books to correct")
    parser.add_argument("--packs", type=Path, help="the folder the named packs were fetched into")
    parser.add_argument("--list", action="store_true", help="name the packs the records are in, and write nothing")
    args = parser.parse_args(argv)
    facts = {document: stated(document) for document in sorted(set(args.documents))}
    of, found = {}, []
    for document in facts:
        glyphs = placed(document, whole=True)
        if not glyphs:
            sys.exit(f"{document} has no published corpus glyph")
        of.update((i, document) for i, _ in glyphs)
        found += glyphs
    if args.list:
        for name in sorted({place[0] for _, place in found}):
            print(name.removeprefix("packs/"))
        return
    if args.packs is None:
        parser.error("--packs names the folder with the packs --list names")
    written, packs = write(args.output, args.packs, found, lambda r: corrected(r, of[r["id"]], facts[of[r["id"]]]))
    db = sqlite3.connect(args.output / "records.sqlite")
    db.execute("CREATE TABLE document_facts(document TEXT PRIMARY KEY, title TEXT, production TEXT)")
    db.executemany("INSERT INTO document_facts VALUES(?, ?, ?)", [
        (d, f["title"], production_info({"id": d, "production": f["production"]})["production"] if f["production"] else None)
        for d, f in facts.items()])
    db.execute("CREATE TABLE document_glyphs(id TEXT PRIMARY KEY, document TEXT NOT NULL, object TEXT NOT NULL, "
               "offset INTEGER NOT NULL, size INTEGER NOT NULL)")
    db.executemany("INSERT INTO document_glyphs VALUES(?, ?, ?, ?, ?)", [(i, of[i], *place) for i, place in found])
    db.execute("UPDATE document_glyphs SET (object, offset, size) = (SELECT r.object, r.offset, r.size FROM record_places r "
               "WHERE r.id = document_glyphs.id) WHERE id IN (SELECT id FROM record_places)")
    db.commit()
    db.close()
    print(f"{len(facts)} documents, {written} of {len(found)} records in {packs} packs -> {args.output}", flush=True)


if __name__ == "__main__":
    main()
