"""Restoring corpus page images from their source files (`scripts/atlas3/page_images.py`)."""

from __future__ import annotations

import importlib
import io
from pathlib import Path

import pytest
from PIL import Image

from glyph_atlas import images

pymupdf = pytest.importorskip("pymupdf")


@pytest.fixture
def page_images(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("page_images")


def _png(size: tuple[int, int], colour: str = "white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, "PNG")
    return buffer.getvalue()


def _pdf(path: Path) -> None:
    """Page 1 holds one scanned image of 400x600; page 2 is drawn, 300x200 points."""
    document = pymupdf.open()
    scan = document.new_page(width=200, height=300)
    scan.insert_image(scan.rect, stream=_png((400, 600), "gray"))
    drawn = document.new_page(width=300, height=200)
    drawn.draw_rect(pymupdf.Rect(10, 10, 100, 100), color=(0, 0, 0))
    document.save(path)
    document.close()


def test_split_page_reads_the_pdf_page_number(page_images):
    assert page_images.split_page("https://x/a.pdf#page=12") == ("https://x/a.pdf", 12)
    assert page_images.split_page("https://x/003.png") == ("https://x/003.png", None)


def test_a_scanned_page_is_its_embedded_image_and_a_drawn_page_is_drawn_to_its_size(page_images, tmp_path):
    pdf = tmp_path / "book.pdf"
    _pdf(pdf)
    scan = page_images.Wanted("https://x/book.pdf#page=1", 400, 600)
    drawn = page_images.Wanted("https://x/book.pdf#page=2", 600, 400)
    taken, failed = page_images.pdf_pages(pdf, [(1, scan), (2, drawn)], tmp_path)
    assert failed == []
    sizes = {wanted.url: Image.open(file).size for file, wanted in taken}
    assert sizes == {scan.url: (400, 600), drawn.url: (600, 400)}


def test_a_page_that_cannot_be_taken_at_its_size_is_reported(page_images, tmp_path):
    pdf = tmp_path / "book.pdf"
    _pdf(pdf)
    taken, failed = page_images.pdf_pages(
        pdf,
        [
            (1, page_images.Wanted("https://x/book.pdf#page=1", 400, 900)),
            (5, page_images.Wanted("https://x/book.pdf#page=5", 1, 1)),
        ],
        tmp_path,
    )
    assert taken == []
    assert [line.split(":")[0] for line in failed] == ["https", "https"]
    assert "recorded 400x900" in failed[0] and "2 pages" in failed[1]


def test_register_all_writes_every_row_and_supersedes_a_changed_one(tmp_path):
    cache = tmp_path / "cache"
    first, second, changed = tmp_path / "a.png", tmp_path / "b.png", tmp_path / "c.png"
    first.write_bytes(_png((4, 4), "red"))
    second.write_bytes(_png((5, 5), "blue"))
    changed.write_bytes(_png((4, 4), "green"))
    images.register(first, "https://x/a", root=cache)
    records = images.register_all([(changed, "https://x/a", {}), (second, "https://x/b", {})], root=cache)
    assert [r.width for r in records] == [4, 5]
    rows = images.index(cache)
    current = {row.url: row.sha256 for row in rows if row.superseded_by is None}
    assert current == {"https://x/a": records[0].sha256, "https://x/b": records[1].sha256}
    assert [row.superseded_by for row in rows if row.url == "https://x/a" and row.superseded_by] == [
        records[0].sha256
    ]
    assert images.held("https://x/b", root=cache) is not None


def test_register_all_with_one_url_twice_keeps_the_first_as_superseded(tmp_path):
    cache = tmp_path / "cache"
    first, second = tmp_path / "a.png", tmp_path / "b.png"
    first.write_bytes(_png((4, 4), "red"))
    second.write_bytes(_png((4, 4), "blue"))
    one, two = images.register_all([(first, "https://x/a", {}), (second, "https://x/a", {})], root=cache)
    rows = {row.sha256: row.superseded_by for row in images.index(cache)}
    assert rows == {one.sha256: two.sha256, two.sha256: None}


def test_a_rotated_scan_is_drawn_rather_than_taken(page_images, tmp_path):
    pdf = tmp_path / "turned.pdf"
    document = pymupdf.open()
    page = document.new_page(width=200, height=300)
    page.insert_image(page.rect, stream=_png((400, 600), "gray"), rotate=180)
    document.save(pdf)
    document.close()
    with pymupdf.open(pdf) as opened:
        assert page_images.whole_page_images(opened[0]) == []
    taken, failed = page_images.pdf_pages(
        pdf, [(1, page_images.Wanted("https://x/turned.pdf#page=1", 400, 600))], tmp_path
    )
    assert failed == [] and taken[0][0].suffix == ".jpg"


def test_a_source_the_corpus_folder_kept_is_read_without_a_download(page_images, tmp_path, monkeypatch):
    kept = tmp_path / "nlk" / "upstream" / "CNTS-1.pdf"
    kept.parent.mkdir(parents=True)
    _pdf(kept)

    def refuse(*_args, **_kwargs):
        raise AssertionError("downloaded")

    monkeypatch.setattr(page_images.net, "download", refuse)
    found = page_images.fetch_source(
        "https://viewer.example/conv/CNTS-1.pdf", tmp_path / "x.pdf", tmp_path, "nlk", pdf=True
    )
    assert found == kept


def test_an_html_answer_for_a_pdf_is_refused(page_images, tmp_path, monkeypatch):
    def html(url, path, **_kwargs):
        path.write_bytes(b"<html>gone</html>")
        return path

    monkeypatch.setattr(page_images.net, "download", html)
    with pytest.raises(page_images.net.DownloadError):
        page_images.fetch_source("https://x/a.pdf", tmp_path / "a.pdf", tmp_path, "", pdf=True)
    assert not (tmp_path / "a.pdf").exists()
