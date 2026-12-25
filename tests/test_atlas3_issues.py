import importlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from test_atlas3_publish import crops, ids, layout, run  # noqa: F401 -- the fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "atlas3"))
issues = importlib.import_module("issues")


def write(tmp_path, name, entries):
    (tmp_path / f"{name}.json").write_text(json.dumps(entries))
    issues.main([str(tmp_path / f"{name}.json"), str(tmp_path / f"{name}.sqlite")])
    return tmp_path / f"{name}.sqlite"


def code(remote, field, key):
    return remote.query("glyph-atlas-v3", f"SELECT code FROM codes WHERE field='{field}' AND key='{key}'")[0]["code"]


def tally(db, kind=0):
    """The tally's cells of a kind, as {cell: n}, its empty cells left out."""
    return {tuple(r[:-1]): r[-1] for r in db.execute(
        "SELECT kind,char,family,book,production,style,state,quiz,decade,sum(n) FROM tally WHERE kind=? GROUP BY 1,2,3,4,5,6,7,8,9",
        (kind,)) if r[-1]}


def cells(db, kind=0):
    """The crops of a kind counted by their tally cells, as {cell: n}."""
    return {tuple(r[:-1]): r[-1] for r in db.execute(
        "SELECT kind,coalesce(char,-1),coalesce(family,-1),book,coalesce(production,-1),coalesce(style,-1),state,quiz,"
        "coalesce((year-CASE WHEN year<0 THEN 9 ELSE 0 END)/10*10,-1),count(*) FROM crops WHERE kind=? GROUP BY 1,2,3,4,5,6,7,8,9",
        (kind,))}


def delta(a, b):
    return {k: b.get(k, 0) - a.get(k, 0) for k in a.keys() | b.keys() if b.get(k, 0) != a.get(k, 0)}


def test_the_writer_takes_only_an_issue_a_crop_is_flagged_with_as_it_stands():
    assert issues.rows([{"id": "ex:a1", "character": "あ", "issue": "crop"}]) == [("ex:a1", "あ", "crop", None)]
    for bad in ({"id": "ex:a1", "character": "あ", "issue": "character"}, {"id": "ex:a1", "character": "U+3042", "issue": "crop"},
                {"id": "ex:a1", "character": "", "issue": "crop"}):
        with pytest.raises(ValueError):
            issues.rows([bad])
    with pytest.raises(ValueError):
        issues.rows([{"id": "ex:a1", "character": "あ", "issue": "crop"}] * 2)
    assert issues.rows([{"id": "ex:a1", "character": None, "issue": "blank"}]) == [("ex:a1", None, "blank", None)]
    with pytest.raises(ValueError):
        issues.rows([{"id": "ex:a1", "character": None, "issue": "crop"}])


def test_a_pending_collected_crop_is_flagged_with_its_issue_once(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    site, local = remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")
    before_site, before_local = (tally(site), cells(site)), (tally(local), cells(local))
    a1, b1 = ids(root)["ex:a1"], ids(root)["ex:b1"]
    path = write(tmp_path, "i", [{"id": "ex:b1", "character": "う", "issue": "merged"}, {"id": "ex:a1", "character": "あ", "issue": "crop"},
                                 {"id": "ex:a2", "character": "い", "issue": "crop"}, {"id": "codh:g1", "character": "が", "issue": "crop"},
                                 {"id": "ex:zz", "character": "え", "issue": "crop"}])
    run(publish, monkeypatch, path)
    flagged = code(remote, "state", "flagged")
    after = crops(remote)
    assert (after[a1]["state"], after[a1]["revision"]) == (flagged, 1) and (after[b1]["state"], after[b1]["revision"]) == (flagged, 1)
    events = remote.query("glyph-atlas-v3", "SELECT e.crop, e.revision, k.key AS kind, e.state, i.key AS issue, e.label = e.shown AS same, "
                          "e.was_state, a.key AS actor, s.key AS submission FROM events e JOIN codes k ON k.field='kind' AND k.code=e.kind "
                          "JOIN codes i ON i.field='issue' AND i.code=e.issue JOIN actors a ON a.id=e.actor "
                          "JOIN submissions s ON s.id=e.submission ORDER BY e.id")
    assert [(e["crop"], e["revision"], e["kind"], e["state"], e["issue"], e["same"], e["was_state"], e["actor"]) for e in events] == [
        (b1, 1, "flag", flagged, "merged", 1, 0, "publish"), (a1, 1, "flag", flagged, "crop", 1, 0, "publish")]
    assert events[0]["submission"].endswith(":issue:0") and events[1]["submission"].endswith(":issue:1")
    requests = [json.loads(r["request"]) for r in remote.query("glyph-atlas-v3", "SELECT request FROM submissions ORDER BY id")]
    assert [(r["target"], r["input"]["finding"], [g["id"] for g in r["input"]["glyphs"]]) for r in requests] == [
        ("@flags", "merged", ["ex:b1"]), ("@flags", "crop", ["ex:a1"])]
    assert remote.query("glyph-atlas-v3", "SELECT crop, state FROM reviews ORDER BY crop") == sorted(
        [{"crop": a1, "state": flagged}, {"crop": b1, "state": flagged}], key=lambda r: r["crop"])
    # The tally moved exactly as the crops' cells did, in D1 and in the local copy.
    assert delta(before_site[0], tally(site)) == delta(before_site[1], cells(site))
    assert delta(before_local[0], tally(local)) == delta(before_local[1], cells(local))
    assert local.execute("SELECT state, revision FROM crops WHERE id=?", (a1,)).fetchone() == (flagged, 1)
    assert local.execute("SELECT count(*) FROM events").fetchone() == (2,)
    run_dir = max((root / "out" / "publish").glob("*-i"))
    report = json.loads((run_dir / "flags.json").read_text())
    del report["at"]
    assert report == {"flagged": ["ex:b1", "ex:a1"], "reviewed": ["ex:a2"], "held": ["codh:g1"], "missing": ["ex:zz"]}
    assert json.loads((run_dir / "flags-outcome.json").read_text()) == {"flagged": ["ex:b1", "ex:a1"], "refused": []}
    sent = remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports")[0]["n"]
    run(publish, monkeypatch, write(tmp_path, "again", [{"id": "ex:a1", "character": "あ", "issue": "crop"}]))
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM imports")[0]["n"] == sent
    assert crops(remote)[a1]["revision"] == 1


def test_a_crop_the_site_shows_under_another_character_is_left_as_it_is(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "ex:a1", "character": "い", "issue": "crop"}]))
    assert crops(remote)[ids(root)["ex:a1"]]["revision"] == 0
    report = json.loads((max((root / "out" / "publish").glob("*-i")) / "flags.json").read_text())
    assert report["changed"] == ["ex:a1"] and "flagged" not in report


def test_a_crop_reviewed_after_it_was_read_keeps_the_sites_review(layout, monkeypatch, tmp_path, capsys):  # noqa: F811
    root, publish, remote = layout
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    before = tally(local), cells(local)
    a1 = ids(root)["ex:a1"]
    site, send = remote.dbs["glyph-atlas-v3"], publish.send

    def review_first(database, file, stamp):
        if database == "glyph-atlas-v3":
            site.execute("UPDATE crops SET state=1, revision=1 WHERE id=?", (a1,))
            site.commit()
        return send(database, file, stamp)
    monkeypatch.setattr(publish, "send", review_first)
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "ex:a1", "character": "あ", "issue": "crop"}]))
    assert (crops(remote)[a1]["state"], crops(remote)[a1]["revision"]) == (1, 1)
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM events")[0]["n"] == 0
    assert remote.query("glyph-atlas-v3", "SELECT count(*) AS n FROM submissions")[0]["n"] == 0
    assert "flags: 0 flagged, 1 refused by D1" in capsys.readouterr().out
    assert local.execute("SELECT state, revision FROM crops WHERE id=?", (a1,)).fetchone() == (1, 1)
    assert delta(before[0], tally(local)) == delta(before[1], cells(local))


def test_a_crop_a_round_showed_and_left_is_flagged(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    a1 = ids(root)["ex:a1"]
    site = remote.dbs["glyph-atlas-v3"]
    site.execute("UPDATE crops SET state=?, revision=1 WHERE id=?", (code(remote, "state", "seen"), a1))
    site.commit()
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "ex:a1", "character": "あ", "issue": "crop"}]))
    assert (crops(remote)[a1]["state"], crops(remote)[a1]["revision"]) == (code(remote, "state", "flagged"), 2)
    assert remote.query("glyph-atlas-v3", "SELECT was_state FROM events") == [{"was_state": code(remote, "state", "seen")}]


def test_flag_events_are_read_back_under_the_local_copys_own_ids(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    site = remote.dbs["glyph-atlas-v3"]
    a1, a2 = ids(root)["ex:a1"], ids(root)["ex:a2"]
    # D1 and the local copy have numbered their actors, submissions and events separately: the local
    # copy holds another crop's event under id 1000, which is the id D1 gives this publish's flag; D1's
    # actor and submission numbers have moved past the local copy's.
    local.execute("INSERT INTO events(id, crop, revision, cut, gen, actor, submission, at, kind) VALUES(1000, ?, 1, 0, 0, 1, 1, 0, 1)", (a2,))
    local.commit()
    site.execute("INSERT INTO events(id, crop, revision, cut, gen, actor, submission, at, kind) VALUES(999, ?, 1, 0, 0, 1, 1, 0, 1)", (a2,))
    site.execute("INSERT INTO actors(id, key, user, via, at) VALUES(665, 'publish', NULL, 'publish', 0)")
    site.execute("INSERT INTO actors(id, key, user, via, at) VALUES(666, 'reviewer', NULL, 'site', 0)")
    site.execute("INSERT INTO submissions(id, key, actor, request, response, at) VALUES(777, 'site:1', 666, '{}', '{}', 0)")
    site.commit()
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "ex:a1", "character": "あ", "issue": "crop"}]))
    actor = dict(local.execute("SELECT key, id FROM actors"))
    events = local.execute("SELECT id, crop, actor, submission, state FROM events ORDER BY id").fetchall()
    assert len(events) == 2
    assert events[0][0] == 1000 and events[0][1] == a2
    assert events[1][1] == a1 and events[1][2] == actor["publish"] and events[1][4] == code(remote, "state", "flagged")
    key = local.execute("SELECT key FROM submissions WHERE id=?", (events[1][3],)).fetchone()[0]
    assert key.startswith("publish:") and key.endswith(":issue:0")
    assert local.execute("SELECT count(*) FROM actors WHERE key='publish'").fetchone() == (1,)


def test_an_unlabelled_crop_is_marked_blank_and_a_labelled_one_is_not_under_it(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    a1, b1 = ids(root)["ex:a1"], ids(root)["ex:b1"]
    site, local = remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")
    for db in (site, local):
        db.execute("UPDATE crops SET char=NULL WHERE id=?", (a1,))
        db.execute("DELETE FROM tally")
        db.execute(f"INSERT INTO tally SELECT (SELECT gen FROM generation WHERE id=0),{publish.TALLY_CELL},count(*) FROM crops c "
                   "GROUP BY 1,2,3,4,5,6,7,8,9,10")
        db.commit()
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "ex:a1", "character": None, "issue": "blank", "note": "Empty page, it's bare."},
                                                    {"id": "ex:b1", "character": None, "issue": "blank"}]))
    flagged = code(remote, "state", "flagged")
    after = crops(remote)
    assert (after[a1]["state"], after[a1]["revision"], after[a1]["char"], after[a1]["quiz"]) == (flagged, 1, None, 0)
    assert after[b1]["revision"] == 0
    assert remote.query("glyph-atlas-v3", "SELECT e.crop, i.key AS issue, e.label, e.shown, e.note FROM events e JOIN codes i "
                        "ON i.field='issue' AND i.code=e.issue") == [{"crop": a1, "issue": "blank", "label": None, "shown": None,
                                                                "note": "Empty page, it's bare."}]
    assert tally(site) == cells(site) and tally(local) == cells(local)


def test_a_corpus_crop_is_marked_blank_with_its_row_and_takes_no_other_issue(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    site, local = remote.dbs["glyph-atlas-v3"], sqlite3.connect(root / "out" / "atlas.sqlite")
    g1, flagged = ids(root)["codh:g1"], code(remote, "state", "flagged")
    # Unreviewed and named by nothing yet, in D1 and in the local copy.
    for db in (site, local):
        db.execute("UPDATE crops SET state=0, revision=0 WHERE id=?", (g1,))
        db.execute("DELETE FROM corpus_rows WHERE crop=?", (g1,))
        db.commit()
    before_site, before_local = (tally(site, 1), cells(site, 1)), (tally(local, 1), cells(local, 1))
    run(publish, monkeypatch, write(tmp_path, "other", [{"id": "codh:g1", "character": "か", "issue": "crop"}]))
    assert crops(remote)[g1]["revision"] == 0
    run(publish, monkeypatch, write(tmp_path, "i", [{"id": "codh:g1", "character": "か", "issue": "blank", "note": "A colour card."}]))
    after = crops(remote)[g1]
    assert (after["state"], after["revision"], after["quiz"]) == (flagged, 1, 0)
    assert remote.query("glyph-atlas-v3", f"SELECT count(*) AS n FROM corpus_rows WHERE crop={g1}") == [{"n": 1}]
    assert local.execute("SELECT count(*) FROM corpus_rows WHERE crop=?", (g1,)).fetchone() == (1,)
    assert delta(before_site[0], tally(site, 1)) == delta(before_site[1], cells(site, 1))
    assert delta(before_local[0], tally(local, 1)) == delta(before_local[1], cells(local, 1))
