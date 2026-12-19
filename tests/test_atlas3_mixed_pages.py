"""A corpus glyph stays in its original slot when it appears on a physical scan."""

import gzip
import hashlib
import importlib
import json
import sqlite3
from pathlib import Path

import pytest


@pytest.fixture
def mixed(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    mod = importlib.import_module("mixed_pages")
    root = tmp_path
    (root / "pages").mkdir()
    with sqlite3.connect(root / "atlas.sqlite") as db:
        db.executescript("""
            CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT);
            CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT, book INTEGER, rev INTEGER);
            CREATE TABLE crops(id INTEGER PRIMARY KEY, book INTEGER, kind INTEGER, cut INTEGER);
            INSERT INTO books VALUES(1,'book');
            INSERT INTO pages VALUES(1,'book:4',1,1),(2,'corpus:book:0',1,7);
            INSERT INTO crops VALUES(1<<24,1,0,0),(2<<24,1,1,0),((2<<24)+1,1,1,0);
        """)
    page = {"id": "book:4", "document": "book", "width": 120, "height": 120}
    (root / "pages/1-1.json.gz").write_bytes(gzip.compress(json.dumps({"page": page}).encode()))
    entries = []
    for slot, line in enumerate(["b", "a"]):
        record = {
            "id": line,
            "unit_id": None,
            "source": {"document_id": "book", "page_id": "book:4", "line_id": line},
            "box": {"x": 35, "y": 5, "w": 10, "h": 12},
            "image": "/atlas/media/" + "a" * 64 + ".webp",
            "image_size": [12, 14],
            "role": "headword",
            "proxyable": slot == 1,
        }
        raw = json.dumps(record).encode()
        name = hashlib.sha256(raw).hexdigest() + ".bin"
        (root / name).write_bytes(raw)
        entries.append({"id": line, "slot": slot, "record_place": ["packs/" + name, 0, len(raw)]})
    entries.append({"id": "retired", "slot": 2, "retired": True})
    (root / "pages/2-7.json.gz").write_bytes(
        gzip.compress(json.dumps({"book": 1, "rev": 7, "crops": entries}).encode())
    )
    return mod, root


def test_mixed_page_uses_source_ids_and_published_images(mixed):
    mod, root = mixed
    assert mod.build(root, "book", root, root) == (1, 2)
    data = json.loads(gzip.decompress((root / "v3/mixed-pages/book.json.gz").read_bytes()))
    a, b = data["pages"]["book:4"]
    assert [a["id"], b["id"]] == [(2 << 24) + 1, 2 << 24]
    assert a["image"].endswith(".webp") and a["rev"] == 7 and a["role"] == "headword"
    assert "image" not in b and "label" not in b


@pytest.mark.parametrize("fault", ["pack", "page", "slot", "bounds"])
def test_incomplete_index_does_not_replace_last_good_one(mixed, fault):
    mod, root = mixed
    mod.build(root, "book", root, root)
    dest = root / "v3/mixed-pages/book.json.gz"
    prior = dest.read_bytes()
    if fault == "bounds":
        scan = root / "pages/1-1.json.gz"
        scan.write_bytes(gzip.compress(gzip.decompress(scan.read_bytes()).replace(b"120", b"20")))
    elif fault == "pack":
        next(root.glob("*.bin")).write_bytes(b"truncated")
    else:
        with sqlite3.connect(root / "atlas.sqlite") as db:
            if fault == "page":
                db.execute("UPDATE pages SET key='other' WHERE id=1")
            else:
                db.execute("INSERT INTO crops VALUES((2<<24)+2,1,1,0)")
    with pytest.raises(ValueError):
        mod.build(root, "book", root, root)
    assert dest.read_bytes() == prior
