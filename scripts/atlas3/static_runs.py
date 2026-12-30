"""Local run replacements for R2. The D1 mirror stays usable for a later --with-runs.

A catalogue replaces the runs starting at each listed anchor, including explicit
empty replacements. A retirement can also remove one window of another anchor.
Keep the publication patch until delivery completes so retries see the old keys too.
"""

import json
import sqlite3
import unicodedata
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS replacements(
 first INTEGER, size INTEGER, graphemes TEXT, hand INTEGER, shuffle INTEGER,
 second INTEGER, third INTEGER, book INTEGER, text TEXT, PRIMARY KEY(first,size)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_key ON replacements(size,graphemes);
CREATE INDEX IF NOT EXISTS by_book ON replacements(book,size,graphemes);
CREATE INDEX IF NOT EXISTS by_second ON replacements(second);
CREATE INDEX IF NOT EXISTS by_third ON replacements(third) WHERE third IS NOT NULL;
"""

# A null book masks a removed window. Empty graphemes still connect line neighbours.
VIEW = """
CREATE TEMP VIEW effective_runs AS
 SELECT r.first,r.size,r.graphemes,r.hand,r.shuffle,r.second,r.third,r.book
 FROM main.runs r
 WHERE NOT EXISTS (SELECT 1 FROM overlay.replacements o WHERE (o.first,o.size)=(r.first,r.size))
 UNION ALL SELECT first,size,graphemes,hand,shuffle,second,third,book FROM overlay.replacements WHERE book IS NOT NULL;
CREATE TEMP VIEW effective_forms AS
 SELECT r.first,r.size,r.graphemes,r.hand,r.shuffle,r.second,r.third,r.book,t.text
 FROM main.runs r LEFT JOIN run_text t ON (t.first,t.size)=(r.first,r.size)
 WHERE NOT EXISTS (SELECT 1 FROM overlay.replacements o WHERE (o.first,o.size)=(r.first,r.size))
 UNION ALL SELECT * FROM overlay.replacements WHERE book IS NOT NULL;
"""


def current(out):
    """The active build's local replacements, if the mirror has been allocated."""
    if (out / "mirror.sqlite").exists():
        with closing(sqlite3.connect(f"file:{out / 'mirror.sqlite'}?mode=ro", uri=True)) as mirror:
            build = mirror.execute("SELECT value FROM meta WHERE key='build'").fetchone()
        if build:
            return out / f"static-runs-{build[0]}.sqlite"
    return None


def attach(db, path):
    db.execute("ATTACH ? AS overlay", (f"file:{path}?mode=ro",))
    if not db.execute("SELECT 1 FROM pragma_table_info('run_text')").fetchone():
        db.execute("CREATE TEMP TABLE run_text(first, size, text, PRIMARY KEY(first, size)) WITHOUT ROWID")
    db.executescript(VIEW)


def plan(run, path, mirror, rows, firsts, retired, *, with_runs):
    """Record changed windows, including the previous book and prefix for invalidation."""
    if not firsts and not retired:
        return False
    before, overrides = {}, set()
    # Only the catalogue's anchors and windows containing a retired crop are in scope.
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True) if path.exists() else sqlite3.connect(":memory:")) as db:
        if not path.exists():
            db.executescript(SCHEMA)
        for column, ids in (("first", firsts | retired), ("second", retired), ("third", retired)):
            ids = sorted(ids)
            for i in range(0, len(ids), 400):
                part = ids[i:i + 400]
                where = f"{column} IN ({','.join('?' * len(part))})"
                for r in mirror.execute(f"SELECT first,size,graphemes,hand,shuffle,second,third,book FROM runs WHERE {where}", part):
                    before.setdefault(tuple(r[:2]), tuple(r))
                # An override can mask a mirror row whose old second or third is retired.
                for r in db.execute(f"SELECT * FROM replacements WHERE {where}", part):
                    overrides.add(r[:2])
                    before[r[:2]] = r
        for key in before.keys() - overrides:
            if key[0] not in firsts and key[0] not in retired:
                r = db.execute("SELECT * FROM replacements WHERE first=? AND size=?", key).fetchone()
                if r:
                    overrides.add(key)
                    before[key] = r
    has_text = mirror.execute("SELECT 1 FROM sqlite_master WHERE name='run_text'").fetchone()
    changes, books, shards = [], set(), set()
    for key in sorted(before.keys() | rows.keys()):
        old, new = before.get(key), rows.get(key)
        if old and key[0] not in firsts and not retired.intersection((old[0], old[5], old[6])):
            continue
        # A retired neighbour can belong to a replacement alone. Keep its tombstone
        # until a publication actually rebuilds the anchor in the D1 mirror.
        release = with_runs and (key[0] in firsts or key[0] in retired) and (not new or new[2])
        if release and key not in overrides:
            continue
        if not release:
            if old and len(old) == 8 and new and old == new[:8]:
                text = mirror.execute("SELECT text FROM run_text WHERE first=? AND size=?", key).fetchone() if has_text else None
                old = (*old, text[0] if text else None)
            if old == new or (not new and (not old or old[7] is None)):
                continue
        changes.append(key if release else new or (*key, *([None] * 7)))
        for row in (old, new):
            if row and row[2]:
                books.add(row[7])
                shards.add((row[1], ord(row[2][0])))
    if changes:
        (run / "static-runs.json").write_text(json.dumps([changes, sorted(books), sorted(shards)]))
    return bool(changes)


def apply(run, path):
    """Replayable even if the process stopped after updating SQLite but before uploading."""
    patch = run / "static-runs.json"
    if not patch.exists():
        return [], []
    changes, books, shards = json.loads(patch.read_text())
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.executemany("DELETE FROM replacements WHERE first=? AND size=?", (r for r in changes if len(r) == 2))
        db.executemany("INSERT OR REPLACE INTO replacements VALUES(?,?,?,?,?,?,?,?,?)", (r for r in changes if len(r) == 9))
    return books, shards


def joins(ch):
    """Whether a code point belongs to the grapheme before it: a mark, a variation selector, a joiner,
    or a conjoining vowel or final consonant jamo."""
    point = ord(ch)
    return (unicodedata.category(ch).startswith("M") or 0xFE00 <= point <= 0xFE0F or 0xE0100 <= point <= 0xE01EF or ch == "\u200d"
            or 0x1160 <= point <= 0x11FF or 0xD7B0 <= point <= 0xD7FB)


def graphemes_of(text):
    """A run's graphemes, one crop each, as the Worker segments them for the scripts the site holds."""
    out = []
    for ch in text:
        if out and (joins(ch) or out[-1].endswith("\u200d")):
            out[-1] += ch
        else:
            out.append(ch)
    return out
