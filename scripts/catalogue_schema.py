"""The tables of a publication catalogue (`catalogue.sql`, and the ledger's from `glyph_atlas.review.ledger`)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from glyph_atlas.review import ledger

DDL = Path(__file__).with_name("catalogue.sql")


def schema(db: sqlite3.Connection) -> None:
    """Make the catalogue's tables that `db` lacks.

    A file made with the site database's migrations holds their triggers, which fill tables a catalogue
    no longer has; it is refused.
    """
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name NOT IN "
                  "('assertions','assertion_evidence','assertion_premises','assertion_actions','forms','representations','structures')").fetchone():
        raise ValueError("this catalogue was made with the site database's migrations; export it again into a new folder")
    db.executescript(DDL.read_text(encoding="utf-8"))
    ledger.schema(db)


def require_reference(catalogue: Path) -> None:
    """Refuse a catalogue without the character reference, which a crops-only export leaves out."""
    source = sqlite3.connect(f"file:{catalogue}?mode=ro", uri=True)
    found = source.execute("SELECT 1 FROM characters LIMIT 1").fetchone()
    source.close()
    if not found:
        raise SystemExit(f"{catalogue} holds no character reference; export it again with "
                         "export_cloudflare.py --no-crops-only")
