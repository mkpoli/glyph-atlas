import gzip
import importlib
import json
import sqlite3
import subprocess

import pytest
from test_atlas3_publish import catalogue, layout, run, unit  # noqa: F401 -- the fixture


@pytest.fixture
def unlisted():
    return importlib.import_module("unlisted")


def site(folder, books):
    """Published books as {key: [entries]}, one storage page each."""
    atlas = sqlite3.connect(":memory:")
    atlas.executescript("CREATE TABLE books(id INTEGER, key TEXT); CREATE TABLE pages(id INTEGER, book INTEGER, rev INTEGER);")
    for number, (key, entries) in enumerate(books.items(), 1):
        atlas.execute("INSERT INTO books VALUES(?,?)", (number, key))
        atlas.execute("INSERT INTO pages VALUES(?,?,1)", (number, number))
        (folder / f"{number}-1.json.gz").write_bytes(gzip.compress(json.dumps({"crops": entries}).encode()))
    return atlas


def glyph(slot, **more):
    return {"slot": slot, "id": f"g{slot}", "record_place": ["packs/a.bin", slot, 1], **more}


def page_list(*numbers):
    return {"pages": [{"units": [[number, 0, 0, 1, 1, "line"] for number in numbers]}]}


CUT = {"box": {"x": 0, "y": 0, "w": 1, "h": 1}, "source": {"page_id": "book:1:1"}}


def test_characters_of_a_page_in_no_list_are_counted_by_book(unlisted, tmp_path):
    atlas = site(tmp_path, {
        "book:1": [glyph(0), glyph(1), glyph(2, retired=True), {"slot": 3, "id": "reviewed on its own page"}],
        "book:2": [glyph(0)],
        "whole": [glyph(0)],
    })
    lists = [page_list((1 << 24) + 0), page_list((3 << 24) + 0)]
    assert unlisted.unlisted(atlas, tmp_path, lists, record=lambda place: CUT) == {"book": (2, 3)}
    assert unlisted.unlisted(atlas, tmp_path, lists, {"whole"}, record=lambda place: CUT) == {}


def test_a_volume_may_list_a_character_of_another(unlisted, tmp_path):
    atlas = site(tmp_path, {"book:1": [glyph(0)], "book:2": []})
    assert unlisted.unlisted(atlas, tmp_path, [page_list(), page_list(1 << 24)], record=lambda place: CUT) == {}


def test_loose_pictures_are_no_gap(unlisted, tmp_path):
    atlas = site(tmp_path, {"loose": [glyph(0)]})
    assert unlisted.unlisted(atlas, tmp_path, [], record=lambda place: {"box": None, "source": {"page_id": ""}}) == {}


def test_a_failed_check_does_not_fail_the_publish(unlisted, tmp_path, monkeypatch, capsys):
    atlas = site(tmp_path, {"book:1": [glyph(0)]})
    (tmp_path / "run" / "pages").mkdir(parents=True)
    (tmp_path / "run" / "pages" / "1-1.json.gz").touch()

    def refuse(*args):
        raise subprocess.CalledProcessError(1, "rclone")
    monkeypatch.setattr(unlisted, "survey", refuse)
    unlisted.warn(atlas, [tmp_path / "run"])
    assert "could not be checked" in capsys.readouterr().out


def test_a_publish_checks_the_books_it_touched(layout, monkeypatch, capsys):  # noqa: F811
    root, publish, _ = layout
    asked = []
    monkeypatch.setattr(publish.unlisted, "survey", lambda atlas, books: asked.append(books) or {"book:a": (1, 2)})
    run(publish, monkeypatch, catalogue(root / "new.sqlite", [unit("ex:a1", "hl:p1", {"x": 0, "y": 0, "w": 10, "h": 10}, "が")]))
    assert asked == [{"book:a"}]
    assert "WARNING: book:a: 1 of 2 published characters stand in no page list" in capsys.readouterr().out
