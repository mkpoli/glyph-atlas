"""Publication of new page-backed corpus cuts with fake D1 and object storage."""

import gzip
import importlib
import json
import sqlite3
import subprocess
import sys

import pytest
from test_atlas3_publish import PACK, corpus_catalogue, ids, layout, media_url, run, write_pack  # noqa: F401

page_lists = importlib.import_module("page_lists")

SCAN = "codh:b:1"
BOOK = "codh:b"
BOX = {"x": 1, "y": 2, "w": 20, "h": 30}


def pack(root):
    path = corpus_catalogue(root / "new.sqlite", [("codh:new", "き", None, None)])
    record = {"id": "codh:new", "box": BOX, "image": media_url("new"),
              "source": {"page_id": SCAN, "document_id": BOOK}}
    _, size = write_pack(root, PACK[3], record)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE corpus_units SET size=?", (size,))
    return path


def book():
    return {"document": BOOK, "pages": [{"id": SCAN, "width": 64, "height": 80, "service": "https://example.org/iiif/1", "units": [[123, 4, 5, 6, 7, None]]}]}


def test_missing_page_blocks_a_new_crop_before_any_send(layout, monkeypatch):  # noqa: F811
    root, publish, remote = layout
    path = pack(root)
    monkeypatch.setattr(page_lists, "read", lambda key: {} if "/map/" in key else book())
    for flags in (("--dry-run",), ()):
        with pytest.raises(SystemExit, match="does not open"):
            run(publish, monkeypatch, path, *flags)
    assert not remote.packs and not remote.uploaded and not remote.answered
    assert "codh:new" not in ids(root)


def test_first_publication_and_recovery_preserve_other_boxes(layout, monkeypatch):  # noqa: F811
    root, publish, remote = layout
    path = pack(root)
    storage = book()

    def fetch(key):
        return {SCAN: BOOK} if "/map/" in key else json.loads(json.dumps(storage))

    def send(files, prefix="v3/pages/"):
        if prefix == "v3/corpus-pages/books/":
            assert len(files) == 1
            storage.update(json.loads(gzip.decompress(files[0].read_bytes())))
            raise SystemExit("interrupted after upload")
        remote.upload(files, prefix)

    monkeypatch.setattr(page_lists, "read", fetch)
    monkeypatch.setattr(publish, "upload", send)
    monkeypatch.setattr(publish.unlisted, "survey", lambda *args: {})
    run(publish, monkeypatch, path, "--dry-run")
    assert "codh:new" not in ids(root) and storage == book()
    with pytest.raises(SystemExit, match="interrupted"):
        run(publish, monkeypatch, path)
    monkeypatch.setattr(sys, "argv", ["publish.py", "--finish"])
    publish.main()
    number = ids(root)["codh:new"]
    assert storage["pages"][0]["units"] == [[123, 4, 5, 6, 7, None], [number, 1, 2, 20, 30, None]]
    assert not sqlite3.connect(root / "out/mirror.sqlite").execute("SELECT 1 FROM pending").fetchall()


def test_mixed_page_uses_the_planned_pack_and_does_not_duplicate(monkeypatch):
    entry = {"page": SCAN, "id": 34, "box": BOX, "place": [PACK[1], 1, 5], "line_id": None}
    monkeypatch.setattr(page_lists.unlisted, "rclone", lambda *a: b"")
    [(key, changed)] = page_lists.mixed_book(BOOK, [entry])
    assert key == "mixed-pages/codh:b"
    assert changed["pages"][SCAN][0]["place"] == entry["place"]
    changed["pages"][SCAN][0]["rev"] = 7
    monkeypatch.setattr(page_lists.unlisted, "rclone", lambda *a: b"codh:b.json.gz")
    monkeypatch.setattr(page_lists, "read", lambda key: changed)
    assert not list(page_lists.mixed_book(BOOK, [entry]))
    with pytest.raises(ValueError, match="conflicting"):
        list(page_lists.mixed_book(BOOK, [dict(entry, place=[PACK[2], 3, 4])]))


def test_volume_with_shared_scan_projects_the_cut_to_the_volume_that_opens(monkeypatch):
    def fetch(key):
        if "/map/" in key:
            return {SCAN: "codh:b:1"}
        return dict(book(), document=key.split("/")[-1])

    monkeypatch.setattr(page_lists, "read", fetch)
    entry = {"page": SCAN, "id": 34, "box": BOX, "line_id": None}
    changes = dict(page_lists.corpus_books({"codh:b:2": [entry]}))
    other = changes["corpus-pages/books/codh:b:1"]["pages"][0]["others"]
    assert other == [changes["corpus-pages/books/codh:b:2"]["pages"][0]["units"][-1]]


@pytest.mark.parametrize("overrides", [{"service": None}, {"width": 20}])
def test_scan_must_show_the_whole_box(monkeypatch, overrides):
    data = book()
    data["pages"][0].update(overrides)
    monkeypatch.setattr(page_lists, "read", lambda key: {SCAN: BOOK} if "/map/" in key else data)
    with pytest.raises(ValueError, match="missing image|outside"):
        list(page_lists.corpus_books({BOOK: [{"page": SCAN, "id": 34, "box": BOX}]}))


def test_lookup_errors_stop_the_send(monkeypatch, tmp_path):
    def fail(*args):
        raise subprocess.TimeoutExpired("rclone", 120)

    monkeypatch.setattr(page_lists, "read", fail)
    with pytest.raises(SystemExit, match="nothing published"):
        page_lists.update({BOOK: {"cuts": [{"page": SCAN}], "mixed": False}}, tmp_path)


def test_upload_without_persistent_list_keeps_the_publication_pending(layout, monkeypatch):  # noqa: F811
    root, publish, _ = layout
    path = pack(root)
    monkeypatch.setattr(page_lists, "read", lambda key: {SCAN: BOOK} if "/map/" in key else book())
    with pytest.raises(SystemExit, match="rerun --finish"):
        run(publish, monkeypatch, path)
    with sqlite3.connect(root / "out/mirror.sqlite") as db:
        assert db.execute("SELECT 1 FROM pending").fetchone()


def test_bucket_mismatch_stops_before_any_send(layout, monkeypatch):  # noqa: F811
    root, publish, remote = layout
    path = pack(root)
    monkeypatch.setattr(page_lists.unlisted, "LISTS", "r2:other/v3")
    monkeypatch.setattr(page_lists, "read", lambda key: {SCAN: BOOK} if "/map/" in key else book())
    with pytest.raises(SystemExit, match="page list store"):
        run(publish, monkeypatch, path)
    assert not remote.packs and not remote.uploaded
