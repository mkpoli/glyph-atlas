import importlib
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from test_atlas3_publish import (  # noqa: F401 -- the fixture
    PACK,
    UNITS,
    FakeD1,
    catalogue,
    copied_by_a_stopped_publication,
    crops,
    ids,
    layout,
    run,
    unit,
    write_source,
)
from test_atlas3_withdraw import entry_of


@pytest.fixture
def relabel(layout, monkeypatch):  # noqa: F811
    sys.modules.pop("relabel", None)
    module = importlib.import_module("relabel")
    db = sqlite3.connect(layout[0] / "out" / "atlas-runs.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS run_text(first INTEGER, size INTEGER, text TEXT NOT NULL, PRIMARY KEY(first, size)) WITHOUT ROWID")
    db.execute("INSERT OR REPLACE INTO run_text SELECT first, size, graphemes FROM runs")
    db.commit()
    return module


def write(relabel, monkeypatch, path, *items):
    listed = path.with_suffix(".json")
    listed.write_text(json.dumps([{"id": i, "label": a, "other": b} for i, a, b in items], ensure_ascii=False))
    monkeypatch.setattr(sys, "argv", ["relabel.py", str(listed), str(path)])
    relabel.main()
    return path


def labels(remote):
    return {r["id"]: r["text"] for r in remote.query("glyph-atlas-v3", "SELECT c.id, g.text FROM crops c JOIN graphemes g ON g.id=c.char")}


def runs(remote):
    return [(r["graphemes"], r["n"]) for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes, n FROM run_stats")]


def test_a_crop_goes_to_the_other_character_with_its_run_and_nothing_else_changes(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    number, before, was = ids(root), crops(remote), entry_of(root, "ex:a1")
    run(publish, monkeypatch, write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a1", "あ", "う")), "--with-runs")
    after = crops(remote)
    assert labels(remote)[number["ex:a1"]] == "う"
    changed = {c for c in after[number["ex:a1"]] if after[number["ex:a1"]][c] != before[number["ex:a1"]][c]}
    # The character's run becomes the relabel's own.
    assert {"char", "grapheme_run", "revision"} <= changed <= {"char", "family", "revision", "category", "grapheme_run"}
    assert remote.query("glyph-atlas-v3", "SELECT m.stage, r.source FROM pipeline_runs r JOIN model_versions m ON m.id = r.model_version "
                        f"WHERE r.id = {after[number['ex:a1']]['grapheme_run']}") == [{"stage": "ocr", "source": "scripts/atlas3/relabel.py"}]
    assert after[number["ex:a1"]]["revision"] == before[number["ex:a1"]]["revision"] + 1
    assert all(after[c] == before[c] for c in before if c != number["ex:a1"])
    assert entry_of(root, "ex:a1") == {**was, "label": "う", "script": "hiragana"}
    assert runs(remote) == [("うい", 1)]
    # Asked again, the relabel finds the crop filed there.
    again = write(relabel, monkeypatch, tmp_path / "again.sqlite", ("ex:a1", "あ", "う"), ("ex:b1", "う", "う"))
    assert sqlite3.connect(again).execute("SELECT count(*) FROM units").fetchone() == (0,)


def test_a_run_is_rewritten_where_its_second_crop_moves_and_its_first_stays(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    second = ids(root)["ex:a2"]
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET state=(SELECT state FROM crops WHERE id=?) WHERE id=?", (ids(root)["ex:a1"], second)).connection.commit()
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a2", "い", "う"))
    assert sqlite3.connect(path).execute("SELECT id, character FROM units ORDER BY id").fetchall() == [("ex:a1", "あ"), ("ex:a2", "う")]
    before = crops(remote)[ids(root)["ex:a1"]]
    run(publish, monkeypatch, path, "--with-runs")
    assert labels(remote)[second] == "う" and runs(remote) == [("あう", 1)]
    assert crops(remote)[ids(root)["ex:a1"]] == before


def test_a_crop_the_site_holds_otherwise_is_left_out(layout, relabel, monkeypatch, tmp_path, capsys):  # noqa: F811
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a1", "い", "う"), ("ex:a2", "い", "う"), ("ex:b1", "う", "ゑ"),
                 ("codh:g1", "か", "う"), ("ex:none", "あ", "う"))
    assert sqlite3.connect(path).execute("SELECT count(*) FROM units").fetchone() == (0,)
    assert [line.split(": ", 1)[1] for line in capsys.readouterr().out.splitlines() if line.startswith("left out")] == [
        "codh:g1: is checked", "ex:a1: filed under あ", "ex:a2: is checked",
        "ex:b1: the site holds no ゑ", "ex:none: not a crop or corpus glyph on the site"]
    with pytest.raises(SystemExit):
        write(relabel, monkeypatch, path, ("ex:a1", "あ", "う"))
    monkeypatch.setattr(relabel, "script_of", lambda c: relabel.Script.HANGUL)
    write(relabel, monkeypatch, tmp_path / "hangul.sqlite", ("ex:a1", "あ", "う"))
    assert "left out: ex:a1: う is neither Han nor kana" in capsys.readouterr().out


def test_a_crop_takes_the_script_category_and_jibo_of_its_new_character(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    for script, category, jibo in ((relabel.Script.HAN, "kanji", None), (relabel.Script.HENTAIGANA, "kana", "宇")):
        monkeypatch.setattr(relabel, "script_of", lambda c, script=script: script)
        monkeypatch.setattr(relabel.refs, "jibo_of_unit", lambda c, jibo=jibo: jibo)
        path = write(relabel, monkeypatch, tmp_path / f"{category}.sqlite", ("ex:a1", "あ", "う"))
        found, data = sqlite3.connect(path).execute("SELECT category, data FROM units WHERE id='ex:a1'").fetchone()
        assert (found, json.loads(data)["script"], json.loads(data).get("jibo")) == (category, str(script), jibo)
    # A 字母 the crop's published entry holds goes with the character it was of.
    held = relabel.entry_of
    monkeypatch.setattr(relabel, "entry_of", lambda atlas, cid: {**held(atlas, cid), "jibo": "安"})
    monkeypatch.setattr(relabel.refs, "jibo_of_unit", lambda c: None)
    path = write(relabel, monkeypatch, tmp_path / "none.sqlite", ("ex:a1", "あ", "う"))
    assert "jibo" not in json.loads(sqlite3.connect(path).execute("SELECT data FROM units WHERE id='ex:a1'").fetchone()[0])


def test_the_script_of_a_marked_kana_is_its_bases(relabel):
    assert [relabel.script_of(c) for c in ("ツ゚", "か゚", "𛂙", "夷")] == [relabel.Script.KATAKANA, relabel.Script.HIRAGANA,
                                                                      relabel.Script.HENTAIGANA, relabel.Script.HAN]


def refused(publish, remote, monkeypatch, path):
    before, uploaded = crops(remote), list(remote.uploaded)
    with pytest.raises(SystemExit, match="1 crops were reviewed or published since"):
        run(publish, monkeypatch, path)
    assert crops(remote) == before and remote.uploaded == uploaded


def test_a_crop_reviewed_on_the_site_since_stops_the_publish(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a1", "あ", "う"))
    remote.dbs["glyph-atlas-v3"].execute("UPDATE crops SET revision=revision+1 WHERE id=?", (ids(root)["ex:a1"],)).connection.commit()
    refused(publish, remote, monkeypatch, path)


def test_an_unlabeled_crop_can_be_labeled_with_null_expected_label(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    cid = ids(root)["ex:a1"]
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET char=NULL, family=NULL WHERE id=?", (cid,)).connection.commit()
    path = write(relabel, monkeypatch, tmp_path / "unlabeled.sqlite", ("ex:a1", None, "う"))
    assert sqlite3.connect(path).execute("SELECT id, character FROM units WHERE id='ex:a1'").fetchone() == ("ex:a1", "う")
    run(publish, monkeypatch, path)
    assert labels(remote)[cid] == "う"


def test_an_unlabeled_crop_is_filed_under_a_grapheme_with_its_character_open(layout, relabel, monkeypatch, tmp_path, capsys):  # noqa: F811
    root, publish, remote = layout
    cid, was = ids(root)["ex:a1"], entry_of(root, "ex:a1")
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET char=NULL, family=NULL WHERE id=?", (cid,)).connection.commit()
    before = crops(remote)
    listed, path = tmp_path / "open.json", tmp_path / "open.sqlite"
    listed.write_text(json.dumps([{"id": "ex:a1", "label": None, "grapheme": "う"}, {"id": "ex:b1", "label": None, "grapheme": "う"},
                                  {"id": "ex:a2", "label": "い", "grapheme": "う"},
                                  {"id": "ex:b2", "label": None, "grapheme": None}], ensure_ascii=False))
    monkeypatch.setattr(sys, "argv", ["relabel.py", str(listed), str(path)])
    relabel.main()
    assert sqlite3.connect(path).execute("SELECT id, character, family, category FROM units").fetchall() == [("ex:a1", None, "う", "kana")]
    assert capsys.readouterr().out.count("left out") == 3
    run(publish, monkeypatch, path)
    (head,) = remote.dbs["glyph-atlas-v3"].execute("SELECT coalesce(head, id) FROM graphemes WHERE text='う'").fetchone()
    after = crops(remote)
    assert (after[cid]["char"], after[cid]["family"], after[cid]["revision"]) == (None, head, before[cid]["revision"] + 1)
    assert remote.query("glyph-atlas-v3", "SELECT m.stage, r.source FROM pipeline_runs r JOIN model_versions m ON m.id = r.model_version "
                        f"WHERE r.id = {after[cid]['grapheme_run']}") == [{"stage": "ocr", "source": "scripts/atlas3/relabel.py"}]
    assert all(after[c] == before[c] for c in before if c != cid)
    assert entry_of(root, "ex:a1") == {**was, "label": "", "script": "hiragana"}


def test_a_grapheme_is_filed_beside_a_neighbour_that_changes_character(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    first, second = ids(root)["ex:a1"], ids(root)["ex:a2"]
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET char=NULL, family=NULL WHERE id=?", (first,))
        db.execute("UPDATE crops SET state=(SELECT state FROM crops WHERE id=?) WHERE id=?", (first, second)).connection.commit()
    listed, path = tmp_path / "both.json", tmp_path / "both.sqlite"
    listed.write_text(json.dumps([{"id": "ex:a1", "label": None, "grapheme": "う"}, {"id": "ex:a2", "label": "い", "other": "う"}], ensure_ascii=False))
    monkeypatch.setattr(sys, "argv", ["relabel.py", str(listed), str(path)])
    relabel.main()
    assert sqlite3.connect(path).execute("SELECT id, character, family FROM units ORDER BY id").fetchall() == [
        ("ex:a1", None, "う"), ("ex:a2", "う", "う")]
    run(publish, monkeypatch, path, "--with-runs")
    after = crops(remote)
    assert after[first]["char"] is None and after[first]["family"] == after[second]["family"] == after[second]["char"]


def test_a_grapheme_filed_by_machine_gives_way_to_a_reviewer_who_came_first(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    cid = ids(root)["ex:a1"]
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET char=NULL, family=NULL WHERE id=?", (cid,)).connection.commit()
    listed, path = tmp_path / "open.json", tmp_path / "open.sqlite"
    listed.write_text(json.dumps([{"id": "ex:a1", "label": None, "grapheme": "う"}], ensure_ascii=False))
    monkeypatch.setattr(sys, "argv", ["relabel.py", str(listed), str(path)])
    relabel.main()
    # A reviewer's label reaches the site after the publisher compared the revisions and before its statements run.
    db, send = remote.dbs["glyph-atlas-v3"], publish.visible_change

    def reviewed(*args, **kwargs):
        db.execute("UPDATE crops SET char=(SELECT id FROM graphemes WHERE text='い'), "
                   "family=(SELECT id FROM graphemes WHERE text='い'), revision=revision+1 WHERE id=? AND char IS NULL", (cid,)).connection.commit()
        return send(*args, **kwargs)
    monkeypatch.setattr(publish, "visible_change", reviewed)
    run(publish, monkeypatch, path)
    assert labels(remote)[cid] == "い"
    assert crops(remote)[cid]["family"] == crops(remote)[cid]["char"]


def test_a_review_the_local_copy_took_since_is_not_put_back(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a1", "あ", "う"))
    copied_by_a_stopped_publication(remote, ids(root)["ex:a1"], state=1)
    refused(publish, remote, monkeypatch, path)


def test_a_page_published_since_stops_the_publish_for_a_crop_listed_as_it_stands(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET state=(SELECT state FROM crops WHERE id=?) WHERE id=?", (ids(root)["ex:a1"], ids(root)["ex:a2"]))
        db.commit()
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a2", "い", "う"))
    run(publish, monkeypatch, catalogue(tmp_path / "recut.sqlite", [unit("ex:a1", "hl:p1", {"x": 1, "y": 1, "w": 12, "h": 12}, "あ")]))
    before = crops(remote)
    with pytest.raises(SystemExit, match="2 crops were reviewed or published since"):
        run(publish, monkeypatch, path)
    assert crops(remote) == before


def test_a_crop_in_a_reviewers_style_is_left_out(layout, relabel, monkeypatch, tmp_path, capsys):  # noqa: F811
    root, _publish, _remote = layout
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    local.execute("CREATE TABLE IF NOT EXISTS reviewer_styles(crop INTEGER PRIMARY KEY)")
    local.execute("INSERT INTO reviewer_styles VALUES(?)", (ids(root)["ex:a1"],))
    local.commit()
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a1", "あ", "う"))
    assert sqlite3.connect(path).execute("SELECT count(*) FROM units").fetchone() == (0,)
    assert "left out: ex:a1: has a reviewer's style" in capsys.readouterr().out


def test_a_run_started_by_a_crop_in_a_reviewers_style_stays_while_its_second_crop_moves(layout, relabel, monkeypatch, tmp_path, capsys):  # noqa: F811
    root, publish, remote = layout
    number = ids(root)
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    for db in (local, remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET state=(SELECT state FROM crops WHERE id=?) WHERE id=?", (number["ex:a1"], number["ex:a2"])).connection.commit()
    before = crops(remote)
    local.execute("CREATE TABLE IF NOT EXISTS reviewer_styles(crop INTEGER PRIMARY KEY)")
    local.execute("INSERT INTO reviewer_styles VALUES(?)", (number["ex:a1"],))
    local.commit()
    path = write(relabel, monkeypatch, tmp_path / "r.sqlite", ("ex:a2", "い", "う"))
    assert "runs left as they are: ex:a1 starts them and has a reviewer's style" in capsys.readouterr().out
    catalogue_db = sqlite3.connect(path)
    assert [r[0] for r in catalogue_db.execute("SELECT id FROM units")] == ["ex:a2"]
    assert catalogue_db.execute("SELECT count(*) FROM unit_ngrams").fetchone() == (0,)
    run(publish, monkeypatch, path)
    after = crops(remote)
    assert labels(remote)[number["ex:a2"]] == "う"
    assert after[number["ex:a1"]] == before[number["ex:a1"]]
    assert runs(remote) == [("あい", 1)]


def mark(id, page, box, character):
    """A collected crop of a mark that is neither Han nor kana, filed under the category the site gives it."""
    row = list(unit(id, page, box, character))
    row[UNITS.index("category")] = "other"
    return tuple(row)


def halves_runs():
    """The runs of か〳〵く as an export wrote them, the halves two members."""
    line = [f"ex:k{i}" for i in range(4)]
    return [(line[i], size, line[i + 1], line[i + 2] if size == 3 else None, "か〳〵く"[i:i + size], "book:a", 1, 1, 0,
             "か〳〵く"[i:i + size]) for size in (2, 3) for i in range(4 - size + 1)]


@pytest.fixture
def marks(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))
    write_source(tmp_path, "units", UNITS, [
        mark("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "〳"),
        unit("ex:a2", "hl:p1", {"x": 0, "y": 20, "w": 10, "h": 10}, "あ"),
        mark("ex:b1", "hl:p2", {"x": 0, "y": 0, "w": 10, "h": 10}, "〱"),
        # か〳〵く down one column, the くの字点 cut as its two halves.
        *[(unit if c in "かく" else mark)(f"ex:k{i}", "hl:p3", {"x": 0, "y": 20 * i, "w": 10, "h": 10}, c) for i, c in enumerate("か〳〵く")],
    ])
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"),
                 [("hl:g1", "〵", "〵", None, 7, PACK[1], 0, 100, "printed", 0, "running", "hl:b", "〵")])
    write_source(tmp_path, "media", ("key", "object", "offset", "size", "content_type"), [])
    write_source(tmp_path, "unit_ngrams", ("first", "size", "second", "third", "text", "document", "vertical", "hand_order",
                                           "shuffle", "graphemes"), [("ex:a2", 2, "ex:a1", None, "あ〳", "book:a", 1, 1, 0, "あ〳"),
                                                                     *halves_runs()])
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
    assert db.execute("SELECT id, origin, character, category FROM units WHERE id IN ('ex:a1', 'hl:g1')").fetchall() == [
        ("ex:a1", "local", "〱", "kana")]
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
    assert "left out: ex:a2: 〱 is neither Han nor kana nor of あ's Unicode category" in capsys.readouterr().out


def test_a_kunojiten_cut_as_its_two_halves_runs_as_one_mark(marks, monkeypatch):
    root, publish, remote = marks
    catalogue = relabelled(root, monkeypatch, [{"id": "ex:k1", "label": "〳", "other": "〱"},
                                               {"id": "ex:k2", "label": "〵", "other": "〱"}])
    db = sqlite3.connect(catalogue)
    assert sorted(db.execute("SELECT first, size, graphemes FROM unit_ngrams")) == [
        ("ex:k0", 2, "か〱"), ("ex:k0", 3, "か〱く"), ("ex:k1", 2, "〱く")]
    assert db.execute("SELECT id FROM runless").fetchall() == [("ex:k2",)]
    run(publish, monkeypatch, catalogue, "--with-runs")
    known = ids(root)
    halves = {r["graphemes"] for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM run_stats")}
    assert {"か〱", "か〱く", "〱く"} <= halves and not halves & {"〱〱", "か〱〱", "〱〱く", "〳〵", "〵く"}
    assert remote.query("glyph-atlas-v3-runs", f"SELECT count(*) AS n FROM runs WHERE first={known['ex:k2']}") == [{"n": 0}]
    assert grapheme(remote, known["ex:k1"]) == grapheme(remote, known["ex:k2"]) == "〱"


def test_an_upper_half_that_ends_its_line_starts_no_run(marks, monkeypatch):
    root, publish, remote = marks
    # か〳 then 〵 alone at the foot: drop the lower half's run to く, so the pair ends the line.
    known = ids(root)
    for runs in (sqlite3.connect(root / "out" / "atlas-runs.sqlite"), remote.dbs["glyph-atlas-v3-runs"]):
        runs.execute("DELETE FROM runs WHERE first IN (?, ?) AND size=3 OR first=? AND second=?",
                     (known["ex:k1"], known["ex:k2"], known["ex:k2"], known["ex:k3"]))
        runs.commit()
    catalogue = relabelled(root, monkeypatch, [{"id": "ex:k1", "label": "〳", "other": "〱"},
                                               {"id": "ex:k2", "label": "〵", "other": "〱"}])
    assert sorted(sqlite3.connect(catalogue).execute("SELECT id FROM runless")) == [("ex:k1",), ("ex:k2",)]
    run(publish, monkeypatch, catalogue, "--with-runs")
    left = remote.query("glyph-atlas-v3-runs", f"SELECT count(*) AS n FROM runs WHERE first IN ({known['ex:k1']}, {known['ex:k2']})")
    assert left == [{"n": 0}]


def test_a_crop_moved_to_an_iteration_mark_takes_the_category_of_its_script(layout, relabel):  # noqa: F811
    atlas = sqlite3.connect(f"file:{layout[0] / 'out' / 'atlas.sqlite'}?mode=ro", uri=True)
    atlas.row_factory = sqlite3.Row
    crop = relabel.crop_of(atlas, ids(layout[0])["ex:a1"])
    assert relabel.unit(atlas, "ex:a1", crop, ("ゝ", "ゝ"))[relabel.COLUMNS.index("category")] == "kana"
    assert relabel.unit(atlas, "ex:a1", crop, ("々", "々"))[relabel.COLUMNS.index("category")] == "kanji"
    assert relabel.unit(atlas, "ex:a1", crop, ("う", "う"))[relabel.COLUMNS.index("category")] == "kana"


def test_the_marks_published_under_another_category_are_filed_by_their_script(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root = layout[0]
    db = sqlite3.connect(root / "out" / "atlas.sqlite")
    db.execute("INSERT INTO graphemes(id, text) VALUES((SELECT max(id)+1 FROM graphemes), '々')")
    db.execute("UPDATE crops SET char=(SELECT id FROM graphemes WHERE text='々') WHERE id=?", (ids(root)["ex:a1"],))
    db.commit()
    sys.modules.pop("recategorise", None)
    recategorise = importlib.import_module("recategorise")

    def listed(name):
        monkeypatch.setattr(sys, "argv", ["recategorise.py", "kanji", str(tmp_path / name)])
        recategorise.main()
        return sqlite3.connect(tmp_path / name)

    catalogue = listed("kanji.sqlite")
    assert catalogue.execute("SELECT id, character, category FROM units").fetchall() == [("ex:a1", "々", "kanji")]
    assert catalogue.execute("SELECT count(*) FROM unit_ngrams").fetchone() == (0,)
    # Filed once, the crop is not listed again.
    db.execute("INSERT OR IGNORE INTO codes(field, code, key) VALUES('category', (SELECT max(code)+1 FROM codes WHERE field='category'), 'kanji')")
    db.execute("UPDATE crops SET category=(SELECT code FROM codes WHERE field='category' AND key='kanji') WHERE id=?", (ids(root)["ex:a1"],))
    db.commit()
    assert listed("again.sqlite").execute("SELECT count(*) FROM units").fetchone() == (0,)


def refolded(root, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["relabel.py", "--refold", str(root / "refold.sqlite")])
    importlib.import_module("relabel").main()
    return sqlite3.connect(root / "refold.sqlite")


def test_a_refold_writes_the_runs_of_a_kunojiten_again_and_moves_no_crop(marks, monkeypatch):
    root, publish, remote = marks
    db = refolded(root, monkeypatch)
    assert sorted(db.execute("SELECT first, size, graphemes, text FROM unit_ngrams WHERE first LIKE 'ex:k%'")) == [
        ("ex:k0", 2, "か〱", "か〳"), ("ex:k0", 3, "か〱く", "か〳く"), ("ex:k1", 2, "〱く", "〳く")]
    assert db.execute("SELECT id FROM runless").fetchall() == [("ex:k2",)]
    assert dict(db.execute("SELECT id, character FROM units WHERE id IN ('ex:k1', 'ex:k2')")) == {"ex:k1": "〳", "ex:k2": "〵"}
    run(publish, monkeypatch, root / "refold.sqlite", "--with-runs")
    known = ids(root)
    keys = {r["graphemes"] for r in remote.query("glyph-atlas-v3-runs", "SELECT graphemes FROM run_stats")}
    assert {"か〱", "か〱く", "〱く"} <= keys and not any(set(k) & set("〳〴〵") for k in keys)
    assert remote.query("glyph-atlas-v3-runs", f"SELECT count(*) AS n FROM runs WHERE first={known['ex:k2']}") == [{"n": 0}]
    assert grapheme(remote, known["ex:k1"]) == "〳" and grapheme(remote, known["ex:k2"]) == "〵"


def test_halves_whose_boxes_stand_out_of_order_are_one_mark(marks, monkeypatch):
    root, _, _ = marks
    known = ids(root)
    upper, lower = known["ex:k1"], known["ex:k2"]
    # The line's boxes run か〵〳く: the lower half comes first.
    runs = sqlite3.connect(root / "out" / "atlas-runs.sqlite")
    for column in ("first", "second", "third"):
        runs.execute(f"UPDATE runs SET {column}=CASE {column} WHEN ? THEN ? WHEN ? THEN ? ELSE {column} END", (upper, lower, lower, upper))
    runs.execute("UPDATE runs SET graphemes=replace(replace(replace(graphemes, '〳', '#'), '〵', '〳'), '#', '〵')")
    runs.commit()
    db = refolded(root, monkeypatch)
    assert sorted(db.execute("SELECT first, size, graphemes FROM unit_ngrams WHERE first LIKE 'ex:k%'")) == [
        ("ex:k0", 2, "か〱"), ("ex:k0", 3, "か〱く"), ("ex:k2", 2, "〱く")]
    assert db.execute("SELECT id FROM runless").fetchall() == [("ex:k1",)]


def written_line(tmp_path, monkeypatch, text, charless=()):
    """A site holding one line of collected crops `text` with the runs an export wrote, a half two members; the
    crops at `charless` have no character, as a glyph the aligner rejected stands by its label."""
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))
    rows = []
    for i, c in enumerate(text):
        row = list((mark if c in "〳〴〵" else unit)(f"ex:k{i}", "hl:p3", {"x": 0, "y": 20 * i, "w": 10, "h": 10}, c))
        if i in charless:
            row[UNITS.index("character")] = None
        rows.append(tuple(row))
    write_source(tmp_path, "units", UNITS, rows)
    write_source(tmp_path, "corpus_units", ("id", "character", "family", "visual_group", "shuffle", "object", "offset",
                                            "size", "production", "named", "style", "document", "label"), [])
    line = [f"ex:k{i}" for i in range(len(text))]
    write_source(tmp_path, "unit_ngrams", ("first", "size", "second", "third", "text", "document", "vertical", "hand_order",
                                           "shuffle", "graphemes"),
                 [(line[i], size, line[i + 1], line[i + 2] if size == 3 else None, text[i:i + size], "book:a", 1, 1, 0,
                   text[i:i + size]) for size in (2, 3) for i in range(len(text) - size + 1)])
    for table, columns in (("media", ("key", "object", "offset", "size", "content_type")), ("pages", ("id", "document", "data")),
                           ("document_dating", ("document", "axis", "kind", "start", "end", "precision", "label", "status")),
                           ("characters", ("code_point", "character", "name", "head")), ("aliases", ("query", "code_point", "rank"))):
        write_source(tmp_path, table, columns, [])
    for name in ("build", "publish", "media_map", "run_answers", "relabel"):
        sys.modules.pop(name, None)
    importlib.import_module("build").main()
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
    refolded(tmp_path, monkeypatch)
    run(publish, monkeypatch, tmp_path / "refold.sqlite", "--with-runs")
    back = {v: k for k, v in ids(tmp_path).items()}
    return sorted((back[r["first"]], r["size"], r["graphemes"]) for r in remote.query(
        "glyph-atlas-v3-runs", "SELECT first, size, graphemes FROM runs"))


def test_two_marks_in_a_row_each_pass_over_their_lower_half(tmp_path, monkeypatch):
    assert written_line(tmp_path, monkeypatch, "か〳〵〴〵く") == [
        ("ex:k0", 2, "か〱"), ("ex:k0", 3, "か〱〲"), ("ex:k1", 2, "〱〲"), ("ex:k1", 3, "〱〲く"), ("ex:k3", 2, "〲く")]


def test_two_reversed_marks_in_a_row_pair_in_line_order(tmp_path, monkeypatch):
    assert written_line(tmp_path, monkeypatch, "か〵〳〵〴く") == [
        ("ex:k0", 2, "か〱"), ("ex:k0", 3, "か〱〲"), ("ex:k1", 2, "〱〲"), ("ex:k1", 3, "〱〲く"), ("ex:k3", 2, "〲く")]
    db = sqlite3.connect(tmp_path / "refold.sqlite")
    assert sorted(db.execute("SELECT id FROM runless").fetchall()) == [("ex:k2",), ("ex:k4",)]


def test_a_refold_keeps_runs_of_a_styled_passed_half(marks, monkeypatch):
    root, publish, remote = marks
    known = ids(root)
    atlas = sqlite3.connect(root / "out" / "atlas.sqlite")
    atlas.execute("CREATE TABLE IF NOT EXISTS reviewer_styles(crop INTEGER PRIMARY KEY)")
    atlas.execute("INSERT INTO reviewer_styles VALUES(?)", (known["ex:k2"],))
    atlas.commit()
    db = refolded(root, monkeypatch)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "runless" not in tables or ("ex:k2",) not in db.execute("SELECT id FROM runless").fetchall()
    run(publish, monkeypatch, root / "refold.sqlite", "--with-runs")
    assert remote.query("glyph-atlas-v3-runs", f"SELECT count(*) AS n FROM runs WHERE first={known['ex:k2']}") == [{"n": 1}]


def test_a_neighbour_with_no_character_keeps_its_runs_by_its_label(tmp_path, monkeypatch):
    assert written_line(tmp_path, monkeypatch, "か〳〵く", charless=(0, 1, 2, 3)) == [
        ("ex:k0", 2, "か〱"), ("ex:k0", 3, "か〱く"), ("ex:k1", 2, "〱く")]


def test_relabel_reads_static_window_instead_of_superseded_mirror(layout, relabel, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    run(publish, monkeypatch, write(relabel, monkeypatch, tmp_path / "edit.sqlite", ("ex:a1", "あ", "う")))
    assert runs(remote) == [("あい", 1)]
    second = ids(root)["ex:a2"]
    for db in (sqlite3.connect(root / "out" / "atlas.sqlite"), remote.dbs["glyph-atlas-v3"]):
        db.execute("UPDATE crops SET state=(SELECT state FROM crops WHERE id=?) WHERE id=?", (ids(root)["ex:a1"], second)).connection.commit()
    path = write(relabel, monkeypatch, tmp_path / "next.sqlite", ("ex:a2", "い", "う"))
    assert sqlite3.connect(path).execute("SELECT graphemes,text FROM unit_ngrams").fetchall() == [("うう", "うう")]
