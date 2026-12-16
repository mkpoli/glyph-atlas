"""The stroke proposal mode must preserve cuts and provide reversible masks."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")


def refine(tmp_path, monkeypatch, page, cuts):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from dictionary import Ink, plane_path, read_scans
    from refine_dictionary import run

    photo = tmp_path / "page.png"
    page.save(photo)
    digest = hashlib.sha256(photo.read_bytes()).hexdigest()
    cache = tmp_path / digest[:2]
    cache.mkdir()
    photo.rename(cache / (digest + ".png"))
    data = {
        "page": "one",
        "edition": "book",
        "width": page.width,
        "height": page.height,
        "sha256": digest,
        "cuts": [{"id": str(i), "role": role, "box": box} for i, (role, box) in enumerate(cuts)],
    }
    source = tmp_path / "input.jsonl"
    source.write_text(json.dumps(data))
    out = tmp_path / "strokes"
    run(source, tmp_path, out, strokes=True)
    (original,) = read_scans(source).values()
    (updated,) = read_scans(out / "predictions.jsonl").values()
    (safe,) = read_scans(out / "unflagged.jsonl").values()
    assert [(c.id, c.role) for c in original.cuts] == [(c.id, c.role) for c in updated.cuts]
    # Read with the actual scorer, including the zero-cut case.
    blank = original.model_copy(update={"cuts": []})
    np.save(plane_path(tmp_path, blank), np.zeros((page.height, page.width), np.int32))
    alpha = Ink.load(blank, updated, tmp_path, out / "visibility").alpha
    rows = list(map(json.loads, (out / "review.jsonl").read_text().splitlines()))
    return original, updated, safe, alpha, rows


@pytest.mark.parametrize("cuts", [[], [("headword", [12, 12, 40, 42])], [("gloss", [0, 0, 1, 1])]])
def test_without_usable_body_text(tmp_path, monkeypatch, cuts):
    page = Image.new("RGB", (60, 60), "white")
    orig, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, cuts)
    assert orig == result == safe
    if cuts and cuts[0][0] == "gloss":
        assert rows[0]["flags"] == ["unclear"]
    else:
        assert not rows
    assert all(np.all(a == 255) for a in alpha.values())


def test_neighbour_mask_and_extension(tmp_path, monkeypatch):
    page = Image.new("RGB", (128, 88), "white")
    draw = ImageDraw.Draw(page)
    draw.line((17, 40, 46, 40), fill="black", width=3)
    draw.line((29, 14, 29, 52), fill="black", width=3)
    draw.line((53, 32, 86, 32), fill="black", width=3)
    draw.line((75, 20, 75, 48), fill="black", width=3)
    cuts = [
        ("unknown", [10, 11, 25, 33]),
        ("gloss", [12, 17, 59, 57]),
        ("headword", [49, 14, 93, 58]),
        ("heading", [95, 10, 112, 50]),
        ("mark", [100, 20, 107, 28]),
    ]
    old, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, cuts)
    assert old == safe
    assert result.cuts[1].box == (12, 14, 59, 57)
    assert rows == [
        {
            "page": "one",
            "id": "1",
            "role": "gloss",
            "was": cuts[1][1],
            "box": [12, 14, 59, 57],
            "flags": ["mask", "neighbor"],
            "hidden_pixels": 18,
        }
    ]
    for i in (0, 2, 3, 4):
        assert result.cuts[i] == old.cuts[i] and np.all(alpha[str(i)] == 255)
    assert np.all(alpha["1"][17:20, 41:] == 0)
    assert np.all(alpha["1"][:, 17] == 255)
    from dictionary import Cut, Ink, score_scan

    ref = old.model_copy(
        update={
            "cuts": [
                Cut(id="body", role="gloss", box=(17, 14, 47, 53)),
                Cut(id="head", role="headword", box=(53, 20, 87, 49)),
            ]
        }
    )
    labels = np.zeros((88, 128), np.uint8)
    ink = np.asarray(page.convert("L")) == 0
    labels[ink] = 1
    labels[:, 53:] *= 2
    counts, _ = score_scan(ref, result, ink=Ink(labels, alpha))
    assert counts["gloss.complete"] == counts["gloss.isolated"] == 1
    assert counts["headword.complete"] == counts["headword.isolated"] == 1
    assert counts["hidden_pixels"] == counts["foreign_pixels"] == 0
    unmasked, _ = score_scan(ref, result, ink=Ink(labels, {}))
    assert unmasked["foreign_pixels"] == 18 and unmasked["gloss.isolated"] == 0


def test_ambiguous_component_gets_no_owner(tmp_path, monkeypatch):
    page = Image.new("RGB", (100, 80), "white")
    ImageDraw.Draw(page).line((12, 30, 55, 30), fill="black", width=4)
    old, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, [("gloss", [15, 10, 60, 55])] * 2)
    assert old == result == safe
    assert [row["flags"] for row in rows] == [["touching"], ["touching"]]
    assert np.all(alpha["1"] == 255)


def test_circle_trim_remains_reviewable(tmp_path, monkeypatch):
    page = Image.new("RGB", (110, 130), "white")
    draw = ImageDraw.Draw(page)
    draw.ellipse((49, 45, 65, 61), outline="black", width=2)
    draw.line((23, 29, 51, 29), fill="black", width=4)
    draw.line((35, 18, 35, 41), fill="black", width=3)
    draw.line((35, 83, 78, 83), fill="black", width=4)
    cuts = [("gloss", [15, 13, 62, 62]), ("headword", [28, 63, 86, 116])]
    orig, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, cuts)
    assert safe == orig
    assert result.cuts[0].box[3] < 45
    assert rows[0]["flags"] == ["circle"]
    assert np.all(alpha["0"] == 255)


def test_unknown_blocks_automatic_growth(tmp_path, monkeypatch):
    page = Image.new("RGB", (100, 80), "white")
    draw = ImageDraw.Draw(page)
    draw.line((22, 33, 65, 33), fill="black", width=4)
    cuts = [("gloss", [16, 15, 62, 58]), ("unknown", [62, 15, 92, 58])]
    old, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, cuts)
    assert result.cuts[0].box[2] == 66
    assert "neighbor" in rows[0]["flags"] and safe == old
    assert result.cuts[1] == old.cuts[1] and np.all(alpha["1"] == 255)


def test_thin_stroke_joined_to_large_neighbour(tmp_path, monkeypatch):
    page = Image.new("RGB", (150, 100), "white")
    draw = ImageDraw.Draw(page)
    for y in (21, 31, 41, 51, 61, 71):
        draw.line((18, y, 72, y), fill="black", width=4)
    draw.line((42, 14, 42, 78), fill="black", width=4)
    draw.line((70, 41, 98, 41), fill="black", width=2)
    draw.line((108, 26, 108, 58), fill="black", width=3)
    orig, result, safe, alpha, rows = refine(
        tmp_path, monkeypatch, page, [("headword", [12, 10, 80, 83]), ("gloss", [78, 18, 123, 61])]
    )
    assert all("touching" in row["flags"] for row in rows) and len(rows) == 2
    assert result == safe == orig
    assert np.all(alpha["1"] == 255)


def test_round_ink_inside_body_is_protected(tmp_path, monkeypatch):
    page = Image.new("RGB", (120, 130), "white")
    draw = ImageDraw.Draw(page)
    draw.ellipse((45, 42, 61, 58), outline="black", width=2)
    draw.line((39, 28, 70, 28), fill="black", width=3)
    draw.line((35, 88, 79, 88), fill="black", width=3)
    cuts = [("gloss", [30, 15, 77, 65]), ("headword", [25, 67, 85, 118])]
    original, result, safe, alpha, rows = refine(tmp_path, monkeypatch, page, cuts)
    assert original == safe == result and not rows
    assert np.all(alpha["0"] == 255)
