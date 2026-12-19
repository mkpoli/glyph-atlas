import importlib
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from test_atlas3_publish import PACK, UNITS, FakeD1, crops, ids, run, unit, write_source


def mark(id, page, box, character):
    """A collected crop of a mark that is neither Han nor kana, filed under the category the site gives it."""
    row = list(unit(id, page, box, character))
    row[UNITS.index("category")] = "other"
    return tuple(row)


@pytest.fixture
def marks(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))
    write_source(tmp_path, "units", UNITS, [
        mark("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "〳"),
        unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "あ"),
        mark("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "〱"),
    ])
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"),
                 [("hl:g1", "〵", "〵", None, 7, PACK[1], 0, 100, "printed", 0, "running", "hl:b", "〵")])
    write_source(tmp_path, "media", ("key", "object", "offset", "size", "content_type"), [])
    write_source(tmp_path, "unit_ngrams", ("first", "size", "second", "third", "text", "document", "vertical", "hand_order",
                                           "shuffle", "graphemes"), [("ex:a2", 2, "ex:a1", None, "あ〳", "book:a", 1, 1, 0, "あ〳")])
    write_source(tmp_path, "pages", ("id", "document", "data"), [])
    write_source(tmp_path, "document_dating", ("document", "axis", "kind", "start", "end", "precision", "label", "status"), [])
    write_source(tmp_path, "characters", ("code_point", "character", "name", "head"), [])
    write_source(tmp_path, "aliases", ("query", "code_point", "rank"), [])
    for name in ("build", "publish", "media_map", "run_answers", "relabel"):
        sys.modules.pop(name, None)
    importlib.import_module("build").main()
    # The written text of the runs, which the run answers keep beside the runs.
    runs = sqlite3.connect(tmp_path / "out" / "atlas-runs.sqlite")
    runs.execute(importlib.import_module("run_answers").RUN_TEXT)
    runs.commit()
    publish = importlib.import_module("publish")
    remote = FakeD1(tmp_path)
    monkeypatch.setattr(publish, "send", remote.send)
    monkeypatch.setattr(publish, "query", remote.query)
    monkeypatch.setattr(publish, "upload", remote.upload)
    monkeypatch.setattr(publish, "subprocess", SimpleNamespace(run=remote.list_packs))
    monkeypatch.setattr(publish, "answer", lambda: None)
    return tmp_path, publish, remote


def relabelled(root, monkeypatch, items):
    path = root / "relabels.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["relabel.py", str(path), str(root / "relabel.sqlite")])
    importlib.import_module("relabel").main()
    return root / "relabel.sqlite"


def grapheme(remote, cid):
    db = remote.dbs["glyph-atlas-v3"]
    return db.execute("SELECT g.text FROM crops c JOIN graphemes g ON g.id=c.char WHERE c.id=?", (cid,)).fetchone()[0]


def test_a_crop_and_a_corpus_glyph_move_between_marks_of_one_script(marks, monkeypatch):
    root, publish, remote = marks
    catalogue = relabelled(root, monkeypatch, [{"id": "ex:a1", "label": "〳", "other": "〱"},
                                               {"id": "hl:g1", "label": "〵", "other": "〱"}])
    db = sqlite3.connect(catalogue)
    assert db.execute("SELECT id, origin, character, category FROM units WHERE id IN ('ex:a1', 'hl:g1') ORDER BY id").fetchall() == [
        ("ex:a1", "local", "〱", "other"), ("hl:g1", "corpus", "〱", None)]
    assert db.execute("SELECT id, character, object FROM corpus_units").fetchall() == [("hl:g1", "〱", PACK[1])]
    assert db.execute("SELECT graphemes FROM unit_ngrams").fetchall() == [("あ〱",)]
    run(publish, monkeypatch, catalogue)
    known = ids(root)
    assert grapheme(remote, known["ex:a1"]) == grapheme(remote, known["hl:g1"]) == "〱"
    assert crops(remote)[known["hl:g1"]]["kind"] == 1


def test_a_kana_is_not_moved_to_a_mark(marks, monkeypatch, capsys):
    root, _publish, _remote = marks
    catalogue = relabelled(root, monkeypatch, [{"id": "ex:a2", "label": "あ", "other": "〱"}])
    assert sqlite3.connect(catalogue).execute("SELECT count(*) FROM units WHERE id='ex:a2' AND character='〱'").fetchone() == (0,)
    assert "left out: ex:a2: 〱 is neither Han nor kana nor of あ's script" in capsys.readouterr().out
