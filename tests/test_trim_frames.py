"""A page rule must continue outside the crop and stay separate from the character."""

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
    import trim_frames

    return trim_frames


def trial(api, role="headword"):
    image = Image.new("L", (100, 100), 200)
    pen = ImageDraw.Draw(image)
    pen.rectangle((44, 48, 55, 50), fill=0)
    pen.rectangle((49, 45, 51, 55), fill=0)
    scan = api.Scan(
        page="p",
        edition="book",
        sha256="a" * 64,
        width=100,
        height=100,
        cuts=[{"id": "c", "role": role, "box": (40, 40, 60, 60)}],
    )
    return scan, image, api.ink_pass.opaque_masks(scan)


@pytest.mark.parametrize("role", ["headword", "gloss"])
@pytest.mark.parametrize(
    ("band", "expected"),
    [
        ((5, 40, 95, 41), (40, 42, 60, 60)),
        ((5, 58, 95, 59), (40, 40, 60, 58)),
        ((40, 5, 41, 95), (42, 40, 60, 60)),
        ((58, 5, 59, 95), (40, 40, 58, 60)),
    ],
)
def test_rule_trim_and_mask_slice(api, role, band, expected):
    s, image, masks = trial(api, role)
    ImageDraw.Draw(image).rectangle(band, fill=0)
    masks["c"][3, 5] = 103
    masks["c"][14, 4] = 0
    original = masks["c"].copy()
    out, alpha, edits = api.process(s, image, masks, set())
    assert s.cuts[0].box == (40, 40, 60, 60)
    assert out.cuts[0].box == expected
    assert edits == [{"id": "c", "was": s.cuts[0].box, "box": expected, "paper": 200.0, "run": 48}]
    x, y, r, b = expected
    assert np.array_equal(alpha["c"], original[y - 40 : b - 40, x - 40 : r - 40])
    assert np.array_equal(masks["c"], original)
    assert api.process(out, image, alpha, set())[2] == []


@pytest.mark.parametrize("role", ["heading", "unknown", "mark"])
def test_skip_other_roles(api, role):
    s, image, masks = trial(api, role)
    ImageDraw.Draw(image).rectangle((4, 40, 92, 41), fill=0)
    assert api.process(s, image, masks, set())[2] == []


@pytest.mark.parametrize(
    "case",
    [
        "protected",
        "stroke",
        "no character",
        "hidden rule",
        "faint dot",
        "touch",
        "masked contact",
        "thickened",
        "gutter",
        "double",
        "faint contact",
    ],
)
def test_do_not_remove_ambiguous_ink(api, case):
    s, image, masks = trial(api)
    pen = ImageDraw.Draw(image)
    if case == "stroke":
        pen.rectangle((40, 40, 59, 41), fill=0)
    else:
        pen.rectangle((4, 40, 92, 41), fill=0)
    if case == "no character":
        pen.rectangle((40, 43, 59, 59), fill=200)
    if case == "hidden rule":
        masks["c"][:2] = 0
    if case == "faint dot":
        pen.rectangle((0, 40, 99, 41), fill=200)
        pen.rectangle((0, 41, 99, 42), fill=0)
        pen.point((48, 40), fill=140)
    if case in ("touch", "masked contact", "faint contact"):
        pen.line((50, 41, 50, 48), fill=140 if case == "faint contact" else 0)
        if case == "masked contact":
            masks["c"][2:5, 10] = 0
    if case == "thickened":
        pen.rectangle((40, 42, 59, 42), fill=0)
    if case == "gutter":
        pen.rectangle((0, 18, 99, 41), fill=0)
    if case == "double":
        pen.line((4, 43, 92, 43), fill=0)
    assert api.process(s, image, masks, {"c"} if case == "protected" else set())[2] == []


def test_frame_files_round_trip(api, tmp_path):
    s, image, _ = trial(api)
    ImageDraw.Draw(image).rectangle((4, 40, 92, 41), fill=0)
    raw = tmp_path / "source.png"
    image.save(raw)
    s.sha256 = hashlib.sha256(raw.read_bytes()).hexdigest()
    dest = tmp_path / s.sha256[:2]
    dest.mkdir()
    raw.rename(dest / (s.sha256 + ".png"))
    pred = tmp_path / "page.jsonl"
    pred.write_text(s.model_dump_json() + "\n")
    out = tmp_path / "trial"
    api.ink_pass.run(api.process, pred, tmp_path, out, opaque=True)
    scan = api.Scan.model_validate_json((out / "predictions.jsonl").read_text())
    assert scan.cuts[0].box == (40, 42, 60, 60)
    assert api.ink_pass.load_alpha(out, scan)["c"].shape == (18, 20)
    assert json.loads((out / "changes.jsonl").read_text())["was"] == [40, 40, 60, 60]


def test_colour_and_unflattened_transparency(api):
    s, image, masks = trial(api)
    pen = ImageDraw.Draw(image)
    pen.rectangle((4, 40, 92, 41), fill=0)
    rgb = image.convert("RGB")
    rgb.putpixel((50, 41), (215, 38, 15))
    assert api.process(s, rgb, masks, set())[2] == []
    with pytest.raises(ValueError, match="grayscale or RGB"):
        api.process(s, image.convert("RGBA"), masks, set())


def test_rectangular_crop_with_faded_rule(api):
    s, image, _ = trial(api)
    s.cuts[0].box = (39, 41, 61, 59)
    masks = api.ink_pass.opaque_masks(s)
    pen = ImageDraw.Draw(image)
    pen.line((39, 4, 39, 92), fill=0)
    pen.point((39, 45), fill=137)
    out, alpha, _ = api.process(s, image, masks, set())
    assert out.cuts[0].box == (40, 41, 61, 59)
    assert alpha["c"].shape == (18, 21)
