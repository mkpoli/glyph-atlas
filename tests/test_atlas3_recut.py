"""recut.py against a small site: one crop whose image was cut without scaling, one whose image is right."""
import gzip
import importlib
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "atlas3"))

PHOTO = Image.new("RGB", (200, 100), "white")
PHOTO.paste("red", (150, 50, 170, 70))
PHOTO.paste("blue", (20, 20, 40, 40))
#: The page is 400×200; its photo is stored at half that.
BOXES = {"ex:wrong": {"x": 300, "y": 100, "w": 40, "h": 40}, "ex:right": {"x": 40, "y": 40, "w": 40, "h": 40}}
PAGE = 1 << 24


@pytest.fixture
def site(tmp_path, monkeypatch):
    out = tmp_path / "atlas" / "out"
    (out / "pages").mkdir(parents=True)
    ids = sqlite3.connect(out / "mirror.sqlite")
    ids.execute("CREATE TABLE ids(text, id)")
    ids.executemany("INSERT INTO ids VALUES(?,?)", [("ex:wrong", PAGE + 1), ("ex:right", PAGE + 2)])
    ids.commit()
    atlas = sqlite3.connect(out / "atlas.sqlite")
    atlas.executescript("""
        CREATE TABLE codes(field, code, key); INSERT INTO codes VALUES('state',1,'checked'),('style',3,'regular'),('category',2,'han');
        CREATE TABLE pages(id, rev); INSERT INTO pages VALUES(1, 7);
        CREATE TABLE graphemes(id, text); INSERT INTO graphemes VALUES(1,'永');
        CREATE TABLE productions(id, key); CREATE TABLE books(id, key); INSERT INTO books VALUES(1,'b');
        CREATE TABLE crops(id, char, visual_group, production, category, state, quiz, book, style, revision);
        INSERT INTO crops VALUES(16777217,1,NULL,NULL,2,1,1,1,3,4),(16777218,1,NULL,NULL,2,1,1,1,3,0);""")
    atlas.commit()
    images = {"/photo": PHOTO, "/wrong": PHOTO.crop((300, 100, 340, 140)), "/right": PHOTO.crop((20, 20, 40, 40))}
    old = {"x": 0, "y": 0, "w": 9, "h": 9}
    crops = [{"slot": n, "id": f"ex:{name}", "box": BOXES[f"ex:{name}"], "crop_box": old, "image": f"/{name}", "image_sha256": name,
              "image_place": ["p", 0, 1], "encodings": [{"pixels": "other"}], "image_size": [9, 9]} for n, name in ((1, "wrong"), (2, "right"))]
    crops[0]["cuts"] = [{"cut": 0, "image_sha256": "page image"}]
    crops.append({"slot": 3, "id": "ex:other", "image_sha256": "page image"})
    page = {"id": "p", "width": 400, "height": 200, "photo": "/photo"}
    (out / "pages" / "1-7.json.gz").write_bytes(gzip.compress(json.dumps({"key": "hl:p", "page": page, "crops": crops}).encode()))
    monkeypatch.setenv("ATLAS3_DIR", str(tmp_path / "atlas"))
    sys.modules.pop("recut", None)
    recut = importlib.import_module("recut")

    def read(self, url, suffix="webp"):
        out = io.BytesIO()
        images[url.removeprefix(recut.SITE)].save(out, "PNG")
        return out.getvalue()
    monkeypatch.setattr(recut.Pictures, "read", read)
    (tmp_path / "crops.json").write_text(json.dumps([*BOXES, "ex:gone"]))
    monkeypatch.setattr(sys, "argv", ["recut.py", str(tmp_path / "crops.json"), "--out", str(tmp_path / "cut"), "--rectangles"])
    recut.main()
    return tmp_path / "cut"


def units(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return {r["id"]: (r, json.loads(r["data"])) for r in db.execute("SELECT * FROM units")}, db


def test_an_image_cut_without_scaling_is_cut_again_from_its_box(site):
    rows, db = units(site / "recut.sqlite")
    assert list(rows) == ["ex:wrong"]
    row, data = rows["ex:wrong"]
    pack, at, size = db.execute("SELECT object, offset, size FROM media WHERE key=?", (data["image"].split("/")[-1][:-5],)).fetchone()
    image = Image.open(io.BytesIO((site / pack).read_bytes()[at:at + size])).convert("RGB")
    red, green, blue = image.getpixel((image.width // 2, image.height // 2))
    assert list(image.size) == data["image_size"] == [23, 23] and red > 200 and green < 60 and blue < 60
    assert data["box"] == data["crop_box"] == BOXES["ex:wrong"] and data["page_id"] == "hl:p"
    # The record names the page image it is cut from, as the other crops of the page do.
    assert data["image_sha256"] == "page image"
    # Nothing of the replaced image stays, and the catalogue speaks for no review.
    assert not {"image_place", "encodings"} & set(data) and row["revision"] < 0
    assert db.execute("SELECT id, revision, page_rev FROM based_on").fetchall()[0][:] == ("ex:wrong", 4, 7)


def test_a_right_image_keeps_its_file_and_takes_its_own_rectangle(site):
    rows, _ = units(site / "rectangles.sqlite")
    assert list(rows) == ["ex:right"]
    _, data = rows["ex:right"]
    assert data["image"] == "/right" and data["image_place"] == ["p", 0, 1] and data["encodings"]
    assert data["crop_box"] == BOXES["ex:right"] and data["image_size"] == [20, 20]


def test_the_report_names_every_crop(site):
    report = {line["id"]: line["result"] for line in json.loads((site / "report.json").read_text())}
    assert report == {"ex:wrong": "cut again", "ex:right": "image right", "ex:gone": "not published"}


def test_a_crop_already_naming_the_page_image_takes_its_own_checksum(site):
    recut, other = sys.modules["recut"], {"slot": 2, "image_sha256": "page image"}
    named = {"slot": 1, "image_sha256": "page image", "cuts": [{"image_sha256": "page image"}]}
    assert recut.source_hash(named, [named, other]) is None
    assert recut.source_hash({**named, "image_sha256": "own"}, [named, other]) == "page image"


def test_a_redrawn_crop_is_cut_in_the_box_the_site_holds(site, monkeypatch):
    recut, box = sys.modules["recut"], {"x": 40, "y": 40, "w": 40, "h": 40}
    monkeypatch.setattr(importlib.import_module("publish"), "pending_boxes", lambda crops: {PAGE + 1: box})
    monkeypatch.setattr(sys, "argv", ["recut.py", str(site.parent / "crops.json"), "--out", str(site), "--redrawn"])
    recut.main()
    rows, db = units(site / "recut.sqlite")
    assert list(rows) == ["ex:wrong"]
    data = rows["ex:wrong"][1]
    pack, at, size = db.execute("SELECT object, offset, size FROM media").fetchone()
    image = Image.open(io.BytesIO((site / pack).read_bytes()[at:at + size])).convert("RGB")
    red, _, blue = image.getpixel((image.width // 2, image.height // 2))
    assert data["box"] == data["crop_box"] == box and blue > 200 and red < 60
    report = {line["id"]: line["result"] for line in json.loads((site / "report.json").read_text())}
    assert report == {"ex:wrong": "cut again", "ex:right": "no redrawn box", "ex:gone": "not published"}
    named = {"slot": 1, "image_sha256": "page image"}
    assert recut.source_hash(named, [named, {"slot": 2, "image_sha256": "page image"}], True) == "page image"


def test_a_box_drawn_where_the_crop_already_is_still_makes_a_re_cut(site, monkeypatch):
    """`publish.py` tells a re-cut in the same box by its checksum, so the record takes the image's own."""
    recut = sys.modules["recut"]
    monkeypatch.setattr(recut, "source_hash", lambda entry, others, moved: "page image" if moved else None)
    monkeypatch.setattr(importlib.import_module("publish"), "pending_boxes", lambda crops: {PAGE + 1: BOXES["ex:wrong"]})
    monkeypatch.setattr(sys, "argv", ["recut.py", str(site.parent / "crops.json"), "--out", str(site), "--redrawn"])
    recut.main()
    data = units(site / "recut.sqlite")[0]["ex:wrong"][1]
    assert data["image_sha256"] == data["image"].split("/")[-1][:-5]


def test_joined_pieces_make_one_crop_and_the_others_redirect_to_it(site, monkeypatch):
    recut = sys.modules["recut"]
    (site.parent / "joins.json").write_text(json.dumps([{"keep": "ex:right", "retire": ["ex:wrong"]}]))
    monkeypatch.setattr(sys, "argv", ["recut.py", str(site.parent / "joins.json"), "--out", str(site), "--joined"])
    recut.main()
    db = sqlite3.connect(site / "recut.sqlite")
    rows = {r[0]: r for r in db.execute("SELECT id, origin, revision, data FROM units")}
    assert rows["ex:right"][1:3] == ("local", recut.SILENT)
    assert rows["ex:wrong"][1:3] == ("retired", 4)
    assert json.loads(rows["ex:right"][3])["box"] == {"x": 40, "y": 40, "w": 300, "h": 100}
    assert db.execute("SELECT * FROM unit_redirects").fetchall() == [("ex:wrong", "ex:right")]
    assert {i: (r, p) for i, r, p in db.execute("SELECT * FROM based_on")} == {"ex:right": (0, 7), "ex:wrong": (4, 7)}


def crop_entry(slot, name, x, **more):
    return {"slot": slot, "id": name, "box": {"x": x, "y": 0, "w": 20, "h": 40}, **more}


@pytest.mark.parametrize("group, more, why", [
    ({"keep": "a", "retire": []}, {}, "nothing to join"),
    ({"keep": "a", "retire": ["a"]}, {}, "named twice"),
    ({"keep": "a", "retire": ["gone"]}, {}, "not published"),
    ({"keep": "a", "retire": ["b"]}, {"box_pending": True}, "waits for a redrawn box"),
    ({"keep": "a", "retire": ["c"]}, {}, "covers b"),
])
def test_a_character_is_left_alone_when_its_pieces_do_not_stand_together(site, group, more, why):
    recut = sys.modules["recut"]
    page = {"crops": [crop_entry(1, "a", 0), crop_entry(2, "b", 20, **more), crop_entry(3, "c", 40)]}
    boxes, refused = recut.joins([group], {"a": PAGE + 1, "b": PAGE + 2, "c": PAGE + 3}, {1: page})
    assert not boxes and why in refused["a"]
