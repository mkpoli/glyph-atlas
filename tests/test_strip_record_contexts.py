import gzip
import importlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest


def key(ch: str) -> str:
    return ch * 64


def url(ch: str) -> str:
    return f"/atlas/media/{key(ch)}.webp"


@pytest.fixture
def strip(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path))
    sys.modules.pop("strip_record_contexts", None)
    module = importlib.import_module("strip_record_contexts")
    module.OUT = tmp_path / "out"
    module.HERE = tmp_path
    return module


def record(glyph: str, page: str) -> dict:
    return {
        "id": glyph, "image": url("1"), "context_image": url("2"), "context_box": {"x": 0, "y": 0, "w": 10, "h": 10},
        "crop_box": {"x": 5, "y": 5, "w": 4, "h": 4}, "source_scale": [1, 1], "context_basis": "derived_viewport",
        "source": {"page_id": page}, "proxyable": True, "label": "字",
    }


def test_strip_record_rewrites_only_a_hosted_page_with_a_packed_context(strip):
    original = record("g1", "p1")
    new, detail = strip.strip_record(original, {"p1"})
    assert detail == key("2")
    assert new["context_image"] is None and new["context_box"] is None and new["context_basis"] == "page_photo"
    assert new["image"] == original["image"] and new["label"] == "字"
    assert original["context_image"] == url("2")
    assert strip.strip_record(record("g1", "p2"), {"p1"}) == (None, "page_not_hosted")
    assert strip.strip_record({**original, "context_image": "https://example.org/c.jpg"}, {"p1"}) == (None, "no_hosted_context")
    assert strip.strip_record({**original, "crop_box": None}, {"p1"}) == (None, "context_not_derivable")
    assert strip.strip_record({**original, "proxyable": False}, {"p1"}) == (None, "context_not_derivable")
    assert strip.strip_record({**original, "image": "https://example.org/i.jpg"}, {"p1"}) == (None, "image_not_hosted")


def test_a_short_record_read_fails_loudly(strip, tmp_path):
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "old.bin").write_bytes(b"{}")
    reader = strip.PackReader(tmp_path)
    with pytest.raises(RuntimeError, match="short record read"):
        reader.read("packs/old.bin", 0, 10)


def test_it_writes_record_packs_and_a_record_places_batch_per_batch(strip, tmp_path):
    out = strip.OUT
    (out / "pages").mkdir(parents=True)
    db = sqlite3.connect(out / "atlas.sqlite")
    db.execute("CREATE TABLE pages(id INTEGER PRIMARY KEY, rev INTEGER NOT NULL)")
    db.execute("INSERT INTO pages VALUES (1, 1)")
    db.commit()
    records = [record("g1", "p1"), record("g2", "p2")]
    pack = b"".join(json.dumps(r).encode() for r in records)
    first = len(json.dumps(records[0]).encode())
    bundle = {"key": "p1", "book": 1, "rev": 1, "page": {}, "crops": [
        {"slot": 0, "id": "g1", "record_place": ["packs/old.bin", 0, first]},
        {"slot": 1, "id": "g2", "record_place": ["packs/old.bin", first, len(pack) - first]},
    ]}
    (out / "pages" / "1-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle).encode()))
    corpus_pages = out / "corpus-pages" / "books"
    corpus_pages.mkdir(parents=True)
    corpus_pages.joinpath("book.json.gz").write_bytes(gzip.compress(json.dumps({"pages": [
        {"id": "p1", "photo": url("f"), "width": 100, "height": 100},
        {"id": "p2", "photo": url("e"), "width": 100, "height": 100},
        {"id": "p3", "photo": url("d")},
    ]}).encode()))
    assert strip.hosted_page_ids(out / "corpus-pages") == {"p1", "p2"}
    packs = tmp_path / "records"
    (packs / "packs").mkdir(parents=True)
    (packs / "packs" / "old.bin").write_bytes(pack)

    assert strip.main([str(tmp_path / "rewritten"), "--packs", str(packs), "--corpus-pages", str(out / "corpus-pages"),
                       "--batch-size", "1"]) == 0
    manifest = json.loads((tmp_path / "rewritten" / "manifest.json").read_text())
    assert manifest["rewritten"] == 2 and len(manifest["batches"]) == 2
    assert (tmp_path / "rewritten" / "context-keys.txt").read_text().split() == [key("2")]
    for number, (glyph, offset, size) in enumerate((("g1", 0, first), ("g2", first, len(pack) - first)), 1):
        batch = tmp_path / "rewritten" / f"batch-{number:04d}"
        db = sqlite3.connect(batch / "records.sqlite")
        row = db.execute("SELECT id, object, offset, size, old_object, old_offset, old_size FROM record_places").fetchone()
        db.close()
        assert row[0] == glyph and row[4:] == ("packs/old.bin", offset, size)
        new = json.loads((batch / row[1]).read_bytes()[row[2]:row[2] + row[3]])
        assert new["id"] == glyph and new["context_image"] is None and new["context_basis"] == "page_photo"
