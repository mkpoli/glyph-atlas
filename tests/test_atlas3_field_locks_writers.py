"""Tests for Step 3 automated batch-writer field-lock guards and --force-override-human."""
from __future__ import annotations

import gzip
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ATLAS3 = ROOT / "scripts" / "atlas3"
if str(ATLAS3) not in sys.path:
    sys.path.insert(0, str(ATLAS3))

import crop_facts
import publish
import relabel
import styles

from glyph_atlas.field_locks import Field, encode_lock_value

MIGRATIONS = ROOT / "apps" / "cloudflare" / "migrations-atlas"


_MIGRATED_SQL: str | None = None


def _migrated(path: Path) -> sqlite3.Connection:
    global _MIGRATED_SQL
    if _MIGRATED_SQL is None:
        parts = []
        for sql_file in sorted(MIGRATIONS.glob("*.sql")):
            if sql_file.name == "indexes-cutover.sql":
                continue
            parts.append(sql_file.read_text(encoding="utf-8"))
        _MIGRATED_SQL = "\n".join(parts)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(_MIGRATED_SQL)
    return db


def _setup_layout(tmp_path: Path, monkeypatch):
    out = tmp_path / "out"
    (out / "pages").mkdir(parents=True)
    (out / "votes").mkdir(parents=True)
    monkeypatch.setattr(publish, "OUT", out)
    monkeypatch.setattr(relabel, "OUT", out)
    relabel._PAGE_BUNDLE_CACHE.clear()

    atlas = _migrated(out / "atlas.sqlite")
    atlas.executescript("""
        INSERT INTO generation VALUES(0, 1);
        INSERT INTO codes(field,code,key) VALUES
            ('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),
            ('category',1,'kana'),('category',2,'kanji'),
            ('style',0,'cursive'),('style',1,'regular');
        INSERT INTO books(id,key) VALUES(1,'doc:1');
        INSERT INTO pages(id,key,book,rev,next_slot) VALUES(1,'doc:1:p1',1,1,4);
        INSERT INTO graphemes(id,text,head) VALUES(1,'は',1),(2,'あ',2);
    """)
    cid0 = publish.PAGE + 0
    cid1 = publish.PAGE + 1
    cid2 = publish.PAGE + 2
    atlas.execute(
        "INSERT INTO crops(id,kind,book,char,family,category,style,state,quiz,shuffle,cut,revision) "
        "VALUES(?,0,1,1,1,1,0,0,1,0,0,0)", (cid0,),
    )
    atlas.execute(
        "INSERT INTO crops(id,kind,book,char,family,category,style,state,quiz,shuffle,cut,revision) "
        "VALUES(?,0,1,1,1,1,0,0,1,1,0,0)", (cid1,),
    )
    atlas.execute(
        "INSERT INTO crops(id,kind,book,char,family,category,style,state,quiz,shuffle,cut,revision) "
        "VALUES(?,1,1,1,1,1,0,0,1,2,0,0)", (cid2,),
    )
    atlas.commit()

    mirror = sqlite3.connect(out / "mirror.sqlite")
    mirror.executescript("""
        CREATE TABLE ids(text TEXT PRIMARY KEY, id INTEGER NOT NULL);
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT UNIQUE);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT UNIQUE, book INTEGER, next_slot INTEGER);
        CREATE TABLE codes(field TEXT, code INTEGER, key TEXT, PRIMARY KEY(field, key));
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO books VALUES(1,'doc:1');
        INSERT INTO pages VALUES(1,'doc:1:p1',1,4);
        INSERT INTO codes VALUES('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),
            ('category',1,'kana'),('category',2,'kanji'),('style',0,'cursive'),('style',1,'regular');
    """)
    mirror.executemany("INSERT INTO ids VALUES(?,?)", [("c0", cid0), ("c1", cid1), ("c2", cid2)])
    mirror.commit()

    runs = sqlite3.connect(out / "atlas-runs.sqlite")
    runs.execute("CREATE TABLE runs(first INTEGER, second INTEGER, third INTEGER, book INTEGER, size INTEGER, graphemes TEXT)")
    runs.commit()
    runs.close()

    bundle = {
        "page": {"id": "doc:1:p1", "width": 100, "height": 100},
        "crops": [
            {"slot": 0, "id": "c0", "label": "は", "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
            {"slot": 1, "id": "c1", "label": "は", "box": {"x": 10, "y": 0, "w": 10, "h": 10}},
            {"slot": 2, "id": "c2", "label": "は", "record_place": ["obj", 0, 10]},
        ],
    }
    (out / "pages" / "1-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle).encode("utf-8")))
    return out, atlas, mirror, (cid0, cid1, cid2)


def test_relabel_skips_grapheme_locked_and_overrides_with_flag(tmp_path, monkeypatch):
    _out, atlas, mirror, (cid0, cid1, cid2) = _setup_layout(tmp_path, monkeypatch)
    # Lock cid0's grapheme and cid2's (corpus) grapheme; leave cid1 unlocked.
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.GRAPHEME), 0, 0, encode_lock_value("は"), "u1", "s1", 100),
    )
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid2, int(Field.GRAPHEME), 0, 0, encode_lock_value("は"), "u1", "s2", 100),
    )
    atlas.commit()

    items = [
        {"id": "c0", "label": "は", "other": "あ"},
        {"id": "c1", "label": "は", "other": "あ"},
        {"id": "c2", "label": "は", "other": "あ"},
    ]
    rows, corpus, moved, left = relabel.units(items, mirror, atlas)
    assert set(moved) == {cid1}
    assert len(rows) == 1 and len(corpus) == 0
    assert left["c0"] == "grapheme is human-verified or flagged"
    assert left["c2"] == "grapheme is human-verified or flagged"

    rows_f, corpus_f, moved_f, left_f = relabel.units(items, mirror, atlas, force_override_human=True)
    assert set(moved_f) == {cid0, cid1, cid2}
    assert len(rows_f) == 2 and len(corpus_f) == 1
    assert not left_f


def test_styles_locked_styles_detects_style_lock_and_flagged(tmp_path, monkeypatch):
    _out, atlas, mirror, (cid0, cid1, _cid2) = _setup_layout(tmp_path, monkeypatch)
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.STYLE), 0, 0, encode_lock_value("cursive"), "u1", "s1", 100),
    )
    atlas.execute("UPDATE crops SET state=2, style=1 WHERE id=?", (cid1,))
    atlas.commit()
    assert styles.locked_styles({"doc:1"}, mirror, atlas) == [cid0, cid1]


def test_publish_live_d1_guards_and_force_override(tmp_path, monkeypatch):
    _out, atlas, mirror, (cid0, cid1, _cid2) = _setup_layout(tmp_path, monkeypatch)
    # Simulate a live D1 copy where cid0 has a grapheme lock (but NO style lock)
    # and cid1 has a style lock (but NO grapheme lock).
    live = sqlite3.connect(":memory:")
    live.row_factory = sqlite3.Row
    atlas.backup(live)
    live.execute(publish.REVIEWER_STYLES)
    atlas.close()
    mirror.close()
    live.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.GRAPHEME), 0, 0, encode_lock_value("は"), "u1", "s1", 100),
    )
    live.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid1, int(Field.STYLE), 0, 0, encode_lock_value("cursive"), "u1", "s2", 100),
    )
    live.commit()

    # Normal publish: tries to change both char (1 -> 2) and style (0 -> 1) on cid0 and cid1.
    m = publish.Mirror(force_override_human=False)
    for cid in (cid0, cid1):
        m.crop(
            {"id": cid, "kind": 0, "book": 1, "char": 2, "family": 2, "category": 1, "style": 1, "state": 0, "quiz": 1, "cut": 0},
            {"id": f"c{cid % publish.PAGE}", "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
            catalogue_revision=0,
            review_columns=True,
        )
    for stmt in m.page_sql[1] + m.style_rows:
        live.execute(stmt)
    live.commit()
    m.atlas.close()
    m.ids.close()
    m.runs.close()

    # cid0: grapheme stayed 1 (locked), style upgraded to 1 (independent!)
    r0 = live.execute("SELECT char, style FROM crops WHERE id=?", (cid0,)).fetchone()
    assert (r0["char"], r0["style"]) == (1, 1)
    # cid1: grapheme upgraded to 2 (unlocked), style stayed 0 (locked!)
    r1 = live.execute("SELECT char, style FROM crops WHERE id=?", (cid1,)).fetchone()
    assert (r1["char"], r1["style"]) == (2, 0)

    # Automated recut on locked cid0 is blocked by cut_writable_sql
    m_recut = publish.Mirror(force_override_human=False)
    live.backup(m_recut.atlas)
    m_recut.crop(
        {"id": cid0, "kind": 0, "book": 1, "char": 1, "family": 1, "category": 1, "style": 1, "state": 0, "quiz": 1, "cut": 1},
        {"id": "c0", "box": {"x": 1, "y": 1, "w": 12, "h": 12}},
        catalogue_revision=0,
        review_columns=True,
        settling_redraw=None,
    )
    for stmt in m_recut.page_sql[1]:
        live.execute(stmt)
    live.commit()
    m_recut.atlas.close()
    m_recut.ids.close()
    m_recut.runs.close()
    assert live.execute("SELECT cut FROM crops WHERE id=?", (cid0,)).fetchone()["cut"] == 0

    # --force-override-human overrides cid0's grapheme lock and logs an override audit row
    m_force = publish.Mirror(force_override_human=True)
    live.backup(m_force.atlas)
    m_force.crop(
        {"id": cid0, "kind": 0, "book": 1, "char": 2, "family": 2, "category": 1, "style": 1, "state": 0, "quiz": 1, "cut": 0},
        {"id": "c0", "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
        catalogue_revision=0,
        review_columns=True,
    )
    for stmt in m_force.page_sql[1]:
        live.execute(stmt)
    live.commit()
    m_force.atlas.close()
    m_force.ids.close()
    m_force.runs.close()
    assert live.execute("SELECT char FROM crops WHERE id=?", (cid0,)).fetchone()["char"] == 2
    assert live.execute("SELECT count(*) FROM crop_field_locks WHERE crop=? AND field=?", (cid0, int(Field.GRAPHEME))).fetchone()[0] == 0
    audit = live.execute("SELECT action, field, old_value, new_value, submission, reason FROM field_lock_audit WHERE crop=?", (cid0,)).fetchone()
    assert tuple(audit) == ("override", int(Field.GRAPHEME), '"は"', '"あ"', "s1", '{"reason":"relabel","by":"u1","at":100}')
    live.close()


def test_publish_settle_redraw_carries_bbox_and_invalidates_old_cut_locks(tmp_path, monkeypatch):
    _out, atlas, _mirror, (cid0, _cid1, _cid2) = _setup_layout(tmp_path, monkeypatch)
    atlas.execute(
        "INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h,base_char,base_state,base_style,base_quiz) "
        "VALUES(?,1,100,1,1,0,1,2,3,14,15,1,0,0,1)",
        (cid0,),
    )
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.BBOX), 0, 0, encode_lock_value({"x": 0, "y": 0, "w": 10, "h": 10}), "u1", "s1", 100),
    )
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.GRAPHEME), 0, 0, encode_lock_value("は"), "u1", "s1", 100),
    )
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.STYLE), 0, 0, encode_lock_value("cursive"), "u2", "s2", 100),
    )
    atlas.commit()

    m = publish.Mirror(force_override_human=False)
    m.settle_redraw(cid0, {"x": 2, "y": 3, "w": 14, "h": 15}, new_cut=1)

    locks = m.atlas.execute("SELECT field, cut, verified_value FROM crop_field_locks WHERE crop=? ORDER BY field", (cid0,)).fetchall()
    assert [(r["field"], r["cut"], r["verified_value"]) for r in locks] == [
        (int(Field.BBOX), 1, '{"h":15,"w":14,"x":2,"y":3}'),
    ]
    audits = m.atlas.execute("SELECT field, action, old_cut, new_cut FROM field_lock_audit WHERE crop=? ORDER BY id", (cid0,)).fetchall()
    assert [(r["field"], r["action"], r["old_cut"], r["new_cut"]) for r in audits] == [
        (int(Field.BBOX), "carry", 0, 1),
        (int(Field.GRAPHEME), "invalidate", 0, 1),
        (int(Field.STYLE), "invalidate", 0, 1),
    ]


def test_publish_retire_skips_locked_unless_forced(tmp_path, monkeypatch):
    _out, atlas, _mirror, (cid0, _cid1, _cid2) = _setup_layout(tmp_path, monkeypatch)
    atlas.execute(
        "INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) VALUES(?,?,?,?,?,?,?,?)",
        (cid0, int(Field.FORM), 0, 0, encode_lock_value("は"), "u1", "s1", 100),
    )
    atlas.commit()

    m = publish.Mirror(force_override_human=False)
    m.retire(cid0, "c0", 0)
    assert m.skipped_locked == [(cid0, "c0", "retire")]
    assert m.atlas.execute("SELECT count(*) FROM crops WHERE id=?", (cid0,)).fetchone()[0] == 1

    m_force = publish.Mirror(force_override_human=True)
    m_force.retire(cid0, "c0", 0)
    assert m_force.atlas.execute("SELECT count(*) FROM crops WHERE id=?", (cid0,)).fetchone()[0] == 0
    assert any("field_lock_audit" in sql for sql in m_force.page_sql[1])


def test_crop_facts_corpus_follow_guards_grapheme_locks(tmp_path, monkeypatch):
    _out, atlas, mirror, (_cid0, _cid1, cid2) = _setup_layout(tmp_path, monkeypatch)
    facts = crop_facts.Facts(mirror, atlas, "b1")
    facts.rows = {t: [] for t in crop_facts.TABLES}
    facts.follows = lambda: [cid2]
    groups_guarded, _ = facts.groups(defer_crops=True, force_override_human=False)
    sql_guarded = "\n".join(stmt for group in groups_guarded for stmt in group)
    assert "crop_field_locks" in sql_guarded and "corpus_follow" in sql_guarded

    groups_forced, _ = facts.groups(defer_crops=True, force_override_human=True)
    sql_forced = "\n".join(stmt for group in groups_forced for stmt in group)
    assert "corpus_follow" in sql_forced and "crop_field_locks" not in sql_forced


def test_default_stage_version_and_publish_stamping(tmp_path, monkeypatch):
    from glyph_atlas.field_locks import (
        default_stage_version,
        field_states,
        read_catalogue_provenance,
        write_catalogue_provenance,
    )

    weights = tmp_path / "weights.pt"
    weights.write_bytes(b"fake-model-weights")
    cutter = default_stage_version(
        "cutter", tool="yolo-dict", model_path=weights, code_commit="abc1234", date="2026-12-20"
    )
    ocr = default_stage_version(
        "ocr", tool="relabel", code_commit="abc1234", date="2026-12-20", recipe={"k": 1}
    )
    style = default_stage_version("style", tool="document-styles", version="custom-v1", code_commit="abc1234")
    assert cutter.version.startswith("yolo-dict@2026-12-20-") and len(cutter.artifact_sha256) == 64
    assert ocr.version == "relabel@2026-12-20-abc1234" and ocr.recipe_hash
    assert style.version == "custom-v1" and style.code_commit == "abc1234"

    cat = sqlite3.connect(":memory:")
    write_catalogue_provenance(cat, [cutter, ocr, style])
    loaded = read_catalogue_provenance(cat)
    assert loaded == {"cutter": cutter, "ocr": ocr, "style": style}

    _out, atlas, _mirror, (cid0, _cid1, _cid2) = _setup_layout(tmp_path, monkeypatch)
    live = sqlite3.connect(":memory:")
    live.row_factory = sqlite3.Row
    atlas.backup(live)
    atlas.close()
    m = publish.Mirror(force_override_human=False)
    m.load_provenance(cat)

    # New crop gets all stamped runs in both local atlas and D1 SQL.
    new_cid = publish.PAGE + 10
    m.crop(
        {"id": new_cid, "kind": 0, "book": 1, "char": 1, "style": 0, "state": 0, "quiz": 1, "shuffle": 0, "cut": 0, "revision": 0},
        {"id": "c-new", "box": [0, 0, 10, 10]},
        catalogue_revision=0,
        review_columns=True,
    )
    prov = field_states(m.atlas, new_cid)
    assert prov[Field.BBOX].version == cutter.version
    assert prov[Field.GRAPHEME].version == ocr.version
    assert prov[Field.STYLE].version == style.version
    assert prov[Field.FORM].version == "legacy"

    # Existing crop recut stamps bbox_run, relabel stamps grapheme_run, style stamps style_run.
    m.crop(
        {"id": cid0, "kind": 0, "book": 1, "char": 2, "style": 1, "state": 0, "cut": 1, "revision": 0},
        {"id": "c0", "box": [1, 1, 10, 10]},
        catalogue_revision=0,
        review_columns=True,
    )
    prov0 = field_states(m.atlas, cid0)
    assert prov0[Field.BBOX].version == cutter.version
    assert prov0[Field.GRAPHEME].version == ocr.version
    assert prov0[Field.STYLE].version == style.version

    # Settling a human redraw must NOT overwrite bbox_run with the automated cutter stamp.
    m.atlas.execute("UPDATE crops SET bbox_run=NULL WHERE id=?", (cid0,))
    m.crop(
        {"id": cid0, "kind": 0, "book": 1, "char": 2, "style": 1, "state": 0, "cut": 2, "revision": 0},
        {"id": "c0", "box": [2, 2, 10, 10]},
        catalogue_revision=0,
        review_columns=True,
        settling_redraw={"x": 2, "y": 2, "w": 10, "h": 10},
    )
    assert field_states(m.atlas, cid0)[Field.BBOX].version == "legacy"

    # Verify D1 SQL (head + page_sql + style_rows) executes cleanly on an independent database.
    for stmt in m.head + m.page_sql[1] + m.style_rows:
        live.execute(stmt)
    live.commit()
    live_prov = field_states(live, new_cid)
    assert live_prov[Field.BBOX].version == cutter.version
    assert live_prov[Field.GRAPHEME].version == ocr.version
    assert live_prov[Field.STYLE].version == style.version
    live_prov0 = field_states(live, cid0)
    assert live_prov0[Field.BBOX].version == cutter.version
    assert live_prov0[Field.GRAPHEME].version == ocr.version
    assert live_prov0[Field.STYLE].version == style.version

    # 1) take_row preserves provenance columns when readback row omits them, and updates when present.
    live.execute(publish.REVIEWER_STYLES)
    bare_row = {c: live.execute(f"SELECT {c} FROM crops WHERE id=?", (new_cid,)).fetchone()[0] for c in publish.CROP_COLS}
    publish.take_row(live, new_cid, bare_row, None)
    assert field_states(live, new_cid)[Field.BBOX].version == cutter.version
    full_row = live.execute("SELECT * FROM crops WHERE id=?", (new_cid,)).fetchone()
    publish.take_row(live, new_cid, full_row, None)
    assert field_states(live, new_cid)[Field.GRAPHEME].version == ocr.version

    # 2) Unstamped catalogue overwriting char resets grapheme_run to legacy (NULL).
    m.atlas.commit()
    m.atlas.close()
    m.ids.close()
    m.runs.close()
    m_unstamped = publish.Mirror(force_override_human=False)
    m_unstamped.crop(
        {"id": new_cid, "kind": 0, "book": 1, "char": 2, "style": 0, "state": 0, "quiz": 1, "shuffle": 0, "cut": 0, "revision": 0},
        {"id": "c-new", "box": [0, 0, 10, 10]},
        catalogue_revision=0,
        review_columns=True,
    )
    assert field_states(m_unstamped.atlas, new_cid)[Field.GRAPHEME].version == "legacy"

    # 3) preserve_existing=True keeps earlier provenance on resume.
    newer_ocr = default_stage_version("ocr", tool="relabel", version="newer-v2", code_commit="def5678")
    write_catalogue_provenance(cat, [newer_ocr], preserve_existing=True)
    assert read_catalogue_provenance(cat)["ocr"].version == ocr.version

    m_unstamped.atlas.close()
    m_unstamped.ids.close()
    m_unstamped.runs.close()
    live.close()
