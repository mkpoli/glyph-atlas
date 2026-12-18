"""Unit tests for the Open Guji book-text importer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from glyph_atlas import tables
from glyph_atlas.importers.open_guji import image_url, import_open_guji, lane_of, read_cell, segments
from glyph_atlas.schema import Classification, Document, Line, LineRole, Page, ReviewState, Unit, UnitKind

SHA = "ab" + "0" * 62


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _book(repo: Path, *, proofing: bool) -> None:
    entry = repo / "Book/x/y/z/bk0000xyz0"
    _write(entry / "manifest.json", {"id": "bk0000xyz0", "versions": [
        {"key": "wyg-cd", "kind": "transcription", "is_original": False},
        {"key": "default", "kind": "self_collated", "is_original": True, "quality": "rough", "source_name": "測試本"},
    ]})
    _write(entry / "default/index.json", {"chapters": [
        {"n": 1, "file": "01", "title": "卷一", "char_file": "01.char.json", "cord_file": "01.cord.json",
         "text_version": "0.1.0", "proofing": proofing},
        {"n": 2, "file": "02", "title": "卷二", "char_file": "02.char.json", "text_version": "0.1.0"},
    ]})
    cells = [
        {"a": "1:1:1", "c": "欽", "u": 1},
        {"a": "1:1:2", "c": "□", "u": 2, "lacuna": True},
        {"a": "1:1:3", "c": "\U0010c000", "u": 3, "zi": "⿰王旦"},
        {"a": "1:1:4a", "c": "兩", "u": 4},
        {"a": "1:1:4b", "c": "採", "u": 5},
        {"a": "1:1:5", "c": "定", "u": 6},
        {"a": "1:1:6", "c": "書", "u": 7},
    ]
    _write(entry / "default/01.char.json", {"book_id": "bk0000xyz0", "volume": 1, "pages": [
        {"page": 1, "columns": [{"col": 1, "cells": cells}, {"col": 2, "kind": "blank", "cells": []}]},
    ]})
    _write(entry / "default/01.cord.json", {"book_id": "bk0000xyz0", "volume": 1, "pages": [
        {"page": 1, "image": {"width": 400, "height": 600, "sha256": SHA},
         "canvas": {"id": "https://data.openguji.com/iiif/bk0000xyz0/canvas/01/0001"},
         "cells": [
             {"a": "1:1:1", "box": [300, 10, 40, 40]},
             {"a": "1:1:2", "box": [300, 60, 40, 40]},
             {"a": "1:1:3", "box": [300, 110, 40, 40]},
             {"a": "1:1:4a", "box": [320, 160, 20, 20]},
             {"a": "1:1:4b", "box": [300, 160, 20, 20]},
             {"a": "1:1:5", "box": [300, 190, 40, 40]},
         ]},
    ]})


def _source(path: Path) -> Path:
    path.write_text(yaml.safe_dump({
        "id": "open-guji", "prefix": "og", "licence": "CC-BY-SA-4.0", "publisher": "開源古籍項目組",
        "attribution": "開源古籍 book-text", "origin": "china", "register": "kanbun",
        "books": {"bk0000xyz0": {"short_id": "test-book", "title": "測試書", "holder": "某館",
                                 "production": "printed/woodblock", "genre": ["other"]}},
    }, allow_unicode=True), encoding="utf-8")
    return path


def _run(tmp_path: Path, *, proofing: bool) -> tuple[dict, list[Unit], list[Line], list[Page], list[Document]]:
    repo = tmp_path / "book-text"
    _book(repo, proofing=proofing)
    out = tmp_path / "out"
    stats = import_open_guji(repo, _source(tmp_path / "open-guji.yaml"), out)
    return (
        stats,
        tables.read(out / "units.parquet", Unit),
        tables.read(out / "lines.parquet", Line),
        tables.read(out / "pages.parquet", Page),
        tables.read(out / "documents.parquet", Document),
    )


def test_cells_become_units_keyed_by_permanent_number(tmp_path: Path) -> None:
    stats, units, _, pages, documents = _run(tmp_path, proofing=True)
    assert sorted(u.id for u in units) == [f"og:test-book:01:{n}" for n in range(1, 7)]
    assert stats["units"] == 6 and stats["cells_without_box"] == 1
    assert pages[0].image == image_url(SHA) == f"https://blob.open-guji.com/sha256/ab/{SHA}.png"
    assert pages[0].sha256 == SHA and (pages[0].width, pages[0].height) == (400, 600)
    assert documents[0].text_rights.licence == "CC-BY-SA-4.0"
    assert documents[0].image_rights.licence == "PD"


def test_flags_keep_cuts_unlabelled(tmp_path: Path) -> None:
    _, units, _, _, _ = _run(tmp_path, proofing=True)
    by_u = {u.upstream["u"]: u for u in units}
    assert by_u["1"].unicode == "U+6B3D" and by_u["1"].classification is Classification.IDENTIFIED
    assert by_u["2"].unicode is None and by_u["2"].text_source is None
    assert by_u["2"].meta["source_damage"]["unrecoverable"] is True
    assert by_u["3"].unicode is None and by_u["3"].text_source is None
    assert by_u["3"].meta["og_zi"] == "⿰王旦" and by_u["3"].meta["og_pua"] == "U+10C000"


@pytest.mark.parametrize(("cell", "text", "kind"), [
    ({"c": "□", "fig": "f1"}, None, UnitKind.CHAR),
    ({"c": "□", "unk": "左王右旦"}, None, UnitKind.CHAR),
    ({"c": "曰", "unk": "无法识别"}, None, UnitKind.CHAR),
    ({"c": "爲", "guess": True}, None, UnitKind.CHAR),
    ({"c": "〓"}, None, UnitKind.CHAR),
    ({"c": "○"}, "○", UnitKind.PUNCTUATION),
    ({"c": "□"}, "□", UnitKind.PUNCTUATION),
    ({"c": "\U0002edf6"}, "\U0002edf6", UnitKind.CHAR),
])
def test_only_written_characters_keep_text(cell: dict, text: str | None, kind: UnitKind) -> None:
    reading = read_cell(cell)
    assert (reading.text, reading.kind) == (text, kind)
    assert (reading.unicode is not None) == (kind is UnitKind.CHAR and text is not None)


def test_double_line_notes_split_into_lanes(tmp_path: Path) -> None:
    _, units, lines, _, _ = _run(tmp_path, proofing=True)
    roles = {line.id: line.role for line in lines}
    assert roles == {
        "og:test-book:01:p0001:c01:00": LineRole.MAIN,
        "og:test-book:01:p0001:c01:01:jz_r": LineRole.WARIGAKI,
        "og:test-book:01:p0001:c01:02:jz_l": LineRole.WARIGAKI,
        "og:test-book:01:p0001:c01:03": LineRole.MAIN,
    }
    first = sorted((u for u in units if u.line_id.endswith("c01:00")), key=lambda u: u.seq)
    assert [u.text_source or u.meta["og_c"] for u in first] == ["欽", "□", "\U0010c000"]
    assert lane_of({"a": "3:4:6a"}) == "jz_r" and lane_of({"a": "3:4:6", "lane": "solo"}) == "solo"


def test_each_note_is_its_own_line_and_nested_notes_keep_their_lane() -> None:
    cells = [{"a": a} for a in ("1:1:1", "1:1:2a", "1:1:2b", "1:1:3", "1:1:4a", "1:1:5ba", "1:1:5bb", "1:1:6")]
    runs = [(lane, [c["a"].rsplit(":", 1)[1] for c in run]) for lane, run in segments(cells)]
    assert runs == [("main", ["1"]), ("jz_r", ["2a"]), ("jz_l", ["2b"]), ("main", ["3"]),
                    ("jz_r", ["4a"]), ("jz_l", ["5ba", "5bb"]), ("main", ["6"])]


@pytest.mark.parametrize(("proofing", "review"), [(True, ReviewState.MACHINE), (False, ReviewState.TRANSCRIBER)])
def test_review_follows_proofing_state(tmp_path: Path, proofing: bool, review: ReviewState) -> None:
    _, units, _, _, _ = _run(tmp_path, proofing=proofing)
    by_u = {u.upstream["u"]: u for u in units}
    assert by_u["1"].review is review
    assert by_u["2"].review is ReviewState.MACHINE


def test_unknown_book_is_refused(tmp_path: Path) -> None:
    repo = tmp_path / "book-text"
    _book(repo, proofing=True)
    with pytest.raises(ValueError, match="not in"):
        import_open_guji(repo, _source(tmp_path / "open-guji.yaml"), tmp_path / "out", books=["nope"])
