import importlib
import json
import sqlite3
import sys

import pytest
from test_atlas3_history import COLUMNS, history, sources
from test_atlas3_load import load
from test_atlas3_publish import ids, layout  # noqa: F401 -- `layout` is the fixture

BOX = {"x": 1, "y": 2, "w": 3, "h": 4}


def marks(path, suspects, scored=None):
    path.write_text(json.dumps({"suspects": suspects, **({"scored_ids": scored} if scored is not None else {})}))
    return path


def orders(path, rows):
    path.write_text(json.dumps({"orders": rows}))
    return path


def quiz(remote, monkeypatch, *flags, send=None):
    for name in ("quiz_marks", "load_history"):
        sys.modules.pop(name, None)
    module = importlib.import_module("quiz_marks")
    load_history = importlib.import_module("load_history")
    monkeypatch.setattr(load_history, "send", send or remote.send)
    monkeypatch.setattr(module, "query", remote.query)
    monkeypatch.setattr(module, "applied", lambda database, stamp: bool(
        remote.query(database, f"SELECT 1 AS n FROM imports WHERE stamp = '{stamp}'")))
    monkeypatch.setattr(sys, "argv", ["quiz_marks.py", *map(str, flags)])
    module.main()


def held(db):
    db.row_factory = None
    return {"suspects": db.execute("SELECT crop, p, reads_as, label, box FROM suspects ORDER BY crop").fetchall(),
            "shapes": db.execute("SELECT crop, shape_order FROM shapes ORDER BY crop").fetchall()}


def test_marks_load_by_crop_in_precedence_order(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    hosted = marks(tmp_path / "hosted.json", {"ex:a1": {"p": 0.01, "reads_as": "ア", "label": "あ", "box": BOX}},
                   scored=["ex:a1", "ex:a2"])
    corpus = marks(tmp_path / "corpus.json", {
        "ex:a1": {"p": 0.02, "reads_as": None, "label": "あ", "box": None},
        "ex:a2": {"p": 0.03, "reads_as": None, "label": "い", "box": None},
        "codh:g1": {"p": 0.0, "reads_as": None, "label": "か", "box": None},
        "ex:gone": {"p": 0.04, "reads_as": None, "label": "え", "box": None}})
    shapes = orders(tmp_path / "quiz-shapes.json", {"ex:a1": 2, "ex:b1": 0, "ex:gone": 5})
    quiz(remote, monkeypatch, "--suspects", hosted, corpus, "--shapes", shapes)
    db = remote.dbs["glyph-atlas-v3"]
    # A dry run sends nothing.
    assert held(db) == {"suspects": [], "shapes": []}
    report = (root / "out" / "quiz-marks-report.txt").read_text()
    assert "1 suspects on crops the mirror lacks, left out" in report
    assert "1 shapes on crops the mirror lacks, left out" in report

    quiz(remote, monkeypatch, "--suspects", hosted, corpus, "--shapes", shapes, "--send")
    # ex:a1 keeps the hosted mark; ex:a2, scored clean there, has none; the corpus glyph takes its own.
    assert held(db) == {
        "suspects": sorted([(crop["ex:a1"], 0.01, "ア", "あ", json.dumps(BOX, sort_keys=True)),
                            (crop["codh:g1"], 0.0, None, "か", None)]),
        "shapes": sorted([(crop["ex:a1"], 2), (crop["ex:b1"], 0)])}
    # The local copy replays the same parts.
    assert held(sqlite3.connect(root / "out" / "atlas.sqlite")) == held(db)
    stamps = db.execute("SELECT count(*) FROM imports").fetchone()[0]
    quiz(remote, monkeypatch, "--suspects", hosted, corpus, "--shapes", shapes, "--send")
    assert db.execute("SELECT count(*) FROM imports").fetchone()[0] == stamps


def test_a_new_file_replaces_its_table_and_leaves_the_other(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    first = marks(tmp_path / "a.json", {"ex:a1": {"p": 0.01, "reads_as": None, "label": "あ", "box": None},
                                        "ex:b1": {"p": 0.02, "reads_as": None, "label": "う", "box": None}})
    quiz(remote, monkeypatch, "--suspects", first, "--shapes", orders(tmp_path / "s.json", {"ex:a1": 1}), "--send")
    second = marks(tmp_path / "b.json", {"ex:a1": {"p": 0.03, "reads_as": None, "label": "あ", "box": None}})
    quiz(remote, monkeypatch, "--suspects", second, "--send")
    assert held(remote.dbs["glyph-atlas-v3"]) == {"suspects": [(crop["ex:a1"], 0.03, None, "あ", None)],
                                                 "shapes": [(crop["ex:a1"], 1)]}
    # removed, added and changed: ex:b1 goes (1 row), ex:a1 changes (its DELETE and INSERT).
    assert "suspects\t1\t1\t0\t1\t3\n" in (root / "out" / "quiz-marks-report.txt").read_text()


def test_a_run_stopped_after_d1_applied_a_part_is_followed_on_rerun(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    shapes = orders(tmp_path / "s.json", {"ex:a1": 1})

    def stopped(database, file, stamp):
        remote.send(database, file, stamp)
        raise KeyboardInterrupt  # D1 holds the part; the local copy never replays it

    with pytest.raises(KeyboardInterrupt):
        quiz(remote, monkeypatch, "--shapes", shapes, "--send", send=stopped)
    quiz(remote, monkeypatch, "--shapes", shapes, "--send")
    assert held(sqlite3.connect(root / "out" / "atlas.sqlite")) == held(remote.dbs["glyph-atlas-v3"])


def test_a_difference_taken_again_after_a_revert_is_sent(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    x = orders(tmp_path / "x.json", {"ex:a1": 1})
    y = orders(tmp_path / "y.json", {})
    quiz(remote, monkeypatch, "--shapes", y, "--send")
    quiz(remote, monkeypatch, "--shapes", x, "--send")
    quiz(remote, monkeypatch, "--shapes", y, "--send")
    quiz(remote, monkeypatch, "--shapes", x, "--send")
    assert held(remote.dbs["glyph-atlas-v3"])["shapes"] == [(crop["ex:a1"], 1)]
    assert held(sqlite3.connect(root / "out" / "atlas.sqlite")) == held(remote.dbs["glyph-atlas-v3"])


@pytest.mark.parametrize("mark", [{"p": "0.1", "reads_as": None, "label": "a", "box": None},
                                  {"p": 2, "reads_as": None, "label": "a", "box": None},
                                  {"p": 0.1, "reads_as": 3, "label": "a", "box": None},
                                  {"p": 0.1, "reads_as": None, "box": None},
                                  {"p": 0.1, "reads_as": None, "label": "a", "box": {"x": 1}},
                                  {"p": 0.1, "reads_as": None, "label": "a", "box": {**BOX, "x": True}},
                                  {"p": 0.1, "reads_as": None, "label": "a", "box": {**BOX, "w": float("nan")}},
                                  {"p": 0.1, "reads_as": None, "label": "a", "box": {**BOX, "h": float("inf")}}])
def test_a_malformed_mark_is_refused(layout, monkeypatch, tmp_path, mark):  # noqa: F811
    _root, _publish, remote = layout
    with pytest.raises(SystemExit, match="ex:a1"):
        quiz(remote, monkeypatch, "--suspects", marks(tmp_path / "m.json", {"ex:a1": mark}))


@pytest.mark.parametrize("order", ["1", -1, True])
def test_a_malformed_shape_order_is_refused(layout, monkeypatch, tmp_path, order):  # noqa: F811
    _root, _publish, remote = layout
    with pytest.raises(SystemExit, match="non-negative integer"):
        quiz(remote, monkeypatch, "--shapes", orders(tmp_path / "s.json", {"ex:a1": order}))


def test_a_dry_run_after_a_stopped_run_counts_what_d1_holds_and_keeps_nothing(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    shapes = orders(tmp_path / "s.json", {"ex:a1": 1})

    def stopped(database, file, stamp):
        remote.send(database, file, stamp)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        quiz(remote, monkeypatch, "--shapes", shapes, "--send", send=stopped)
    local = root / "out" / "atlas.sqlite"
    before = held(sqlite3.connect(local))
    quiz(remote, monkeypatch, "--shapes", shapes)
    # D1 holds the stopped run's part, so the same marks are nothing to send, and the local copy is as it was.
    assert "shapes\t1\t0\t0\t0\t0\n" in (root / "out" / "quiz-marks-report.txt").read_text()
    assert held(sqlite3.connect(local)) == before == {"suspects": [], "shapes": []}
    quiz(remote, monkeypatch, "--shapes", shapes, "--send")
    assert held(sqlite3.connect(local)) == held(remote.dbs["glyph-atlas-v3"])


def test_a_history_load_after_quiz_marks_leaves_them(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    crop = ids(root)
    cutover = {"unit_suspects": [("ex:a1", 0.9, "い", "あ", None)], "unit_shapes": [("ex:a1", 7)]}
    sources(root, **cutover)
    assert history(monkeypatch, root)[0] == 0
    load(publish, remote, monkeypatch)
    quiz(remote, monkeypatch, "--suspects", marks(tmp_path / "m.json", {"ex:b1": {"p": 0.2, "reads_as": None, "label": "う", "box": None}}),
         "--shapes", orders(tmp_path / "s.json", {"ex:b1": 0}), "--send")
    after = held(remote.dbs["glyph-atlas-v3"])
    # The history load of a later copy neither deletes the quiz's marks nor puts the cutover's back.
    for table in COLUMNS:
        (root / f"source-{table}.sqlite").unlink()
    sources(root, **cutover, favourites=[("user-1", "ex:a1", "2026-10-01T00:00:03Z")])
    assert history(monkeypatch, root)[0] == 0
    load(publish, remote, monkeypatch)
    assert remote.dbs["glyph-atlas-v3"].execute("SELECT count(*) FROM favourites").fetchone() == (1,)
    assert held(remote.dbs["glyph-atlas-v3"]) == after == {"suspects": [(crop["ex:b1"], 0.2, None, "う", None)],
                                                          "shapes": [(crop["ex:b1"], 0)]}
    assert held(sqlite3.connect(root / "out" / "atlas.sqlite")) == after


def test_agreed_crops_load_with_their_labels_and_leave_the_other_tables(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    db = remote.dbs["glyph-atlas-v3"]
    quiz(remote, monkeypatch, "--shapes", orders(tmp_path / "s.json", {"ex:a1": 1}), "--send")
    agreed = tmp_path / "agreed-marks.json"
    agreed.write_text(json.dumps({"agreed": {"ex:a1": {"label": "あ", "cut": 0}, "ex:b1": {"label": "い", "cut": 0},
                                             "ex:gone": {"label": "え", "cut": 0}}, "flagged": {}}))
    quiz(remote, monkeypatch, "--agreed", agreed, "--send")
    rows = lambda held: held.execute("SELECT crop, label FROM agreed ORDER BY crop").fetchall()
    assert rows(db) == sorted([(crop["ex:a1"], "あ"), (crop["ex:b1"], "い")])
    assert rows(sqlite3.connect(root / "out" / "atlas.sqlite")) == rows(db)
    assert held(db)["shapes"] == [(crop["ex:a1"], 1)]
    assert "1 agreed on crops the mirror lacks, left out" in (root / "out" / "quiz-marks-report.txt").read_text()
    # A later file replaces the table whole.
    agreed.write_text(json.dumps({"agreed": {"ex:b1": {"label": "い", "cut": 0}, "ex:a1": {"label": "あ", "cut": 1}}}))
    quiz(remote, monkeypatch, "--agreed", agreed, "--send")
    assert rows(db) == [(crop["ex:b1"], "い")]
    assert "1 agreed on crops cut again since, left out" in (root / "out" / "quiz-marks-report.txt").read_text()
    agreed.write_text(json.dumps({"agreed": {"ex:b1": {"label": "い"}}}))
    with pytest.raises(SystemExit, match="names the label and the cut"):
        quiz(remote, monkeypatch, "--agreed", agreed)


def test_flagged_crops_load_as_suspects_of_their_own_basis_beside_the_classifier_s(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    db = remote.dbs["glyph-atlas-v3"]
    rows = lambda held: held.execute("SELECT crop, p, reads_as, label, box, basis FROM suspects ORDER BY crop").fetchall()
    classifier = marks(tmp_path / "m.json", {"ex:a1": {"p": 0.2, "reads_as": None, "label": "あ", "box": None}})
    quiz(remote, monkeypatch, "--suspects", classifier, "--send")
    flagged = tmp_path / "agreed-marks.json"
    flagged.write_text(json.dumps({"agreed": {}, "flagged": {
        "ex:a1": {"label": "あ", "form": "𛀂", "cut": 0}, "ex:b1": {"label": "い", "form": "𛀆", "cut": 0},
        "ex:a2": {"label": "う", "form": "𛀋", "cut": 1}, "ex:gone": {"label": "え", "form": "𛀁", "cut": 0}}}))
    quiz(remote, monkeypatch, "--forms", flagged, "--send")
    both = sorted([(crop["ex:a1"], 0.2, None, "あ", None, None), (crop["ex:b1"], 0.0, "𛀆", "い", None, "form")])
    assert rows(db) == both
    assert rows(sqlite3.connect(root / "out" / "atlas.sqlite")) == both
    report = (root / "out" / "quiz-marks-report.txt").read_text()
    assert "forms\t1\t0\t1\t0\t1\n" in report
    for reason in ("the mirror lacks", "cut again since", "the classifier marks"):
        assert f"1 forms on crops {reason}, left out" in report
    # The classifier's marks replaced whole leave the neighbours' marks, and take a crop both name.
    quiz(remote, monkeypatch, "--suspects", marks(tmp_path / "n.json", {"ex:b1": {"p": 0.1, "reads_as": "え", "label": "い", "box": None}}),
         "--forms", flagged, "--send")
    assert rows(db) == sorted([(crop["ex:a1"], 0.0, "𛀂", "あ", None, "form"), (crop["ex:b1"], 0.1, "え", "い", None, None)])
    quiz(remote, monkeypatch, "--suspects", marks(tmp_path / "o.json", {}), "--send")
    quiz(remote, monkeypatch, "--forms", flagged, "--send")
    assert rows(db) == sorted([(crop["ex:a1"], 0.0, "𛀂", "あ", None, "form"), (crop["ex:b1"], 0.0, "𛀆", "い", None, "form")])
    quiz(remote, monkeypatch, "--suspects", classifier, "--send")
    assert rows(db) == sorted([(crop["ex:a1"], 0.2, None, "あ", None, None), (crop["ex:b1"], 0.0, "𛀆", "い", None, "form")])
    flagged.write_text(json.dumps({"flagged": {"ex:b1": {"label": "い", "form": "い", "cut": 0}}}))
    with pytest.raises(SystemExit, match="names its label, another form and the cut"):
        quiz(remote, monkeypatch, "--forms", flagged)


def test_doubtful_cuts_load_with_their_box_and_cut_beside_other_doubts(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    db = remote.dbs["glyph-atlas-v3"]
    rows = lambda held: held.execute("SELECT crop, p, reads_as, label, box, basis FROM suspects ORDER BY crop").fetchall()
    path = tmp_path / "cuts.json"
    path.write_text(json.dumps({"method": "cut-doubt-v1", "suspects": {
        "ex:a1": {"p": 0.7, "reads_as": None, "label": "あ", "box": BOX, "cut": 0},
        "ex:b1": {"p": 0.8, "reads_as": None, "label": "う", "box": BOX, "cut": 1},
        "ex:a2": {"p": 0.9, "reads_as": None, "label": "い", "box": BOX, "cut": 0},
        "ex:gone": {"p": 0.6, "reads_as": None, "label": "え", "box": BOX, "cut": 0}}}))
    quiz(remote, monkeypatch, "--cuts", path, "--send")
    cut_box = json.dumps(BOX, sort_keys=True)
    assert rows(db) == sorted([(crop["ex:a1"], 0.7, None, "あ", cut_box, "cut"),
                               (crop["ex:a2"], 0.9, None, "い", cut_box, "cut")])
    assert rows(sqlite3.connect(root / "out" / "atlas.sqlite")) == rows(db)
    report = (root / "out" / "quiz-marks-report.txt").read_text()
    for reason in ("the mirror lacks", "cut again since"):
        assert f"1 cuts on crops {reason}, left out" in report
    # The classifier takes a crop it names; the other cut doubts stay.
    classifier = marks(tmp_path / "m.json", {"ex:a2": {"p": 0.2, "reads_as": None, "label": "い", "box": None}})
    quiz(remote, monkeypatch, "--suspects", classifier, "--cuts", path, "--send")
    assert rows(db) == sorted([(crop["ex:a1"], 0.7, None, "あ", cut_box, "cut"),
                               (crop["ex:a2"], 0.2, None, "い", None, None)])
    assert "1 cuts on crops another doubt holds it, left out" in (root / "out" / "quiz-marks-report.txt").read_text()
    # A later cuts file replaces the cut doubts alone.
    path.write_text(json.dumps({"suspects": {"ex:b1": {"p": 0.8, "reads_as": None, "label": "う", "box": BOX, "cut": 0}}}))
    quiz(remote, monkeypatch, "--cuts", path, "--send")
    assert rows(db) == sorted([(crop["ex:b1"], 0.8, None, "う", cut_box, "cut"),
                               (crop["ex:a2"], 0.2, None, "い", None, None)])


@pytest.mark.parametrize("mark", [{"p": 2, "reads_as": None, "label": "あ", "box": BOX, "cut": 0},
                                  {"p": 0.1, "reads_as": "い", "label": "あ", "box": BOX, "cut": 0},
                                  {"p": 0.1, "reads_as": None, "label": "あ", "cut": 0},
                                  {"p": 0.1, "reads_as": None, "label": "", "box": BOX, "cut": 0},
                                  {"p": 0.1, "reads_as": None, "label": "あ", "box": BOX, "cut": True}])
def test_a_malformed_cut_mark_is_refused(layout, monkeypatch, tmp_path, mark):  # noqa: F811
    _root, _publish, remote = layout
    path = tmp_path / "cuts.json"
    path.write_text(json.dumps({"suspects": {"ex:a1": mark}}))
    with pytest.raises(SystemExit, match="ex:a1"):
        quiz(remote, monkeypatch, "--cuts", path)


def test_cut_marks_need_the_trigger_that_drops_them_on_a_recut(layout, monkeypatch, tmp_path):  # noqa: F811
    _root, _publish, remote = layout
    path = tmp_path / "cuts.json"
    path.write_text(json.dumps({"suspects": {"ex:a1": {"p": 0.5, "reads_as": None, "label": "あ", "box": BOX, "cut": 0}}}))
    remote.dbs["glyph-atlas-v3"].execute("DROP TRIGGER suspects_cut")
    with pytest.raises(SystemExit, match="0052_suspect_cut"):
        quiz(remote, monkeypatch, "--cuts", path)


def test_a_form_doubt_holds_its_crop_against_the_cut_doubt(layout, monkeypatch, tmp_path):  # noqa: F811
    root, _publish, remote = layout
    crop = ids(root)
    db = remote.dbs["glyph-atlas-v3"]
    forms = tmp_path / "agreed-marks.json"
    forms.write_text(json.dumps({"agreed": {}, "flagged": {"ex:a1": {"label": "あ", "form": "𛀂", "cut": 0}}}))
    quiz(remote, monkeypatch, "--forms", forms, "--send")
    cuts = tmp_path / "cuts.json"
    cuts.write_text(json.dumps({"suspects": {
        "ex:a1": {"p": 0.7, "reads_as": None, "label": "あ", "box": BOX, "cut": 0},
        "ex:b1": {"p": 0.8, "reads_as": None, "label": "う", "box": BOX, "cut": 0}}}))
    quiz(remote, monkeypatch, "--cuts", cuts, "--send")
    rows = db.execute("SELECT crop, p, reads_as, label, box, basis FROM suspects ORDER BY crop").fetchall()
    assert rows == sorted([(crop["ex:a1"], 0.0, "𛀂", "あ", None, "form"),
                           (crop["ex:b1"], 0.8, None, "う", json.dumps(BOX, sort_keys=True), "cut")])
    assert "1 cuts on crops another doubt holds it, left out" in (root / "out" / "quiz-marks-report.txt").read_text()
