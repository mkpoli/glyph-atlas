"""Tests for scripts/atlas3/host_page_photos.py."""
import gzip
import hashlib
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/atlas3"))

import host_page_photos as photos
import reclaim_context_packs as reclaim

CUTOUT = f"/atlas/media/{'c' * 64}.webp"


class Site:
    """A local copy of the site with one book, and an image cache."""

    def __init__(self, root: Path):
        self.out, self.images = root / "out", root / "images"
        (self.out / "pages").mkdir(parents=True)
        self.db = sqlite3.connect(self.out / "atlas.sqlite")
        self.db.execute("CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE)")
        self.db.execute("INSERT INTO books VALUES(7, 'book:1')")
        self.db.execute("CREATE TABLE pages(id INTEGER PRIMARY KEY, rev INTEGER NOT NULL)")

    def scan(self, size: tuple[int, int], colour: str = "white") -> str:
        raw = io.BytesIO()
        Image.new("RGB", size, colour).save(raw, "PNG")
        name = hashlib.sha256(raw.getvalue()).hexdigest()
        (self.images / name[:2]).mkdir(parents=True, exist_ok=True)
        (self.images / name[:2] / f"{name}.png").write_bytes(raw.getvalue())
        return name

    def page(self, number: int, scan: str | None, facts: dict | None = None, crop: dict | None = None, more: tuple = ()) -> None:
        facts = None if facts == {} else {"id": f"book:1:{number}", "document": "book:1", "width": 400, "height": 300, "licence": "PD",
                 "previous": None, "next": "book:1:9"} | (facts or {})
        crop = {"slot": 0, "image": CUTOUT, "context_image": CUTOUT, "context_box": {"x": 0, "y": 0, "w": 9, "h": 9},
                "crop_box": {"x": 1, "y": 1, "w": 5, "h": 5}, "image_sha256": scan, "source_scale": [1, 1], "id": f"c:{number}",
                "licence": "PD", "source": "Book", "page_number": number} | (crop or {})
        self.db.execute("INSERT INTO pages VALUES(?, 1)", (number,))
        self.db.commit()
        bundle = {"id": number, "book": 7, "key": f"book:1:{number}", "rev": 1, "page": facts, "crops": [crop, *(crop | other for other in more)]}
        (self.out / "pages" / f"{number}-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle).encode()))

    def run(self, *args: str) -> None:
        photos.main(["--out", str(self.out), "--images", str(self.images), *args])


@pytest.fixture
def site(tmp_path, monkeypatch):
    photos.opted_out.cache_clear()
    photos.unhosted.cache_clear()
    monkeypatch.setattr(photos.registry, "unhosted_documents", lambda: {"closed:1"})
    monkeypatch.setattr(photos.registry, "unhosted_sources", set)
    return Site(tmp_path)


def test_a_page_takes_its_photograph_and_keeps_its_facts(site, tmp_path, capsys):
    site.page(1, site.scan((400, 300)), {"holder": "a library"})
    site.run("make", str(tmp_path / "new"))
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["photographs"] == 1
    db = sqlite3.connect(tmp_path / "new/pages.sqlite")
    (key, document, data), = db.execute("SELECT * FROM pages")
    facts = json.loads(data)
    assert (key, document, facts["holder"]) == ("book:1:1", "book:1", "a library")
    assert "previous" not in facts and "next" not in facts
    (media, obj, offset, size, _), = db.execute("SELECT * FROM media")
    assert facts["photo"] == f"/atlas/media/{media}.webp"
    picture = (tmp_path / "new" / obj).read_bytes()[offset:offset + size]
    assert Image.open(io.BytesIO(picture)).size == (400, 300)
    # With the photograph in its facts, the clean-up takes the cutout.
    bundle = {"rev": 1, "page": facts, "crops": [{"slot": 0, "image": CUTOUT, "context_image": CUTOUT, "crop_box": {"x": 1, "y": 1, "w": 5, "h": 5}}]}
    assert reclaim.rewrite_bundle(bundle)[0]["crops"][0]["context_basis"] == "page_photo"


def test_a_scan_larger_than_the_page_is_known_by_its_scale(site, tmp_path, capsys):
    site.page(1, site.scan((800, 600)), crop={"source_scale": [2, 2]})
    site.page(2, site.scan((800, 600), "black"))
    site.run("make", str(tmp_path / "new"))
    done = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (done["photographs"], done["another size"]) == (1, 1)


@pytest.mark.parametrize(("facts", "crop", "why"), [
    ({"licence": "no"}, {}, "licence"),
    ({"document": "closed:1"}, {}, "opted out"),
    ({"width": None}, {}, "no size"),
    (None, {"image_sha256": None}, "crops name no scan"),
])
def test_why_a_page_has_none(site, capsys, facts, crop, why):
    site.page(1, "a" * 64, facts, crop)
    site.run("list")
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"pages": 0, "cutouts": 0, "passed over": {why: 1}}


def test_pages_that_need_nothing_are_not_named(site, capsys):
    site.page(1, "a" * 64, {"photo": CUTOUT})
    site.page(2, "a" * 64, crop={"context_image": None})
    site.page(3, "a" * 64, crop={"retired": True})
    site.run("list")
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["passed over"] == {}


def test_a_page_without_its_scan_is_counted(site, tmp_path, capsys):
    site.page(1, "a" * 64)
    site.run("make", str(tmp_path / "new"))
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"no scan in the cache": 1}


def test_only_the_named_pages(site, tmp_path, capsys):
    for number, colour in ((1, "white"), (2, "black")):
        site.page(number, site.scan((400, 300), colour))
    site.run("make", str(tmp_path / "new"), "--page", "book:1:2")
    assert [row for row, in sqlite3.connect(tmp_path / "new/pages.sqlite").execute("SELECT id FROM pages")] == ["book:1:2"]
    with pytest.raises(SystemExit, match="book:1:8"):
        site.run("make", str(tmp_path / "other"), "--page", "book:1:8")


def test_a_crop_that_names_its_own_image_is_of_the_same_scan(site, capsys):
    scan = site.scan((400, 300))
    site.page(1, scan, more=({"slot": 1, "image_sha256": "c" * 64},))
    site.page(2, scan, more=({"slot": 1, "image_sha256": "d" * 64},))
    site.run("list")
    said = capsys.readouterr().out
    assert '"pages": 1' in said and '"crops of several scans": 1' in said


def test_a_page_published_without_a_record_gets_one(site, tmp_path, capsys):
    site.page(1, site.scan((400, 300)), facts={})
    site.run("make", str(tmp_path / "new"))
    data = sqlite3.connect(tmp_path / "new/pages.sqlite").execute("SELECT data FROM pages").fetchone()[0]
    facts = json.loads(data)
    assert facts.pop("photo").startswith("/atlas/media/")
    assert facts == {"id": "book:1:1", "document": "book:1", "title": "Book", "page_number": 1, "width": 400, "height": 300,
                     "licence": "PD", "attribution": None, "rights_url": None, "holder": None, "service": None, "crops": ["c:1"]}
    back = sqlite3.connect(tmp_path / "new/back.sqlite")
    assert json.loads(back.execute("SELECT data FROM pages").fetchone()[0]) == facts
    assert back.execute("SELECT count(*) FROM media").fetchone()[0] == 0


def test_a_crop_without_a_cutout_counts_for_the_scan(site, capsys):
    site.page(1, site.scan((400, 300)), more=({"slot": 1, "context_image": None, "image_sha256": "d" * 64},))
    site.run("list")
    assert '"crops of several scans": 1' in capsys.readouterr().out
