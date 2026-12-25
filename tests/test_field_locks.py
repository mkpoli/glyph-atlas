import sqlite3
from pathlib import Path

import pytest

from glyph_atlas.field_locks import (
    AUDIT_TABLE,
    FIELD_NAMES,
    LEGACY,
    LOCK_TABLE,
    Field,
    FieldLock,
    cut_writable_sql,
    decode_lock_value,
    encode_lock_value,
    field_states,
    field_writable_sql,
    insert_lock,
    register_pipeline_run,
    release_lock,
    settle_redraw_locks,
    upsert_lock,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "apps/cloudflare/migrations-atlas"


def database() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    for path in sorted(MIGRATIONS.glob("*.sql")):
        db.executescript(path.read_text())
    db.execute("INSERT OR IGNORE INTO codes(field,code,key) VALUES"
               " ('state',0,'pending'),('state',1,'checked'),('state',2,'flagged')")
    db.execute("INSERT INTO crops(id,kind,book,char,form,style,state,quiz,shuffle,cut,revision) VALUES(1,0,1,1,1,1,0,1,1,0,0)")
    return db


def lock(crop=1, field=Field.STYLE, cut=0, revision=0, value='"regular"', actor="reviewer-1",
         submission="u1:s1", at=10):
    return FieldLock(crop=crop, field=field, cut=cut, revision=revision, value=value,
                     actor=actor, submission=submission, at=at)


def writable(db: sqlite3.Connection, field: Field, crop: str = "c") -> bool:
    return bool(db.execute(
        f"SELECT {field_writable_sql(crop, field)} FROM crops {crop} WHERE {crop}.id=1"
    ).fetchone()[0])


def cut_writable(db: sqlite3.Connection) -> bool:
    return bool(db.execute(
        f"SELECT {cut_writable_sql('c')} FROM crops c WHERE c.id=1"
    ).fetchone()[0])


def test_migration_adds_independent_provenance_and_lock_tables():
    db = database()
    columns = {row[1] for row in db.execute("PRAGMA table_info(crops)")}
    assert {"bbox_run", "grapheme_run", "form_run", "style_run"} <= columns
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO crop_field_locks(crop,field,cut,revision,actor,at) VALUES(1,4,0,0,'a',0)")
    assert len(FIELD_NAMES) == 4
    assert db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN (?,?)",
                      (LOCK_TABLE, AUDIT_TABLE)).fetchone()[0] == 2


def test_guard_is_per_field_and_also_reads_standing_negative_verdicts():
    db = database()
    assert all(writable(db, field) for field in Field)
    assert cut_writable(db)

    upsert_lock(db, lock(field=Field.STYLE, value='"regular"'))
    assert not writable(db, Field.STYLE)
    assert all(writable(db, field) for field in (Field.BBOX, Field.GRAPHEME, Field.FORM))
    assert not cut_writable(db)

    db.execute("UPDATE crops SET state=2 WHERE id=1")
    assert not any(writable(db, field) for field in Field)
    assert not cut_writable(db)

    db.execute("UPDATE crops SET state=0 WHERE id=1")
    db.execute("DELETE FROM crop_field_locks")
    assert all(writable(db, field) for field in Field)
    db.execute("INSERT INTO form_glyphs(crop,family,decision,issue) VALUES(1,'U+4E00','d1','character')")
    assert not any(writable(db, field) for field in Field)

    db.execute("DELETE FROM form_glyphs")
    db.execute("INSERT INTO form_clusters(id,key,family,label,count,coherence,shape_position,size_position,"
               "list,issue) VALUES(1,'c1','U+4E00','一',1,1,0,0,'l1','crop')")
    db.execute("UPDATE crops SET cluster=1 WHERE id=1")
    assert not any(writable(db, field) for field in Field)
    db.execute("UPDATE form_clusters SET issue='mixed' WHERE id=1")
    assert all(writable(db, field) for field in Field)


def test_an_empty_field_is_open_whatever_is_said_about_the_crop():
    db = database()
    db.execute("INSERT OR IGNORE INTO codes(field,code,key) VALUES('style',90,'unassessed')")
    db.execute("UPDATE crops SET state=2, char=NULL, form=NULL, style=90 WHERE id=1")
    assert [writable(db, field) for field in Field] == [False, True, True, True]
    # A claim withdrawn leaves a lock with no value, or none; one that names a character still holds the field.
    upsert_lock(db, lock(field=Field.GRAPHEME, value=None))
    assert writable(db, Field.GRAPHEME)
    upsert_lock(db, lock(field=Field.GRAPHEME, value='"羫"'))
    assert not writable(db, Field.GRAPHEME)
    assert not cut_writable(db)


def test_provenance_versions_are_resolved_and_locks_are_independent():
    db = database()
    assert {state.status for state in field_states(db, 1).values()} == {"machine_predicted"}
    assert {state.version for state in field_states(db, 1).values()} == {LEGACY}

    style_run = register_pipeline_run(
        db, stage="style", version="glyph-style/v0.7.0", recipe_hash="sha256:abc",
        code_commit="abc123", artifact_sha256="def456", started_at=100,
    )
    assert style_run == register_pipeline_run(
        db, stage="style", version="glyph-style/v0.7.0", recipe_hash="sha256:abc",
        code_commit="abc123", artifact_sha256="def456", started_at=200,
    )
    db.execute("UPDATE crops SET style_run=? WHERE id=1", (style_run,))
    upsert_lock(db, lock(field=Field.GRAPHEME, value=encode_lock_value("一")))
    states = field_states(db, 1)
    assert states[Field.STYLE].status == "machine_predicted"
    assert states[Field.STYLE].version == "glyph-style/v0.7.0"
    assert states[Field.STYLE].run_id == style_run
    assert states[Field.GRAPHEME].status == "human_verified"
    assert states[Field.GRAPHEME].version == LEGACY
    assert decode_lock_value(states[Field.GRAPHEME].lock.value) == "一"
    assert states[Field.BBOX].status == "machine_predicted"


def test_insert_lock_is_idempotent_and_release_is_audited():
    db = database()
    first = lock(field=Field.FORM, value='"時"')
    assert insert_lock(db, first) is True
    assert insert_lock(db, lock(field=Field.FORM, value='"别的"')) is False
    assert db.execute("SELECT verified_value FROM crop_field_locks WHERE crop=1 AND field=?",
                      (Field.FORM,)).fetchone()[0] == '"時"'

    released = release_lock(db, 1, Field.FORM, actor="reviewer-2", submission="u2:s2",
                            reason="returned to automation", at=500)
    assert released is not None and released.value == '"時"'
    assert db.execute("SELECT count(*) FROM crop_field_locks").fetchone()[0] == 0
    audit = db.execute("SELECT action,old_cut,new_cut,old_value,new_value,actor,reason,at "
                       "FROM field_lock_audit ORDER BY id").fetchall()
    assert audit == [("release", 0, 0, '"時"', None, "reviewer-2", "returned to automation", 500)]


def test_redraw_carries_bbox_and_deletes_other_cut_locks_with_audit():
    db = database()
    db.execute("UPDATE crops SET cut=2,revision=5 WHERE id=1")
    upsert_lock(db, lock(field=Field.BBOX, cut=2, revision=5, value=encode_lock_value(
        {"x": 1, "y": 2, "w": 3, "h": 4}), actor="reviewer-box", submission="u1:box", at=10))
    for field, value in ((Field.GRAPHEME, "一"), (Field.FORM, "時"), (Field.STYLE, "regular")):
        upsert_lock(db, lock(field=field, cut=2, revision=5, value=encode_lock_value(value)))

    result = settle_redraw_locks(
        db, 1, old_cut=2, new_cut=3, revision=6, box={"x": 10, "y": 20, "w": 30, "h": 40},
        actor="publisher", submission="publish:1", at=1000,
    )
    assert result.created is False
    assert {lock.field for lock in result.invalidated} == {Field.GRAPHEME, Field.FORM, Field.STYLE}
    locks = {row[0]: row for row in db.execute(
        "SELECT field,cut,revision,verified_value,actor,submission,at FROM crop_field_locks WHERE crop=1")}
    assert set(locks) == {Field.BBOX}
    assert locks[Field.BBOX] == (Field.BBOX, 3, 6, encode_lock_value(
        {"x": 10, "y": 20, "w": 30, "h": 40}), "reviewer-box", "u1:box", 10)

    audit = db.execute(
        "SELECT field,action,old_cut,new_cut,old_value,new_value FROM field_lock_audit ORDER BY id"
    ).fetchall()
    assert audit == [
        (Field.BBOX, "carry", 2, 3, encode_lock_value({"x": 1, "y": 2, "w": 3, "h": 4}),
         encode_lock_value({"x": 10, "y": 20, "w": 30, "h": 40})),
        (Field.GRAPHEME, "invalidate", 2, 3, encode_lock_value("一"), None),
        (Field.FORM, "invalidate", 2, 3, encode_lock_value("時"), None),
        (Field.STYLE, "invalidate", 2, 3, encode_lock_value("regular"), None),
    ]


def test_redraw_creates_a_bbox_lock_when_the_crop_had_none():
    db = database()
    db.execute("UPDATE crops SET cut=2,revision=5 WHERE id=1")
    result = settle_redraw_locks(
        db, 1, old_cut=2, new_cut=3, revision=6, box={"x": 10, "y": 20, "w": 30, "h": 40},
        actor="publisher", submission="publish:1", at=1000,
    )
    assert result.created is True
    assert db.execute("SELECT cut,revision,verified_value FROM crop_field_locks WHERE crop=1 AND field=0"
                      ).fetchone() == (3, 6, encode_lock_value({"x": 10, "y": 20, "w": 30, "h": 40}))
    assert db.execute("SELECT action,old_cut,new_cut FROM field_lock_audit").fetchall() == [("lock", None, 3)]
