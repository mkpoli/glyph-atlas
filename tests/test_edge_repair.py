"""Synthetic full scans and Atlas guards for outward-only repair."""

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")
from glyph_atlas import edge_repair
from glyph_atlas.crop_ids import crop_id, public_id

WINDOW = [20, 20, 40, 40]


def scan():
    image = Image.new("L", (80, 80), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((27, 32, 53, 36), fill=0)
    draw.rectangle((38, 26, 41, 64), fill=0)
    return image


@pytest.mark.parametrize(
    "turns, expected",
    [(0, [20, 20, 40, 46]), (1, [20, 20, 46, 40]), (2, [20, 14, 40, 46]), (3, [14, 20, 46, 40])],
)
def test_trace_to_paper_on_each_side(turns, expected):
    assert edge_repair.extend(scan().rotate(turns * 90), WINDOW, []) == expected


@pytest.mark.parametrize(
    "obstacle",
    [
        (38, 65, 41, 75),  # continues beyond the search strip
        (20, 62, 59, 63),  # crossing rule
        (38, 15, 41, 30),  # broken rail across window
        (50, 61, 51, 63),  # unrelated ink in the new area
        (20, 59, 40, 61),  # leaves the strip
        (46, 59, 48, 62),  # competing tip with no root
        (40, 66, 45, 73),  # one white row before unidentified ink
    ],
)
def test_obstruction_holds(obstacle):
    image = scan()
    ImageDraw.Draw(image).rectangle(obstacle, fill=0)
    assert edge_repair.extend(image, WINDOW, []) == WINDOW


def test_neighbour_cannot_supply_or_claim_the_stroke():
    for obstacles in (None, [[38, 62, 5, 6]], [[36, 50, 10, 7]]):
        assert edge_repair.extend(scan(), WINDOW, obstacles) == WINDOW
    image = scan()
    ImageDraw.Draw(image).rectangle((40, 66, 45, 73), fill=0)
    assert edge_repair.extend(image, WINDOW, [[40, 66, 6, 8]]) == [20, 20, 40, 46]


def test_corner_cannot_introduce_unseen_ink():
    image = scan()
    draw = ImageDraw.Draw(image)
    draw.rectangle((35, 33, 63, 36), fill=0)
    assert edge_repair.extend(image, WINDOW, []) == [20, 20, 45, 46]
    draw.point((62, 62), fill=0)
    assert edge_repair.extend(image, WINDOW, []) == WINDOW


def test_scan_edge_and_invalid_geometry():
    assert edge_repair.extend(scan().crop((0, 0, 80, 65)), WINDOW, []) == WINDOW
    assert edge_repair.extend(Image.new("L", (80, 80)), WINDOW, []) == WINDOW
    with pytest.raises(ValueError):
        edge_repair.extend(scan(), WINDOW, [[75, 0, 8, 4]])


CID = crop_id(1, 2)


@pytest.fixture
def atlas(tmp_path):
    db = sqlite3.connect(":memory:")
    for migration in sorted((Path(__file__).parents[1] / "apps/cloudflare/migrations-atlas").glob("*.sql")):
        db.executescript(migration.read_text())
    db.execute(
        "INSERT OR IGNORE INTO codes(field,code,key) VALUES ('state',0,'pending'),('state',2,'flagged')"
    )
    db.execute("INSERT INTO pages(id,key,book,rev) VALUES(1,'p',1,3)")
    db.execute(
        "INSERT INTO crops(id,kind,book,state,quiz,shuffle,cut,revision,char) VALUES(?,0,1,0,1,1,4,5,98)",
        (CID,),
    )
    db.commit()
    yield (
        db,
        {
            "id": public_id(CID),
            "revision": 5,
            "cut": 4,
            "page_revision": 3,
            "visible": WINDOW,
            "neighbours": [],
            "image": str(tmp_path / "scan.png"),
        },
    )
    db.close()


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE crops SET state=1 WHERE id=?",
        "UPDATE crops SET state=2 WHERE id=?",
        "INSERT INTO form_glyphs(crop,family,issue,decision) VALUES(?,'a','wrong','review')",
        "INSERT INTO crop_field_locks(crop,field,cut,revision,actor,at) VALUES(?,0,1,1,'a',0)",
        "INSERT INTO reviews(crop,gen,at,state) VALUES(?,1,1,0)",
        "INSERT INTO crop_field_locks(crop,field,cut,revision,actor,at) VALUES(?,1,1,1,'a',0)",
    ],
)
def test_protected_before_opening_image(atlas, sql):
    db, request = atlas
    db.execute(sql, (CID,))
    result = edge_repair.propose(db, request)
    assert result["reason"] == "protected"
    assert result["proposed"] == WINDOW


def test_missing_context(atlas):
    db, request = atlas
    for key in ("revision", "cut", "page_revision"):
        assert edge_repair.propose(db, request | {key: 0})["reason"] == "stale"
    assert edge_repair.propose(db, request | {"neighbours": None})["reason"] == "missing neighbours"


def test_overlay_only(atlas, tmp_path, monkeypatch, capsys):
    db, request = atlas
    scan().save(request["image"])
    copy = sqlite3.connect(tmp_path / "atlas.sqlite")
    db.backup(copy)
    copy.close()
    path = tmp_path / "in.jsonl"
    path.write_text(json.dumps(request))
    monkeypatch.setattr(sys, "argv", ["edge_repair", str(tmp_path / "atlas.sqlite"), str(path)])
    edge_repair.main()
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "id": public_id(CID),
        "revision": 5,
        "cut": 4,
        "page_revision": 3,
        "visible": WINDOW,
        "proposed": [20, 20, 40, 46],
        "reason": "extend",
    }
    assert db.execute("SELECT id,char,revision,cut FROM crops").fetchall() == [(CID, 98, 5, 4)]


@pytest.mark.parametrize("tilt", [0, 3, 11])
def test_broken_or_skewed_ruling(tilt):
    image = Image.new("L", (80, 80), 255)
    d = ImageDraw.Draw(image)
    d.rectangle((27, 32, 53, 36), fill=0)
    d.line((30, 8, 30 + tilt, 64), fill=0, width=2)
    d.line((30, 45, 45, 45), fill=255)
    assert edge_repair.extend(image, WINDOW, []) == WINDOW


def test_faint_or_broken_continuations_are_not_paper():
    for start, value in [(65, 190), (67, 0)]:
        image = scan()
        ImageDraw.Draw(image).rectangle((38, start, 41, 75), fill=value)
        assert edge_repair.extend(image, WINDOW, []) == WINDOW


def test_neighbour_is_reserved_even_if_pale():
    image = scan()
    ImageDraw.Draw(image).rectangle((50, 61, 51, 63), fill=80)
    assert edge_repair.extend(image, WINDOW, [[50, 61, 2, 3]]) == WINDOW
