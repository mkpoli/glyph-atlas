"""Separate isolated entry circles while retaining reviewed and ambiguous cuts."""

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
    import separate_rings

    return separate_rings


@pytest.fixture
def sample(api):
    page = Image.new("L", (200, 200), 240)
    pen = ImageDraw.Draw(page)
    pen.ellipse((92, 82, 108, 98), outline=30, width=2)
    pen.rectangle((76, 111, 124, 115), fill=0)
    pen.rectangle((99, 105, 103, 154), fill=0)
    pen.rectangle((80, 62, 120, 64), fill=0)
    scan = api.Scan(
        page="book:1",
        edition="book",
        width=200,
        height=200,
        sha256="a" * 64,
        cuts=[
            {"id": "entry", "role": "headword", "box": (60, 96, 140, 165)},
            {"id": "one", "role": "gloss", "box": (76, 49, 124, 101)},
        ],
    )
    return scan, page, api.ink_pass.opaque_masks(scan)


def test_separate_and_replay(api, sample):
    scan, page, masks = sample
    masks["one"][0, :3] = [0, 65, 177]
    masks["entry"][0, 40] = 0
    original = {k: v.copy() for k, v in masks.items()}
    revised, output, [log] = api.process(scan, page, masks, set())
    assert revised.cuts[:-1] == scan.cuts and len(scan.cuts) == 2
    mark = revised.cuts[-1]
    assert mark.role == "mark" and mark.id == log["id"]
    assert log["method"] == "wide"
    assert set(np.unique(output[mark.id])) == {0, 255}
    x, y, r, b = mark.box
    assert output[mark.id].shape == (b - y, r - x)
    assert output[mark.id][98 - y, 100 - x] == 255
    assert output["entry"][2, 40] == output["one"][49, 24] == 0
    for k, previous in original.items():
        np.testing.assert_array_equal(masks[k], previous)
        assert np.flatnonzero(previous != output[k]).tolist() == log["hidden"][k]
    np.testing.assert_array_equal(output["one"][:25], original["one"][:25])
    np.testing.assert_array_equal(output["entry"][9:], original["entry"][9:])
    assert not api.process(revised, page, output, set())[2]


@pytest.mark.parametrize("role", ["heading", "unknown", "mark", "headword"])
def test_conflicting_claim(api, sample, role):
    scan, page, masks = sample
    scan.cuts[1].role = role
    assert not api.process(scan, page, masks, set())[2]


@pytest.mark.parametrize("locked", ["entry", "one"])
def test_protected(api, sample, locked):
    assert not api.process(*sample, {locked})[2]


@pytest.mark.parametrize("shape", ["square", "dot", "attached", "open", "only", "blank"])
def test_uncertain_ink(api, sample, shape):
    scan, page, masks = sample
    pen = ImageDraw.Draw(page)
    if shape in ("blank", "square"):
        pen.rectangle((92, 82, 108, 98), fill=240)
    if shape == "square":
        pen.rectangle((92, 82, 108, 98), outline=30, width=2)
    if shape == "dot":
        pen.rectangle((99, 89, 101, 91), fill=0)
    if shape == "attached":
        pen.rectangle((99, 97, 101, 109), fill=0)
    if shape == "open":
        pen.rectangle((94, 79, 106, 89), fill=240)
    if shape == "only":
        masks["one"][:30] = 0
    assert not api.process(scan, page, masks, set())[2]


def test_trial_files(api, sample, tmp_path):
    from dictionary import load_alpha, read_scans

    scan, page, _ = sample
    scan.cuts = [scan.cuts[0].model_copy(update={"box": (60, 104, 140, 165)})]
    image = tmp_path / "page.png"
    page.save(image)
    scan.sha256 = hashlib.sha256(image.read_bytes()).hexdigest()
    folder = tmp_path / scan.sha256[:2]
    folder.mkdir()
    image.rename(folder / (scan.sha256 + ".png"))
    predictions = tmp_path / "source.jsonl"
    predictions.write_text(scan.model_dump_json())
    out = tmp_path / "trial"
    api.ink_pass.run(api.process, predictions, tmp_path, out, opaque=True)
    result = read_scans(out / "predictions.jsonl")[scan.page]
    assert len(result.cuts) == 2
    log = json.loads((out / "changes.jsonl").read_text())
    assert log["hidden"] == {} and log["page"] == scan.page
    alpha = load_alpha(out, result)
    assert alpha["entry"].min() == 255 and alpha[log["id"]].max() == 255


@pytest.mark.parametrize("value", [0, 65, 177])
def test_no_new_visibility_for_masked_pixels(api, sample, value):
    scan, page, masks = sample
    masks["one"][33, 24] = value
    assert not api.process(scan, page, masks, set())[2]


def test_faint_bridge(api, sample):
    scan, page, masks = sample
    ImageDraw.Draw(page).line((100, 98, 100, 105), fill=180)
    assert not api.process(scan, page, masks, set())[2]


def test_faint_circle(api, sample):
    scan, page, masks = sample
    ImageDraw.Draw(page).ellipse((92, 82, 108, 98), outline=170, width=2)
    _, _, [log] = api.process(scan, page, masks, set())
    assert set(log["hidden"]) == {"one", "entry"}


def test_syllable_component(api, sample):
    scan, page, masks = sample
    ImageDraw.Draw(page).rectangle((84, 73, 116, 75), fill=0)
    assert not api.process(scan, page, masks, set())[2]


@pytest.mark.parametrize("width", [40, 80, 220])
def test_page_scale(api, sample, width):
    scan, page, _ = sample
    # Leave enough white paper to keep strokes distinct after downsampling.
    ImageDraw.Draw(page).rectangle((98, 104, 104, 110), fill=240)
    scale = width / 80
    scan.width = scan.height = round(200 * scale)
    for c in scan.cuts:
        c.box = tuple(round(x * scale) for x in c.box)
    page = page.resize((scan.width, scan.height))
    _, _, [log] = api.process(scan, page, api.ink_pass.opaque_masks(scan), set())
    assert set(log["hidden"]) == {"entry", "one"}


def test_adjacent_heads_claim_same_gap(api, sample):
    scan, page, _ = sample
    scan.cuts = [
        api.Cut(id="left", role="headword", box=(52, 104, 132, 165)),
        api.Cut(id="right", role="headword", box=(68, 104, 148, 165)),
    ]
    assert not api.process(scan, page, api.ink_pass.opaque_masks(scan), set())[2]


def test_id_collision(api, sample):
    scan, page, masks = sample
    _, _, [proposal] = api.process(scan, page, masks, set())
    scan.cuts.append(api.Cut(id=proposal["id"], role="unknown", box=(0, 0, 10, 10)))
    assert not api.process(scan, page, api.ink_pass.opaque_masks(scan), set())[2]


def test_circle_center_inside_headword_box(api, sample):
    scan, page, _ = sample
    scan.cuts[0].box = (60, 78, 140, 165)
    masks = api.ink_pass.opaque_masks(scan)
    revised, result, [log] = api.process(scan, page, masks, set())
    assert log["head"] == "entry" and revised.cuts[-1].role == "mark"
    assert log["method"] == "compact"
    assert result["entry"][90 - 78, 100 - 60] == 0
    np.testing.assert_array_equal(result["entry"][105 - 78 :], masks["entry"][105 - 78 :])
    assert not api.process(revised, page, result, set())[2]
    assert not api.process(scan, page, masks, {"one"})[2]


@pytest.mark.parametrize("shape", ["nearby", "square", "bridge", "low"])
def test_uncertain_circle_inside_headword(api, sample, shape):
    scan, page, _ = sample
    scan.cuts[0].box = (60, 62 if shape == "low" else 78, 140, 165)
    pen = ImageDraw.Draw(page)
    if shape == "nearby":
        pen.line((83, 101, 116, 101), fill=0, width=2)
    if shape == "square":
        pen.rectangle((92, 82, 108, 98), fill=240, outline=30, width=2)
    if shape == "bridge":
        pen.line((100, 98, 100, 105), fill=180)
    assert not api.process(scan, page, api.ink_pass.opaque_masks(scan), set())[2]


@pytest.mark.parametrize("shape", ["beside", "above", "solid", "centre"])
def test_keep_possible_components(api, sample, shape):
    scan, page, _ = sample
    scan.cuts[0].box = (60, 78, 140, 165)
    pen = ImageDraw.Draw(page)
    if shape == "beside":
        pen.rectangle((76, 86, 80, 94), fill=0)
    elif shape == "above":
        pen.rectangle((76, 79, 80, 82), fill=0)
    elif shape == "solid":
        pen.ellipse((90, 80, 110, 100), fill=0)
    else:
        pen.ellipse((98, 88, 102, 92), fill=0)
    assert not api.process(scan, page, api.ink_pass.opaque_masks(scan), set())[2]


def test_compact_requires_clear_broad_contrast(api, sample):
    scan, page, _ = sample
    head = scan.cuts[0]
    head.box = (60, 78, 140, 165)
    local = 240 - np.asarray(page)
    broad = local.copy()
    assert api._locate(local, head, 80, broad=broad) is not None
    # Only the wider window reveals the link between the circle and the next stroke.
    broad[99:105, 100] = api.INK
    assert api._locate(local, head, 80, broad=broad) is None
    broad = local.copy()
    broad[90, 100] = api.INK
    assert api._locate(local, head, 80, broad=broad) is None
