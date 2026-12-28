"""Books shown by their page pictures alone are written as pages marked `page_only`, each with its photograph."""

import hashlib
import importlib
import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from glyph_atlas import images, tables
from glyph_atlas.review.media import MediaCache
from glyph_atlas.schema import Document, Page


@pytest.fixture
def exporter(tmp_path, monkeypatch):
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("export_page_books")


def dataset(tmp_path, held=2):
    """A manuscript of two pages, the images of the first `held` of them in the cache."""
    pages = []
    for seq in range(2):
        picture = tmp_path / f"{seq}.jpg"
        Image.new("RGB", (60, 40), (200, 180, 40 * seq)).save(picture)
        sha = hashlib.sha256(picture.read_bytes()).hexdigest()
        if seq < held:
            target = images.images_root() / sha[:2] / f"{sha}.jpg"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(picture.read_bytes())
        pages.append(Page(id=f"ms:{seq + 1}", document_id="ms", seq=seq, image=f"https://example.org/{seq}.jpg", sha256=sha, width=60, height=40))
    document = Document.model_validate({"id": "ms", "title": "寫本", "holder": "Library", "image_rights": {"licence": "PD", "attribution": "Library, MS 1"}})
    out = tmp_path / "dataset"
    out.mkdir()
    tables.write(out / "documents.parquet", [document], Document)
    tables.write(out / "pages.parquet", pages, Page)
    return out


def test_every_page_is_written_with_its_photograph_and_the_mark(exporter, tmp_path):
    out = tmp_path / "out"
    assert exporter.export(out, dataset(tmp_path), MediaCache(directory=tmp_path / "media")) == 2
    db = sqlite3.connect(out / "catalogue.sqlite")
    pages = [json.loads(data) for data, in db.execute("SELECT data FROM pages ORDER BY id")]
    assert [(p["page_number"], p["page_only"], p["crops"], p["title"], p["attribution"]) for p in pages] == [
        (1, True, [], "寫本", "Library, MS 1"), (2, True, [], "寫本", "Library, MS 1")]
    packed = {key for key, in db.execute("SELECT key FROM media")}
    assert {p["photo"].rsplit("/", 1)[-1].removesuffix(".webp") for p in pages} == packed and len(packed) == 2


def test_a_page_with_no_picture_stops_the_export(exporter, tmp_path):
    with pytest.raises(SystemExit, match="1 pages have no picture to show, for example ms:2"):
        exporter.export(tmp_path / "out", dataset(tmp_path, held=1), MediaCache(directory=tmp_path / "media"))
