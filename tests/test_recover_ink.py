"""Boundary extensions use only scan pixels and leave original masks intact."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "models/benchmark"))
    import recover_ink

    return recover_ink


@pytest.fixture
def sample(api):
    page = Image.new("L", (60, 60), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((7, 25, 52, 27), fill=0)
    pen.rectangle((29, 7, 31, 52), fill=0)
    # Unrelated ink in the extended rectangle must stay transparent.
    pen.rectangle((8, 11, 9, 17), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=60,
        height=60,
        sha256="a" * 64,
        cuts=[{"id": "crop", "role": "headword", "box": (10, 10, 50, 50)}],
    )
    return scan, page, api.ink_pass.opaque_masks(scan)


@pytest.mark.parametrize("role", ["headword", "gloss"])
def test_four_sides_with_mask(api, sample, role):
    scan, image, masks = sample
    scan.cuts[0].role = role
    masks["crop"][0, :4] = [0, 20, 128, 190]
    before = masks["crop"].copy()
    result, trial, changes = api.process(scan, image, masks, set())
    assert scan.cuts[0].box == (10, 10, 50, 50)
    assert result.cuts[0].box == (7, 7, 53, 53)
    assert result.cuts[0].role == role
    np.testing.assert_array_equal(masks["crop"], before)
    expected = np.zeros((46, 46), np.uint8)
    expected[18:21, :] = 255
    expected[:, 22:25] = 255
    expected[3:-3, 3:-3] = before
    np.testing.assert_array_equal(trial["crop"], expected)
    expected[3:-3, 3:-3] = 0
    assert changes == [
        {
            "id": "crop",
            "was": scan.cuts[0].box,
            "box": result.cuts[0].box,
            "added": np.flatnonzero(expected).tolist(),
        }
    ]


@pytest.mark.parametrize("role", ["gloss", "heading", "mark", "unknown"])
def test_second_claim(api, sample, role):
    scan, image, masks = sample
    scan.cuts.append(scan.cuts[0].model_copy(update={"id": "second", "role": role}))
    masks["second"] = masks["crop"].copy()
    assert not api.process(scan, image, masks, set())[2]
    scan.cuts.reverse()
    assert not api.process(scan, image, masks, set())[2]


def test_protection_and_hidden_pixels(api, sample):
    scan, image, masks = sample
    assert not api.process(scan, image, masks, {"crop"})[2]
    masks["crop"][15, 10] = 254
    assert not api.process(scan, image, masks, set())[2]
    scan.cuts[0].role = "mark"
    assert not api.process(scan, image, masks, set())[2]
    with pytest.raises(ValueError, match="dimensions"):
        api.process(scan, image.crop((0, 0, 59, 60)), masks, set())


@pytest.mark.parametrize("box", [(7, 14, 20, 15), (1, 25, 20, 26), (7, 25, 10, 26)])
def test_corner_long_stroke_or_shallow_contact(api, sample, box):
    scan, image, masks = sample
    image.paste(255, (0, 0, 60, 60))
    ImageDraw.Draw(image).rectangle(box, fill=0)
    assert not api.process(scan, image, masks, set())[2]


def test_revised_plane_roundtrip(api, sample, tmp_path):
    scan, image, masks = sample
    file = tmp_path / "page.png"
    image.save(file)
    scan.sha256 = hashlib.sha256(file.read_bytes()).hexdigest()
    directory = tmp_path / scan.sha256[:2]
    directory.mkdir()
    file.rename(directory / (scan.sha256 + ".png"))
    source = tmp_path / "in.jsonl"
    source.write_text(scan.model_dump_json())
    masks["crop"][0, 2] = 80
    prior = api.ink_pass.plane_path(tmp_path, scan)
    np.save(prior, masks["crop"].ravel())
    trial = tmp_path / "out"
    api.ink_pass.run(api.process, source, tmp_path, trial, alpha=tmp_path)
    (new,) = api.ink_pass.read_scans(trial / "predictions.jsonl").values()
    assert not api.ink_pass.plane_path(trial, scan).exists()
    assert new.cuts[0].box == (7, 7, 53, 53)
    mask = api.ink_pass.load_alpha(trial, new)["crop"]
    np.testing.assert_array_equal(mask[3:-3, 3:-3], masks["crop"])
    row = json.loads((trial / "changes.jsonl").read_text())
    assert row["page"] == scan.page and row["box"] == list(new.cuts[0].box)
    np.testing.assert_array_equal(np.load(prior), masks["crop"].ravel())
    assert source.read_text() == scan.model_dump_json()


@pytest.mark.parametrize("role", ["gloss", "mark", "unknown"])
def test_tiny_protected_neighbour(api, sample, role):
    scan, image, masks = sample
    image.paste(255, (0, 0, 60, 60))
    ImageDraw.Draw(image).rectangle((20, 25, 52, 27), fill=0)
    scan.cuts.append(scan.cuts[0].model_copy(update={"id": "dot", "role": role, "box": (50, 25, 53, 28)}))
    masks["dot"] = np.full((3, 3), 255, np.uint8)
    assert not api.process(scan, image, masks, {"dot"})[2]


@pytest.mark.parametrize("tone", [233, 0])
def test_broad_connection_veto(api, sample, tone):
    scan, _, _ = sample
    scan.width = 100
    image = Image.new("L", (100, 60), 255)
    pen = ImageDraw.Draw(image)
    pen.rectangle((26, 27, 52, 30), fill=0)
    pen.rectangle((72, 26, 83, 31), fill=0)
    # A pale bridge, or a solid block wider than the fine contrast window.
    if tone:
        pen.line((53, 28, 71, 28), fill=tone)
    else:
        pen.rectangle((53, 17, 71, 40), fill=0)
    scan.cuts.append(scan.cuts[0].model_copy(update={"id": "b", "role": "gloss", "box": (62, 10, 97, 50)}))
    masks = api.ink_pass.opaque_masks(scan)
    assert not api.process(scan, image, masks, set())[2]


def test_faint_opposite_end(api, sample):
    scan, image, masks = sample
    image.paste(255, (0, 0, 60, 60))
    pen = ImageDraw.Draw(image)
    pen.rectangle((7, 25, 49, 27), fill=0)
    pen.rectangle((50, 25, 52, 27), fill=222)
    assert not api.process(scan, image, masks, set())[2]


def test_red_annotation(api, sample):
    scan, _, masks = sample
    image = Image.new("RGB", (60, 60), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((19, 25, 49, 28), fill="black")
    pen.rectangle((50, 25, 52, 28), fill="red")
    assert not api.process(scan, image, masks, set())[2]


def test_touching_separator_and_internal_hole(api, sample):
    scan, image, masks = sample

    # First keep the loop inside the character, then move it to the boundary.
    image.paste(255, (0, 0, 60, 60))
    pen = ImageDraw.Draw(image)
    pen.line((30, 7, 30, 40), fill=0, width=3)
    pen.ellipse((23, 20, 37, 34), outline=0, width=2)
    assert api.process(scan, image, masks, set())[2]
    image.paste(255, (0, 0, 60, 60))
    pen = ImageDraw.Draw(image)
    pen.ellipse((23, 7, 37, 21), outline=0, width=2)
    pen.line((30, 21, 30, 40), fill=0, width=3)
    assert not api.process(scan, image, masks, set())[2]


@pytest.mark.parametrize("horizontal", [False, True])
@pytest.mark.parametrize("role", ["headword", "gloss"])
def test_broken_ruling_at_a_stroke_tip(api, horizontal, role):
    page = Image.new("L", (160, 160), 255)
    pen = ImageDraw.Draw(page)
    # A gap on either side of the crossing separates the rule from the tip.
    pen.line((59, 12, 59, 147), fill=0)
    pen.line((59, 74, 59, 85), fill=255)
    pen.rectangle((59, 79, 84, 80), fill=0)
    # The second stroke crosses the opposite edge without reaching a rule.
    pen.rectangle((78, 87, 101, 89), fill=0)
    if horizontal:
        page = page.transpose(Image.Transpose.TRANSPOSE)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=160,
        height=160,
        sha256="a" * 64,
        cuts=[{"id": "crop", "role": role, "box": (60, 60, 100, 100)}],
    )
    masks = api.ink_pass.opaque_masks(scan)
    revised, alpha, changes = api.process(scan, page, masks, set())
    expected = (60, 60, 100, 102) if horizontal else (60, 60, 102, 100)
    assert revised.cuts[0].box == expected
    assert len(changes[0]["added"]) == 6
    assert np.count_nonzero(alpha["crop"]) == 1606
    assert np.all(masks["crop"] == 255)


@pytest.mark.parametrize("line", ["offset", "one-sided", "short"])
def test_nearby_ink_keeps_the_stroke_tip(api, line):
    page = Image.new("L", (160, 160), 255)
    pen = ImageDraw.Draw(page)
    x = 58 if line == "offset" else 59
    start, stop = (60, 99) if line == "short" else (12, 147)
    pen.line((x, start, x, 73), fill=0)
    if line != "one-sided":
        pen.line((x, 86, x, stop), fill=0)
    pen.rectangle((59, 79, 84, 80), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=160,
        height=160,
        sha256="a" * 64,
        cuts=[{"id": "crop", "role": "headword", "box": (60, 60, 100, 100)}],
    )
    masks = api.ink_pass.opaque_masks(scan)
    revised, alpha, changes = api.process(scan, page, masks, set())
    assert revised.cuts[0].box == (59, 60, 100, 100)
    assert len(changes[0]["added"]) == 2
    assert np.count_nonzero(alpha["crop"]) == 1602


def test_rule_needs_evidence_inside_the_scan(api):
    labels = np.ones((160, 1), dtype=np.int32)
    cols = np.array([0])
    labels[[0, 19, 20, 139, 140, 159], 0] = 2
    for y in (0, 19, 140, 159):
        assert not api._on_rule(labels, np.array([y]), cols, 40)
    for y in (20, 139):
        assert api._on_rule(labels, np.array([y]), cols, 40)


def test_tall_headword_does_not_supply_its_own_rule(api):
    page = Image.new("L", (240, 240), 255)
    pen = ImageDraw.Draw(page)
    pen.rectangle((89, 87, 91, 145), fill=0)
    pen.rectangle((89, 27, 91, 80), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=240,
        height=240,
        sha256="a" * 64,
        cuts=[
            {"id": "head", "role": "headword", "box": (60, 90, 120, 150)},
            {"id": "a", "role": "gloss", "box": (180, 0, 220, 40)},
            {"id": "b", "role": "gloss", "box": (180, 50, 220, 90)},
        ],
    )
    result, _, _ = api.process(scan, page, api.ink_pass.opaque_masks(scan), set())
    assert result.cuts[0].box == (60, 87, 120, 150)


def test_second_tip_near_scan_edge_cannot_hide_a_rule(api):
    page = Image.new("L", (160, 160), 255)
    pen = ImageDraw.Draw(page)
    pen.line((59, 0, 59, 147), fill=0)
    pen.line((59, 34, 59, 45), fill=255)
    pen.rectangle((59, 39, 84, 40), fill=0)
    pen.rectangle((80, 17, 82, 50), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=160,
        height=160,
        sha256="a" * 64,
        cuts=[{"id": "head", "role": "headword", "box": (60, 20, 100, 60)}],
    )
    assert not api.process(scan, page, api.ink_pass.opaque_masks(scan), set())[2]


def rim_pair(api):
    image = Image.new("L", (102, 60), 255)
    pen = ImageDraw.Draw(image)
    pen.rectangle((18, 24, 51, 27), fill=0)
    pen.rectangle((62, 17, 68, 38), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=image.width,
        height=image.height,
        sha256="a" * 64,
        cuts=[
            {"id": "a", "role": "headword", "box": (10, 10, 50, 50)},
            {"id": "b", "role": "gloss", "box": (50, 10, 90, 50)},
        ],
    )
    return scan, image, api.ink_pass.opaque_masks(scan)


@pytest.mark.parametrize("reverse", [False, True])
def test_connected_tip_inside_one_gloss_margin(api, reverse):
    scan, image, masks = rim_pair(api)
    if reverse:
        scan.cuts.reverse()
    revised, planes, changes = api.process(scan, image, masks, set())
    assert [c["id"] for c in changes] == ["a"]
    assert changes[0]["box"] == (10, 10, 52, 50)
    assert len(changes[0]["added"]) == 8
    assert (planes["a"][14:18, 40:] == 255).all()
    assert np.count_nonzero(planes["a"]) == 1608
    assert (planes["b"] == 255).all()
    assert not api.process(revised, image, planes, set())[2]


@pytest.mark.parametrize("veto", ["protected", "masked", "third", "heading", "deep", "weak", "empty"])
def test_ambiguous_margin_keeps_original_box(api, veto):
    scan, image, masks = rim_pair(api)
    protected = set()
    if veto == "protected":
        protected.add("b")
    elif veto == "masked":
        masks["b"][14, 0] = 254
    elif veto == "third":
        scan.cuts.append(scan.cuts[1].model_copy(update={"id": "c"}))
        masks["c"] = masks["b"].copy()
    elif veto == "heading":
        scan.cuts[1].role = "heading"
    elif veto == "deep":
        ImageDraw.Draw(image).line((52, 25, 58, 25), fill=0)
    elif veto == "weak":
        ImageDraw.Draw(image).rectangle((50, 24, 51, 27), fill=210)
    else:
        ImageDraw.Draw(image).rectangle((62, 17, 68, 38), fill=255)
    assert not api.process(scan, image, masks, protected)[2]


@pytest.mark.parametrize("case", ["partial", "long", "split", "red", "bridge"])
def test_margin_tip_must_be_short_and_uncontested(api, case):
    scan, image, masks = rim_pair(api)
    pen = ImageDraw.Draw(image)
    if case == "partial":
        scan.cuts[1].box = (51, 10, 91, 50)
    elif case == "long":
        pen.line((50, 25, 50, 36), fill=0)
    elif case == "split":
        pen.line((50, 26, 51, 26), fill=255)
    elif case == "red":
        image = image.convert("RGB")
        ImageDraw.Draw(image).point((51, 25), fill="red")
    else:
        pen.line((52, 25, 61, 25), fill=232)
    assert not api.process(scan, image, masks, set())[2]


@pytest.mark.parametrize("evidence", ["red", "other", "hidden"])
def test_neighbour_must_have_its_own_ink(api, evidence):
    scan, image, masks = rim_pair(api)
    if evidence == "red":
        image = image.convert("RGB")
        ImageDraw.Draw(image).rectangle((62, 17, 68, 38), fill="red")
    elif evidence == "other":
        scan.cuts.append(scan.cuts[1].model_copy(update={"id": "c", "box": (56, 10, 96, 50)}))
        masks["c"] = masks["b"].copy()
    else:
        masks["b"][7:29, 12:19] = 0
    assert not api.process(scan, image, masks, set())[2]
