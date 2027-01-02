import gc
import gzip
import hashlib
import importlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "atlas3"))

PAGE = 1 << 24


# Record packs named by their content (`pack_names`).
PACK = {n: f"packs/{str(n) * 64}.bin" for n in (1, 2, 3)}


def media_url(seed):
    return f"/atlas/media/{hashlib.sha256(seed.encode()).hexdigest()}.webp"


def write_pack(directory, pack_name, record=None, *, offset=0):
    raw = json.dumps(record or {"id": "rec", "proxyable": True, "image": media_url(pack_name)}).encode()
    path = directory / pack_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * offset + raw)
    return offset, len(raw)


def unit(id, page, box, character="あ", state="pending", revision=0, quiz=1, document="book:a", priority=1):
    data = {"page_id": page, "box": box, "image": media_url(id), "label": character}
    return (id, "local", character, None, None, "printed", "kana", state, revision, quiz, priority, 1, document, "unassessed", None,
            json.dumps(data))


UNITS = ("id", "origin", "character", "family", "visual_group", "production", "category", "state", "revision", "quiz", "priority",
         "shuffle", "document", "style", "written_form", "data")


def write_source(root, name, cols, rows):
    db = sqlite3.connect(root / f"source-{name}.sqlite")
    db.execute(f"CREATE TABLE {name}(_rowid,{','.join(cols)})")
    db.executemany(f"INSERT INTO {name} VALUES({','.join('?' * (len(cols) + 1))})", [(i + 1, *r) for i, r in enumerate(rows)])
    db.commit()


def catalogue(path, units, ngrams=()):
    db = sqlite3.connect(path)
    db.execute(f"CREATE TABLE units({','.join(UNITS)})")
    db.executemany(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})", units)
    db.execute("CREATE TABLE unit_ngrams(first,size,second,third,text,document,vertical,hand_order,shuffle,graphemes)")
    db.executemany("INSERT INTO unit_ngrams VALUES(?,?,?,?,?,?,?,?,?,?)", ngrams)
    db.commit()
    return path


class FakeD1:
    """Applies what publish.py sends to two in-memory databases built from the same schemas."""

    def __init__(self, root):
        self.dbs = {"glyph-atlas-v3": sqlite3.connect(root / "out" / "atlas.sqlite.remote"),
                    "glyph-atlas-v3-runs": sqlite3.connect(root / "out" / "atlas-runs.sqlite.remote")}
        for name, local in (("glyph-atlas-v3", "atlas.sqlite"), ("glyph-atlas-v3-runs", "atlas-runs.sqlite")):
            sqlite3.connect(root / "out" / local).backup(self.dbs[name])
        build = sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT value FROM meta WHERE key='build'").fetchone()[0]
        self.dbs["glyph-atlas-v3"].execute("INSERT INTO imports VALUES(?, 0)", (f"build:{build}",))
        self.dbs["glyph-atlas-v3"].commit()
        self.uploaded = []
        self.packs = {}

    def list_packs(self, args, **kwargs):
        """rclone against the bucket's `packs/`: a listing, or a copy of the named packs from a folder."""
        if args[:2] == ["rclone", "copy"]:
            assert args[3].endswith("/packs") and "--no-check-dest" in args and "--immutable" not in args
            for name in kwargs["input"].split():
                self.packs[f"packs/{name}"] = (Path(args[2]) / name).stat().st_size
                self.sent_packs = getattr(self, "sent_packs", []) + [f"packs/{name}"]
            return CompletedProcess(args, 0, "", "")
        assert args[:2] == ["rclone", "lsf"] and args[2].endswith("/packs")
        return CompletedProcess(args, 0, "".join(f"{Path(name).name} {size}\n" for name, size in self.packs.items()))

    def send(self, database, file, stamp):
        db = self.dbs[database]
        if not db.execute("SELECT 1 FROM imports WHERE stamp=?", (stamp,)).fetchone():
            db.executescript("BEGIN;\n" + Path(file).read_text() + "COMMIT;\n")
        return True

    def query(self, database, sql):
        db = self.dbs[database]
        if ";" in sql.strip().rstrip(";"):
            # D1 runs a command of several statements in one transaction and answers with the last.
            db.executescript(f"BEGIN; {sql}; COMMIT;")
            return []
        # Rows as dicts for this read alone, so a test reading the database itself gets tuples.
        cursor = db.cursor()
        cursor.row_factory = sqlite3.Row
        return [dict(r) for r in cursor.execute(sql)]

    def upload(self, files, prefix="v3/pages/"):
        self.uploaded += [f.name for f in files]
        self.prefixes = getattr(self, "prefixes", []) + [prefix] * len(files)


@pytest.fixture
def layout(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))
    write_source(tmp_path, "units", UNITS, [
        unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
        unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3),
        unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "う"),
        ("codh:g1", "corpus", "か", None, None, "printed", "kana", "checked", 2, 0, 1, 1, "codh:b", "unassessed", None, "{}"),
    ])
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"),
                 [("codh:g1", "が", None, None, 7, PACK[1], 0, 100, "printed", 0, "unassessed", "codh:b", None)])
    write_source(tmp_path, "media", ("key", "object", "offset", "size", "content_type"), [])
    write_source(tmp_path, "unit_ngrams", ("first", "size", "second", "third", "text", "document", "vertical", "hand_order",
                                           "shuffle", "graphemes"), [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")])
    write_source(tmp_path, "pages", ("id", "document", "data"), [])
    write_source(tmp_path, "document_dating", ("document", "axis", "kind", "start", "end", "precision", "label", "status"),
                 [("book:a", "witness", "printed", 1700, 1700, "year", "1700", "single")])
    write_source(tmp_path, "characters", ("code_point", "character", "name", "head"), [])
    write_source(tmp_path, "aliases", ("query", "code_point", "rank"), [])
    for name in ("build", "publish", "media_map", "run_answers"):
        sys.modules.pop(name, None)
    build = importlib.import_module("build")
    build.main()
    publish = importlib.import_module("publish")
    remote = FakeD1(tmp_path)
    monkeypatch.setattr(publish, "send", remote.send)
    monkeypatch.setattr(publish, "query", remote.query)
    monkeypatch.setattr(publish, "upload", remote.upload)
    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=remote.list_packs))
    monkeypatch.setattr(publish.withdrawn_images, "shown_now", lambda: {"han-input": set()})
    # A publish ends by publishing its answers; test_atlas3_answers.py runs them.
    remote.answered = 0
    monkeypatch.setattr(publish, "answer", lambda: setattr(remote, "answered", remote.answered + 1))
    return tmp_path, publish, remote


def run(publish, monkeypatch, path, *flags):
    monkeypatch.setattr(sys, "argv", ["publish.py", str(path), *flags])
    publish.main()


def ids(root):
    return dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))


def copied_by_a_stopped_publication(remote, crop, **columns):
    """A review of the site's on one crop (`columns`, one revision on, listed in `touched`), then a
    publication of the answers that bumped the generation, copied the listed crop into `absorbing` and
    stopped there."""
    d1 = remote.dbs["glyph-atlas-v3"]
    gen = d1.execute("SELECT gen FROM generation").fetchone()[0]
    d1.execute(f"UPDATE crops SET {','.join(f'{c}=?' for c in columns)}, revision=revision+1 WHERE id=?", (*columns.values(), crop))
    d1.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) SELECT id,revision,cut,?,1,1,0,1 FROM crops WHERE id=?",
               (gen, crop))
    d1.execute("INSERT INTO touched VALUES(?,?)", (crop, gen))
    d1.commit()
    sys.modules.pop("answers", None)
    assert importlib.import_module("answers").bump("20260101T000000Z", gen)
    assert d1.execute("SELECT crop FROM absorbing").fetchall() == [(crop,)]


def crops(remote):
    db = remote.dbs["glyph-atlas-v3"]
    db.row_factory = sqlite3.Row
    return {r["id"]: dict(r) for r in db.execute("SELECT * FROM crops")}


def test_a_new_crop_takes_the_next_slot_of_its_page_and_keeps_it(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    path = catalogue(tmp_path / "c1.sqlite", [unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")])
    run(publish, monkeypatch, path)
    ids = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    assert ids["ex:a3"] == ids["ex:a1"] + 2
    assert ids["ex:a3"] in crops(remote)
    run(publish, monkeypatch, catalogue(tmp_path / "c2.sqlite", [unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]))
    assert dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a3"] == ids["ex:a3"]


def test_an_unchanged_catalogue_sends_nothing_and_keeps_every_page_revision(layout, monkeypatch, tmp_path):
    _root, publish, remote = layout
    before = remote.query("glyph-atlas-v3", "SELECT id, rev FROM pages")
    run(publish, monkeypatch, catalogue(tmp_path / "same.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")]))
    assert remote.query("glyph-atlas-v3", "SELECT id, rev FROM pages") == before
    assert remote.uploaded == []
    assert [r["graphemes"] for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM runs")] == ["あい"]
    assert remote.query("glyph-atlas-v3-runs", "SELECT graphemes, n FROM run_stats") == [{"graphemes": "あい", "n": 1}]


def test_a_review_made_since_the_mirror_read_is_kept_and_read_back(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"]
    remote.dbs["glyph-atlas-v3"].execute("UPDATE crops SET state=2, revision=1 WHERE id=?", (a1,))
    remote.dbs["glyph-atlas-v3"].commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ",
                                                                     state="checked", revision=0)]))
    assert crops(remote)[a1]["state"] == 2
    local = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT state, revision FROM crops WHERE id=?", (a1,)).fetchone()
    assert local == (2, 1)


def test_a_newer_review_in_the_catalogue_is_applied_with_its_revision(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ",
                                                                     state="checked", revision=4)]))
    # The crop's revision moves on by one; the store's revision is recorded beside it.
    assert crops(remote)[a1]["state"] == 1 and crops(remote)[a1]["revision"] == 1
    # A change a reviewer sees: a publication event, the boundary, at the crop's new revision, with the
    # store's revision recorded there.
    assert remote.query("glyph-atlas-v3", "SELECT revision, at FROM review_revisions WHERE crop=" + str(a1)) == [{"revision": 4, "at": 1}]
    # It names what it set (publish.SET_BITS): the state, as a character it set to none would be named too.
    assert remote.query("glyph-atlas-v3", f"SELECT revision, kind, published FROM events WHERE crop={a1}") == [
        {"revision": 1, "kind": 8, "published": publish.SET_BITS["state"]}]


def test_a_publication_speaks_against_the_revision_the_store_counts_not_the_marks(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    # On the site: a seen mark (revision 1), then a review (revision 2). The store imported the review at 2.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executemany("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, ?, 0, 0, 1, 1, 1, ?)",
                       [(a1, 1, 3), (a1, 2, 1)])
        db.execute("UPDATE crops SET revision=2 WHERE id=?", (a1,))
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ",
                                                                     revision=2)]))
    logical = f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a1}"
    assert remote.query("glyph-atlas-v3", logical) == [{"n": 2}]
    assert sqlite3.connect(root / "out" / "atlas.sqlite").execute(logical).fetchone() == (2,)


def events(root, remote, crop, *rows, state=None):
    """Events on the site and in the local copy, (revision, kind), the crop at the last revision."""
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executemany("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, ?, 0, 0, 1, 1, 1, ?)",
                       [(crop, revision, kind) for revision, kind in rows])
        db.execute("UPDATE crops SET revision=?, state=coalesce(?, state) WHERE id=?", (rows[-1][0], state, crop))
        db.commit()


def logical(publish, db_query, crop):
    return db_query(f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={crop}")


def test_a_publication_that_changes_nothing_a_reviewer_sees_anchors_at_the_crops_own_revision(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    # Two marks, then a review: revision 3 on the site, 1 as the store counts it.
    events(root, remote, a1, (1, 3), (2, 3), (3, 1))
    state = remote.query("glyph-atlas-v3", f"SELECT k.key FROM crops c JOIN codes k ON k.field='state' AND k.code=c.state WHERE c.id={a1}")
    char = remote.query("glyph-atlas-v3", f"SELECT g.text FROM crops c JOIN graphemes g ON g.id=c.char WHERE c.id={a1}")[0]["text"]
    # The store, which imported the review as two of its own, publishes the crop unchanged at its revision 2.
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, char,
                                                                     state=state[0]["key"], revision=2)]))
    assert crops(remote)[a1]["revision"] == 3
    assert logical(publish, lambda q: remote.query("glyph-atlas-v3", q), a1) == [{"n": 2}]
    # Nothing a reviewer sees changed, so there is no boundary: open views and undos stand.
    assert remote.query("glyph-atlas-v3", f"SELECT count(*) AS n FROM events WHERE crop={a1} AND kind=8") == [{"n": 0}]
    events(root, remote, a1, (4, 1))
    assert logical(publish, lambda q: remote.query("glyph-atlas-v3", q), a1) == [{"n": 3}]


def test_a_re_cut_that_clears_a_mark_leaves_the_revision_the_store_counts(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    seen = remote.dbs["glyph-atlas-v3"].execute("SELECT code FROM codes WHERE field='state' AND key='seen'").fetchone()[0]
    events(root, remote, a1, (1, 3), state=seen)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 1, "y": 1, "w": 10, "h": 10}, revision=1)]))
    assert remote.query("glyph-atlas-v3", f"SELECT kind FROM events WHERE crop={a1} ORDER BY revision DESC LIMIT 1") == [{"kind": 7}]
    assert logical(publish, lambda q: remote.query("glyph-atlas-v3", q), a1) == [{"n": 1}]


def test_the_review_migrations_reach_a_copy_that_took_an_earlier_one(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    # Both copies took migration 0015 as it first stood, with no table for the store's revisions.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executescript("DROP INDEX event_reviews; DROP TABLE review_revisions;")
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お")]))
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        assert {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE name IN ('review_revisions','event_reviews')")} == {
            "review_revisions", "event_reviews"}
        assert "evidence" in {r[1] for r in db.execute("PRAGMA table_info(submissions)")}


def test_migrate_applies_the_review_migrations_alone_and_stamps_them(layout, monkeypatch):
    root, publish, remote = layout
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executescript("DROP INDEX event_reviews; DROP TABLE review_revisions;")
        db.commit()
    pages = remote.query("glyph-atlas-v3", "SELECT id, rev FROM pages")
    monkeypatch.setattr(sys, "argv", ["publish.py", "--migrate"])
    publish.main()
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM sqlite_master WHERE name IN ('review_revisions','event_reviews')") == [{"n": 2}]
    assert remote.query("glyph-atlas-v3", "SELECT stamp FROM imports WHERE stamp LIKE 'migration:001_'") == [{"stamp": "migration:0016"}]
    assert remote.query("glyph-atlas-v3", "SELECT id, rev FROM pages") == pages
    # Run again, it finds both in place and sends nothing.
    publish.main()
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports WHERE stamp LIKE 'migration:001_'") == [{"n": 1}]


def test_migrate_gives_a_database_the_list_of_touched_crops_and_its_snapshot(layout, monkeypatch):
    root, publish, remote = layout
    made = "SELECT name FROM sqlite_master WHERE name IN ('touched','absorbing') ORDER BY name"
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executescript("DROP TABLE touched; DROP TABLE absorbing;")
        db.commit()
    monkeypatch.setattr(sys, "argv", ["publish.py", "--migrate"])
    publish.main()
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        assert [r[0] for r in db.execute(made)] == ["absorbing", "touched"]
    assert remote.query("glyph-atlas-v3", "SELECT stamp FROM imports WHERE stamp LIKE 'migration:001_'") == [{"stamp": "migration:0018"}]


def remove_run_outbox(db):
    """Remove migration 0065 before dropping site or crops.bumps, which its triggers read."""
    triggers = db.execute("SELECT name FROM sqlite_schema WHERE type='trigger' AND sql LIKE '%run_review_outbox%'").fetchall()
    for (name,) in triggers:
        db.execute(f'DROP TRIGGER "{name}"')
    db.execute("DROP TABLE run_review_outbox")


def test_a_database_that_took_an_earlier_0016_gains_its_new_columns_under_a_stamp_of_their_own(layout, monkeypatch):
    root, publish, remote = layout
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        remove_run_outbox(db)
        db.executescript("ALTER TABLE crops DROP COLUMN bumps; ALTER TABLE events DROP COLUMN published;")
        db.commit()
    # As publish.py stamps the whole migration when it applies one.
    remote.dbs["glyph-atlas-v3"].execute("INSERT INTO imports(stamp, at) VALUES('migration:0016', 0)")
    remote.dbs["glyph-atlas-v3"].commit()
    # Before them, the count reads the anchors and leaves re-cut events out.
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    assert "review_revisions" in publish.logical_sql(local) and "kind IN (7," in publish.logical_sql(local)
    monkeypatch.setattr(sys, "argv", ["publish.py", "--migrate"])
    publish.main()
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        assert "bumps" in {r[1] for r in db.execute("PRAGMA table_info(crops)")}
        assert "published" in {r[1] for r in db.execute("PRAGMA table_info(events)")}
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports WHERE stamp LIKE 'migration:0016+%'") == [{"n": 1}]


def test_a_new_character_is_numbered_after_those_the_site_numbered(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    d1 = remote.dbs["glyph-atlas-v3"]
    # Reviewers name three characters no crop had, which the site numbers itself; the local copy already took the second.
    for text in ("漢", "字", "⿰耳取"):
        d1.execute("INSERT INTO graphemes(text) VALUES(?)", (text,))
    d1.commit()
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    local.execute("INSERT INTO graphemes(id,text) VALUES(?,?)", d1.execute("SELECT id, text FROM graphemes WHERE text='字'").fetchone()[:])
    local.commit()
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:n1", "hl:p1", {"x": 40, "y": 0, "w": 10, "h": 10}, character="⿰亻匕"),
                                             unit("ex:n2", "hl:p1", {"x": 60, "y": 0, "w": 10, "h": 10}, character="漢")])
    run(publish, monkeypatch, path, "--dry-run")
    assert not local.execute("SELECT 1 FROM graphemes WHERE text='⿰耳取'").fetchone()
    run(publish, monkeypatch, path)
    held = "SELECT id, text FROM graphemes ORDER BY id"
    assert local.execute(held).fetchall() == [tuple(r) for r in d1.execute(held)]
    assert [t for _, t in local.execute(held)][-2:] == ["⿰耳取", "⿰亻匕"]


def test_the_crops_a_stopped_publication_of_the_answers_copied_are_taken_before_a_publish_plans(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    d1, crop = remote.dbs["glyph-atlas-v3"], ids(root)["ex:a1"]
    # A reviewer checks the crop, and a publication of the answers copies it and stops.
    copied_by_a_stopped_publication(remote, crop, state=1)
    # The publish gives the crop another priority.
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, priority=2)])
    with pytest.raises(SystemExit, match="take them first"):
        run(publish, monkeypatch, path, "--dry-run")
    run(publish, monkeypatch, path)
    # The publish took the copied crop itself, before its plan: the answers were not run here.
    assert remote.answered == 1 and d1.execute("SELECT count(*) FROM absorbing").fetchone()[0] == 0
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    local.row_factory = sqlite3.Row
    held = dict(local.execute("SELECT * FROM crops WHERE id=?", (crop,)).fetchone())
    # The crop keeps the review and the publish's own row.
    assert held == crops(remote)[crop] and (held["state"], held["priority"], held["revision"]) == (1, 2, 1)
    assert local.execute("SELECT revision, at FROM review_revisions WHERE crop=?", (crop,)).fetchone()[:] == (1, 1)


def test_a_crop_s_category_goes_only_with_the_character_it_belongs_to(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    d1, crop = remote.dbs["glyph-atlas-v3"], ids(root)["ex:a1"]
    # A reviewer reads the crop as 漢, which the Worker files under a category of its own, and a
    # publication of the answers copies the crop; the publish below takes it into the local copy.
    char = d1.execute("INSERT INTO graphemes(text) VALUES('漢')").lastrowid
    kana = d1.execute("SELECT category FROM crops WHERE id=?", (crop,)).fetchone()[0]
    kanji = d1.execute("SELECT max(code) + 1 FROM codes WHERE field='category'").fetchone()[0]
    d1.execute("INSERT INTO codes(field,code,key) VALUES('category',?,'kanji')", (kanji,))
    copied_by_a_stopped_publication(remote, crop, char=char, category=kanji, state=1)
    box = {"x": 0, "y": 0, "w": 10, "h": 10}

    def sent():
        return "".join(part.read_text() for part in (root / "out" / "publish").rglob("atlas-*.sql"))

    def held():
        local = sqlite3.connect(root / "out" / "atlas.sqlite")
        local.row_factory = sqlite3.Row
        found = dict(local.execute("SELECT * FROM crops WHERE id=?", (crop,)).fetchone())
        assert found == crops(remote)[crop]
        return found["char"], found["category"], found["priority"]

    # A catalogue from before the review carries the crop as あ, a kana, with another priority.
    run(publish, monkeypatch, catalogue(tmp_path / "stale.sqlite", [unit("ex:a1", "hl:p1", box, priority=2)]))
    assert f"priority=2 WHERE id={crop}" in sent() and "category=" not in sent()
    assert held() == (char, kanji, 2)
    # One that has taken the review in and reads the crop as あ speaks for the character, and its category goes with it.
    # It names no model run, so the run that read the replaced character is cleared.
    run(publish, monkeypatch, catalogue(tmp_path / "newer.sqlite", [unit("ex:a1", "hl:p1", box, state="checked", revision=2, priority=2)]))
    a = d1.execute("SELECT id FROM graphemes WHERE text='あ'").fetchone()[0]
    # The statement passes over a crop whose character a reviewer locked.
    assert re.search(rf"UPDATE crops SET char={a},[^;]*category={kana},grapheme_run=NULL,revision=revision\+1 WHERE id IN "
                     r"\([^;]*c\.revision=1 AND \(NOT EXISTS \(SELECT 1 FROM crop_field_locks [^;]*\);", sent())
    assert held() == (a, kana, 2)


def test_a_local_copy_without_the_review_history_is_refused(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    db = sqlite3.connect(root / "out" / "atlas.sqlite")
    db.execute("DROP TABLE submissions")
    db.commit()
    with pytest.raises(SystemExit, match="run load_history.py first"):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10})]),
            "--dry-run")


def test_a_publish_keeps_the_crops_and_fields_it_does_not_carry_in_the_page_bundle(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お")]))
    pid = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"] // PAGE
    body = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-2.json.gz").read_bytes()))
    assert [c["id"] for c in body["crops"]] == ["ex:a1", "ex:a2"]
    assert body["crops"][0]["label"] == "お"
    assert body["crops"][1]["label"] == "い"


def test_a_page_bundle_carries_the_whole_record_but_what_the_crop_row_holds(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    row = list(unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お"))
    data = json.loads(row[-1])
    data.update(role="gloss", production_evidence=[{"source": "colophon"}], context=True, source_scale=[1, 1], state="pending")
    row[-1] = json.dumps(data)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [tuple(row)]))
    pid = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"] // PAGE
    entry = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-2.json.gz").read_bytes()))["crops"][0]
    assert entry["role"] == "gloss"
    assert entry["production_evidence"] == [{"source": "colophon"}] and entry["context"] is True and entry["source_scale"] == [1, 1]
    assert "state" not in entry and "page_id" not in entry and entry["id"] == "ex:a1"


def test_a_new_record_replaces_the_old_and_keeps_an_unchanged_image_place(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    pid = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"] // PAGE
    path = root / "out" / "pages" / f"{pid}-1.json.gz"
    body = json.loads(gzip.decompress(path.read_bytes()))
    body["crops"][0].update(repair={"by": "old"}, image_place=["packs/p.bin", 0, 9])
    path.write_bytes(gzip.compress(json.dumps(body).encode()))
    row = list(unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お"))
    data = json.loads(row[-1])
    data.update(issue="crop", written_character="於", crop_editable=True)
    row[-1] = json.dumps(data)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [tuple(row)]))
    entry = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-2.json.gz").read_bytes()))["crops"][0]
    assert "repair" not in entry and entry["image_place"] == ["packs/p.bin", 0, 9]
    assert not {"issue", "written_character", "crop_editable"} & set(entry)


def test_a_new_box_over_a_published_crop_stops_the_publish(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:recut", "hl:p1", {"x": 1, "y": 1, "w": 10, "h": 10})]))
    assert "ex:recut" not in dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))


def test_a_known_crop_on_another_page_stops_the_publish(layout, monkeypatch, tmp_path):
    _root, publish, _remote = layout
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p9", {"x": 0, "y": 0, "w": 10, "h": 10})]))


def test_a_dry_run_allocates_nothing(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})]), "--dry-run")
    assert "ex:new" not in dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    assert "ex:new" not in str(crops(remote))


def test_finish_completes_a_stopped_publish_without_its_catalogue(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "か")])

    def stop(*_):
        raise SystemExit("stopped")
    monkeypatch.setattr(publish, "upload", stop)
    with pytest.raises(SystemExit, match="stopped"):
        run(publish, monkeypatch, path)
    crop = ids(root)["ex:new"]
    held = f"SELECT count(*) AS n FROM crops WHERE id={crop}"
    assert remote.query("glyph-atlas-v3", held) == [{"n": 0}] and remote.answered == 0
    path.unlink()
    monkeypatch.setattr(publish, "upload", remote.upload)
    monkeypatch.setattr(sys, "argv", ["publish.py", "--finish"])
    publish.main()
    assert remote.query("glyph-atlas-v3", held) == [{"n": 1}] and remote.answered == 1
    assert sqlite3.connect(root / "out" / "atlas.sqlite").execute(held).fetchone() == (1,)
    assert sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT count(*) FROM pending").fetchone() == (0,)
    # Run again, it finds none and sends no crop.
    stamps = remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports")
    publish.main()
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports") == stamps


@pytest.mark.parametrize("flags", [["c.sqlite"], ["--dry-run"], ["--no-runs"], ["--with-runs"], ["--approve-styles", "0"]])
def test_finish_takes_nothing_else(layout, monkeypatch, flags):
    _root, publish, _remote = layout
    monkeypatch.setattr(sys, "argv", ["publish.py", "--finish", *flags])
    with pytest.raises(SystemExit) as stopped:
        publish.main()
    assert stopped.value.code == 2


def test_a_publish_stopped_after_allocating_is_finished_by_the_next_run_of_its_catalogue(layout, monkeypatch, tmp_path):
    root, publish, remote = layout

    def fail(*args):
        raise SystemExit("network")

    monkeypatch.setattr(publish, "send", fail)
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})]))
    new = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:new"]
    monkeypatch.setattr(publish, "send", remote.send)
    run(publish, monkeypatch, tmp_path / "c.sqlite")
    run(publish, monkeypatch, catalogue(tmp_path / "other.sqlite", [unit("ex:other", "hl:p4", {"x": 0, "y": 0, "w": 10, "h": 10})]))
    assert new in crops(remote)
    ids = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    assert len(set(ids.values())) == len(ids)


def test_runs_of_a_published_crop_follow_its_catalogue(layout, monkeypatch, tmp_path):
    _root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
                                             unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")],
                     [("ex:a1", 2, "ex:a3", None, "あえ", "book:a", 1, 1, 0, "あえ")])
    run(publish, monkeypatch, path, "--with-runs")
    runs = remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM runs")
    stats = {r["graphemes"]: r["n"] for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes, n FROM run_stats")}
    assert [r["graphemes"] for r in runs] == ["あえ"]
    assert stats == {"あえ": 1}


def test_a_retired_crop_leaves_the_galleries_and_its_runs_but_keeps_its_id(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    ids = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, revision=3)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [(gone[0], "retired", *gone[2:])]), "--with-runs")
    assert ids["ex:a2"] not in crops(remote)
    assert remote.query("glyph-atlas-v3-runs", "SELECT * FROM runs") == []
    assert remote.query("glyph-atlas-v3-runs", "SELECT * FROM run_stats") == []
    body = json.loads(gzip.decompress((root / "out" / "pages" / f"{ids['ex:a2'] // PAGE}-2.json.gz").read_bytes()))
    assert {"id": "ex:a2", "retired": True}.items() <= next(c for c in body["crops"] if c["id"] == "ex:a2").items()


def test_a_crop_put_back_goes_past_the_events_of_its_earlier_life(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    # Marked once (revision 1, 0 as the store counts it), retired at 0, then put back at 0.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, 1, 0, 0, 1, 1, 1, 3)", (a2,))
        db.execute("UPDATE crops SET revision=1 WHERE id=?", (a2,))
        db.commit()
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", revision=0)
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [(gone[0], "retired", *gone[2:])]))
    assert a2 not in crops(remote)
    run(publish, monkeypatch, catalogue(tmp_path / "back.sqlite", [gone]))
    assert crops(remote)[a2]["revision"] == 2
    count = f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a2}"
    assert remote.query("glyph-atlas-v3", count) == [{"n": 0}]
    assert sqlite3.connect(root / "out" / "atlas.sqlite").execute(count).fetchone() == (0,)


def test_a_crop_put_back_takes_a_revision_no_view_from_before_holds(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    # Two marks, then a review showing あ: revision 3 on the site, 1 as the store counts it.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executemany("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, ?, 0, 0, 1, 1, 1, ?)",
                       [(a2, 1, 3), (a2, 2, 3), (a2, 3, 1)])
        db.execute("UPDATE crops SET revision=3 WHERE id=?", (a2,))
        db.commit()
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "あ", revision=1)
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [(gone[0], "retired", *gone[2:])]))
    back = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", revision=2)
    run(publish, monkeypatch, catalogue(tmp_path / "back.sqlite", [back]))
    # A new revision, above every event and the one it was retired at; the store's 2 is recorded there.
    assert crops(remote)[a2]["revision"] == 4
    assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a2}") == [{"n": 2}]
    assert remote.query("glyph-atlas-v3", f"SELECT revision, kind, published FROM events WHERE crop={a2} AND kind=8") == [
        {"revision": 4, "kind": 8, "published": publish.EVERYTHING}]


def test_a_crop_retired_without_its_revision_is_not_put_back(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    # Seen, undone, seen (1–3), a review (4), then a publication moved it to 5 with no event.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.executemany("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, ?, 0, 0, 1, 1, 1, ?)",
                       [(a2, 1, 3), (a2, 2, 5), (a2, 3, 3), (a2, 4, 1)])
        db.execute("UPDATE crops SET revision=5 WHERE id=?", (a2,))
        db.commit()
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", revision=4)
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [(gone[0], "retired", *gone[2:])]))
    # A bundle written before retired entries kept their revision.
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (a2 // PAGE,)).fetchone()[0]
    path = root / "out" / "pages" / f"{a2 // PAGE}-{rev}.json.gz"
    body = json.loads(gzip.decompress(path.read_bytes()))
    for e in body["crops"]:
        if e["id"] == "ex:a2":
            del e["revision"]
    path.write_bytes(gzip.compress(json.dumps(body).encode()))
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "back.sqlite", [gone]))
    assert a2 not in crops(remote)


def test_a_book_style_moves_no_revision_and_sets_no_boundary(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    before = crops(remote)[a1]
    path = tmp_path / "styles.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE book_styles(document, style)")
    db.execute("INSERT INTO book_styles VALUES('book:a', 'cursive')")
    db.commit()
    with pytest.raises(SystemExit, match=r"--approve-styles (\d+)") as refused:
        run(publish, monkeypatch, path)
    approved = re.search(r"--approve-styles (\d+)", str(refused.value)).group(1)
    # The refused run's frames hold its lock on out/mirror.lock until they are released.
    del refused
    gc.collect()
    run(publish, monkeypatch, path, "--approve-styles", approved)
    after = crops(remote)[a1]
    # A book's style is a fact about the document: open views and undos stand, and the store's count is untouched.
    assert after["style"] != before["style"] and after["revision"] == before["revision"]
    assert remote.query("glyph-atlas-v3", f"SELECT count(*) AS n FROM review_revisions WHERE crop={a1}") == [{"n": 0}]
    assert remote.query("glyph-atlas-v3", f"SELECT count(*) AS n FROM events WHERE crop={a1}") == [{"n": 0}]


def merged_on_the_site(root, remote, crop, target, *, taken=True):
    """`crop` merged into `target` as the site does it: its row goes, an event and an open merge stay. `taken`: a
    publication of the answers has carried that to the local copy."""
    d1 = remote.dbs["glyph-atlas-v3"]
    row = crops(remote)[crop]
    revision = row["revision"] + 1
    d1.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(?,?,0,1,1,1,1,10)", (crop, revision))
    d1.execute("INSERT INTO crop_merges(absorbed,target,submission,actor,at,undone,snapshot) VALUES(?,?,1,1,1,0,?)", (crop, target, json.dumps(row)))
    d1.execute("DELETE FROM crops WHERE id=?", (crop,))
    d1.commit()
    if taken:
        local = sqlite3.connect(root / "out" / "atlas.sqlite")
        local.execute("DELETE FROM crops WHERE id=?", (crop,))
        local.commit()
    return row


@pytest.mark.parametrize("taken", [True, False])
def test_a_page_published_again_does_not_bring_back_a_merged_piece(layout, monkeypatch, tmp_path, capsys, taken):
    root, publish, remote = layout
    known = ids(root)
    merged_on_the_site(root, remote, known["ex:a2"], known["ex:a1"], taken=taken)
    page = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ", priority=2),
            unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3, priority=2)]
    path = catalogue(tmp_path / "c.sqlite", page, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")])
    run(publish, monkeypatch, path, "--with-runs")
    assert known["ex:a2"] not in crops(remote) and crops(remote)[known["ex:a1"]]["priority"] == 2
    assert "1 crops were merged into another or removed on the site and stay off it, e.g. ex:a2" in capsys.readouterr().out
    assert remote.query("glyph-atlas-v3-runs", "SELECT * FROM runs") == []
    # Cut again, it stays away too.
    run(publish, monkeypatch, catalogue(tmp_path / "d.sqlite", [unit("ex:a2", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "い", revision=3)]))
    assert known["ex:a2"] not in crops(remote)


def one_corpus_glyph(tmp_path):
    path = tmp_path / "corpus.sqlite"
    off, sz = write_pack(tmp_path, PACK[2], {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1")})
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[2]}',{off},{sz},'printed',0,'unassessed','codh:b',NULL)")
    db.commit()
    return path


def test_a_corpus_glyph_merged_into_another_is_not_brought_back(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    known = ids(root)
    merged_on_the_site(root, remote, known["codh:g1"], known["ex:a1"])
    run(publish, monkeypatch, one_corpus_glyph(tmp_path))
    assert known["codh:g1"] not in crops(remote)


def removed_on_the_site(root, remote, crop, *, taken=True):
    """The box taken off its page: flagged, its last event saying so."""
    for db in [remote.dbs["glyph-atlas-v3"]] + [sqlite3.connect(root / "out" / "atlas.sqlite")] * taken:
        db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,state,issue) SELECT id,revision+1,cut,1,1,1,1,6,2,7 "
                   "FROM crops WHERE id=?", (crop,))
        db.execute("UPDATE crops SET state=2, revision=revision+1 WHERE id=?", (crop,))
        db.commit()


@pytest.mark.parametrize("taken", [True, False])
@pytest.mark.parametrize(("name", "state", "revision", "y"), [
    ("ex:a2", "checked", 3, 20), ("ex:a2", "checked", 3, 40), ("ex:a2", "checked", 4, 20), ("ex:a2", "flagged", 4, 20), ("codh:g1", "flagged", 3, 0),
    ("codh:g1", None, 0, 0)])
def test_a_removed_piece_stays_removed_when_its_page_is_published_again(layout, monkeypatch, tmp_path, name, state, revision, y, taken):
    root, publish, remote = layout
    crop = ids(root)[name]
    removed_on_the_site(root, remote, crop, taken=taken)
    row = unit(name, "hl:p1", {"x": 0, "y": y, "w": 10, "h": 10}, "い", state=state, revision=revision)
    if name == "codh:g1":
        path = one_corpus_glyph(tmp_path)
        if state:
            db = sqlite3.connect(path)
            db.execute(f"CREATE TABLE units({','.join(UNITS)})")
            db.execute(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})", (row[0], "corpus", *row[2:]))
            db.commit()
    else:
        path = catalogue(tmp_path / "c.sqlite", [row])
    run(publish, monkeypatch, path)
    issue = f"SELECT coalesce(kept_issue,issue) AS n FROM events WHERE crop={crop} ORDER BY revision DESC LIMIT 1"
    assert crops(remote)[crop]["state"] == 2 and remote.query("glyph-atlas-v3", issue) == [{"n": 7}]


@pytest.mark.parametrize("ngrams", [[("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")], []])
def test_runs_that_start_with_a_merged_piece_go(layout, monkeypatch, tmp_path, ngrams):
    root, publish, remote = layout
    known = ids(root)
    merged_on_the_site(root, remote, known["ex:a1"], known["ex:a2"])
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10})], ngrams), "--with-runs")
    assert remote.query("glyph-atlas-v3-runs", "SELECT * FROM runs") == []


def merge_taken_back(remote, crop, row):
    """The merge undone on the site alone; the local copy has not heard of it."""
    d1 = remote.dbs["glyph-atlas-v3"]
    merge = d1.execute("SELECT id FROM events WHERE crop=? AND kind=10", (crop,)).fetchone()[0]
    row = {**row, "revision": row["revision"] + 2}
    d1.execute("UPDATE crop_merges SET undone=1 WHERE absorbed=?", (crop,))
    d1.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,reverses) VALUES(?,?,0,1,1,1,1,5,?)", (crop, row["revision"], merge))
    d1.execute(f"INSERT INTO crops({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
    d1.commit()
    return row


def test_a_crop_brought_back_and_reviewed_on_the_site_keeps_its_review(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    box = {"x": 0, "y": 20, "w": 10, "h": 10}
    row = merged_on_the_site(root, remote, a2, ids(root)["ex:a1"])
    gone = unit("ex:a2", "hl:p1", box, "い", state="checked", revision=3)
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [(gone[0], "retired", *gone[2:])]))
    row = merge_taken_back(remote, a2, row)
    d1 = remote.dbs["glyph-atlas-v3"]
    d1.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,state,issue) VALUES(?,?,0,1,1,1,1,1,2,2)", (a2, row["revision"] + 1))
    d1.execute("UPDATE crops SET state=2, revision=revision+1 WHERE id=?", (a2,))
    d1.commit()
    for name in ("c", "d"):
        run(publish, monkeypatch, catalogue(tmp_path / f"{name}.sqlite", [gone]))
        assert crops(remote)[a2]["state"] == 2
        assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a2}") == [{"n": 4}]


@pytest.mark.parametrize("again", [False, True])
def test_a_merge_changed_while_a_publish_runs_holds(layout, monkeypatch, tmp_path, again):
    root, publish, remote = layout
    known = ids(root)
    a2, target = known["ex:a2"], known["ex:a1"]
    row = merge_taken_back(remote, a2, merged_on_the_site(root, remote, a2, target))
    send, sent = remote.send, []

    def late(database, file, stamp):
        if again and database == "glyph-atlas-v3" and not sent:
            sent.append(stamp)
            merged_on_the_site(root, remote, a2, target, taken=False)
        return send(database, file, stamp)

    monkeypatch.setattr(publish, "send", late)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [
        unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3, priority=2)]))
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    held = local.execute("SELECT revision FROM crops WHERE id=?", (a2,)).fetchone()
    assert bool(sent) == again
    # The site's row, or its absence, stands. A merge made meanwhile reaches the local copy with the answers.
    assert (crops(remote).get(a2) or {}).get("revision") == (None if again else row["revision"])
    assert again or held == (row["revision"],)


def test_the_pieces_of_a_character_left_out_are_not_retired(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    part = unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")
    run(publish, monkeypatch, catalogue(tmp_path / "first.sqlite", [part]))
    known = ids(root)
    merged_on_the_site(root, remote, known["ex:a2"], known["ex:a1"], taken=False)
    path = catalogue(tmp_path / "join.sqlite", [unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 30}, "い", state="checked", revision=3),
                                                (part[0], "retired", *part[2:])])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unit_redirects(id,target)")
    db.execute("INSERT INTO unit_redirects VALUES('ex:a3','ex:a2')")
    db.commit()
    run(publish, monkeypatch, path)
    assert known["ex:a3"] in crops(remote) and known["ex:a2"] not in crops(remote)


def test_a_local_copy_from_before_the_merges_takes_their_table(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    local.execute("DROP TABLE crop_merges")
    local.commit()
    known = ids(root)
    merge_taken_back(remote, known["ex:a2"], merged_on_the_site(root, remote, known["ex:a2"], known["ex:a1"]))
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [
        unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3)]))
    assert known["ex:a2"] in crops(remote)


def test_a_merge_taken_back_is_no_review(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    crop = ids(root)["ex:a2"]
    row = merged_on_the_site(root, remote, crop, ids(root)["ex:a1"])
    d1, local = remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")
    merge = d1.execute("SELECT id FROM events WHERE crop=? AND kind=10", (crop,)).fetchone()[0]
    row["revision"] += 2
    d1.execute("UPDATE crop_merges SET undone=1")
    for db in (d1, local):
        db.execute("INSERT OR IGNORE INTO events(id,crop,revision,cut,gen,actor,submission,at,kind) VALUES(?,?,?,0,1,1,1,1,10)", (merge, crop, row["revision"] - 1))
        db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,reverses) VALUES(?,?,0,1,1,1,1,5,?)", (crop, row["revision"], merge))
        db.execute(f"INSERT INTO crops({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        db.commit()
    assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={crop}") == [{"n": 3}]
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, revision=3)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [(gone[0], "retired", *gone[2:])]))
    assert crop not in crops(remote)


def test_a_corpus_catalogue_keeps_the_review_of_a_corpus_glyph(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    g1 = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["codh:g1"]
    before = crops(remote)[g1]
    path = tmp_path / "corpus.sqlite"
    off, sz = write_pack(tmp_path, PACK[2], {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1")})
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[2]}',{off},{sz},'printed',0,'unassessed','codh:b',NULL)")
    db.commit()
    run(publish, monkeypatch, path)
    after = crops(remote)[g1]
    assert (after["char"], after["state"], after["quiz"], after["revision"]) == (before["char"], before["state"], before["quiz"], 2)
    body = json.loads(gzip.decompress((root / "out" / "pages" / f"{g1 // PAGE}-2.json.gz").read_bytes()))
    assert body["crops"][0]["record_place"] == [PACK[2], off, sz]


def test_a_retirement_older_than_a_review_is_refused(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, revision=1)
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [(gone[0], "retired", *gone[2:])]))
    ids = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    assert ids["ex:a2"] in crops(remote)


def test_a_re_cut_onto_another_crops_glyph_stops_the_publish(layout, monkeypatch, tmp_path):
    _root, publish, _remote = layout
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10})]))


def test_a_crop_cut_again_in_the_box_it_has_may_share_its_glyph(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, shared = ids(root)["ex:a1"], {"x": 0, "y": 20, "w": 10, "h": 10}
    drawn = unit("ex:a1", "hl:p1", shared)
    run(publish, monkeypatch, catalogue(tmp_path / "drawn.sqlite", [
        (*drawn[:-1], json.dumps({**json.loads(drawn[-1]), "box_pending": True, "image_sha256": "1"}))]))
    before = crops(remote)[a1]["cut"]
    run(publish, monkeypatch, catalogue(tmp_path / "again.sqlite", [
        (*drawn[:-1], json.dumps({**json.loads(drawn[-1]), "image_sha256": "2"}))]))
    assert crops(remote)[a1]["cut"] == before + 1


def test_a_crop_cut_again_in_the_box_it_has_still_holds_its_place_against_a_new_crop(layout, monkeypatch, tmp_path):
    _root, publish, _remote = layout
    box = {"x": 0, "y": 20, "w": 10, "h": 10}
    a2 = unit("ex:a2", "hl:p1", box, "い", state="checked", revision=3)

    def stored(name, sha, *more):
        return catalogue(tmp_path / name, [(*a2[:-1], json.dumps({**json.loads(a2[-1]), "image_sha256": sha})), *more])
    run(publish, monkeypatch, stored("one.sqlite", "1"))
    with pytest.raises(SystemExit, match="slot matcher"):
        run(publish, monkeypatch, stored("two.sqlite", "2", unit("ex:new", "hl:p1", box)))


def test_a_box_a_reviewer_redrew_onto_another_crops_glyph_is_published_as_the_site_holds_it(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    a1 = unit("ex:a1", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10})
    data = {**json.loads(a1[-1]), "box_pending": True}
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [(*a1[:-1], json.dumps(data))]))
    page = ids(root)["ex:a1"] // PAGE
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (page,)).fetchone()[0]
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{page}-{rev}.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:a1")
    assert entry["box"] == {"x": 0, "y": 20, "w": 10, "h": 10}


def test_a_known_crop_with_another_box_is_re_cut_under_its_own_id(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    before = crops(remote)[a2]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い",
                                                                     state="checked", revision=3)]))
    after = crops(remote)[a2]
    assert ids(root)["ex:a2"] == a2 and after["cut"] == before["cut"] + 1
    assert {k: after[k] for k in ("char", "state")} == {k: before[k] for k in ("char", "state")}
    # A new cut is a change a reviewer sees: one revision on, with a publication event holding the new cut;
    # the store's count and its anchor are untouched, as the publication did not speak for the crop.
    assert after["revision"] == before["revision"] + 1
    assert remote.query("glyph-atlas-v3", f"SELECT revision, cut, kind, published FROM events WHERE crop={a2}") == [
        {"revision": after["revision"], "cut": after["cut"], "kind": 8, "published": publish.SET_BITS["cut"]}]
    assert remote.query("glyph-atlas-v3", f"SELECT count(*) AS n FROM review_revisions WHERE crop={a2}") == [{"n": 0}]
    assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a2}") == [{"n": before["revision"]}]
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{a2 // PAGE}-2.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:a2")
    assert entry["box"] == {"x": 2, "y": 22, "w": 12, "h": 9}


def test_a_re_cut_still_outlining_its_old_box_stops_the_publish(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    box = {"x": 20, "y": 220, "w": 120, "h": 90}
    row = unit("ex:a2", "hl:p1", box, "い", state="checked", revision=3)

    def stored(name, **fields):
        return catalogue(tmp_path / name, [(*row[:-1], json.dumps({**json.loads(row[-1]), **fields}))])
    before = crops(remote)[ids(root)["ex:a2"]]["cut"]
    with pytest.raises(SystemExit, match="crop_box that is not their box"):
        run(publish, monkeypatch, stored("old.sqlite", crop_box={"x": 0, "y": 200, "w": 100, "h": 100}))
    # The box in the pixels of a picture half the page's size.
    run(publish, monkeypatch, stored("new.sqlite", crop_box={"x": 10, "y": 110, "w": 60, "h": 45}, source_scale=[0.5, 0.5]))
    assert crops(remote)[ids(root)["ex:a2"]]["cut"] == before + 1


def test_a_re_cut_to_a_redrawn_box_leaves_it_pending_no_longer(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = ids(root)["ex:a1"], ids(root)["ex:a2"]
    redrawn = {"x": 2, "y": 22, "w": 12, "h": 9}
    # A reviewer redrew a2 to the box the catalogue now cuts; a1 was redrawn again since its import.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 2, 22, 12, 9 "
                   "FROM crops WHERE id=?", (a2,))
        db.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 3, 3, 5, 5 "
                   "FROM crops WHERE id=?", (a1,))
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", redrawn, "い", state="checked", revision=3),
                                                                 unit("ex:a1", "hl:p1", {"x": 1, "y": 1, "w": 9, "h": 9})]))
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        boxes = {crop: box for crop, *box in db.execute("SELECT crop, x, y, w, h FROM reviews")}
        assert boxes == {a2: [None] * 4, a1: [3, 3, 5, 5]}


def with_locks(root, site):
    if not site.execute("SELECT 1 FROM sqlite_master WHERE name='crop_field_locks'").fetchone():
        migration = (Path(__file__).resolve().parents[1] / "apps/cloudflare/migrations-atlas/0054_field_provenance.sql").read_text()
        for db in (site, sqlite3.connect(root / "out" / "atlas.sqlite")):
            db.executescript(migration)


def test_a_re_cut_of_a_crop_locked_on_the_site_leaves_its_record(layout, monkeypatch, tmp_path, capsys):
    """A box drawn again since the cut: the page's record would show the new cut while D1 keeps the old one."""
    root, publish, remote = layout
    a2, site = ids(root)["ex:a2"], remote.dbs["glyph-atlas-v3"]
    with_locks(root, site)
    before = site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0]
    site.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 3, 3, 5, 5 FROM crops WHERE id=?", (a2,))
    site.execute("INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at) VALUES(?,0,?,0,'{}','u','s',0)",
                 (a2, before + 1))
    site.commit()
    page = site.execute("SELECT rev FROM pages WHERE id=?", (a2 // publish.PAGE,)).fetchone()[0]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い", revision=-1)]))
    assert "1 crops hold a reviewer's lock on the site" in capsys.readouterr().out
    assert site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0] == before
    assert site.execute("SELECT rev FROM pages WHERE id=?", (a2 // publish.PAGE,)).fetchone()[0] == page
    assert site.execute("SELECT x, y, w, h FROM reviews WHERE crop=?", (a2,)).fetchone()[:] == (3, 3, 5, 5)


@pytest.mark.parametrize("locked", [None, "ex:a1", "ex:a2"])
def test_pieces_of_a_character_are_joined_whole_or_not_at_all(layout, monkeypatch, tmp_path, locked):
    root, publish, remote = layout
    a1, a2, site = ids(root)["ex:a1"], ids(root)["ex:a2"], remote.dbs["glyph-atlas-v3"]
    with_locks(root, site)
    if locked:
        site.execute("INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at) "
                     "VALUES(?,1,0,0,'\"い\"','u','s',0)", (ids(root)[locked],))
        site.commit()
    before = crops(remote)
    path = catalogue(tmp_path / "c.sqlite", [
        unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 40, "h": 40}, revision=-1),
        ("ex:a2", "retired", *[None] * 6, before[a2]["revision"], 1, None, 1, "book:a", None, None, json.dumps({"page_id": "hl:p1"}))])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unit_redirects(id, target)")
    db.execute("INSERT INTO unit_redirects VALUES('ex:a2', 'ex:a1')")
    db.commit()
    run(publish, monkeypatch, path)
    after = crops(remote)
    if locked:
        assert after == before
    else:
        assert after[a1]["cut"] == before[a1]["cut"] + 1 and a2 not in after


def test_a_re_cut_left_out_for_a_lock_still_holds_its_place(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2, site = ids(root)["ex:a2"], remote.dbs["glyph-atlas-v3"]
    with_locks(root, site)
    site.execute("INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at) VALUES(?,1,0,0,'{}','u','s',0)", (a2,))
    site.commit()
    # ex:a2 would move away, and a new crop take its place; the lock keeps ex:a2 where it is.
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [
            unit("ex:a2", "hl:p1", {"x": 60, "y": 60, "w": 10, "h": 10}, "い", revision=-1),
            unit("ex:new", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い")]))


def test_a_box_drawn_while_a_publish_runs_keeps_its_own_cut_to_come(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2, site = ids(root)["ex:a2"], remote.dbs["glyph-atlas-v3"]
    with_locks(root, site)
    before = site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0]
    # The site holds the newer box; the publish read the older one when it started.
    site.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 3, 3, 5, 5 FROM crops WHERE id=?", (a2,))
    site.execute("INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at) VALUES(?,1,?,0,'\"い\"','u','s',0)",
                 (a2, before + 1))
    site.commit()
    monkeypatch.setattr(publish, "pending_boxes", lambda crops: {a2: {"x": 2, "y": 22, "w": 12, "h": 9}})
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い", revision=-1)]))
    assert site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0] == before
    assert site.execute("SELECT x, y, w, h FROM reviews WHERE crop=?", (a2,)).fetchone()[:] == (3, 3, 5, 5)
    assert [r[:] for r in site.execute("SELECT field, cut FROM crop_field_locks WHERE crop=?", (a2,))] == [(1, before + 1)]


def test_a_re_cut_settles_a_redraw_and_locks_only_the_site_holds(layout, monkeypatch, tmp_path):
    """The local copy takes in no waiting box and no lock from the site, so the publish asks D1 for the box."""
    root, publish, remote = layout
    a2, site = ids(root)["ex:a2"], remote.dbs["glyph-atlas-v3"]
    with_locks(root, site)
    before = site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0]
    site.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 2, 22, 12, 9 FROM crops WHERE id=?", (a2,))
    # The character was confirmed with the new box, the form on the cut before it.
    site.executemany("INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at) VALUES(?,?,?,0,?,'u','s',0)",
                     [(a2, 0, before + 1, '{"h":9,"w":12,"x":2,"y":22}'), (a2, 1, before + 1, '"い"'), (a2, 2, before, '"い"')])
    site.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い", revision=-1)]))
    assert site.execute("SELECT cut FROM crops WHERE id=?", (a2,)).fetchone()[0] == before + 1
    assert site.execute("SELECT x, y, w, h FROM reviews WHERE crop=?", (a2,)).fetchone()[:] == (None,) * 4
    assert [r[:] for r in site.execute("SELECT field, cut FROM crop_field_locks WHERE crop=? ORDER BY field", (a2,))] == [(0, before + 1), (1, before + 1)]
    assert [r[:] for r in site.execute("SELECT field, action, old_value FROM field_lock_audit WHERE crop=?", (a2,))] == [(2, "invalidate", '"い"')]


class Drawn:
    """ex:a2 on the site: drawn, claimed on, and cut again by a publication from a page image."""

    def __init__(self, layout, monkeypatch, tmp_path):
        self.root, self.publish, remote = layout
        self.monkeypatch, self.path, self.remote = monkeypatch, tmp_path / "c.sqlite", remote
        self.site, self.crop = remote.dbs["glyph-atlas-v3"], ids(self.root)["ex:a2"]
        # As the Worker resolves a slot after a write, from the crop as its page record shows it.
        self.record = {"box": {"x": 0, "y": 20, "w": 10, "h": 10}, "image_sha256": "px1"}

    def claims(self):
        return importlib.import_module("claims")

    def resolve(self):
        cut = self.site.execute("SELECT cut FROM crops WHERE id=?", (self.crop,)).fetchone()[0]
        self.site.executescript("\n".join(self.claims().settle_statements([self.claims().shown_as(self.crop, cut, self.record)])))

    def draw(self, box):
        self.site.execute("INSERT OR REPLACE INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, ?, ?, ?, ? FROM crops WHERE id=?",
                          (*(box or [None] * 4), self.crop))
        self.resolve()

    def claim(self, by, box, value, pixels="px1"):
        effective = self.site.execute(f"SELECT {self.claims().effective_cut(self.crop)}").fetchone()[0]
        self.site.execute("INSERT INTO assertions(id,subject,crop,cut,predicate,scope,slot,object,tier,asserted_by,asserted_at) "
                          "VALUES(?,'ex:a2',?,?,'has_grapheme','','',?,'observed',?,'2026-01-01T00:00:00.000Z')", (by, self.crop, effective, value, by))
        self.site.execute("INSERT INTO assertion_evidence(assertion,kind,ref,crop,cut) VALUES(?,'crop',?,?,?)",
                          (by, f"x@{pixels}@{','.join(map(str, box))}", self.crop, effective))
        self.resolve()

    def publish_box(self, box, pixels="px1", *flags):
        self.record = {"box": dict(zip("xywh", box, strict=True)), "image_sha256": pixels}
        *rest, data = unit("ex:a2", "hl:p1", self.record["box"], "い", state="checked", revision=3)
        self.path.unlink(missing_ok=True)
        run(self.publish, self.monkeypatch, catalogue(self.path, [(*rest, json.dumps({**json.loads(data), "image_sha256": pixels}))]), *flags)

    def held(self):
        """The slot as the site's readers find it: by the crop's effective cut."""
        self.site.row_factory = None
        return self.site.execute("SELECT status, object, supporting FROM current_claims c WHERE c.crop=? AND c.predicate='has_grapheme' AND c.cut="
                                 + self.claims().effective_cut("c.crop"), (self.crop,)).fetchall()


@pytest.fixture
def drawn(layout, monkeypatch, tmp_path):
    return Drawn(layout, monkeypatch, tmp_path)


B, C, D = [2, 22, 12, 9], [3, 23, 12, 9], [4, 24, 12, 9]


def test_a_claim_made_on_a_drawn_box_while_it_is_published_holds_on_it(drawn):
    drawn.draw(B)
    upload, claimed = drawn.remote.upload, []
    drawn.monkeypatch.setattr(drawn.publish, "upload", lambda files, *rest: (
        claimed or claimed.append(drawn.claim("r1", B, "U+4E00")), upload(files, *rest)))
    drawn.publish_box(B)
    assert claimed and drawn.held() == [("asserted", "U+4E00", '["r1"]')]


def test_a_claim_on_a_drawn_box_holds_through_the_publication_of_the_boxes_drawn_before_it(drawn):
    """B is exported, and C drawn over it; C is exported, and D drawn over that and claimed."""
    drawn.draw(C)
    drawn.publish_box(B)
    drawn.draw(D)
    drawn.claim("r1", D, "U+4E00")
    drawn.publish_box(C)
    assert drawn.held() == [("asserted", "U+4E00", '["r1"]')]
    drawn.publish_box(D)
    assert drawn.held() == [("asserted", "U+4E00", '["r1"]')]
    assert drawn.site.execute("SELECT x FROM reviews WHERE crop=?", (drawn.crop,)).fetchone() == (None,)


def test_a_claim_on_another_box_is_not_read_on_the_one_published_and_comes_back_with_its_own(drawn):
    drawn.claim("r0", [0, 20, 10, 10], "U+4E00")
    drawn.draw(B)
    drawn.claim("r1", B, "U+4E8C")
    drawn.draw(C)
    assert drawn.held() == []
    drawn.claim("r2", C, "U+4E09")
    assert drawn.held() == [("asserted", "U+4E09", '["r2"]')]
    # D, which nobody claimed on, is published: C waits still, and undone leaves D with no claim.
    drawn.publish_box(D)
    assert drawn.held() == [("asserted", "U+4E09", '["r2"]')]
    drawn.draw(None)
    assert drawn.held() == []
    for box, held in ((B, [("asserted", "U+4E8C", '["r1"]')]), ([0, 20, 10, 10], [("asserted", "U+4E00", '["r0"]')]), (D, [])):
        drawn.draw(box)
        assert drawn.held() == held, box
    drawn.draw(B)
    drawn.publish_box(B)
    assert drawn.held() == [("asserted", "U+4E8C", '["r1"]')]


def test_a_claim_on_a_box_drawn_back_to_the_one_published_holds_before_and_after(drawn):
    drawn.claim("r0", [0, 20, 10, 10], "U+4E00")
    drawn.draw(B)
    drawn.draw([0, 20, 10, 10])
    drawn.claim("r1", [0, 20, 10, 10], "U+4E00")
    assert drawn.held() == [("asserted", "U+4E00", '["r0","r1"]')]
    # The same box again is no new cut, so the drawing waits still.
    drawn.publish_box([0, 20, 10, 10])
    assert drawn.held() == [("asserted", "U+4E00", '["r0","r1"]')]
    drawn.draw(None)
    assert drawn.held() == [("asserted", "U+4E00", '["r0","r1"]')]


def test_a_claim_on_a_drawn_box_of_a_page_image_since_replaced_holds_no_longer(drawn):
    drawn.publish_box(B)
    drawn.draw(C)
    drawn.claim("r1", C, "U+4E00")
    drawn.publish_box(B, "px2")
    assert drawn.site.execute("SELECT cut FROM crops WHERE id=?", (drawn.crop,)).fetchone() == (2,)
    assert drawn.held() == []
    drawn.draw(None)
    assert drawn.held() == []
    drawn.draw(C)
    assert drawn.held() == []


def test_a_claim_on_a_drawn_box_does_not_hold_on_that_box_published_from_another_page_image(drawn):
    drawn.publish_box(B)
    drawn.draw(C)
    drawn.claim("r1", C, "U+4E00")
    drawn.publish_box(C, "px2")
    assert drawn.held() == []
    drawn.publish_box(C, "px1")
    assert drawn.held() == [("asserted", "U+4E00", '["r1"]')]


def test_runs_a_publication_filed_by_a_claim_are_filed_back_when_it_stops_whoever_fails_to(drawn):
    """The claim on C is revived by the publication of B, whose reconcile files the run; C is drawn over, and the Worker's filing fails."""
    root, site, runs = drawn.root, drawn.site, drawn.remote.dbs["glyph-atlas-v3-runs"]
    a1 = ids(root)["ex:a1"]
    filed = lambda: runs.execute("SELECT graphemes FROM runs").fetchall()
    drawn.draw(C)
    drawn.claim("r1", C, "U+4E00")
    drawn.publish_box(B, "px1", "--with-runs")
    assert filed() == [("あ一",)] and runs.execute("SELECT first, size, crop FROM run_moves").fetchall() == [(a1, 2, drawn.crop)]
    drawn.draw(D)
    site.commit()
    assert drawn.held() == [] and filed() == [("あ一",)]
    drawn.path.unlink()
    run(drawn.publish, drawn.monkeypatch, catalogue(drawn.path, [unit("ex:a4", "hl:p1", {"x": 0, "y": 60, "w": 10, "h": 10}, "お")]), "--with-runs")
    assert filed() == [("あい",)] and runs.execute("SELECT count(*) FROM run_moves").fetchone() == (0,)


def test_the_claims_of_crops_are_found_by_their_index(drawn):
    _, write, _ = drawn.claims().settle_statements([drawn.claims().shown_as(drawn.crop, 0, drawn.record)])
    plan = [row[3] for row in drawn.site.execute("EXPLAIN QUERY PLAN " + write)]
    assert not [step for step in plan if re.match(r"SCAN (a|x|e|c|rv)\b", step)]
    assert any("assertion_crop" in step for step in plan)


def test_the_claims_of_the_crops_cut_again_alone_are_resolved_and_their_grapheme_claims_filed(drawn):
    """A publication that revives a grapheme claim dates it, so that `reconcile` files its crop's runs."""
    drawn.draw(C)
    drawn.claim("r1", C, "U+4E00")
    drawn.site.execute("UPDATE current_claims SET at='2026-01-01T00:00:00.000Z'")
    drawn.site.commit()
    drawn.publish_box(B)
    at, = drawn.site.execute("SELECT at FROM current_claims WHERE crop=?", (drawn.crop,)).fetchone()
    assert at > "2026-01-01T00:00:00.000Z"
    run, = (drawn.root / "out" / "publish").iterdir()
    assert [path.name.startswith("claims-") for path in run.glob("claims-*.sql")] == [True]
    assert "claims settled" in drawn.publish.journal(run)


def test_the_first_publish_resolves_every_claimed_crop_by_its_box_once(drawn):
    """A slot resolved by cut alone before: a claim on a drawing the published box replaced, shown on it."""
    drawn.publish_box(D)
    # A copy kept from before the pass.
    with sqlite3.connect(drawn.root / "out" / "mirror.sqlite") as mirror:
        mirror.execute("DELETE FROM meta WHERE key=?", (drawn.publish.SETTLED_BY_BOX,))
    drawn.claim("r1", B, "U+4E00")
    drawn.site.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                       "VALUES('ex:a2','has_grapheme','','',?,1,'asserted','U+4E00','[]','[\"r1\"]','[]','ledger-r1','t')", (drawn.crop,))
    drawn.site.commit()
    assert drawn.held() == [("asserted", "U+4E00", '["r1"]')]
    other = drawn.root / "other.sqlite"
    run(drawn.publish, drawn.monkeypatch, catalogue(other, [unit("ex:a4", "hl:p1", {"x": 0, "y": 60, "w": 10, "h": 10}, "お")]))
    assert drawn.held() == []
    first = sorted(path.name for path in (drawn.root / "out" / "publish").glob("*/claims-*.sql"))
    assert len(first) == 1
    other.unlink()
    run(drawn.publish, drawn.monkeypatch, catalogue(other, [unit("ex:a5", "hl:p1", {"x": 0, "y": 80, "w": 10, "h": 10}, "か")]))
    assert sorted(path.name for path in (drawn.root / "out" / "publish").glob("*/claims-*.sql")) == first


def test_a_statement_writes_each_parameter_once_whatever_the_values_hold(drawn):
    assert drawn.claims().statement("SELECT ?1, ?2", '["1?2x"]', "[]") == "SELECT '[\"1?2x\"]', '[]';"


def test_a_crop_is_shown_in_every_encoding_of_its_cut_and_by_whole_numbers(drawn):
    record = {"image_sha256": "q", "encodings": [{"pixels": "p"}], "box": {"x": 5.0, "y": 0, "w": 10, "h": 10}}
    assert drawn.claims().shown_as(1, 2, record) == [1, 2, ["@q", "@p"], "@5,0,10,10"]
    assert drawn.claims().shown_as(1, 2, {**record, "box": {"x": 5.5, "y": 0, "w": 10, "h": 10}})[3] is None


def test_a_crop_cut_again_with_no_claim_sends_nothing_for_claims(drawn):
    drawn.publish_box(B)
    run, = (drawn.root / "out" / "publish").iterdir()
    assert not list(run.glob("claims-*.sql")) and "claims settled" in drawn.publish.journal(run)


def test_a_re_cut_over_a_neighbour_stands_only_as_a_reviewer_drew_it(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    # a2 re-cut onto a1's glyph: a box no reviewer drew there would let two crops trade a glyph.
    over = {"x": 0, "y": 1, "w": 10, "h": 10}
    with pytest.raises(SystemExit, match="need the slot matcher"):
        run(publish, monkeypatch, catalogue(tmp_path / "a.sqlite", [unit("ex:a2", "hl:p1", over, "い", revision=3)]))
    # The same box, redrawn by a reviewer on the site, is the crop's own.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("INSERT INTO reviews(crop, gen, at, char, state, x, y, w, h) SELECT id, 0, 0, char, 1, 0, 1, 10, 10 "
                   "FROM crops WHERE id=?", (a2,))
        db.commit()
    before = crops(remote)[a2]["cut"]
    run(publish, monkeypatch, catalogue(tmp_path / "b.sqlite", [unit("ex:a2", "hl:p1", over, "い", revision=3)]))
    assert crops(remote)[a2]["cut"] == before + 1
    assert remote.query("glyph-atlas-v3", f"SELECT x FROM reviews WHERE crop={a2}") == [{"x": None}]


def test_a_publication_that_does_not_speak_for_a_crop_leaves_the_stores_revision_alone(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    # The store last spoke for the crop at its revision 2, the crop's 3; a review since is not yet imported.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind) VALUES(?, 4, 0, 0, 1, 1, 1, 1)", (a2,))
        db.execute("UPDATE crops SET revision=4 WHERE id=?", (a2,))
        db.execute("INSERT INTO review_revisions(crop, revision, at) VALUES(?, 2, 3)", (a2,))
        db.commit()
    # A catalogue behind the site: its revision speaks for nothing, but its new cut applies.
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い", revision=2)]))
    assert crops(remote)[a2]["revision"] == 5
    assert remote.query("glyph-atlas-v3", f"SELECT revision, at FROM review_revisions WHERE crop={a2}") == [{"revision": 2, "at": 3}]
    assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={a2}") == [{"n": 3}]


def test_a_re_cut_takes_a_marked_crop_back_to_pending_with_its_event(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    # A round marked the crop seen at its first cut: its state is the mark, one revision on.
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("UPDATE crops SET state=3, revision=1 WHERE id=?", (a1,))
        db.execute("INSERT INTO reviews(crop, gen, at, char, state) SELECT id, 0, 0, char, 3 FROM crops WHERE id=?", (a1,))
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 1, "y": 1, "w": 9, "h": 9})]))
    after = crops(remote)[a1]
    # The new cut moves it on to 2 with a boundary; clearing the mark is event 3.
    assert (after["cut"], after["state"], after["revision"]) == (1, 0, 3)
    db = remote.dbs["glyph-atlas-v3"]
    assert [tuple(r) for r in db.execute("SELECT crop, revision, cut, actor, submission, kind, state FROM events ORDER BY revision")] == [
        (a1, 2, 1, 0, 0, 8, None), (a1, 3, 1, 0, 0, 7, 0)]
    assert [tuple(r) for r in db.execute("SELECT state FROM reviews")] == [(0,)]
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    assert local.execute("SELECT state, revision FROM crops WHERE id=?", (a1,)).fetchone() == (0, 3)
    # A crop that is not marked keeps its state through a re-cut: only the new cut's publication event.
    run(publish, monkeypatch, catalogue(tmp_path / "d.sqlite", [unit("ex:a1", "hl:p1", {"x": 2, "y": 2, "w": 8, "h": 8})]))
    assert [tuple(r) for r in db.execute("SELECT kind, count(*) FROM events GROUP BY kind ORDER BY kind")] == [(7, 1), (8, 2)]


def test_fields_a_catalogue_does_not_carry_keep_their_values(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1 = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["ex:a1"]
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("UPDATE crops SET form=7, cluster=8, cut=3, flags=4 WHERE id=?", (a1,))
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お")]))
    c = crops(remote)[a1]
    assert (c["form"], c["cluster"], c["cut"], c["flags"]) == (7, 8, 3, 4)


def test_a_corpus_overlay_sets_the_reviewed_style(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    g1 = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))["codh:g1"]
    path = tmp_path / "corpus.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[1]}',0,100,'printed',0,'unassessed','codh:b',NULL)")
    db.execute(f"CREATE TABLE units({','.join(UNITS)})")
    db.execute(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})",
               ("codh:g1", "corpus", "か", None, None, "printed", "kana", "checked", 5, 0, 1, 1, "codh:b", "cursive", None, "{}"))
    db.commit()
    run(publish, monkeypatch, path)
    styles = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT key, code FROM codes WHERE field='style'"))
    assert crops(remote)[g1]["style"] == styles["cursive"]
    assert remote.query("glyph-atlas-v3", f"SELECT {publish.LOGICAL} AS n FROM crops c WHERE c.id={g1}") == [{"n": 5}]


def test_a_change_of_page_facts_alone_moves_the_page_revision(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE pages(id, document, data)")
    db.execute("INSERT INTO pages VALUES('hl:p2', 'book:a', ?)", (json.dumps({"iiif": "https://example.org/p2"}),))
    db.commit()
    run(publish, monkeypatch, path)
    pid = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT key, id FROM pages"))["hl:p2"]
    assert remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pid}") == [{"rev": 2}]
    body = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-2.json.gz").read_bytes()))
    # The book's other page has no facts, so this one has no neighbour.
    assert body["page"] == {"iiif": "https://example.org/p2", "previous": None, "next": None}
    assert [c["id"] for c in body["crops"]] == ["ex:b1"]


def test_republishing_a_page_with_delta_crops_preserves_existing_page_crops(layout, monkeypatch, tmp_path):
    root, publish, _ = layout
    first = page_catalogue(
        tmp_path / "first.sqlite",
        [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")],
        {"hl:p1": {"id": "hl:p1", "document": "book:a", "title": "Book", "page_number": 1, "crops": ["ex:a1"]}},
    )
    run(publish, monkeypatch, first)
    delta = page_catalogue(
        tmp_path / "delta.sqlite",
        [unit("gap:hl:p1:0", "hl:p1", {"x": 20, "y": 0, "w": 10, "h": 10}, "い")],
        {"hl:p1": {"id": "hl:p1", "document": "book:a", "title": "Book", "page_number": 1, "crops": ["gap:hl:p1:0"]}},
    )
    run(publish, monkeypatch, delta)
    pid, rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute(
        "SELECT id, rev FROM pages WHERE key='hl:p1'"
    ).fetchone()
    body = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))
    assert body["page"]["crops"] == ["gap:hl:p1:0", "ex:a1"]
    assert {c["id"] for c in body["crops"]} >= {"ex:a1", "gap:hl:p1:0"}


def page_catalogue(path, units, pages):
    """A catalogue of `units` with the facts of `pages` of book:a, {key: facts}."""
    db = sqlite3.connect(catalogue(path, units))
    db.execute("CREATE TABLE pages(id, document, data)")
    db.executemany("INSERT INTO pages VALUES(?, 'book:a', ?)", [(key, json.dumps(facts)) for key, facts in pages.items()])
    db.commit()
    return path


def test_published_credits_take_the_words_a_reader_should_see(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    noted, whole = "unstated holder, via Wikimedia Commons, https://example.org/x", "国立国会図書館 National Diet Library, JAPAN"
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "う")]
    units = [(*u[:-1], json.dumps({**json.loads(u[-1]), "attribution": a, "cut_at": "2026-10-03"}))
             for u, a in zip(units, (noted, "unresolved for review: no licence statement"), strict=True)]
    run(publish, monkeypatch, page_catalogue(tmp_path / "c.sqlite", units, {
        "hl:p1": {"page_number": 1, "attribution": noted}, "hl:p2": {"page_number": 2, "attribution": whole}}))
    pages = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT key, id FROM pages"))

    def bundle(key):
        rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pages[key]}")[0]["rev"]
        return rev, json.loads(gzip.decompress((root / "out" / "pages" / f"{pages[key]}-{rev}.json.gz").read_bytes()))
    before = {key: bundle(key) for key in ("hl:p1", "hl:p2")}
    crops = remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id")
    sys.modules.pop("credits", None)
    credits = importlib.import_module("credits")
    credits.main([str(tmp_path / "credits.sqlite")])
    assert dict(sqlite3.connect(tmp_path / "credits.sqlite").execute("SELECT * FROM credits")) == {
        noted: "Wikimedia Commons, https://example.org/x", "unresolved for review: no licence statement": None}

    run(publish, monkeypatch, tmp_path / "credits.sqlite")
    (rev, page), (other_rev, other) = bundle("hl:p1"), bundle("hl:p2")
    assert page["page"] == {**before["hl:p1"][1]["page"], "attribution": "Wikimedia Commons, https://example.org/x"}
    assert other["page"] == before["hl:p2"][1]["page"], "a credit that needs no change stays"
    entries = {c["id"]: c for c in (*page["crops"], *other["crops"])}
    held = {c["id"]: c for key in before for c in before[key][1]["crops"]}
    assert entries["ex:a1"] == {**held["ex:a1"], "attribution": "Wikimedia Commons, https://example.org/x"}
    assert entries["ex:b1"] == {k: v for k, v in held["ex:b1"].items() if k != "attribution"}
    assert entries["ex:a2"] == held["ex:a2"]
    assert (rev, other_rev) == (before["hl:p1"][0] + 1, before["hl:p2"][0] + 1)
    assert remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id") == crops, "no crop row changes"
    capsys.readouterr()
    run(publish, monkeypatch, tmp_path / "credits.sqlite")
    assert "nothing changed" in capsys.readouterr().out
    # A retired crop's record loses its credit too, and a page with no live crop left is passed over.
    path = root / "out" / "pages" / f"{pages['hl:p2']}-{other_rev}.json.gz"
    gone = "unresolved for review: no licence statement"
    path.write_bytes(gzip.compress(json.dumps({**other, "page": {**other["page"], "attribution": gone},
                                               "crops": [{**c, "retired": True, "attribution": gone} for c in other["crops"]]}).encode()))
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("DELETE FROM crops WHERE id >= ? AND id < ?", (pages["hl:p2"] * publish.PAGE, (pages["hl:p2"] + 1) * publish.PAGE))
        db.commit()
    run(publish, monkeypatch, tmp_path / "credits.sqlite")
    assert "credits: 1 crops and 0 pages" in capsys.readouterr().out
    assert all("attribution" not in c for c in bundle("hl:p2")[1]["crops"])
    with sqlite3.connect(tmp_path / "credits.sqlite") as db:
        db.execute("CREATE TABLE media(key)")
    with pytest.raises(SystemExit, match="holds credits alone"):
        run(publish, monkeypatch, tmp_path / "credits.sqlite")


def test_a_corpus_record_is_written_again_with_the_credit_a_reader_should_see(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    noted = "橋本雄太, Honkoku-Lines v2.0; transcriptions from みんなで翻刻 (CC BY-SA 4.0); images per holder"
    old = {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1"),
           "attribution": "国立国会図書館", "text_attribution": noted, "box": {"x": 1}}
    raw = json.dumps(old, ensure_ascii=False).encode()
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    (fetched / PACK[1].removeprefix("packs/")).write_bytes(b"x" * 40 + raw)
    (tmp_path / "packs").mkdir(exist_ok=True)
    (tmp_path / PACK[1]).write_bytes(b"x" * 40 + raw)
    db = sqlite3.connect(tmp_path / "c.sqlite")
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[1]}',40,{len(raw)},'printed',0,'unassessed','codh:b',NULL)")
    db.commit()
    run(publish, monkeypatch, tmp_path / "c.sqlite")
    crops = remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id")
    sys.modules.pop("record_credits", None)
    record_credits = importlib.import_module("record_credits")
    capsys.readouterr()
    record_credits.main([str(tmp_path / "out1"), "--books", "codh:", "--list"])
    assert capsys.readouterr().out.split() == [PACK[1].removeprefix("packs/")]
    record_credits.main([str(tmp_path / "out1"), "--books", "book:", "--packs", str(fetched)])
    assert "0 of 0 records" in capsys.readouterr().out
    record_credits.main([str(tmp_path / "out2"), "--books", "codh:", "--packs", str(fetched)])
    (glyph, pack, offset, size, *replaced), = sqlite3.connect(tmp_path / "out2" / "records.sqlite").execute("SELECT * FROM record_places")
    assert replaced == [PACK[1], 40, len(raw)]
    new = json.loads((tmp_path / "out2" / pack).read_bytes()[offset:offset + size])
    assert new == {**old, "text_attribution": "橋本雄太, Honkoku-Lines v2.0; みんなで翻刻 (CC BY-SA 4.0)"}

    run(publish, monkeypatch, tmp_path / "out2" / "records.sqlite")
    pid = ids(root)["codh:g1"] // publish.PAGE
    rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pid}")[0]["rev"]
    entry, = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))["crops"]
    assert (glyph, entry["record_place"]) == ("codh:g1", [pack, offset, size])
    assert remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id") == crops, "no crop row changes"
    capsys.readouterr()
    run(publish, monkeypatch, tmp_path / "out2" / "records.sqlite")
    assert "nothing changed" in capsys.readouterr().out
    # A record published since the catalogue was written is kept, not put back.
    off_other, sz_other = write_pack(tmp_path / "out2", PACK[2], old)
    with sqlite3.connect(tmp_path / "out2" / "records.sqlite") as db:
        db.execute("UPDATE record_places SET object=?, offset=?, size=?, old_offset=41", (PACK[2], off_other, sz_other))
    with pytest.raises(SystemExit, match="published since the catalogue was written, e.g. codh:g1"):
        run(publish, monkeypatch, tmp_path / "out2" / "records.sqlite")
    with sqlite3.connect(tmp_path / "out2" / "records.sqlite") as db:
        db.execute("DELETE FROM record_places")
        db.execute(f"INSERT INTO record_places VALUES('ex:a1', '{PACK[2]}', {off_other}, {sz_other}, '{PACK[1]}', 0, 1)")
    with pytest.raises(SystemExit, match="no published record, e.g. ex:a1"):
        run(publish, monkeypatch, tmp_path / "out2" / "records.sqlite")


def test_a_book_cut_from_its_pages_takes_the_title_of_its_page_records(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    db = sqlite3.connect(catalogue(tmp_path / "c.sqlite", [
        unit("te:g1", "te:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, document="te:1")]))
    db.execute("CREATE TABLE pages(id, document, data)")
    db.execute("INSERT INTO pages VALUES('te:p1', 'te:1', ?)", (json.dumps({"title": "聯珠篆文", "page_number": 1}),))
    db.commit()
    path = tmp_path / "c.sqlite"
    run(publish, monkeypatch, path)
    titles = lambda: dict(remote.dbs["glyph-atlas-v3"].execute("SELECT key, title FROM books"))
    assert titles()["te:1"] == "聯珠篆文"
    # A book published with no title takes it when its catalogue is published again, once.
    for held in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        held.execute("UPDATE books SET title=NULL WHERE key='te:1'")
        held.commit()
    run(publish, monkeypatch, path)
    assert titles()["te:1"] == "聯珠篆文"
    for held in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        held.execute("UPDATE books SET title='given by hand' WHERE key='te:1'")
        held.commit()
    run(publish, monkeypatch, path)
    assert titles()["te:1"] == "given by hand"


def published_pages(root):
    """Each page of the local copy by key: its revision and the facts of its bundle."""
    found = {}
    for pid, key, rev in sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT id, key, rev FROM pages"):
        found[key] = (rev, json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))["page"])
    return found


def links(root):
    return {key: (page["previous"], page["next"]) for key, (_, page) in published_pages(root).items() if page}


def test_a_page_links_to_its_neighbours_among_the_pages_of_its_book_the_site_holds(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    run(publish, monkeypatch, page_catalogue(tmp_path / "first.sqlite", [], {"hl:p1": {"page_number": 3}, "hl:p2": {"page_number": 9}}))
    assert links(root) == {"hl:p1": (None, "hl:p2"), "hl:p2": ("hl:p1", None)}
    # A later catalogue holds one page alone, which lies between the two.
    batch = page_catalogue(tmp_path / "batch.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})],
                           {"hl:p3": {"page_number": 5}})
    remote.uploaded.clear()
    run(publish, monkeypatch, batch)
    assert links(root) == {"hl:p1": (None, "hl:p3"), "hl:p3": ("hl:p1", "hl:p2"), "hl:p2": ("hl:p3", None)}
    pages = published_pages(root)
    assert {key: pages[key][0] for key in ("hl:p1", "hl:p2", "hl:p3")} == {"hl:p1": 3, "hl:p2": 3, "hl:p3": 1}
    assert pages["hl:p1"][1] == {"page_number": 3, "previous": None, "next": "hl:p3"}
    assert len(remote.uploaded) == 3
    assert "2 pages published before take other neighbours in their book" in capsys.readouterr().out
    # The same catalogue again finds every page as it is.
    remote.uploaded.clear()
    stamps = remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports")
    run(publish, monkeypatch, batch)
    assert remote.uploaded == [] and remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports") == stamps
    assert published_pages(root) == pages
    assert "nothing changed" in capsys.readouterr().out


def test_links_a_catalogue_carries_are_not_heard(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    numbers = {"hl:p1": {"page_number": 1}, "hl:p2": {"page_number": 2}}
    run(publish, monkeypatch, page_catalogue(tmp_path / "first.sqlite", [], numbers))
    before = published_pages(root)
    remote.uploaded.clear()
    # A catalogue with no links leaves the published ones; one of a few pages cannot break them.
    run(publish, monkeypatch, page_catalogue(tmp_path / "plain.sqlite", [], {"hl:p2": numbers["hl:p2"]}))
    run(publish, monkeypatch, page_catalogue(tmp_path / "linked.sqlite", [],
                                             {"hl:p2": {**numbers["hl:p2"], "previous": None, "next": "hl:p9"}}))
    assert published_pages(root) == before and remote.uploaded == []
    assert links(root) == {"hl:p1": (None, "hl:p2"), "hl:p2": ("hl:p1", None)}


def test_a_dry_run_writes_the_pages_that_take_other_neighbours(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    run(publish, monkeypatch, page_catalogue(tmp_path / "first.sqlite", [], {"hl:p1": {"page_number": 3}, "hl:p2": {"page_number": 9}}))
    before = published_pages(root)
    remote.uploaded.clear()
    capsys.readouterr()
    run(publish, monkeypatch, page_catalogue(tmp_path / "batch.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})],
                                             {"hl:p3": {"page_number": 5}}), "--dry-run")
    out = capsys.readouterr().out
    assert "3 pages" in out and "2 pages published before take other neighbours in their book" in out
    folder = next(p for p in (root / "out" / "publish").iterdir() if "batch" in p.name)
    written = {body["key"]: body["page"] for body in (json.loads(gzip.decompress(f.read_bytes())) for f in (folder / "pages").iterdir())}
    # The new page has its key and book in the dry run as in a publish, so the bundles are those a publish sends.
    assert {key: (page["previous"], page["next"]) for key, page in written.items()} == {
        "hl:p1": (None, "hl:p3"), "hl:p3": ("hl:p1", "hl:p2"), "hl:p2": ("hl:p3", None)}
    assert published_pages(root) == before and remote.uploaded == []


def test_a_page_that_loses_its_last_crop_leaves_the_chain(layout, monkeypatch, tmp_path):
    root, publish, _ = layout
    box = {"x": 0, "y": 0, "w": 10, "h": 10}
    numbers = {"hl:p1": {"page_number": 1}, "hl:p2": {"page_number": 2}, "hl:p3": {"page_number": 3}}
    run(publish, monkeypatch, page_catalogue(tmp_path / "first.sqlite", [unit("ex:c1", "hl:p3", box)], numbers))
    assert links(root) == {"hl:p1": (None, "hl:p2"), "hl:p2": ("hl:p1", "hl:p3"), "hl:p3": ("hl:p2", None)}
    # The only crop of hl:p2 is retired by a catalogue that carries no page of the book.
    retired = list(unit("ex:b1", "hl:p2", box))
    retired[UNITS.index("origin")] = "retired"
    run(publish, monkeypatch, catalogue(tmp_path / "second.sqlite", [tuple(retired)]))
    assert links(root)["hl:p1"] == (None, "hl:p3") and links(root)["hl:p3"] == ("hl:p1", None)


def test_a_page_marked_page_only_is_published_without_a_crop_and_keeps_its_picture(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    photo = {"title": "寫本", "service": "https://example.org/x"}
    shown = {"ms:1": {"page_number": 1, "page_only": True, **photo}, "ms:2": {"page_number": 2, "page_only": True, **photo},
             "ms:3": {"page_number": 3, **photo}}
    path = page_catalogue(tmp_path / "first.sqlite", [], shown)
    db = sqlite3.connect(path)
    db.execute("UPDATE pages SET document='ms'")
    db.commit()
    run(publish, monkeypatch, path)
    # A page with neither the mark nor a crop has no place.
    assert {key: value for key, value in links(root).items() if key.startswith("ms:")} == {"ms:1": (None, "ms:2"), "ms:2": ("ms:1", None)}
    assert remote.query("glyph-atlas-v3", "SELECT b.key, b.title, count(*) AS n FROM pages p JOIN books b ON b.id=p.book "
                        "WHERE b.key='ms' GROUP BY b.id") == [{"key": "ms", "title": "寫本", "n": 2}]
    before = published_pages(root)
    remote.uploaded.clear()
    run(publish, monkeypatch, path)
    assert published_pages(root) == before and remote.uploaded == []
    db.execute("UPDATE pages SET data=json_set(data, '$.title', '寫本一')")
    db.commit()
    run(publish, monkeypatch, path, "--retitle")
    assert remote.query("glyph-atlas-v3", "SELECT title FROM books WHERE key='ms'") == [{"title": "寫本一"}]


def test_a_books_pages_are_linked_by_number_then_key_with_unnumbered_pages_last(layout):
    _root, publish, _remote = layout
    assert publish.page_links([("d:10", 10), ("d:2", 2), ("d:b", 2), ("d:x", None), ("d:a", None)]) == {
        "d:2": (None, "d:b"), "d:b": ("d:2", "d:10"), "d:10": ("d:b", "d:a"), "d:a": ("d:10", "d:x"), "d:x": ("d:a", None)}
    assert publish.page_links([("d:1", 1)]) == {"d:1": (None, None)}
    assert publish.page_links([]) == {}


@pytest.mark.parametrize("own", [True, False])
def test_a_publish_stopped_before_its_bundles_reached_r2_is_finished_by_its_command_or_by_finish(layout, monkeypatch, tmp_path, own):
    root, publish, remote = layout

    def fail(files):
        raise SystemExit("network")

    monkeypatch.setattr(publish, "upload", fail)
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p5", {"x": 0, "y": 0, "w": 10, "h": 10})]))
    monkeypatch.setattr(publish, "upload", remote.upload)
    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=remote.list_packs))
    other = catalogue(tmp_path / "other.sqlite", [unit("ex:other", "hl:p6", {"x": 0, "y": 0, "w": 10, "h": 10})])
    if own:
        run(publish, monkeypatch, tmp_path / "c.sqlite")
    else:
        (name,), = sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT run FROM pending").fetchall()
        before = crops(remote)
        with pytest.raises(SystemExit, match=rf"{name} of .*c\.sqlite .* is unfinished"):
            run(publish, monkeypatch, other)
        # The same path written again is another catalogue, and replacements beside it make another publish.
        kept = tmp_path / "kept.sqlite"
        (tmp_path / "c.sqlite").rename(kept)
        with pytest.raises(SystemExit, match="is unfinished"):
            run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:third", "hl:p6", {"x": 0, "y": 0, "w": 10, "h": 10})]))
        assert crops(remote) == before
        monkeypatch.setattr(sys, "argv", ["publish.py", "--finish"])
        publish.main()
    run(publish, monkeypatch, other)
    ids = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT text, id FROM ids"))
    assert ids["ex:new"] in crops(remote) and ids["ex:other"] in crops(remote)
    assert sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT count(*) FROM pending").fetchone() == (0,)


def test_a_page_never_splits_across_parts(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    monkeypatch.setattr(publish, "PART_BYTES", 1)
    new = [unit(f"ex:n{i}", f"hl:q{i % 3}", {"x": 0, "y": 20 * i, "w": 10, "h": 10}) for i in range(9)]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", new))
    run_dir = max((root / "out" / "publish").iterdir())
    parts = sorted(run_dir.glob("atlas-*.sql"))
    assert len(parts) > 1
    for part in parts:
        text = part.read_text()
        for pid in {int(x.split(",")[0]) // (1 << 24) for x in text.split("INSERT INTO crops(")[1:] for x in [x.split("VALUES(")[1]]}:
            assert f"UPDATE pages SET rev=1, next_slot=max(next_slot,3) WHERE id={pid};" in text
    assert len(crops(remote)) == 4 + 9


def test_a_new_corpus_glyph_stays_in_its_own_book(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    path = tmp_path / "corpus.sqlite"
    off, sz = write_pack(tmp_path, PACK[3], {"id": "codh:x1", "label": "き", "proxyable": True, "image": media_url("codh:x1")})
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:x1','き',NULL,NULL,7,'{PACK[3]}',{off},{sz},'printed',0,'unassessed','codh:b:x',NULL)")
    db.commit()
    run(publish, monkeypatch, path)
    pages = dict(sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT id, key FROM pages"))
    assert pages[ids(root)["codh:x1"] // PAGE] == "corpus:codh:codh:b:x:0"


def test_a_corpus_book_takes_the_title_its_catalogue_gives(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    path = tmp_path / "corpus.sqlite"
    off, sz = write_pack(tmp_path, PACK[3], {"id": "gy:x1", "label": "き", "proxyable": True, "image": media_url("gy:x1")})
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('gy:x1','き',NULL,NULL,7,'{PACK[3]}',{off},{sz},'printed',0,'unassessed','gy:1',NULL)")
    db.execute("CREATE TABLE corpus_documents(document PRIMARY KEY, n, title)")
    db.execute("INSERT INTO corpus_documents VALUES('gy:1', 0, '廣韻 卷一')")
    db.commit()
    run(publish, monkeypatch, path)
    titles = lambda: dict(remote.dbs["glyph-atlas-v3"].execute("SELECT key, title FROM books"))
    assert titles()["gy:1"] == "廣韻 卷一"
    # A book the site holds with no title takes the catalogue's on the next publish; one it has keeps its own.
    for held in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        held.execute("UPDATE books SET title=NULL WHERE key='gy:1'")
        held.commit()
    run(publish, monkeypatch, path)
    assert titles()["gy:1"] == "廣韻 卷一"
    for held in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        held.execute("UPDATE books SET title='given by hand' WHERE key='gy:1'")
        held.commit()
    run(publish, monkeypatch, path)
    assert titles()["gy:1"] == "given by hand"
    # Asked to, it takes the catalogue's whatever D1 holds, and a second run has nothing to change.
    remote.dbs["glyph-atlas-v3"].execute("UPDATE books SET title='of another hand' WHERE key='gy:1'")
    remote.dbs["glyph-atlas-v3"].commit()
    run(publish, monkeypatch, path, "--retitle")
    assert titles()["gy:1"] == "廣韻 卷一"
    assert dict(sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT key, title FROM books")) == titles()
    capsys.readouterr()
    run(publish, monkeypatch, path, "--retitle")
    assert "nothing changed" in capsys.readouterr().out


def test_two_new_boxes_on_one_glyph_stop_the_publish(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:d1", "hl:p7", {"x": 0, "y": 0, "w": 10, "h": 10}),
                                                                   unit("ex:d2", "hl:p7", {"x": 1, "y": 0, "w": 10, "h": 10})]))
    assert "ex:d1" not in ids(root)


def test_a_review_newer_on_the_site_than_in_the_catalogue_is_reported(layout, monkeypatch, tmp_path, capsys):
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    for db in (remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")):
        db.execute("UPDATE crops SET state=2, revision=5 WHERE id=?", (a1,))
        db.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10},
                                                                     state="checked", revision=1)]))
    assert "1 crops have a newer review on the site" in capsys.readouterr().out
    assert crops(remote)[a1]["state"] == 2


def test_a_mirror_from_another_build_is_refused(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    mirror = sqlite3.connect(root / "out" / "mirror.sqlite")
    mirror.execute("UPDATE meta SET value='other' WHERE key='build'")
    mirror.commit()
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:z", "hl:p8", {"x": 0, "y": 0, "w": 10, "h": 10})]))


def test_a_crop_with_no_style_is_published_as_unassessed(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    row = list(unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10}))
    row[UNITS.index("style")] = None
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [tuple(row)]))
    unassessed = remote.query("glyph-atlas-v3", "SELECT code FROM codes WHERE field='style' AND key='unassessed'")[0]["code"]
    assert crops(remote)[ids(root)["ex:new"]]["style"] == unassessed


def test_a_build_takes_every_migration_of_the_new_layout(layout):
    root, _publish, _remote = layout
    names = {r[0] for r in sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"crop_char", "crop_undated"} <= names


def test_a_crop_retired_before_the_new_layout_gets_a_number_and_a_retired_entry(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    row = list(unit("ex:old", "hl:p1", {"x": 40, "y": 40, "w": 10, "h": 10}))
    row[UNITS.index("origin")] = "retired"
    path = catalogue(tmp_path / "c.sqlite", [tuple(row)])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unit_redirects(id, target)")
    db.execute("INSERT INTO unit_redirects VALUES('ex:old', 'ex:a1')")
    db.commit()
    run(publish, monkeypatch, path)
    old = ids(root)["ex:old"]
    assert old // PAGE == ids(root)["ex:a1"] // PAGE and old not in crops(remote)
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{old // PAGE}-2.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:old")
    assert entry["retired"] is True and entry["replaced_by"] == ids(root)["ex:a1"] and entry["box"] == {"x": 40, "y": 40, "w": 10, "h": 10}


def test_a_crop_retired_later_names_its_replacement(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    gone = list(unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "う"))
    gone[UNITS.index("origin")] = "retired"
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [tuple(gone)]))
    path = catalogue(tmp_path / "named.sqlite", [tuple(gone)])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unit_redirects(id, target)")
    db.execute("INSERT INTO unit_redirects VALUES('ex:b1', 'ex:a1')")
    db.commit()
    run(publish, monkeypatch, path)
    b1 = ids(root)["ex:b1"]
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{b1 // PAGE}-3.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:b1")
    assert entry["retired"] is True and entry["replaced_by"] == ids(root)["ex:a1"]


def retired_catalogue(path, units, redirects):
    path = catalogue(path, units)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unit_redirects(id, target)")
    db.executemany("INSERT INTO unit_redirects VALUES(?, ?)", redirects)
    db.commit()
    return path


def retired_unit(id, page, box, character="う"):
    row = list(unit(id, page, box, character))
    row[UNITS.index("origin")] = "retired"
    return tuple(row)


def bundle_entry_of(root, text_id):
    cid = ids(root)[text_id]
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (cid // PAGE,)).fetchone()[0]
    path = root / "out" / "pages" / f"{cid // PAGE}-{rev}.json.gz"
    return next(e for e in json.loads(gzip.decompress(path.read_bytes()))["crops"] if e["id"] == text_id), path


def test_a_crop_retired_for_a_crop_new_in_the_same_catalogue_names_its_number(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    path = retired_catalogue(tmp_path / "c.sqlite", [
        retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}),
        unit("ex:z9", "hl:p9", {"x": 0, "y": 0, "w": 10, "h": 10})], [("ex:b1", "ex:z9")])
    run(publish, monkeypatch, path)
    entry, _ = bundle_entry_of(root, "ex:b1")
    assert entry["replaced_by"] == ids(root)["ex:z9"]


def test_a_replacement_is_found_along_the_redirect_chain(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    path = retired_catalogue(tmp_path / "c.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})],
                             [("ex:b1", "ex:gone"), ("ex:gone", "ex:a1")])
    run(publish, monkeypatch, path)
    entry, _ = bundle_entry_of(root, "ex:b1")
    assert entry["replaced_by"] == ids(root)["ex:a1"]


def test_a_replacement_passes_a_retired_crop_on_the_chain(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    run(publish, monkeypatch, retired_catalogue(tmp_path / "c1.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})], []))
    path = retired_catalogue(tmp_path / "c2.sqlite", [retired_unit("ex:old", "hl:p2", {"x": 40, "y": 40, "w": 10, "h": 10})],
                             [("ex:old", "ex:b1"), ("ex:b1", "ex:a1")])
    run(publish, monkeypatch, path)
    entry, _ = bundle_entry_of(root, "ex:old")
    assert entry["replaced_by"] == ids(root)["ex:a1"]


@pytest.mark.parametrize("redirects", [[("ex:b1", "ex:nowhere")], [("ex:b1", "ex:x"), ("ex:x", "ex:y"), ("ex:y", "ex:x")]])
def test_a_chain_with_no_live_crop_leaves_the_replacement_unset(layout, monkeypatch, tmp_path, capsys, redirects):
    root, publish, remote = layout
    path = retired_catalogue(tmp_path / "c.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})], redirects)
    run(publish, monkeypatch, path)
    entry, _ = bundle_entry_of(root, "ex:b1")
    assert entry["retired"] is True and "replaced_by" not in entry and ids(root)["ex:b1"] not in crops(remote)
    assert "1 retired crops have no live crop on their redirect chain" in capsys.readouterr().out


def test_a_replacement_whose_chain_lost_its_live_crop_is_removed(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    run(publish, monkeypatch, retired_catalogue(tmp_path / "c1.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})],
                                                [("ex:b1", "ex:a1")]))
    run(publish, monkeypatch, retired_catalogue(tmp_path / "c2.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})],
                                                [("ex:b1", "ex:nowhere")]))
    entry, _ = bundle_entry_of(root, "ex:b1")
    assert entry["retired"] is True and "replaced_by" not in entry


def test_the_replacements_pass_names_a_retired_crop_no_catalogue_carries(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, retired_catalogue(tmp_path / "c.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})], []))
    assert "replaced_by" not in bundle_entry_of(root, "ex:b1")[0]
    write_source(root, "unit_redirects", ("id", "target"), [("ex:b1", "ex:gone"), ("ex:gone", "ex:a1"), ("ex:a2", "ex:a1")])
    sent = len(remote.uploaded)
    monkeypatch.setattr(sys, "argv", ["publish.py", "--replacements"])
    publish.main()
    entry, _ = bundle_entry_of(root, "ex:b1")
    assert entry["replaced_by"] == ids(root)["ex:a1"] and len(remote.uploaded) == sent + 1
    publish.main()
    assert len(remote.uploaded) == sent + 1


def test_a_replacement_held_as_a_text_id_is_rewritten_as_a_number(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    path = retired_catalogue(tmp_path / "c.sqlite", [retired_unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10})],
                             [("ex:b1", "ex:a1")])
    run(publish, monkeypatch, path)
    entry, bundle = bundle_entry_of(root, "ex:b1")
    body = json.loads(gzip.decompress(bundle.read_bytes()))
    for e in body["crops"]:
        if e["id"] == "ex:b1":
            e["replaced_by"] = "ex:a1"
    bundle.write_bytes(gzip.compress(json.dumps(body).encode()))
    sent = len(remote.uploaded)
    run(publish, monkeypatch, path)
    entry, again = bundle_entry_of(root, "ex:b1")
    assert again != bundle and entry["replaced_by"] == ids(root)["ex:a1"] and len(remote.uploaded) == sent + 1
    run(publish, monkeypatch, path)
    assert len(remote.uploaded) == sent + 1


def test_two_crops_trading_glyphs_stop_the_publish(layout, monkeypatch, tmp_path):
    _root, publish, remote = layout
    before = crops(remote)
    with pytest.raises(SystemExit):
        run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "あ"),
                                                                    unit("ex:a2", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "い",
                                                                         state="checked", revision=3)]))
    assert crops(remote) == before


def test_a_retired_crop_put_back_with_another_box_is_published_again(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    gone = list(unit("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "う"))
    gone[UNITS.index("origin")] = "retired"
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [tuple(gone)]))
    assert ids(root)["ex:b1"] not in crops(remote)
    run(publish, monkeypatch, catalogue(tmp_path / "back.sqlite", [unit("ex:b1", "hl:p2", {"x": 3, "y": 3, "w": 10, "h": 10}, "う")]))
    assert ids(root)["ex:b1"] in crops(remote)


def test_a_re_cut_keeps_the_version_it_replaced_among_the_crops_cuts(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    a2 = ids(root)["ex:a2"]
    run(publish, monkeypatch, catalogue(tmp_path / "c1.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "い",
                                                                      state="checked", revision=3)]))
    run(publish, monkeypatch, catalogue(tmp_path / "c2.sqlite", [unit("ex:a2", "hl:p1", {"x": 3, "y": 23, "w": 12, "h": 9}, "い",
                                                                      state="checked", revision=3)]))
    # A later record with the same box carries the cuts along.
    run(publish, monkeypatch, catalogue(tmp_path / "c3.sqlite", [unit("ex:a2", "hl:p1", {"x": 3, "y": 23, "w": 12, "h": 9}, "う",
                                                                      state="checked", revision=3)]))
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (a2 // PAGE,)).fetchone()[0]
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{a2 // PAGE}-{rev}.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:a2")
    assert [(c["cut"], c["box"]) for c in entry["cuts"]] == [(0, {"x": 0, "y": 20, "w": 10, "h": 10}),
                                                            (1, {"x": 2, "y": 22, "w": 12, "h": 9})]
    assert entry["box"] == {"x": 3, "y": 23, "w": 12, "h": 9}


def test_a_crop_put_back_after_retirement_continues_from_its_cut(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    box_b, box_c = {"x": 2, "y": 22, "w": 12, "h": 9}, {"x": 4, "y": 24, "w": 12, "h": 9}
    run(publish, monkeypatch, catalogue(tmp_path / "b.sqlite", [unit("ex:a2", "hl:p1", box_b, "い", state="checked", revision=3)]))
    gone = list(unit("ex:a2", "hl:p1", box_b, "い", state="checked", revision=3))
    gone[UNITS.index("origin")] = "retired"
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [tuple(gone)]))
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a2", "hl:p1", box_c, "い", state="checked", revision=3)]))
    assert crops(remote)[a2]["cut"] == 2
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (a2 // PAGE,)).fetchone()[0]
    entry = next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{a2 // PAGE}-{rev}.json.gz").read_bytes()))["crops"]
                 if e["id"] == "ex:a2")
    assert [(c["cut"], c["box"]) for c in entry["cuts"]] == [(0, {"x": 0, "y": 20, "w": 10, "h": 10}), (1, box_b)]
    assert entry["box"] == box_c and not entry.get("retired")


def test_a_publish_needing_a_statement_over_d1s_limit_allocates_nothing(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    row = list(unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10}))
    row[UNITS.index("visual_group")] = "x" * 100_000
    db = sqlite3.connect(tmp_path / "c.sqlite")
    db.execute(f"CREATE TABLE units({','.join(UNITS)})")
    db.execute(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})", row)
    db.commit()
    with pytest.raises(SystemExit, match="over D1's limit"):
        run(publish, monkeypatch, tmp_path / "c.sqlite")
    assert "ex:new" not in ids(root)


def corpus_catalogue(path, rows):
    off, sz = write_pack(path.parent, PACK[3])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.executemany(f"INSERT INTO corpus_units VALUES(?,?,?,NULL,7,'{PACK[3]}',{off},{sz},'printed',0,'unassessed','codh:b',?)", rows)
    db.commit()
    return path


def filed_under(remote):
    return {r[0]: r[1] for r in remote.dbs["glyph-atlas-v3"].execute("SELECT c.id, g.text FROM crops c JOIN graphemes g ON g.id=c.char")}


def test_a_source_s_own_spelling_is_filed_under_the_one_spelling(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    rows = [("codh:x1", "⿱日⿰月月", None, "⿱日⿰月月"), ("codh:x2", "⿱日朋", None, "⿱日朋"), ("codh:x3", "⿱雨⿱田八", None, None),
            ("codh:x4", "⿳雨田八", None, None)]
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", rows))
    number, filed = ids(root), filed_under(remote)
    assert [filed[number[f"codh:x{n}"]] for n in range(1, 5)] == ["⿱日朋", "⿱日朋", "⿱雨⿱田八", "⿳雨田八"]
    # The glyph's own label stays as its source wrote it.
    pid, slot = divmod(number["codh:x1"], publish.PAGE)
    entries = json.loads(gzip.decompress(max((root / "out" / "pages").glob(f"{pid}-*.json.gz")).read_bytes()))["crops"]
    assert next(e["label"] for e in entries if e["slot"] == slot) == "⿱日⿰月月"
    # Another publish of the source moves nothing.
    before = crops(remote)
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", rows))
    assert crops(remote) == before


def test_a_character_the_site_holds_in_an_older_spelling_gets_no_second_one(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", [("codh:x1", "⿱日⿰月月", None, None)]), "--keep-spellings")
    assert filed_under(remote)[ids(root)["codh:x1"]] == "⿱日⿰月月"
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", [("codh:x1", "⿱日⿰月月", None, None), ("codh:x2", "⿱日朋", None, None)]))
    assert [filed_under(remote)[ids(root)[i]] for i in ("codh:x1", "codh:x2")] == ["⿱日⿰月月"] * 2


def test_two_spellings_the_site_holds_are_joined_and_can_be_parted_again(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    rows = [("codh:x1", "⿱日⿰月月", None, None), ("codh:x2", "⿱日朋", None, None)]
    spelt = lambda: [filed_under(remote)[ids(root)[i]] for i in ("codh:x1", "codh:x2")]
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", rows), "--keep-spellings")
    assert spelt() == ["⿱日⿰月月", "⿱日朋"]
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", rows))
    assert spelt() == ["⿱日朋", "⿱日朋"]
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c3.sqlite", rows), "--keep-spellings")
    assert spelt() == ["⿱日⿰月月", "⿱日朋"]


def test_a_run_spells_its_descriptions_as_its_crops_are_filed(layout):
    _, publish, _ = layout
    mirror = publish.Mirror()
    assert mirror.filed_run("あ⿱日⿰月月い") == "あ⿱日朋い"
    descriptions = ("⿱日⿰月月", "⿱{88}龴", "⿰&GW-u5929-g;木", "⿱雨⿱田八", "{88}", "\u303e\uf900", "⿾木", "㇯木日")
    for keep in (False, True):
        mirror.keep_spellings, mirror.files = keep, {}
        for text in descriptions:
            assert mirror.filed_run(f"あ{text}日{text}") == f"あ{mirror.filed(text)}日{mirror.filed(text)}"
        # What is no description stays as it is written.
        for text in ("", "あい", "か゚⿱日", "⿿[90]日い", "木\U000e0100日", "{x}日"):
            assert mirror.filed_run(text) == text
    assert mirror.filed_run("⿱{88}龴日") == "⿱{88}龴日"


def test_a_corpus_republish_keeps_a_followed_character_and_moves_its_base(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", [("codh:x1", "き", None, None), ("codh:x2", "き", None, None)]))
    x1, x2 = ids(root)["codh:x1"], ids(root)["codh:x2"]
    db = remote.dbs["glyph-atlas-v3"]
    grapheme = lambda text: db.execute("SELECT id FROM graphemes WHERE text=?", (text,)).fetchone()[0]
    # A forms decision moved x1 to か in the Worker; its base is き.
    db.execute("INSERT INTO form_bases(crop, char) VALUES(?, ?)", (x1, grapheme("き")))
    db.execute("INSERT INTO form_glyphs(crop,family,form,decision) VALUES(?, 'U+304B', 'か', 'd')", (x1,))
    db.execute("UPDATE crops SET char=? WHERE id=?", (grapheme("か"), x1))
    db.commit()
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", [("codh:x1", "く", None, None), ("codh:x2", "く", None, None)]))
    after = crops(remote)
    assert (after[x1]["char"], after[x2]["char"]) == (grapheme("か"), grapheme("く"))
    # A withdrawn form restores the base, now the new upstream character.
    assert db.execute("SELECT char FROM form_bases WHERE crop=?", (x1,)).fetchone()[0] == grapheme("く")
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    assert local.execute("SELECT char FROM crops WHERE id=?", (x2,)).fetchone()[0] == grapheme("く")
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c3.sqlite", [("codh:x1", "く", None, None), ("codh:x2", "く", None, None)]))
    assert crops(remote)[x1]["char"] == grapheme("か")


def test_a_followed_run_keeps_its_written_variant_when_upstream_changes_to_the_head(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", [("codh:x1", "き", None, None)]))
    crop = ids(root)["codh:x1"]
    atlas, runs = remote.dbs["glyph-atlas-v3"], remote.dbs["glyph-atlas-v3-runs"]
    chars = dict(atlas.execute("SELECT text,id FROM graphemes"))
    atlas.execute("UPDATE graphemes SET head=? WHERE id=?", (chars["あ"], chars["か"]))
    atlas.execute("INSERT INTO form_bases VALUES(?,?)", (crop, chars["き"]))
    atlas.execute("INSERT INTO form_glyphs(crop,family,form,decision) VALUES(?, 'U+3042', 'か', 'd')", (crop,))
    atlas.execute("UPDATE crops SET char=? WHERE id=?", (chars["か"], crop))
    atlas.commit()
    runs.execute("INSERT INTO run_written(crop,char) VALUES(?, 'か')", (crop,))
    runs.execute("INSERT INTO runs(size,graphemes,hand,shuffle,first,second,third,book) VALUES(2,'ああ',0,0,?,?,NULL,1)",
                 (crop, ids(root)["ex:a1"]))
    runs.commit()
    # The live decisions have reached the local baseline before publication.
    for name, db in (("atlas.sqlite", atlas), ("atlas-runs.sqlite", runs)):
        with sqlite3.connect(root / "out" / name) as local:
            db.backup(local)
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", [("codh:x1", "あ", None, None)]))
    assert atlas.execute("SELECT char FROM crops WHERE id=?", (crop,)).fetchone()[0] == chars["か"]
    assert runs.execute("SELECT char FROM run_written WHERE crop=?", (crop,)).fetchone()[0] == "か"
    with sqlite3.connect(root / "out" / "atlas.sqlite") as local:
        assert local.execute("SELECT char FROM crops WHERE id=?", (crop,)).fetchone()[0] == chars["か"]
    # A base equal to the followed character still advances, so withdrawing the decision restores it.
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c3.sqlite", [("codh:x1", "か", None, None)]))
    assert atlas.execute("SELECT char FROM form_bases WHERE crop=?", (crop,)).fetchone()[0] == chars["か"]


def test_a_republish_releases_an_inactive_legacy_base_before_upstream_correction(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c1.sqlite", [("codh:x1", "き", None, None)]))
    crop = ids(root)["codh:x1"]
    atlas = remote.dbs["glyph-atlas-v3"]
    base = atlas.execute("SELECT char FROM crops WHERE id=?", (crop,)).fetchone()[0]
    # The old drain restored this character but kept its base; no decision or queued follow remains.
    atlas.execute("INSERT INTO form_bases VALUES(?,?)", (crop, base))
    atlas.commit()
    with sqlite3.connect(root / "out" / "atlas.sqlite") as local:
        atlas.backup(local)
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "c2.sqlite", [("codh:x1", "く", None, None)]))
    assert atlas.execute("SELECT g.text FROM crops c JOIN graphemes g ON g.id=c.char WHERE c.id=?", (crop,)).fetchone()[0] == "く"
    assert atlas.execute("SELECT * FROM form_bases WHERE crop=?", (crop,)).fetchall() == []


def test_a_glyph_is_filed_under_the_family_its_source_names(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    run(publish, monkeypatch, corpus_catalogue(tmp_path / "corpus.sqlite",
                                               [("codh:m1", None, "U+3082", "も"), ("codh:m2", "𛄝", "U+3082", "も")]))
    graphemes = dict(remote.dbs["glyph-atlas-v3"].execute("SELECT text, id FROM graphemes"))
    found = crops(remote)
    assert (found[ids(root)["codh:m1"]]["char"], found[ids(root)["codh:m1"]]["family"]) == (None, graphemes["も"])
    # A glyph with a character keeps its source's family too: it joins its character's family, and the
    # family it is filed under should a review clear its character.
    assert (found[ids(root)["codh:m2"]]["char"], found[ids(root)["codh:m2"]]["family"]) == (graphemes["𛄝"], graphemes["も"])


def test_a_build_files_a_glyph_with_no_character_under_its_family(layout, monkeypatch, tmp_path):
    root, _publish, _remote = layout
    (tmp_path / "source-corpus_units.sqlite").unlink()
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"),
                 [("codh:m1", None, "U+3082", None, 7, PACK[1], 0, 100, "printed", 0, "unassessed", "codh:b", "も")])
    sys.modules.pop("build", None)
    monkeypatch.setattr(sys, "argv", ["build.py", "--replace"])
    importlib.import_module("build").main()
    atlas = sqlite3.connect(root / "out" / "atlas.sqlite")
    family, char = atlas.execute("SELECT family, char FROM crops WHERE kind=1").fetchone()
    assert char is None and atlas.execute("SELECT text FROM graphemes WHERE id=?", (family,)).fetchone()[0] == "も"


def test_a_layout_without_the_family_column_is_refused_by_a_publish(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    local.executescript("".join(f"DROP {kind} {name};" for kind, name in local.execute(
        "SELECT type,name FROM sqlite_master WHERE type IN ('index','trigger') AND sql LIKE '%family%' ORDER BY type DESC").fetchall()) + "ALTER TABLE crops DROP COLUMN family;")
    local.close()
    with pytest.raises(SystemExit, match="fill.py"):
        run(publish, monkeypatch, corpus_catalogue(tmp_path / "corpus.sqlite", [("codh:m1", None, "U+3082", "も")]))


def test_a_publish_that_sent_something_publishes_the_answers_after(layout, monkeypatch, tmp_path):
    _root, publish, remote = layout
    run(publish, monkeypatch, catalogue(tmp_path / "dry.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お")]), "--dry-run")
    run(publish, monkeypatch, catalogue(tmp_path / "same.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")]))
    assert remote.answered == 0
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "お")]))
    assert remote.answered == 1


def entry_of(root, cid):
    rev = sqlite3.connect(root / "out" / "atlas.sqlite").execute("SELECT rev FROM pages WHERE id=?", (cid // PAGE,)).fetchone()[0]
    return next(e for e in json.loads(gzip.decompress((root / "out" / "pages" / f"{cid // PAGE}-{rev}.json.gz").read_bytes()))["crops"]
                if e["slot"] == cid % PAGE)


def test_a_cut_keeps_when_it_was_recorded_and_hands_it_to_its_earlier_cut_on_a_re_cut(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    a2, g1 = ids(root)["ex:a2"], ids(root)["codh:g1"]
    encodings = [{"pixels": "r0", "image": "/atlas/media/g.webp", "at": "2026-09-26T10:58:08.863Z"}]
    # The history load's facts: set on entries this catalogue does not otherwise publish, a corpus glyph's too.
    path = tmp_path / "facts.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE cut_facts(id TEXT PRIMARY KEY, cut_at TEXT, encodings TEXT NOT NULL)")
    db.executemany("INSERT INTO cut_facts VALUES(?,?,?)", [("ex:a2", "2026-10-03T00:00:00.000Z", "[]"),
                                                          ("codh:g1", "2026-10-13T16:53:07.985Z", json.dumps(encodings))])
    db.commit()
    run(publish, monkeypatch, path)
    assert entry_of(root, a2)["cut_at"] == "2026-10-03T00:00:00.000Z" and "encodings" not in entry_of(root, a2)
    assert entry_of(root, g1)["cut_at"] == "2026-10-13T16:53:07.985Z" and entry_of(root, g1)["encodings"] == encodings
    assert "record_place" in entry_of(root, g1)
    # A record with the same box carries both along.
    run(publish, monkeypatch, catalogue(tmp_path / "same.sqlite", [unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "う",
                                                                        state="checked", revision=3)]))
    assert entry_of(root, a2)["cut_at"] == "2026-10-03T00:00:00.000Z"
    # A re-cut gives the cut it replaced that time, and its own cut the time of the publish.
    run(publish, monkeypatch, catalogue(tmp_path / "recut.sqlite", [unit("ex:a2", "hl:p1", {"x": 2, "y": 22, "w": 12, "h": 9}, "う",
                                                                         state="checked", revision=3)]))
    e = entry_of(root, a2)
    assert [(c["cut"], c.get("at")) for c in e["cuts"]] == [(0, "2026-10-03T00:00:00.000Z")]
    assert e["cut_at"] > "2026-10-03" and e["cut_at"].endswith("Z")


def test_a_corpus_glyph_takes_its_review_overlays_category(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    g1 = ids(root)["codh:g1"]
    kana = remote.dbs["glyph-atlas-v3"].execute("SELECT code FROM codes WHERE field='category' AND key='kana'").fetchone()[0]
    # The build files it under its overlay's category; a publish keeps it there.
    assert crops(remote)[g1]["category"] == kana
    path = tmp_path / "corpus.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[1]}',0,100,'printed',0,'unassessed','codh:b',NULL)")
    db.execute(f"CREATE TABLE units({','.join(UNITS)})")
    db.execute(f"INSERT INTO units VALUES({','.join('?' * len(UNITS))})",
               ("codh:g1", "corpus", "か", None, None, "printed", "kanji", "checked", 2, 0, 1, 1, "codh:b", "unassessed", None, "{}"))
    db.commit()
    run(publish, monkeypatch, path)
    kanji = remote.dbs["glyph-atlas-v3"].execute("SELECT code FROM codes WHERE field='category' AND key='kanji'").fetchone()[0]
    assert crops(remote)[g1]["category"] == kanji


def test_a_float_literal_reads_back_as_the_same_double(layout):
    _, publish, _ = layout
    pull = importlib.import_module("pull")
    db = sqlite3.connect(":memory:")
    # SQLite 3.45 reads the shortest form of the first three one bit off; D1 reads them exactly.
    rounded = [round(i / 99991, 5) for i in range(99991)]
    for v in (0.93256, 0.87006, 0.96381, 0.1, 1e-30, 123456.789, *rounded):
        assert db.execute(f"SELECT {publish.lit(v)}").fetchone()[0] == v
        assert db.execute(f"SELECT {pull.sql_lit(v)}").fetchone()[0] == v
    assert publish.lit(3) == "3" and pull.sql_lit(3) == "3"


def test_a_run_with_a_claimed_crop_is_published_under_the_grapheme_the_claim_reads(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    # い read as う; the Worker filed the run あい as あう when the claim was made.
    atlas, runs = remote.dbs["glyph-atlas-v3"], remote.dbs["glyph-atlas-v3-runs"]
    atlas.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                  "VALUES('ex:a2','has_grapheme','','',?,0,'asserted','U+3046','[]','[]','[]','r','2026-10-23')", (a2,))
    atlas.commit()
    runs.executescript(f"""UPDATE runs SET graphemes='あう' WHERE first={a1} AND size=2; DELETE FROM run_stats WHERE graphemes='あい';
      INSERT INTO run_stats VALUES(2,'あう',1,1); INSERT INTO run_written VALUES({a2},'い'); INSERT INTO run_moves VALUES({a1},2,{a2});""")
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3)]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")]), "--with-runs")
    local = sqlite3.connect(root / "out" / "atlas-runs.sqlite")
    for db in (runs, local):
        assert db.execute("SELECT graphemes FROM runs").fetchall() == [("あう",)]
        assert db.execute("SELECT graphemes, n FROM run_stats").fetchall() == [("あう", 1)]
        assert db.execute("SELECT crop, char FROM run_written").fetchall() == [(a2, "い")]


def test_a_claim_made_before_a_publish_files_its_runs_there(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    atlas = remote.dbs["glyph-atlas-v3"]
    atlas.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                  "VALUES('ex:a2','has_grapheme','','',?,0,'asserted','U+3046','[]','[]','[]','r','2026-10-23')", (a2,))
    atlas.commit()
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3)]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")]), "--with-runs")
    assert [r["graphemes"] for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM runs")] == ["あう"]
    assert remote.query("glyph-atlas-v3-runs", "SELECT graphemes, n FROM run_stats") == [{"graphemes": "あう", "n": 1}]
    assert remote.query("glyph-atlas-v3-runs", "SELECT crop, char FROM run_written") == [{"crop": a2, "char": "い"}]


def claim_and_move(remote, a1, a2):
    """い read as う, and the run あい filed as あう, as the Worker does when the claim is saved."""
    atlas, runs = remote.dbs["glyph-atlas-v3"], remote.dbs["glyph-atlas-v3-runs"]
    atlas.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                  "VALUES('ex:a2','has_grapheme','','',?,0,'asserted','U+3046','[]','[]','[]','r','2026-10-23')", (a2,))
    atlas.commit()
    runs.executescript(f"""UPDATE runs SET graphemes='あう' WHERE first={a1} AND size=2; DELETE FROM run_stats WHERE graphemes='あい';
      INSERT INTO run_stats VALUES(2,'あう',1,1); INSERT INTO run_written VALUES({a2},'い'); INSERT INTO run_moves VALUES({a1},2,{a2});""")


def claimed_catalogue(tmp_path):
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3)]
    return catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")])


def held_runs(db):
    return (db.execute("SELECT graphemes FROM runs").fetchall(), db.execute("SELECT graphemes, n FROM run_stats").fetchall())


def test_a_dry_run_takes_the_runs_a_claim_moved_and_owes_their_answers_to_the_next_publish(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    claim_and_move(remote, *(ids(root)[t] for t in ("ex:a1", "ex:a2")))
    path = claimed_catalogue(tmp_path)
    run(publish, monkeypatch, path, "--dry-run", "--with-runs")
    local = sqlite3.connect(root / "out" / "atlas-runs.sqlite")
    assert held_runs(local) == ([("あう",)], [("あう", 1)])
    assert local.execute("SELECT kind FROM answers_owed ORDER BY kind").fetchall() == [("book",), ("shard",)]
    run(publish, monkeypatch, path, "--with-runs")
    local = sqlite3.connect(root / "out" / "atlas-runs.sqlite")
    assert held_runs(local) == ([("あう",)], [("あう", 1)])
    assert local.execute("SELECT count(*) FROM answers_owed").fetchone() == (0,)


def test_a_claim_disputed_while_a_publish_is_under_way_is_not_undone_by_it(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    claim_and_move(remote, a1, a2)
    deliver = publish.deliver

    def disputed_meanwhile(m, run_dir, **options):
        # Between planning and landing, another reader disputes the claim and the Worker files the run back.
        remote.dbs["glyph-atlas-v3"].execute("UPDATE current_claims SET status='disputed'")
        remote.dbs["glyph-atlas-v3"].commit()
        remote.dbs["glyph-atlas-v3-runs"].executescript(f"""UPDATE runs SET graphemes='あい' WHERE first={a1} AND size=2;
          DELETE FROM run_stats WHERE graphemes='あう'; INSERT INTO run_stats VALUES(2,'あい',1,1); DELETE FROM run_written WHERE crop={a2};""")
        return deliver(m, run_dir, **options)
    monkeypatch.setattr(publish, "deliver", disputed_meanwhile)
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3),
             unit("ex:a4", "hl:p1", {"x": 0, "y": 60, "w": 10, "h": 10}, "お")]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")]), "--with-runs")
    runs = remote.dbs["glyph-atlas-v3-runs"]
    assert held_runs(runs) == ([("あい",)], [("あい", 1)])
    assert runs.execute("SELECT count(*) FROM run_moves").fetchone() == (0,)
    assert held_runs(sqlite3.connect(root / "out" / "atlas-runs.sqlite")) == ([("あい",)], [("あい", 1)])


def test_a_claim_a_redrawn_box_stops_is_filed_back_by_the_next_publish(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    claim_and_move(remote, a1, a2)
    # The crop is cut again on the site; its claim was made on the old cut and no longer holds.
    remote.dbs["glyph-atlas-v3"].execute("UPDATE crops SET cut=1 WHERE id=?", (a2,))
    remote.dbs["glyph-atlas-v3"].commit()
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [unit("ex:b2", "hl:p2", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]), "--with-runs")
    runs = remote.dbs["glyph-atlas-v3-runs"]
    assert held_runs(runs) == ([("あい",)], [("あい", 1)])
    assert runs.execute("SELECT count(*) FROM run_moves").fetchone() == (0,)


def test_a_claim_saved_while_a_publish_reads_the_claims_is_published_once(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    read = publish.claimed_heads

    saved = []

    def saved_meanwhile(atlas, recut, crops=None):
        if not saved:
            claim_and_move(remote, a1, a2)
            saved.append(True)
        return read(atlas, recut, crops)
    monkeypatch.setattr(publish, "claimed_heads", saved_meanwhile)
    run(publish, monkeypatch, claimed_catalogue(tmp_path), "--with-runs")
    for db in (remote.dbs["glyph-atlas-v3-runs"], sqlite3.connect(root / "out" / "atlas-runs.sqlite")):
        assert held_runs(db) == ([("あう",)], [("あう", 1)])


def test_a_crop_cut_again_leaves_its_claims_on_the_old_cut(layout):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    claim_and_move(remote, a1, a2)
    atlas = sqlite3.connect(root / "out" / "atlas.sqlite")
    assert publish.claimed_heads(atlas, set()) == {a2: "う"}
    assert publish.claimed_heads(atlas, {a2}) == {}


def test_a_run_is_split_into_graphemes_as_the_worker_splits_it(layout):
    _root, publish, _remote = layout
    assert publish.graphemes_of("가나") == ["가", "나"]
    assert publish.graphemes_of("가나") == ["가", "나"]
    assert publish.graphemes_of("葛\U000E0100城") == ["葛\U000E0100", "城"]
    assert publish.graphemes_of("がな") == ["が", "な"]


def counts_match(db):
    """The runs by key, and the counts the database keeps of them."""
    db.row_factory = None
    return (db.execute("SELECT size, graphemes, count(*) FROM runs GROUP BY 1, 2 ORDER BY 1, 2").fetchall(),
            db.execute("SELECT size, graphemes, n FROM run_stats ORDER BY 1, 2").fetchall())


def saved_before_landing(publish, monkeypatch, remote, a1, a2):
    """The claim and its Worker filing land after the publish has planned, before its parts do."""
    deliver, done = publish.deliver, []

    def claimed_meanwhile(m, run_dir, **options):
        if not done:
            claim_and_move(remote, a1, a2)
            done.append(True)
        return deliver(m, run_dir, **options)
    monkeypatch.setattr(publish, "deliver", claimed_meanwhile)


def test_a_run_rewritten_by_a_publish_after_a_claim_moved_it_is_one_run(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    saved_before_landing(publish, monkeypatch, remote, a1, a2)
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3),
             unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]
    path = catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a3", None, "あえ", "book:a", 1, 1, 0, "あえ")])
    run(publish, monkeypatch, path, "--with-runs")
    runs = remote.dbs["glyph-atlas-v3-runs"]
    runs.row_factory = None
    assert runs.execute(f"SELECT graphemes FROM runs WHERE first={a1} AND size=2").fetchall() == [("あえ",)]
    rows, stats = counts_match(runs)
    assert rows == stats
    # The next publish of the same book keeps it so.
    units[2] = unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え", state="checked", revision=1)
    run(publish, monkeypatch, catalogue(tmp_path / "c2.sqlite", units, [("ex:a1", 2, "ex:a3", None, "あえ", "book:a", 1, 1, 0, "あえ")]), "--with-runs")
    assert runs.execute(f"SELECT graphemes FROM runs WHERE first={a1} AND size=2").fetchall() == [("あえ",)]
    rows, stats = counts_match(runs)
    assert rows == stats


def test_a_crop_retired_after_a_claim_moved_its_run_leaves_no_run(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    saved_before_landing(publish, monkeypatch, remote, a1, a2)
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, revision=3)
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [(gone[0], "retired", *gone[2:])]), "--with-runs")
    runs = remote.dbs["glyph-atlas-v3-runs"]
    assert counts_match(runs) == ([], [])
    assert runs.execute("SELECT count(*) FROM run_moves").fetchone() == (0,)


def test_a_claim_disputed_while_the_reconcile_reads_is_not_filed_back(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, a2 = (ids(root)[t] for t in ("ex:a1", "ex:a2"))
    claim_and_move(remote, a1, a2)
    read, calls = publish.claimed_heads, []

    def heads_then_dispute(atlas, recut, crops=None):
        out = read(atlas, recut, crops)
        calls.append(1)
        if len(calls) == 2:
            # Once the reconcile has read the claims, a dispute lands and the Worker files the run back.
            remote.dbs["glyph-atlas-v3"].execute("UPDATE current_claims SET status='disputed', at='2026-10-24'")
            remote.dbs["glyph-atlas-v3"].commit()
            remote.dbs["glyph-atlas-v3-runs"].executescript(f"""UPDATE runs SET graphemes='あい' WHERE first={a1} AND size=2;
              DELETE FROM run_stats WHERE graphemes='あう'; INSERT INTO run_stats VALUES(2,'あい',1,1); DELETE FROM run_written WHERE crop={a2};""")
        return out
    monkeypatch.setattr(publish, "claimed_heads", heads_then_dispute)
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3),
             unit("ex:a4", "hl:p1", {"x": 0, "y": 60, "w": 10, "h": 10}, "お")]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい")]), "--with-runs")
    runs = remote.dbs["glyph-atlas-v3-runs"]
    assert held_runs(runs) == ([("あい",)], [("あい", 1)])
    assert runs.execute("SELECT count(*) FROM run_written").fetchone() == (0,)


def test_a_publish_after_the_claims_are_filed_reconciles_nothing(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    claim_and_move(remote, *(ids(root)[t] for t in ("ex:a1", "ex:a2")))
    run(publish, monkeypatch, claimed_catalogue(tmp_path), "--with-runs")
    sent, send = [], remote.send
    monkeypatch.setattr(publish, "send", lambda database, file, stamp: (sent.append(stamp), send(database, file, stamp))[1])
    run(publish, monkeypatch, catalogue(tmp_path / "c2.sqlite", [unit("ex:b2", "hl:p2", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]), "--with-runs")
    assert sent and not [s for s in sent if ".reconcile" in s]


def test_a_claim_committed_after_a_newer_one_was_read_is_still_reconciled(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a2 = ids(root)["ex:a2"]
    run(publish, monkeypatch, claimed_catalogue(tmp_path), "--with-runs")
    atlas = remote.dbs["glyph-atlas-v3"]
    atlas.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                  "VALUES('ex:zz','has_grapheme','','',999,0,'asserted','U+3042','[]','[]','[]','r','2026-10-23T00:00:00.200Z')")
    atlas.commit()
    query = publish.query

    def late_commit(database, sql):
        out = query(database, sql)
        if "max(at)" in sql:
            # A claim timed before the one just read commits after the read, and its filing failed.
            atlas.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) "
                          "VALUES('ex:a2','has_grapheme','','',?,0,'asserted','U+3046','[]','[]','[]','r','2026-10-23T00:00:00.100Z')", (a2,))
            atlas.commit()
        return out
    monkeypatch.setattr(publish, "query", late_commit)
    run(publish, monkeypatch, catalogue(tmp_path / "c2.sqlite", [unit("ex:b2", "hl:p2", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]), "--with-runs")
    monkeypatch.setattr(publish, "query", query)
    run(publish, monkeypatch, catalogue(tmp_path / "c3.sqlite", [unit("ex:b2", "hl:p2", {"x": 0, "y": 40, "w": 12, "h": 10}, "え")]), "--with-runs")
    assert held_runs(remote.dbs["glyph-atlas-v3-runs"]) == ([("あう",)], [("あう", 1)])


def test_a_part_boundary_never_falls_inside_a_guarded_run_change(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    claim_and_move(remote, *(ids(root)[t] for t in ("ex:a1", "ex:a2")))
    monkeypatch.setattr(publish, "PART_BYTES", 300)
    units = [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ"),
             unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "い", state="checked", revision=3),
             unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")]
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", units, [("ex:a1", 2, "ex:a2", None, "あい", "book:a", 1, 1, 0, "あい"),
                                                                       ("ex:a2", 2, "ex:a3", None, "いえ", "book:a", 1, 1, 0, "いえ")]), "--with-runs")
    rows, stats = counts_match(remote.dbs["glyph-atlas-v3-runs"])
    assert rows == stats == [(2, "あう", 1), (2, "うえ", 1)]
    for part in (root / "out" / "publish").rglob("runs-*.sql"):
        assert not part.read_text().splitlines()[0].startswith("INSERT INTO run_stats(size,graphemes,n,down) SELECT")


def test_a_style_a_reviewer_gave_on_the_site_outlasts_a_catalogue_that_speaks(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, site = ids(root)["ex:a1"], remote.dbs["glyph-atlas-v3"]
    # A reviewer's style on the site that the local copy has not seen: the store does not count it, so the
    # catalogue still speaks for the crop, and its change of style waits on D1 holding none.
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) VALUES(?,0,0,0,0,0,0,?,"
                 "(SELECT code FROM codes WHERE field='style' AND key='unassessed'))", (a1, publish.STYLE_KIND))
    site.execute("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,base_char,base_state,base_style,base_quiz) "
                 "SELECT id,0,0,char,state,style,quiz,char,state,style,quiz FROM crops WHERE id=?", (a1,))
    site.commit()
    before = crops(remote)[a1]["style"]
    row = tuple("cursive" if k == "style" else v for k, v in zip(UNITS, unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10})))
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [row]))
    assert crops(remote)[a1]["style"] == before
    # Taking the reviewer's style back returns to the publication's, which is now cursive.
    cursive = remote.query("glyph-atlas-v3", "SELECT code FROM codes WHERE field='style' AND key='cursive'")[0]["code"]
    assert remote.query("glyph-atlas-v3", f"SELECT base_style FROM reviews WHERE crop={a1}") == [{"base_style": cursive}]


def test_a_style_the_local_copy_knows_a_reviewer_gave_changes_no_page(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, site = ids(root)["ex:a1"], remote.dbs["glyph-atlas-v3"]
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    for db in (local, site):
        db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) VALUES(?,0,0,0,0,0,0,?,"
                   "(SELECT code FROM codes WHERE field='style' AND key='unassessed'))", (a1, publish.STYLE_KIND))
        db.execute("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,base_char,base_state,base_style,base_quiz) "
                   "SELECT id,0,0,char,state,style,quiz,char,state,style,quiz FROM crops WHERE id=?", (a1,))
        db.commit()
    before = crops(remote)[a1]["style"]
    row = tuple("cursive" if k == "style" else v for k, v in zip(UNITS, unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10})))
    # The catalogue's only change is the style of a crop that keeps the reviewer's: no page changes, and it publishes.
    run(publish, monkeypatch, catalogue(tmp_path / "c.sqlite", [row]))
    cursive = remote.query("glyph-atlas-v3", "SELECT code FROM codes WHERE field='style' AND key='cursive'")[0]["code"]
    assert crops(remote)[a1]["style"] == before
    assert remote.query("glyph-atlas-v3", f"SELECT base_style FROM reviews WHERE crop={a1}") == [{"base_style": cursive}]


def test_a_reviewer_style_read_back_keeps_its_baseline_current(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, site = ids(root)["ex:a1"], remote.dbs["glyph-atlas-v3"]
    box = {"x": 0, "y": 0, "w": 10, "h": 10}
    styled = lambda id, name, box=box: tuple(name if k == "style" else v for k, v in zip(UNITS, unit(id, "hl:p1", box)))
    code = lambda name: remote.query("glyph-atlas-v3", f"SELECT code FROM codes WHERE field='style' AND key='{name}'")[0]["code"]
    # A publication numbers regular, as publications number every style; then a reviewer gives a1 regular on the site.
    run(publish, monkeypatch, catalogue(tmp_path / "numbered.sqlite", [styled("ex:a2", "regular", {"x": 10, "y": 0, "w": 10, "h": 10})]))
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) "
                 "SELECT id,revision+1,cut,0,0,0,0,?,? FROM crops WHERE id=?", (publish.STYLE_KIND, code("regular"), a1))
    site.execute("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,base_char,base_state,base_style,base_quiz) "
                 "SELECT id,0,0,char,state,?,quiz,char,state,style,quiz FROM crops WHERE id=?", (code("regular"), a1))
    site.execute("UPDATE crops SET style=?,revision=revision+1 WHERE id=?", (code("regular"), a1))
    site.commit()
    # The first publication reads D1's row back, with the reviewer's style; the next names regular, which the crop already shows.
    for name in ("cursive", "regular"):
        run(publish, monkeypatch, catalogue(tmp_path / f"{name}.sqlite", [styled("ex:a1", name)]))
        assert crops(remote)[a1]["style"] == code("regular")
        assert remote.query("glyph-atlas-v3", f"SELECT base_style FROM reviews WHERE crop={a1}") == [{"base_style": code(name)}]


def test_a_reviewer_style_taken_back_on_the_site_follows_publications_again(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, site = ids(root)["ex:a1"], remote.dbs["glyph-atlas-v3"]
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    box = {"x": 0, "y": 0, "w": 10, "h": 10}
    styled = lambda name: tuple(name if k == "style" else v for k, v in zip(UNITS, unit("ex:a1", "hl:p1", box)))
    code = lambda name: remote.query("glyph-atlas-v3", f"SELECT code FROM codes WHERE field='style' AND key='{name}'")[0]["code"]
    unassessed = code("unassessed")
    # The local copy knows a reviewer's style; on the site the reviewer has since taken it back.
    for db in (local, site):
        db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) VALUES(?,0,0,0,0,0,0,?,?)",
                   (a1, publish.STYLE_KIND, unassessed))
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) VALUES(?,1,0,0,0,0,0,?,NULL)", (a1, publish.STYLE_KIND))
    site.execute("UPDATE crops SET revision=revision+1 WHERE id=?", (a1,))
    for db in (local, site):
        db.commit()
    # The first publication meets a revision it did not know and reads the crop back; the next gives it the style.
    for name in ("cursive", "cursive"):
        run(publish, monkeypatch, catalogue(tmp_path / f"{name}-{len(list(tmp_path.iterdir()))}.sqlite", [styled(name)]))
    assert crops(remote)[a1]["style"] == code("cursive")


def test_a_reviewer_style_taken_back_after_a_read_back_takes_the_next_publication(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a1, site = ids(root)["ex:a1"], remote.dbs["glyph-atlas-v3"]
    box = {"x": 0, "y": 0, "w": 10, "h": 10}
    styled = lambda id, name, box=box: tuple(name if k == "style" else v for k, v in zip(UNITS, unit(id, "hl:p1", box)))
    code = lambda name: remote.query("glyph-atlas-v3", f"SELECT code FROM codes WHERE field='style' AND key='{name}'")[0]["code"]
    run(publish, monkeypatch, catalogue(tmp_path / "numbered.sqlite", [styled("ex:a2", "regular", {"x": 10, "y": 0, "w": 10, "h": 10}),
                                                                       styled("ex:a1", "cursive")]))
    # A reviewer gives a1 regular; a publication then reads that back.
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) SELECT id,revision+1,cut,0,0,0,0,?,? FROM crops WHERE id=?",
                 (publish.STYLE_KIND, code("regular"), a1))
    site.execute("UPDATE crops SET style=?,revision=revision+1 WHERE id=?", (code("regular"), a1))
    site.commit()
    run(publish, monkeypatch, catalogue(tmp_path / "again.sqlite", [styled("ex:a1", "seal")]))
    assert crops(remote)[a1]["style"] == code("regular")
    # The reviewer takes it back to cursive; the next catalogue names regular, which the local copy already shows.
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,style) SELECT id,revision+1,cut,0,0,0,0,?,NULL FROM crops WHERE id=?",
                 (publish.STYLE_KIND, a1))
    site.execute("UPDATE crops SET style=?,revision=revision+1 WHERE id=?", (code("cursive"), a1))
    site.commit()
    for name in ("first", "second"):
        run(publish, monkeypatch, catalogue(tmp_path / f"{name}.sqlite", [styled("ex:a1", "regular")]))
    assert crops(remote)[a1]["style"] == code("regular")


def test_publish_refuses_external_non_proxyable_or_unmapped_images(layout, monkeypatch, tmp_path):
    _root, publish, _remote = layout
    # 1. Local unit with an external image URL or malformed /atlas/media/ path is refused.
    for bad_url in (
        "https://gallica.bnf.fr/iiif/ark:/12148/btv1b83018108/f1/1,2,3,4/480,/0/default.jpg",
        "/atlas/media/invalid.webp",
    ):
        bad_local = dict(json.loads(unit("ex:ext1", "hl:p1", {"x": 50, "y": 50, "w": 10, "h": 10})[-1]))
        bad_local["image"] = bad_url
        bad_row = (*unit("ex:ext1", "hl:p1", {"x": 50, "y": 50, "w": 10, "h": 10})[:-1], json.dumps(bad_local))
        with pytest.raises(SystemExit, match="non-proxyable or unhosted images"):
            run(publish, monkeypatch, catalogue(tmp_path / f"bad-local-{hashlib.sha256(bad_url.encode()).hexdigest()[:6]}.sqlite", [bad_row]))

    # 2. Corpus unit pack containing an external image URL or external context_image is refused.
    for tag, rec in (
        ("ext-img", {"id": "hng:x1", "label": "一", "proxyable": True,
                     "image": "https://raw.githubusercontent.com/chise/hng-basic-data/rev/a.bmp"}),
        ("ext-ctx", {"id": "hng:x2", "label": "一", "proxyable": True,
                     "image": media_url("hng:x2"), "context_image": "https://codh.rois.ac.jp/iiif/p/1,2,3,4/900,/0/default.jpg"}),
        ("non-proxy", {"id": "hp:x1", "label": "一", "proxyable": False,
                       "image": media_url("hp:x1")}),
    ):
        cdir = tmp_path / tag
        off, sz = write_pack(cdir, PACK[2], rec)
        db = sqlite3.connect(cdir / "c.sqlite")
        db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
        db.execute(f"INSERT INTO corpus_units VALUES(?,'一',NULL,NULL,1,'{PACK[2]}',{off},{sz},'printed',0,'unassessed','hng:x',NULL)",
                   (rec["id"],))
        db.commit()
        with pytest.raises(SystemExit, match="non-proxyable or unhosted images"):
            run(publish, monkeypatch, cdir / "c.sqlite")

    # 3. Missing pack file beside the catalogue refuses to publish rather than skipping validation.
    miss_dir = tmp_path / "missing-pack"
    miss_dir.mkdir()
    db = sqlite3.connect(miss_dir / "c.sqlite")
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('hng:missing','一',NULL,NULL,1,'{PACK[2]}',0,10,'printed',0,'unassessed','hng:x',NULL)")
    db.commit()
    with pytest.raises(SystemExit, match="record packs are missing"):
        run(publish, monkeypatch, miss_dir / "c.sqlite")

    # 4. A record pointing at a 64-hex /atlas/media/ key absent from the media map is refused when media is checked.
    um_dir = tmp_path / "unmapped"
    off, sz = write_pack(um_dir, PACK[2], {"id": "hng:x3", "label": "一", "proxyable": True, "image": f"/atlas/media/{'b' * 64}.webp"})
    db = sqlite3.connect(um_dir / "c.sqlite")
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute("CREATE TABLE media(key,object,offset,size,content_type)")
    db.execute(f"INSERT INTO corpus_units VALUES('hng:x3','一',NULL,NULL,1,'{PACK[2]}',{off},{sz},'printed',0,'unassessed','hng:x',NULL)")
    db.commit()
    with pytest.raises(SystemExit, match="absent from the media map"):
        run(publish, monkeypatch, um_dir / "c.sqlite")


def test_pack_corpus_images_repacks_external_crops_and_publishes_with_media(monkeypatch, tmp_path, capsys):
    from PIL import Image

    from glyph_atlas import images, tables
    from glyph_atlas.corpus import crops as crops_mod
    from glyph_atlas.schema import Page

    cache = tmp_path / "cache"
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(cache))
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))

    # Create a local HNG standalone BMP, a matching cached page scan, and a mismatched-dimension scan.
    hng_dir = cache / "hng-basic-data" / "03_book" / "glyphs" / "BMP"
    hng_dir.mkdir(parents=True)
    Image.new("RGB", (64, 64), (245, 240, 230)).save(hng_dir / "dng0001.bmp")
    hng_url = f"{crops_mod._hng_crop_prefix()}03_book/glyphs/BMP/dng0001.bmp"

    scan = tmp_path / "page.png"
    Image.new("RGB", (300, 300), (235, 230, 215)).save(scan)
    hl_service = "https://iiif.dl.itc.u-tokyo.ac.jp/iiif/2/erilibsc%2FL000346%2FL000346_0001.tif"
    images.register(scan, hl_service, service=hl_service)
    scaled_service = "https://iiif.dl.itc.u-tokyo.ac.jp/iiif/2/erilibsc%2FL000346%2FL000346_0002.tif"
    images.register(scan, scaled_service, service=scaled_service)
    gallica_service = "https://gallica.bnf.fr/iiif/ark:/12148/btv1b83018108/f1"

    work = tmp_path / "work"
    (work / "honkoku-lines").mkdir(parents=True)
    tables.write(work / "honkoku-lines" / "pages.parquet", [
        Page(id="hl:book1:0", document_id="hl:book1", seq=0, image=hl_service, width=300, height=300),
        Page(id="hl:book1:1", document_id="hl:book1", seq=1, image=scaled_service, width=150, height=150),
    ], Page)

    rec_hng = {
        "id": "hng:dng:0001", "label": "一", "proxyable": True, "licence": "CC-BY-SA-4.0",
        "image": hng_url, "image_is_served_by_this_api": False, "box": None,
        "source": {"corpus": "hng", "document_id": "hng:dng", "image_service": None},
        "source_revision": "rev-hng",
    }
    rec_hl = {
        "id": "hl:book1:0:1", "label": "二", "proxyable": True, "licence": "PD",
        "image": f"{hl_service}/40,50,60,70/480,/0/default.jpg", "image_is_served_by_this_api": False,
        "box": {"x": 40, "y": 50, "w": 60, "h": 70}, "context_image": None, "context_box": None,
        "source": {"corpus": "honkoku-lines", "document_id": "hl:book1", "page_id": "hl:book1:0", "image_service": hl_service},
        "source_revision": "rev-hl",
    }
    rec_mismatch = {
        "id": "hl:book1:1:1", "label": "四", "proxyable": True, "licence": "PD",
        "image": f"{scaled_service}/10,20,30,40/480,/0/default.jpg", "image_is_served_by_this_api": False,
        "box": {"x": 10, "y": 20, "w": 30, "h": 40}, "context_image": None, "context_box": None,
        "source": {"corpus": "honkoku-lines", "document_id": "hl:book1", "page_id": "hl:book1:1", "image_service": scaled_service},
        "source_revision": "rev-mis",
    }
    rec_gallica = {
        "id": "hng-kiridashi:fhs:1", "label": "三", "proxyable": True, "licence": "PD",
        "image": f"{gallica_service}/10,20,30,40/480,/0/default.jpg", "image_is_served_by_this_api": False,
        "box": {"x": 10, "y": 20, "w": 30, "h": 40},
        "source": {"corpus": "hng-kiridashi", "document_id": "hng-kiridashi:fhs", "image_service": gallica_service},
        "source_revision": "rev-gal",
    }

    # Build a layout holding these pre-existing external corpus records (before the publish guard).
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    buf = bytearray()
    places = {}
    for rec in (rec_hng, rec_hl, rec_mismatch, rec_gallica):
        raw = json.dumps(rec, ensure_ascii=False).encode()
        places[rec["id"]] = (len(buf), len(raw))
        buf.extend(raw)
    old_pack = f"packs/{hashlib.sha256(buf).hexdigest()}.bin"
    (fetched / old_pack.removeprefix("packs/")).write_bytes(buf)

    write_source(tmp_path, "units", UNITS, [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")])
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"), [
        (rec["id"], rec["label"], None, None, 7, old_pack, *places[rec["id"]], "printed", 0, "unassessed", doc, None)
        for rec, doc in ((rec_hng, "hng:dng"), (rec_hl, "hl:book1"), (rec_mismatch, "hl:book1"), (rec_gallica, "hng-kiridashi:fhs"))
    ])
    for name, cols in (
        ("media", ("key", "object", "offset", "size", "content_type")),
        ("unit_ngrams", ("first", "size", "second", "third", "text", "document", "vertical", "hand_order", "shuffle", "graphemes")),
        ("pages", ("id", "document", "data")),
        ("document_dating", ("document", "axis", "kind", "start", "end", "precision", "label", "status")),
        ("characters", ("code_point", "character", "name", "head")),
        ("aliases", ("query", "code_point", "rank")),
    ):
        write_source(tmp_path, name, cols, [])
    for mod in ("build", "publish", "media_map", "run_answers", "pack_corpus_images"):
        sys.modules.pop(mod, None)
    importlib.import_module("build").main()
    publish = importlib.import_module("publish")
    remote = FakeD1(tmp_path)
    monkeypatch.setattr(publish, "send", remote.send)
    monkeypatch.setattr(publish, "query", remote.query)
    monkeypatch.setattr(publish, "upload", remote.upload)
    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=remote.list_packs))
    monkeypatch.setattr(publish, "answer", lambda: None)
    before_crops = remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id")

    # Run pack_corpus_images.py --list and then repack from --packs.
    packer = importlib.import_module("pack_corpus_images")
    capsys.readouterr()
    packer.main([str(tmp_path / "repack"), "--books", "hng:", "--books", "hl:book1", "--books", "hng-kiridashi:", "--list"])
    assert capsys.readouterr().out.split() == [old_pack.removeprefix("packs/")]

    packer.main([str(tmp_path / "repack"), "--books", "hng:", "--books", "hl:book1", "--books", "hng-kiridashi:",
                 "--packs", str(fetched), "--corpus-root", str(work)])
    summary = json.loads(capsys.readouterr().out)
    assert summary["rewritten"] == 2
    assert summary["uncached"] == 1
    assert summary["mismatch"] == 1
    assert summary["missing_hosts"] == {"gallica.bnf.fr": 1}
    assert summary["media_packed"] == 3  # hng crop + hl crop + hl context
    assert not (tmp_path / "repack" / ".render").exists()
    uncached = json.loads((tmp_path / "repack" / "uncached.json").read_text())
    assert {c["id"]: c["reason"] for c in uncached["crops"]} == {
        "hng-kiridashi:fhs:1": "uncached",
        "hl:book1:1:1": "dimension_mismatch",
    }

    repack_db = sqlite3.connect(tmp_path / "repack" / "records.sqlite")
    rp_rows = {r[0]: r[1:] for r in repack_db.execute("SELECT * FROM record_places")}
    assert set(rp_rows) == {"hng:dng:0001", "hl:book1:0:1"}
    media_rows = {r[0]: r[1:] for r in repack_db.execute("SELECT * FROM media")}

    # Verify rewritten record JSONs keep source_revision and point at mapped /atlas/media/ keys.
    hng_obj, hng_off, hng_sz, *_ = rp_rows["hng:dng:0001"]
    new_hng = json.loads((tmp_path / "repack" / hng_obj).read_bytes()[hng_off:hng_off + hng_sz])
    assert new_hng["source_revision"] == "rev-hng"
    assert publish.hosted_media_key(new_hng["image"]) in media_rows
    assert new_hng["image_is_served_by_this_api"] is True

    hl_obj, hl_off, hl_sz, *_ = rp_rows["hl:book1:0:1"]
    new_hl = json.loads((tmp_path / "repack" / hl_obj).read_bytes()[hl_off:hl_off + hl_sz])
    assert new_hl["source_revision"] == "rev-hl"
    assert publish.hosted_media_key(new_hl["image"]) in media_rows
    assert publish.hosted_media_key(new_hl["context_image"]) in media_rows
    assert new_hl["context_box"] is not None

    remote.packs = {obj: (tmp_path / "repack" / obj).stat().st_size for obj, *_ in media_rows.values()}
    # Publish records.sqlite (with both media and record_places) atomically!
    remote.uploaded.clear()
    remote.prefixes = []
    run(publish, monkeypatch, tmp_path / "repack" / "records.sqlite")
    assert remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id") == before_crops
    first_page = remote.prefixes.index("v3/pages/")
    assert all(p == "v3/media/" for p in remote.prefixes[:first_page])
    assert first_page > 0

    for gid, (obj, off, sz, *_) in rp_rows.items():
        pid = ids(tmp_path)[gid] // publish.PAGE
        rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pid}")[0]["rev"]
        crops_in_page = {e["id"]: e for e in json.loads(gzip.decompress((tmp_path / "out" / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))["crops"]}
        assert crops_in_page[gid]["record_place"] == [obj, off, sz]

    capsys.readouterr()
    run(publish, monkeypatch, tmp_path / "repack" / "records.sqlite")
    assert "nothing changed" in capsys.readouterr().out


def test_crop_runs_uses_run_second_index_even_for_100_id_batch():
    import publish

    db = sqlite3.connect(":memory:")
    schema = Path(__file__).resolve().parents[1] / "apps/cloudflare/migrations-atlas-runs/0001_init.sql"
    db.executescript(schema.read_text())
    ids_sql = ",".join(str(i) for i in range(1, 101))
    plan = [row[3] for row in db.execute(f"EXPLAIN QUERY PLAN {publish.CROP_RUNS.format(ids=ids_sql)}")]
    assert any("INDEX run_second" in line for line in plan), plan
    assert not any("PRIMARY KEY (size=?)" in line or "SCAN runs" in line for line in plan), plan



def test_crop_roles_only_fill_bound_crops(layout, monkeypatch, tmp_path, capsys):
    import crop_roles

    root, publish, remote = layout
    out = root / "out"
    manifest = tmp_path / "roles.jsonl"
    target = tmp_path / "planned"
    row = {"id": "ex:a1", "page": "hl:p1", "box": [0, 0, 10, 10], "cut": 0,
           "image": media_url("ex:a1"), "role": "headword"}
    pid = ids(root)["ex:a1"] // PAGE

    def bundle():
        rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pid}")[0]["rev"]
        return json.loads(gzip.decompress((out / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))

    before = bundle()
    crops = remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id")
    for invalid in ({"cut": True}, {"cut": 1}, {"role": "maybe"}, {"image": media_url("ex:a2")},
                    {"page": "hl:p2"}, {"box": [0, 0, 9, 10]}, {"box": [1, 1, 1, 2]}, {"id": "missing"}, {}):
        lines = [{**row, **invalid}] if invalid else [row, row]
        manifest.write_text("\n".join(map(json.dumps, lines)))
        with pytest.raises(ValueError):
            crop_roles.prepare(out, manifest, tmp_path, target)
        assert not target.exists()
    manifest.write_text(json.dumps(row))
    assert crop_roles.prepare(out, manifest, tmp_path, target) == (1, 0)
    catalogue_path = target / "roles.sqlite"
    with sqlite3.connect(catalogue_path) as db:
        db.execute("UPDATE crop_roles SET binding=json_set(binding,'$.cut',2)")
    with pytest.raises(SystemExit, match="stale crop binding"):
        run(publish, monkeypatch, catalogue_path)
    with sqlite3.connect(catalogue_path) as db:
        db.execute("UPDATE crop_roles SET binding=?", (json.dumps(row),))
    with pytest.raises(SystemExit, match="published alone"):
        run(publish, monkeypatch, catalogue_path, "--replacements")
    run(publish, monkeypatch, catalogue_path)
    before["rev"] += 1
    next(e for e in before["crops"] if e["id"] == "ex:a1")["role"] = "headword"
    assert bundle() == before
    assert remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id") == crops
    capsys.readouterr()
    run(publish, monkeypatch, catalogue_path)
    assert "nothing changed" in capsys.readouterr().out
    assert crop_roles.prepare(out, manifest, tmp_path, tmp_path / "again") == (0, 0)
    manifest.write_text(json.dumps({**row, "role": "gloss"}))
    with pytest.raises(ValueError, match="conflicting role"):
        crop_roles.prepare(out, manifest, tmp_path, tmp_path / "conflict")


def test_crop_roles_check_archive_bytes_and_keep_record_fields(layout, monkeypatch, tmp_path):
    import crop_roles

    root, publish, _ = layout
    record = {"id": "codh:g1", "source": {"page_id": "print:1"}, "label": "が", "image": media_url("codh:g1"),
              "box": {"x": 5, "y": 2, "w": 12, "h": 15}, "review": {"state": "checked"}}
    raw = json.dumps(record).encode()
    data = b"first" + raw
    name = f"packs/{hashlib.sha256(data).hexdigest()}.bin"
    (tmp_path / "packs").mkdir(exist_ok=True)
    (tmp_path / name).write_bytes(data)
    seed = tmp_path / "seed.sqlite"
    with sqlite3.connect(seed) as db:
        db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,"
                   "production,named,style,document,label)")
        db.execute("INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,?,5,?,'printed',0,'unassessed','codh:b',NULL)",
                   (name, len(raw)))
    run(publish, monkeypatch, seed)
    manifest = tmp_path / "roles.jsonl"
    manifest.write_text(json.dumps({"id": "codh:g1", "page": "print:1", "box": [5, 2, 17, 17],
                                    "cut": 0, "image": record["image"], "role": "gloss"}))
    target = tmp_path / "planned"
    (tmp_path / name).write_bytes(b"other" + raw)
    with pytest.raises(ValueError, match="digest"):
        crop_roles.prepare(root / "out", manifest, tmp_path / "packs", target)
    assert not target.exists()
    (tmp_path / name).write_bytes(data)
    assert crop_roles.prepare(root / "out", manifest, tmp_path / "packs", target) == (0, 1)
    path = target / "records.sqlite"
    with sqlite3.connect(path) as db:
        (uid, pack, offset, size, *guard), = db.execute("SELECT * FROM record_places")
        db.execute("UPDATE record_places SET expected_cut=1")
    assert (uid, guard) == ("codh:g1", [name, 5, len(raw), 0])
    assert json.loads((target / pack).read_bytes()[offset:offset + size]) == {**record, "role": "gloss"}
    with pytest.raises(SystemExit, match="stale corpus cut"):
        run(publish, monkeypatch, path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE record_places SET expected_cut=0")
    run(publish, monkeypatch, path)
    assert crop_roles.prepare(root / "out", manifest, target / "packs", tmp_path / "again") == (0, 0)


def test_numbered_role_packs_require_a_trusted_digest_on_every_binding(tmp_path):
    import crop_roles

    record = {"id": "book:g1", "source": {"page_id": "book:1"}}
    data = b"other" + json.dumps(record).encode()
    digest = hashlib.sha256(data).hexdigest()
    name = "corpus-0001.bin"
    (tmp_path / name).write_bytes(data)
    place = [name, 5, len(data) - 5]
    verified = {}
    assert crop_roles.read_record(tmp_path, place, verified, digest) == record
    with pytest.raises(ValueError, match="requires pack_sha256"):
        crop_roles.read_record(tmp_path, place, verified, None)
    with pytest.raises(ValueError, match="wrong digest"):
        crop_roles.read_record(tmp_path, place, verified, "0" * 64)
    with pytest.raises(ValueError, match="invalid record location"):
        crop_roles.read_record(tmp_path, ["../" + name, *place[1:]], verified, digest)
    with pytest.raises(ValueError, match="conflicting digest"):
        crop_roles.read_record(tmp_path, [f"packs/{digest}.bin", *place[1:]], verified, "0" * 64)


def test_upload_skips_dest_checks_and_post_listing_on_success(monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "atlas3"))
    import publish
    f = tmp_path / "a.json.gz"
    f.write_bytes(b"ok")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=fake_run))
    publish.upload([f], "v3/pages/")
    assert len(calls) == 1
    assert calls[0][:2] == ["rclone", "copy"]
    assert "--no-check-dest" in calls[0]
    assert "--s3-no-check-bucket" in calls[0]


def test_upload_retries_on_failure(monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "atlas3"))
    import publish
    f = tmp_path / "a.json.gz"
    f.write_bytes(b"ok")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, 0 if len(calls) == 2 else 1, "", "")

    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=fake_run))
    monkeypatch.setattr(publish.time, "sleep", lambda _: None)
    publish.upload([f], "v3/pages/")
    assert len(calls) == 2


@pytest.mark.parametrize("flags", [(), ("--no-runs",)])
def test_no_runs_skips_runs_database_and_leaves_local_runs_untouched(layout, monkeypatch, tmp_path, flags):
    root, publish, remote = layout
    box = {"x": 50, "y": 0, "w": 10, "h": 10}
    cat = catalogue(tmp_path / "new.sqlite", [unit("ex:n1", "hl:p1", box, character="漢")],
                    [("ex:a1", 2, "ex:n1", None, "あ漢", "book:a", 1, 1, 0, "あ漢")])

    runs_calls = []
    orig_send = remote.send
    orig_query = remote.query

    def spy_send(database, file, stamp):
        if database == "glyph-atlas-v3-runs":
            runs_calls.append(("send", stamp))
        return orig_send(database, file, stamp)

    def spy_query(database, sql):
        if database == "glyph-atlas-v3-runs":
            runs_calls.append(("query", sql))
        return orig_query(database, sql)

    monkeypatch.setattr(publish, "send", spy_send)
    monkeypatch.setattr(publish, "query", spy_query)

    runs_before = sqlite3.connect(root / "out" / "atlas-runs.sqlite").execute("SELECT count(*) FROM runs").fetchone()[0]
    run(publish, monkeypatch, cat, *flags)
    runs_after = sqlite3.connect(root / "out" / "atlas-runs.sqlite").execute("SELECT count(*) FROM runs").fetchone()[0]

    assert runs_calls == []
    assert runs_after == runs_before
    # Crop itself still landed in glyph-atlas-v3
    assert "ex:n1" in ids(root) and ids(root)["ex:n1"] in crops(remote)
    assert list((root / "out" / "publish").rglob("runs-*.sql")) == []
    assert list((root / "out" / "publish").rglob("no-runs")) != []


def test_with_runs_and_no_runs_are_mutually_exclusive(layout, monkeypatch, tmp_path):
    _root, publish, _remote = layout
    monkeypatch.setattr(sys, "argv", ["publish.py", str(tmp_path / "c.sqlite"), "--with-runs", "--no-runs"])
    with pytest.raises(SystemExit) as stopped:
        publish.main()
    assert stopped.value.code == 2


def test_a_pack_held_too_short_is_sent_to_both_stores_and_a_new_one_to_b2(layout, tmp_path, monkeypatch):
    _, publish, _ = layout
    (tmp_path / "packs").mkdir()
    for name in ("new", "short", "whole"):
        (tmp_path / f"packs/{name}.bin").write_bytes(b"x" * 10)
    monkeypatch.setattr(publish, "r2_pack_lengths", lambda: {"packs/short.bin": 4, "packs/whole.bin": 10})
    sent = []

    class Done:
        returncode = 0

    monkeypatch.setattr(publish.subprocess, "run", lambda args, input, **kw: sent.append((args[3].split(":")[0], input.split())) or Done())
    held = publish.send_catalogue_packs({f"packs/{name}.bin": 10 for name in ("new", "short", "whole")}, tmp_path)
    assert sent == [("b2", ["new.bin", "short.bin"]), ("r2", ["short.bin"])]
    assert set(held.values()) == {10}


def test_a_book_on_a_new_scan_keeps_its_crops_and_goes_back(layout, monkeypatch, tmp_path):
    from PIL import Image

    root, publish, remote = layout
    old_box, new_box = {"x": 10, "y": 20, "w": 30, "h": 40}, {"x": 200, "y": 300, "w": 60, "h": 80}
    drawn, drawn_new = {"x": 12, "y": 22, "w": 30, "h": 40}, {"x": 204, "y": 304, "w": 60, "h": 80}
    record = {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1"), "source_revision": "a" * 64,
              "attribution": "first scan", "box": old_box, "crop_box": old_box, "source_scale": [2, 2], "context_box": old_box,
              "source": {"document_id": "codh:b", "shelfmark": None, "image_service": "https://example.org/iiif/1"}}
    raw = json.dumps(record, ensure_ascii=False).encode()
    before, moved = tmp_path / "before", tmp_path / "moved"
    for base in (tmp_path, before):
        (base / "packs").mkdir(parents=True, exist_ok=True)
        (base / PACK[1]).write_bytes(b"x" * 40 + raw)
    db = sqlite3.connect(tmp_path / "c.sqlite")
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[1]}',40,{len(raw)},'printed',0,'unassessed','codh:b',NULL)")
    db.execute("CREATE TABLE media(key,object,offset,size,content_type)")
    db.execute(f"INSERT INTO media VALUES('{publish.hosted_media_key(record['image'])}','{PACK[1]}',0,40,'image/webp')")
    db.commit()
    run(publish, monkeypatch, tmp_path / "c.sqlite")
    crops = remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id")
    crop = ids(root)["codh:g1"]

    (before / "books").mkdir()
    page = {"id": "codh:b:1", "seq": 0, "width": 100, "height": 100, "units": [[crop, *old_box.values(), "が"]]}
    (before / "books" / "codh:b.json.gz").write_bytes(gzip.compress(json.dumps({"document": "codh:b", "pages": [page]}).encode()))
    (moved / "leaves").mkdir(parents=True)
    Image.new("RGB", (400, 500), "#c0b090").save(moved / "leaves" / "codh_b_1.webp")
    (moved / "boxes.jsonl").write_text(json.dumps({"id": "c", "page": "codh:b:1", "old": old_box, "new": new_box}) + "\n")
    (moved / "also-moved.jsonl").write_text(json.dumps({"page": "codh:b:1", "old": drawn, "new": drawn_new}) + "\n")
    ref = f"c@{'a' * 64}@"
    none = dict.fromkeys(("was_x", "was_y", "was_w", "was_h"))
    (moved / "site.json").write_text(json.dumps({
        "reviews": [{"crop": crop, "page": "codh:b:1", **drawn}],
        "events": [{"id": 5, "crop": crop, "page": "codh:b:1", **drawn, **none},
                   {"id": 6, "crop": crop, "page": "codh:b:1", **dict.fromkeys("xywh"), **{f"was_{k}": v for k, v in drawn.items()}}],
        "assertion_evidence": [{"assertion": "cf:1", "ref": ref + "12,22,30,40", "crop": crop, "page": "codh:b:1"}],
        "page_crops": [{"id": "mc:1", "page": "codh:b:1", **old_box, "active": 1},
                       {"id": "mc:2", "page": "codh:b:1", "x": 99, "y": 0, "w": 1, "h": 9, "active": 0}]}))
    for name in ("pack_corpus_images", "rescan_records"):
        sys.modules.pop(name, None)
    rescan = importlib.import_module("rescan_records")
    out = tmp_path / "out3"
    facts = {"attribution": "second scan", "shelfmark": "12357"}
    assert rescan.build(moved, before, out, ["codh"], set(), facts, moved)["crops"] == 1

    held = sqlite3.connect(":memory:")
    held.executescript(f"""CREATE TABLE reviews(crop,x,y,w,h); INSERT INTO reviews VALUES({crop},12,22,30,40),(1,12,22,30,40);
        CREATE TABLE events(id,x,y,w,h,was_x,was_y,was_w,was_h);
        INSERT INTO events VALUES(5,12,22,30,40,NULL,NULL,NULL,NULL),(6,NULL,NULL,NULL,NULL,12,22,30,40);
        CREATE TABLE assertion_evidence(assertion,kind,ref); INSERT INTO assertion_evidence VALUES('cf:1','crop','{ref}12,22,30,40');
        CREATE TABLE page_crops(id,x,y,w,h); INSERT INTO page_crops VALUES('mc:1',10,20,30,40),('mc:2',99,0,1,9);""")
    first = list(held.iterdump())
    held.executescript((out / "site.sql").read_text())
    assert held.execute("SELECT * FROM reviews").fetchall() == [(crop, 204, 304, 60, 80), (1, 12, 22, 30, 40)]
    assert held.execute("SELECT * FROM events").fetchall() == [(5, 204, 304, 60, 80, *[None] * 4), (6, *[None] * 4, 204, 304, 60, 80)]
    assert held.execute("SELECT ref FROM assertion_evidence").fetchall() == [(ref + "204,304,60,80",)]
    assert held.execute("SELECT * FROM page_crops").fetchall() == [("mc:1", 200, 300, 60, 80), ("mc:2", 99, 0, 1, 9)]
    held.executescript((out / "back" / "site.sql").read_text())
    assert list(held.iterdump()) == first

    shown = json.loads(gzip.decompress((out / "books" / "codh:b.json.gz").read_bytes()))
    assert (shown["shelfmark"], shown["pages"][0]["width"], shown["pages"][0]["units"]) == ("12357", 400, [[crop, 200, 300, 60, 80, "が"]])

    def entry():
        rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={crop // publish.PAGE}")[0]["rev"]
        one, = json.loads(gzip.decompress((root / "out" / "pages" / f"{crop // publish.PAGE}-{rev}.json.gz").read_bytes()))["crops"]
        return one

    run(publish, monkeypatch, out / "records.sqlite")
    pack, offset, size = entry()["record_place"]
    now = json.loads((out / pack).read_bytes()[offset:offset + size])
    assert (now["box"], now["crop_box"], now["attribution"], now["source"]["shelfmark"]) == (new_box, new_box, "second scan", "12357")
    assert now["source_revision"] == record["source_revision"]
    assert (now["context_box"], now["source"]["image_service"], "source_scale" in now) == (None, None, False)
    assert [(c["cut"], c["box"], c["image"]) for c in entry()["cuts"]] == [(-1, old_box, record["image"])]
    assert remote.query("glyph-atlas-v3", "SELECT * FROM crops ORDER BY id") == crops, "no crop row changes"
    run(publish, monkeypatch, out / "back" / "records.sqlite")
    assert entry()["record_place"] == [PACK[1], 40, len(raw)]
    assert [(c["cut"], c["box"]) for c in entry()["cuts"]] == [(-2, new_box), (-1, old_box)]


def test_every_published_crop_joins_the_page_lists_before_a_move(tmp_path, monkeypatch):
    for name in ("pack_corpus_images", "rescan_records"):
        sys.modules.pop(name, None)
    rescan = importlib.import_module("rescan_records")
    before, live = tmp_path / "before", tmp_path / "live"
    (before / "books").mkdir(parents=True)
    live.mkdir()
    places = {10: ("p:1", 0), 11: ("p:1", 2), 12: ("p:2", 0), 13: ("p:1", 50), 14: ("p:2", 1)}
    pack, published = b"", {}
    for number, (page, x) in places.items():
        body = json.dumps({"char": "字", "box": {"x": x, "y": 0, "w": 20, "h": 20},
                           "source": {"page_id": page, "document_id": "b:1", "line_id": f"l{number}"}}).encode()
        published[number] = {"id": f"c{number}", "record_place": ["pack", len(pack), len(body)]}
        pack += body
    (before / "pack").write_bytes(pack)
    monkeypatch.setattr(rescan, "entries", lambda books: published)
    # 10 stands where it was cut, 12 on a wrong page, 99 is off the site; 11, 13 and 14 are in no list.
    book = {"document": "b:1", "pages": [{"id": "p:1", "seq": 0, "units": [[10, 0, 0, 20, 20, "l10"], [12, 50, 0, 20, 20, "l12"], [99, 50, 0, 20, 20, "l"]]}]}
    (before / "books" / "b:1.json.gz").write_bytes(rescan.zipped(book))
    rows = [{"id": f"p:{n}", "seq": n - 1, "width": 9, "height": 9, "image_url": "", "units": []} for n in (1, 2)]
    (live / "pages.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    told = rescan.complete(live, before, ["b"])
    assert (told["added"], told["listed at a wrong place"]) == (3, ["c12"])
    [(_, after)] = rescan.page_lists(before, ["b"])
    assert {page["id"]: sorted(unit[0] for unit in page["units"]) for page in after["pages"]} == {"p:1": [10, 11, 13, 99], "p:2": [12, 14]}
    # 11 doubles 10 and 14 doubles 12; 13 lies on a crop that is off the site, so it is shown.
    assert json.loads((before / "complete" / "hidden.json").read_text()) == [11, 14]
    with pytest.raises(SystemExit):
        rescan.complete(live, before, ["b"])


def test_static_answers_survive_retry_and_opt_in(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    a = unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")
    b = unit("ex:a3", "hl:p1", {"x": 0, "y": 40, "w": 10, "h": 10}, "え")
    row = ("ex:a1", 2, "ex:a3", None, "あえ", "book:a", 1, 1, 0, "あえ")
    cat = catalogue(tmp_path / "r.sqlite", [a, b], [row])
    out = root / "out"
    answers = out / "runs-answers"

    def read(name):
        return json.loads(gzip.decompress((answers / (name + ".json.gz")).read_bytes()))

    run(publish, monkeypatch, cat, "--dry-run")
    assert not list(out.glob("static-runs-*.sqlite"))
    assert not answers.exists()

    def fail(files, prefix="v3/pages/"):
        if prefix.startswith("v3/runs/"):
            raise RuntimeError("offline")
        remote.upload(files, prefix)

    monkeypatch.setattr(publish, "upload", fail)
    with pytest.raises(RuntimeError, match="offline"):
        run(publish, monkeypatch, cat)
    monkeypatch.setattr(publish, "upload", remote.upload)
    run(publish, monkeypatch, "--finish")
    assert read("grid-2") == [["あえ", 1, 1, 1]]
    assert read("forms/2-3042") == {"あえ": [1, [["あえ", 1]]]}
    assert read("books/1-2") == [["あえ", 1, 1]]
    assert remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM runs") == [{"graphemes": "あい"}]
    # A full answer refresh outside publish.py sees the same overlay.
    translation = tmp_path / "translation.sqlite"
    with sqlite3.connect(translation) as db:
        db.execute("CREATE TABLE texts(first,size,text)")
    for texts in (None, translation):
        writer = publish.Answers(texts)
        try:
            writer.shards()
            writer.grids()
        finally:
            writer.close()
        assert read("grid-2") == [["あえ", 1, 1, 1]]
    sent = list(remote.uploaded)
    run(publish, monkeypatch, cat)
    assert remote.uploaded == sent
    run(publish, monkeypatch, cat, "--with-runs")
    assert read("grid-2") == [["あえ", 1, 1, 1]]
    assert remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM runs") == [{"graphemes": "あえ"}]


def test_static_unlabelled_link_and_retired_member(layout, monkeypatch, tmp_path):
    root, publish, _remote = layout
    a = unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "あ")
    row = ("ex:a1", 2, "ex:a2", None, None, "book:a", 1, 1, 0, "")
    run(publish, monkeypatch, catalogue(tmp_path / "link.sqlite", [a], [row]))
    overlay = next((root / "out").glob("static-runs-*.sqlite"))
    grid = root / "out/runs-answers/grid-2.json.gz"
    assert json.loads(gzip.decompress(grid.read_bytes())) == []
    with sqlite3.connect(overlay) as db:
        assert db.execute("SELECT second,graphemes FROM replacements").fetchall() == [(ids(root)["ex:a2"], "")]
    gone = unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, revision=3)
    run(publish, monkeypatch, catalogue(tmp_path / "gone.sqlite", [(gone[0], "retired", *gone[2:])]))
    with sqlite3.connect(overlay) as db:
        assert db.execute("SELECT book FROM replacements").fetchall() == [(None,)]


@pytest.mark.parametrize(("opt_in", "old_third"), [(True, 5), (False, 3)])
def test_static_retirement_cannot_expose_a_superseded_window(tmp_path, opt_in, old_third):
    import static_runs

    mirror = sqlite3.connect(":memory:")
    mirror.execute("CREATE TABLE runs(first,size,graphemes,hand,shuffle,second,third,book)")
    mirror.execute("INSERT INTO runs VALUES(1,3,'甲乙丙',1,0,2,?,7)", (old_third,))
    path = tmp_path / "overlay.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript(static_runs.SCHEMA)
        db.execute("INSERT INTO replacements VALUES(1,3,'丁丙戊',1,0,3,4,7,'丁丙戊')")
    assert static_runs.plan(tmp_path, path, mirror, {}, set(), {3}, with_runs=opt_in)
    assert static_runs.apply(tmp_path, path) == ([7], [[3, ord("丁")]])
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT first,size,book FROM replacements").fetchall() == [(1, 3, None)]


def test_static_only_refresh_stamps_once_after_upload_even_on_retry(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    claim_and_move(remote, *(ids(root)[t] for t in ("ex:a1", "ex:a2")))
    path = claimed_catalogue(tmp_path)
    run(publish, monkeypatch, path)
    out = root / "out"
    assert json.loads(gzip.decompress((out / "runs-answers/grid-2.json.gz").read_bytes())) == [["あう", 1, 1, 1]]
    with sqlite3.connect(path) as db:
        db.execute("UPDATE unit_ngrams SET text='あう'")

    def stamps():
        return remote.query("glyph-atlas-v3", "SELECT stamp FROM imports WHERE stamp LIKE '%.static' ORDER BY rowid")

    before = stamps()

    def interrupted(files, prefix="v3/pages/"):
        if prefix.startswith("v3/runs/"):
            raise RuntimeError("before upload")
        remote.upload(files, prefix)

    monkeypatch.setattr(publish, "upload", interrupted)
    with pytest.raises(RuntimeError, match="before upload"):
        run(publish, monkeypatch, path)
    assert stamps() == before
    monkeypatch.setattr(publish, "upload", remote.upload)

    def lost_reply(database, file, stamp):
        sent = remote.send(database, file, stamp)
        if stamp.endswith(".static"):
            raise RuntimeError("after stamp")
        return sent

    monkeypatch.setattr(publish, "send", lost_reply)
    with pytest.raises(RuntimeError, match="after stamp"):
        run(publish, monkeypatch, "--finish")
    after = stamps()
    assert len(after) == len(before) + 1
    monkeypatch.setattr(publish, "send", remote.send)
    run(publish, monkeypatch, "--finish")
    assert stamps() == after
    assert held_runs(sqlite3.connect(out / "atlas-runs.sqlite"))[0] == [("あい",)]


def test_static_answers_follow_a_claim_then_its_withdrawal_without_moving_the_mirror(layout, monkeypatch, tmp_path):
    root, publish, remote = layout
    claim_and_move(remote, *(ids(root)[t] for t in ("ex:a1", "ex:a2")))
    path = claimed_catalogue(tmp_path)
    run(publish, monkeypatch, path, "--with-runs")
    out = root / "out"
    grid = out / "runs-answers/grid-2.json.gz"
    # The catalogue still says あい after the mirror was filed under あう.
    run(publish, monkeypatch, path)
    assert json.loads(gzip.decompress(grid.read_bytes())) == [["あう", 1, 1, 1]]
    with remote.dbs["glyph-atlas-v3"] as atlas:
        atlas.execute("UPDATE current_claims SET status='disputed'")
    run(publish, monkeypatch, path)
    assert json.loads(gzip.decompress(grid.read_bytes())) == [["あい", 1, 1, 1]]
    assert held_runs(sqlite3.connect(out / "atlas-runs.sqlite"))[0] == [("あう",)]
