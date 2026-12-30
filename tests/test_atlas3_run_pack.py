"""The Worker reads this same fixture to check the binary contract."""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/atlas3"))
import run_pack
import static_runs


def sample():
    db = sqlite3.connect(":memory:", uri=True)
    db.executescript("""
        CREATE TABLE runs(size,graphemes,hand,shuffle,first,second,third,book);
        CREATE TABLE run_written(crop INTEGER PRIMARY KEY,char);
    """)
    # Non-consecutive IDs and a storage boundary, with a terminal page that
    # has only incoming edges. The final pair is a link without a searchable key.
    ids = [(30000 + min(i, 2)) * run_pack.PAGE + 40 - i for i in range(12)]
    ids[-1] += run_pack.PAGE
    db.execute("INSERT INTO run_written VALUES(?,?)", (ids[1], "學"))
    for i, first in enumerate(ids[:-1]):
        for size in (2, 3):
            if i + size > len(ids):
                continue
            key = "大学衍義甲乙丙丁戊己庚辛"[i:i + size] if i + size < len(ids) else ""
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)", (
                size, key, 1, run_pack.shuffle(first), first, ids[i + 1], ids[i + 2] if size == 3 else None, 17))
    db.commit()
    return db


def test_build_and_overlay(tmp_path):
    db = sample()
    pack = run_pack.build(db, tmp_path)
    assert pack == run_pack.build(db, tmp_path)
    assert pack["postings"] == 19 and pack["edges"] == 11
    path = tmp_path / "delta.sqlite"
    with sqlite3.connect(path) as delta:
        delta.executescript(static_runs.SCHEMA)
        row = db.execute("SELECT first,size FROM runs WHERE graphemes='大学'").fetchone()
        delta.execute("INSERT INTO replacements(first,size) VALUES(?,?)", row)
    changed = run_pack.build(db, tmp_path, path)
    assert changed["postings"] == 18 and changed["edges"] == 10


def test_overlay_forms_keep_nested_ids_and_variation_selectors_together():
    assert run_pack.characters("か⿰亻木") == ["か", "⿰亻木"]
    assert run_pack.characters("⿱宀⿱丆皿天\U000e0100") == ["⿱宀⿱丆皿", "天\U000e0100"]


def test_bad_data_does_not_produce_a_pack(tmp_path):
    import pytest

    db = sample()
    db.execute("INSERT INTO runs SELECT * FROM runs WHERE graphemes='大学'")
    with pytest.raises(ValueError, match="branching"):
        run_pack.build(db, tmp_path)
    assert not list(tmp_path.iterdir())


if __name__ == "__main__":
    print(json.dumps(run_pack.build(sample(), Path(sys.argv[1]))))
