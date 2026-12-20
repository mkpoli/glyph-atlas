import gzip
import importlib
import json
import sqlite3
import sys
from pathlib import Path

from glyph_atlas.field_locks import Field, decode_lock_value

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "apps/cloudflare/migrations-atlas"
PAGE = 1 << 24
sys.path.insert(0, str(ROOT / "scripts" / "atlas3"))
module = importlib.import_module("backfill_field_locks")


def migrated(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    # One script so a file database commits its schema once instead of once per migration file.
    script = "\n".join(file.read_text() for file in sorted(MIGRATIONS.glob("*.sql")))
    db.executescript("BEGIN;\n" + script + "\nCOMMIT;")
    db.execute("INSERT OR IGNORE INTO codes(field,code,key) VALUES "
               "('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),"
               "('style',2,'regular')")
    db.execute("INSERT INTO books(id,key) VALUES(1,'book:1')")
    db.execute("INSERT INTO actors(id,key,user,via,at) VALUES"
               "(1,'u1','u1','account',1),(2,'reviewer-00000001',NULL,'legacy',1)")
    db.execute("INSERT INTO submissions(id,key,actor,request,response,at) VALUES"
               "(1,'u1:sub1',1,'{}','{}',1000),(2,'u1:sub2',1,'{}','{}',2000)")
    db.commit()
    return db


def crop(db: sqlite3.Connection, crop_id: int, *, char: int = 1, style: int = 2,
         cut: int = 0, revision: int = 0, state: int = 0, cluster: int | None = None) -> None:
    db.execute(
        "INSERT INTO crops(id,kind,book,char,style,state,quiz,shuffle,cut,revision,cluster) "
        "VALUES(?,0,1,?,?,?,1,1,?,?,?)",
        (crop_id, char, style, state, cut, revision, cluster))


def setup_basic(path: Path) -> sqlite3.Connection:
    db = migrated(path)
    db.executemany("INSERT INTO graphemes(id,text) VALUES(?,?)", [(1, "一"), (2, "二")])
    crop(db, 1, cut=0, revision=2)
    crop(db, 2, cut=0, revision=0, char=2)
    # A human match that also redrew the box, and a separate style choice.
    db.execute(
        "INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,x,y,w,h) "
        "VALUES(1,1,0,0,1,1,1000,0,1,1,1,10,20,30,40)")
    db.execute(
        "INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,style) "
        "VALUES(1,2,0,0,1,2,2000,9,1,1,1,2)")
    db.execute(
        "INSERT INTO form_decisions(id,at,actor,kind,family,revision,units,crops,note,form) "
        "VALUES('d1','2026-10-01T00:00:00+00:00','u1','glyph','U+4E00','r1','[]','[]','','一')")
    db.execute("INSERT INTO form_glyphs(crop,family,form,decision) VALUES(1,'U+4E00','一','d1')")
    db.execute("UPDATE crops SET revision=2 WHERE id=1")
    db.commit()
    return db


def lock_map(db: sqlite3.Connection) -> dict[tuple[int, Field], str | None]:
    return {(row[0], Field(row[1])): row[2] for row in db.execute(
        "SELECT crop,field,verified_value FROM crop_field_locks")}


def test_dry_run_finds_each_field_independently_and_writes_nothing(tmp_path):
    path = tmp_path / "atlas.sqlite"
    db = setup_basic(path)
    before = db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0]
    report = module.backfill(db, database=path, pages=None)
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == before == 0
    assert report.crops == 2
    assert report.proposed_for(Field.BBOX) == 1
    assert report.proposed_for(Field.GRAPHEME) == 1
    assert report.proposed_for(Field.FORM) == 1
    assert report.proposed_for(Field.STYLE) == 1
    locks = {(lock.crop, lock.field): lock for lock in report.proposed}
    assert set(locks) == {(1, field) for field in Field}
    assert decode_lock_value(locks[(1, Field.BBOX)].value) == {"x": 10, "y": 20, "w": 30, "h": 40}
    assert decode_lock_value(locks[(1, Field.GRAPHEME)].value) == "一"
    assert decode_lock_value(locks[(1, Field.FORM)].value) == "一"
    assert decode_lock_value(locks[(1, Field.STYLE)].value) == "regular"
    assert all(lock.cut == 0 and lock.revision == 2 for lock in report.proposed)
    assert report.legacy == {field: 2 for field in Field}
    assert report.existing == {field: 0 for field in Field}
    assert report.proposed_by_field[Field.FORM] == 1
    assert all((lock.crop == 1) for lock in report.proposed)

    applied = module.apply_locks(db, report.proposed)
    assert applied == 4
    assert lock_map(db) == {
        (1, Field.BBOX): locks[(1, Field.BBOX)].value,
        (1, Field.GRAPHEME): locks[(1, Field.GRAPHEME)].value,
        (1, Field.FORM): locks[(1, Field.FORM)].value,
        (1, Field.STYLE): locks[(1, Field.STYLE)].value,
    }
    again = module.backfill(db, database=path, pages=None)
    assert again.proposed == [] and again.already_locked == 4
    assert {field: again.existing[field] for field in Field} == {field: 1 for field in Field}


def test_negative_clear_undo_and_ambiguous_actor_do_not_lock(tmp_path):
    path = tmp_path / "atlas.sqlite"
    db = setup_basic(path)
    # A later negative verdict clears the earlier match and redraw for this crop. The flagged
    # state is what the guard reads; the backfill must not call it human_verified.
    crop(db, 3, revision=2, state=2)
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz) "
               "VALUES(3,1,0,0,1,1,1000,0,1,1,1)")
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,issue) "
               "VALUES(3,2,0,0,1,1,2000,1,1,2,1,0)")
    # An undone match is not standing.
    crop(db, 4, revision=2)
    db.execute("INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz) "
               "VALUES(50,4,1,0,0,1,1,1000,0,1,1,1)")
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,reverses) "
               "VALUES(4,2,0,0,1,1,2000,5,1,1,1,50)")
    # An ambiguous local actor's form decision is reported, not locked.
    db.execute("INSERT INTO form_decisions(id,at,actor,kind,family,revision,units,crops,note,form) "
               "VALUES('d-local','2026-10-01T00:00:00+00:00','local','cluster','U+4E00','r1','[]','[]','','二')")
    db.execute("INSERT INTO form_glyphs(crop,family,form,decision) VALUES(2,'U+4E00','二','d-local')")
    db.commit()
    report = module.backfill(db, database=path, pages=None)
    assert all(lock.crop != 3 for lock in report.proposed)
    assert all(lock.crop != 4 for lock in report.proposed)
    assert all(lock.crop != 2 for lock in report.proposed)
    assert report.ambiguous["local"] >= 1
    applied = module.apply_locks(db, report.proposed)
    assert applied == len(report.proposed)
    # The operator can name an ambiguous actor as human after checking it.
    explicit = module.backfill(db, database=path, pages=None, explicit_human={"local"})
    assert any(lock.crop == 2 and lock.field == Field.FORM for lock in explicit.proposed)


def bundle(path: Path, page: int, rev: int, entries: list[dict]) -> None:
    directory = path / "pages"
    directory.mkdir(exist_ok=True)
    (directory / f"{page}-{rev}.json.gz").write_bytes(gzip.compress(json.dumps({"crops": entries}).encode()))


def test_pending_and_settled_redraws_anchor_to_the_right_cut(tmp_path):
    path = tmp_path / "atlas.sqlite"
    db = migrated(path)
    db.execute("INSERT INTO pages(id,key,book,rev) VALUES(?,'page:1',1,0),(?,'page:2',1,0)",
               (5, 6))
    db.executemany("INSERT INTO graphemes(id,text) VALUES(?,?)", [(1, "一")])
    # A pending redraw names the cut it will settle into.
    pending_crop = 5 * PAGE + 1
    crop(db, pending_crop, cut=2, revision=1)
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,x,y,w,h) "
               "VALUES(?,1,2,0,1,1,1000,0,1,1,1,11,22,33,44)", (pending_crop,))
    db.execute("INSERT INTO reviews(crop,gen,at,char,state,quiz,x,y,w,h) "
               "VALUES(?,0,1000,1,1,1,11,22,33,44)", (pending_crop,))
    # A redraw settled into cut 1: the event is from cut 0 and the current bundle still has its box.
    settled_crop = 6 * PAGE + 1
    crop(db, settled_crop, cut=1, revision=2)
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,x,y,w,h) "
               "VALUES(?,1,0,0,1,1,1200,0,1,1,1,5,6,7,8)", (settled_crop,))
    bundle(tmp_path, 6, 0, [{"slot": 1, "box": {"x": 5, "y": 6, "w": 7, "h": 8}}])
    # A redraw whose box the current cut no longer has is a conflict, not a lock.
    changed_crop = 6 * PAGE + 2
    crop(db, changed_crop, cut=1, revision=2)
    db.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,x,y,w,h) "
               "VALUES(?,1,0,0,1,1,1300,0,1,1,1,1,2,3,4)", (changed_crop,))
    bundle(tmp_path, 6, 0, [
        {"slot": 1, "box": {"x": 5, "y": 6, "w": 7, "h": 8}},
        {"slot": 2, "box": {"x": 9, "y": 9, "w": 9, "h": 9}},
    ])
    db.commit()
    pages = tmp_path / "pages"
    report = module.backfill(db, database=path, pages=pages)
    locks = {(lock.crop, lock.field): lock for lock in report.proposed}
    assert locks[(pending_crop, Field.BBOX)].cut == 3
    assert locks[(settled_crop, Field.BBOX)].cut == 1
    assert decode_lock_value(locks[(settled_crop, Field.BBOX)].value) == {
        "x": 5, "y": 6, "w": 7, "h": 8}
    assert (changed_crop, Field.BBOX) not in locks
    assert report.skipped["bbox:value_changed"] == 1


def test_human_claims_and_cluster_decisions_are_read(tmp_path):
    path = tmp_path / "atlas.sqlite"
    db = migrated(path)
    db.executemany("INSERT INTO graphemes(id,text) VALUES(?,?)", [(1, "一"), (2, "二")])
    # A human `has_form` claim on a form id with its representation.
    db.execute("INSERT INTO representations(id,scheme,value) VALUES('rp1','unicode','二')")
    db.execute("INSERT INTO forms(id,anchor,created_by,created_at) VALUES('fm1','rp1','u1','2026-10-01T00:00:00Z')")
    crop(db, 1, cut=0, revision=0, char=1)
    db.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,value,members,"
               "supporting,claims,resolver,at) VALUES('crop:1','has_form','','',1,0,'asserted','fm1',NULL,"
               "'[]','[]','[{\"claim\":\"a1\",\"asserted_by\":\"u1\",\"at\":\"2026-10-01T00:00:00Z\","
               "\"standing\":true}]','r','2026-10-01T00:00:00Z')")
    crop(db, 3, char=1)
    db.execute("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,value,members,"
               "supporting,claims,resolver,at) VALUES('crop:3','has_grapheme','','',3,0,'asserted','U+4E00',NULL,"
               "'[]','[]','[{\"claim\":\"a3\",\"asserted_by\":\"u1\",\"at\":\"2026-10-01T00:00:00Z\","
               "\"standing\":true}]','r','2026-10-01T00:00:00Z')")
    # A human cluster decision applies to its glyphs with no form row of their own.
    db.execute("INSERT INTO form_clusters(id,key,family,label,count,coherence,shape_position,"
               "size_position,list,form,issue,decision) VALUES(7,'k7','U+4E8C','二',1,1,0,0,'l7','二',NULL,'d7')")
    db.execute("INSERT INTO form_decisions(id,at,actor,kind,family,cluster,revision,units,crops,note,form) "
               "VALUES('d7','2026-10-02T00:00:00+00:00','reviewer-00000001','cluster','U+4E8C','k7',"
               "'r','[]','[]','','二')")
    crop(db, 2, char=2, cluster=7)
    db.commit()
    report = module.backfill(db, database=path, pages=None)
    found = {(lock.crop, lock.field): decode_lock_value(lock.value) for lock in report.proposed}
    assert found[(1, Field.FORM)] == "二"
    assert found[(2, Field.FORM)] == "二"
    assert found[(3, Field.GRAPHEME)] == "一"


def test_cli_is_a_dry_run_unless_apply_or_sql_is_given(tmp_path, capsys):
    path = tmp_path / "atlas.sqlite"
    db = setup_basic(path)
    db.close()
    assert module.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "dry run; no rows written" in out
    assert "database:" in out and "human_verified" in out
    db = sqlite3.connect(path)
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == 0
    db.close()
    sql_path = tmp_path / "locks.sql"
    assert module.main([str(path), "--sql", str(sql_path)]) == 0
    assert "INSERT OR IGNORE INTO crop_field_locks" in sql_path.read_text()
    assert "dry run" not in capsys.readouterr().out
    assert module.main([str(path), "--apply"]) == 0
    assert "applied: 4 lock rows" in capsys.readouterr().out
    db = sqlite3.connect(path)
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == 4
    db.close()


def test_generated_sql_executes_cleanly_in_sqlite_and_is_idempotent(tmp_path):
    path = tmp_path / "atlas.sqlite"
    db = setup_basic(path)
    db.close()
    sql_path = tmp_path / "locks.sql"
    assert module.main([str(path), "--sql", str(sql_path)]) == 0
    sql = sql_path.read_text(encoding="utf-8")
    db = sqlite3.connect(path)
    db.executescript(sql)
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM field_lock_audit WHERE action='backfill'").fetchone()[0] == 4
    # Re-executing the same SQL is a no-op.
    db.executescript(sql)
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM field_lock_audit WHERE action='backfill'").fetchone()[0] == 4
    db.close()
