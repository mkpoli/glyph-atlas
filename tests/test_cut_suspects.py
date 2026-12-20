import gzip
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from glyph_atlas.review import cut_suspects as cs


def test_ink_mask_keeps_the_dark_writing():
    gray = np.full((20, 20), 255, dtype=np.uint8)
    gray[5:8, 5:8] = 0
    assert cs.ink_mask(gray).sum() == 9


def test_box_features_see_ink_crossing_an_edge():
    mask = np.zeros((60, 60), bool)
    box = {"x": 10, "y": 10, "w": 20, "h": 20}
    # Ink crossing the right edge (x = 30) and a little inside the box.
    mask[12:28, 28:34] = True
    f = cs.box_features(mask, box)
    assert f["lr"] > 0 and f["fill"] > 0 and f["edge"] >= f["lr"]
    assert 0 <= f["cx"] <= 0.5 and 0 <= f["cy"] <= 0.5 and f["side"] > 0
    assert cs.box_features(mask, {"x": 100, "y": 100, "w": 3, "h": 3}) is None


def test_geometry_reads_overlap_and_size_against_the_page():
    entries = [{"slot": 1, "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
               {"slot": 2, "box": {"x": 0, "y": 20, "w": 10, "h": 10}},
               {"slot": 3, "box": {"x": 0, "y": 40, "w": 10, "h": 10}},
               {"slot": 4, "box": {"x": 2, "y": 3, "w": 40, "h": 5}}]
    found = cs.geometry(entries)
    assert set(found) == {1, 2, 3, 4}
    assert found[4]["overlap"] > 0.2 and found[4]["w"] > found[1]["w"] and found[4]["near"] < 1
    shifted = cs.geometry([{"slot": 1, "box": {"x": 50, "y": 0, "w": 40, "h": 30}},
                           {"slot": 2, "box": {"x": 50, "y": 40, "w": 40, "h": 30}},
                           {"slot": 3, "box": {"x": 50, "y": 80, "w": 40, "h": 30}},
                           {"slot": 4, "box": {"x": 200, "y": 80, "w": 40, "h": 30}}])
    assert shifted[4]["dx"] > 1 and shifted[4]["near"] != 1
    assert cs.geometry(entries[:2]) == {}


def test_the_model_marks_the_score_that_keeps_its_recall():
    rows = [({"a": 0.0, "b": 0.0}, False)] * 20 + [({"a": 3.0, "b": 2.0}, True)] * 10
    model = cs.fit(rows, ["a", "b"])
    assert model["report"]["auc"] == 1.0 and model["report"]["n"] == 30 and model["report"]["bad"] == 10
    assert model["report"]["precision"] == 1.0 and model["report"]["recall"] >= 0.9
    assert cs.probability(model, {"a": 3.0, "b": 2.0}) > cs.probability(model, {"a": 0.0, "b": 0.0})
    assert 0 <= model["mark"] <= 1
    with pytest.raises(ValueError):
        cs.fit([({"a": 0.0}, False)] * 5, ["a"])
    # Five bad cuts: linear interpolation would put the mark between the two lowest and keep 4 of 5.
    small = [({"a": float(n)}, False) for n in range(20)] + [({"a": 20.0 + n}, True) for n in range(5)]
    assert cs.fit(small, ["a"])["report"]["recall"] >= 0.9


def page_database(root: Path):
    atlas = sqlite3.connect(root / "atlas.sqlite")
    atlas.executescript("""
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT, title TEXT);
        CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, book INTEGER, rev INTEGER, next_slot INTEGER DEFAULT 0);
        CREATE TABLE crops(id INTEGER PRIMARY KEY, kind INTEGER, book INTEGER, char INTEGER, state INTEGER,
                           quiz INTEGER, cut INTEGER, revision INTEGER DEFAULT 0);
        CREATE TABLE codes(field TEXT, code INTEGER, key TEXT, PRIMARY KEY(field, code));
        CREATE TABLE events(id INTEGER PRIMARY KEY, crop INTEGER, revision INTEGER, issue INTEGER,
                            kept_issue INTEGER);
        INSERT INTO books VALUES(1, 'bk:1', 'book one');
        INSERT INTO graphemes VALUES(1, 'あ');
        INSERT INTO codes VALUES('issue', 2, 'crop');
    """)
    mirror = sqlite3.connect(root / "mirror.sqlite")
    mirror.execute("CREATE TABLE ids(id INTEGER PRIMARY KEY, text TEXT)")
    pages = root / "pages"
    pages.mkdir()
    boxes = [{"x": 50, "y": 20 + slot * 40, "w": 40, "h": 30} for slot in range(4)]
    for number in range(10):
        pid = 101 + number
        atlas.execute("INSERT INTO pages(id, book, rev) VALUES(?, 1, 0)", (pid,))
        entries = []
        for slot in range(4):
            cid = (pid << 24) | slot
            entries.append({"slot": slot, "box": boxes[slot]})
            atlas.execute("INSERT INTO crops(id, kind, book, char, state, quiz, cut) VALUES(?, 0, 1, 1, ?, ?, 0)",
                          (cid, 1 if number < 5 else (2 if slot == 0 else 0), 0 if number == 9 and slot == 3 else 1))
            mirror.execute("INSERT INTO ids(id, text) VALUES(?, ?)", (cid, f"ex:{cid}"))
        if number >= 5:
            cid = (pid << 24)
            atlas.execute("INSERT INTO events(crop, revision, issue, kept_issue) VALUES(?, 1, ?, ?)",
                          (cid, 0 if number == 5 else 2, 2 if number == 5 else None))
        body = {"page": {"width": 200, "height": 200}, "crops": entries}
        (pages / f"{pid}-0.json.gz").write_bytes(gzip.compress(json.dumps(body).encode()))
    atlas.commit()
    mirror.commit()
    return atlas, mirror, pages


def test_pending_crops_that_look_like_the_flagged_cuts_are_marked(monkeypatch, tmp_path):
    atlas, _mirror, pages = page_database(tmp_path)
    good = np.full((200, 200), 255, dtype=np.uint8)
    bad = good.copy()
    for slot in range(4):
        y = 20 + slot * 40
        bad[y:y + 30, 49:52] = 0
        bad[y:y + 30, 88:91] = 0
    monkeypatch.setattr(cs, "page_scan", lambda pid, page, scans: bad if pid >= 106 else good)
    result = cs.run(["bk:1"], atlas=tmp_path / "atlas.sqlite", mirror=tmp_path / "mirror.sqlite",
                    pages=pages, scans=tmp_path / "scans", workers=1)
    assert result["reports"]["crops"] == 40
    assert result["reports"]["reviewed"] == {"bad": 5, "good": 20}
    # Three pending crops on each bad page, less the one withheld from rounds.
    assert result["reports"]["scored"] == 14 and result["reports"]["marked"] == 14
    assert result["reports"]["full"]["auc"] == 1.0
    pending = {f"ex:{((106 + number) << 24) | slot}" for number in range(5) for slot in (1, 2, 3)
               if not (number == 4 and slot == 3)}
    assert set(result["suspects"]) == pending
    mark = result["suspects"][next(iter(pending))]
    assert mark["reads_as"] is None and mark["label"] == "あ" and mark["cut"] == 0 and mark["p"] > 0.5
    assert sorted(mark["box"]) == ["h", "w", "x", "y"]
    with pytest.raises(ValueError):
        cs.book_ids(atlas, ["bk:missing"])
