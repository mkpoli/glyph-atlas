"""A shared stroke must stay visible in another cut of the same scan."""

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
    import shared_ink

    return shared_ink


@pytest.fixture
def pair(api, tmp_path):
    image = Image.new("RGB", (80, 40), "white")
    draw = ImageDraw.Draw(image)
    # Two horizontal strokes cross opposite edges of the overlap.
    draw.rectangle((8, 10, 39, 13), fill="black")
    draw.rectangle((40, 25, 71, 28), fill="black")
    file = tmp_path / "page.png"
    image.save(file)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    path = tmp_path / digest[:2] / (digest + ".png")
    path.parent.mkdir()
    file.rename(path)
    scan = api.Scan(
        edition="book",
        page="book:1",
        sha256=digest,
        width=80,
        height=40,
        cuts=[
            {"id": "a", "box": (0, 0, 42, 40), "role": "headword"},
            {"id": "b", "box": (38, 0, 80, 40), "role": "gloss"},
        ],
    )
    return image, scan, api.ink_pass.opaque_masks(scan)


def test_simultaneous_transfers_are_order_independent(api, pair):
    image, scan, alpha = pair
    changes = api.propose(scan, image, alpha)
    assert changes == {
        "a": {"b": [42 * y + x for y in range(25, 29) for x in (40, 41)]},
        "b": {"a": [42 * y + x for y in range(10, 14) for x in (0, 1)]},
    }
    scan.cuts.reverse()
    assert api.propose(scan, image, alpha) == changes
    assert all(a.min() == 255 for a in alpha.values())


@pytest.mark.parametrize("role", ["heading", "mark", "unknown", "gloss"])
def test_ambiguous_claim_vetoes_component(api, pair, role):
    image, scan, alpha = pair
    scan.cuts.append(scan.cuts[0].model_copy(update={"id": "third", "role": role}))
    assert "b" not in api.propose(scan, image, api.ink_pass.opaque_masks(scan))
    scan.cuts[0].role = "mark"
    scan.cuts.pop()
    assert not api.propose(scan, image, alpha)


def test_connected_strokes_and_low_support_stay_visible(api, pair):
    image, scan, alpha = pair
    ImageDraw.Draw(image).line((39, 13, 40, 25), fill="black")
    assert not api.propose(scan, image, alpha)
    scan.cuts.pop()
    assert not api.propose(scan, image, alpha)


def test_existing_transparency_never_counts_as_preserved_ink(api, pair):
    image, scan, alpha = pair
    alpha["b"][25, 2] = 254
    assert set(api.propose(scan, image, alpha)) == {"b"}
    alpha["a"][10, 38] = 0
    assert not api.propose(scan, image, alpha)


def test_read_only_pass_carries_reviews_and_existing_masks(api, pair, tmp_path):
    _, scan, alpha = pair
    alpha["a"][26, 41] = 0
    alpha["a"][26, 40] = 180
    prior = api.ink_pass.plane_path(tmp_path, scan)
    np.save(prior, np.concatenate([a.ravel() for a in alpha.values()]))
    saved = prior.read_bytes()
    source = tmp_path / "input.jsonl"
    source.write_text(scan.model_dump_json())
    keep = tmp_path / "protect.jsonl"
    keep.write_text(json.dumps({"page": "book:1", "id": "b"}))
    output = tmp_path / "trial"
    api.ink_pass.run(api.process, source, tmp_path, output, alpha=tmp_path, protect=keep)
    assert prior.read_bytes() == saved and source.read_text() == scan.model_dump_json()
    masks = api.ink_pass.load_alpha(output, scan)
    change = json.loads((output / "changes.jsonl").read_text())
    assert change["id"] == "a" and change["page"] == scan.page
    changed = change["owners"]["b"]
    assert len(changed) == 6
    alpha["a"].flat[changed] = 0
    for uid in alpha:
        np.testing.assert_array_equal(masks[uid], alpha[uid])
    with pytest.raises(FileExistsError):
        api.ink_pass.run(api.process, source, tmp_path, output, opaque=True)


def test_empty_page(api, pair, tmp_path):
    _, scan, _ = pair
    scan.cuts.clear()
    source = tmp_path / "input.jsonl"
    source.write_text(scan.model_dump_json())
    output = tmp_path / "out"
    api.ink_pass.run(api.process, source, tmp_path, output, opaque=True)
    assert api.ink_pass.load_alpha(output, scan) == {}
    assert (output / "changes.jsonl").read_bytes() == b""


def test_no_partial_results_on_invalid_input(api, pair, tmp_path):
    _, scan, _ = pair
    second = scan.model_copy(update={"page": "book:2", "sha256": "f" * 64})
    source = tmp_path / "input.jsonl"
    source.write_text(scan.model_dump_json() + "\n" + second.model_dump_json())
    output = tmp_path / "trial"
    with pytest.raises(ValueError, match="cached image"):
        api.ink_pass.run(api.process, source, tmp_path, output, opaque=True)
    assert not output.exists()
    keep = tmp_path / "protect.jsonl"
    keep.write_text(json.dumps({"page": "book:1", "id": "missing"}))
    with pytest.raises(ValueError, match="unknown protected cut"):
        api.ink_pass.run(api.process, source, tmp_path, output, opaque=True, protect=keep)
    assert not output.exists()


def test_hidden_interior_cannot_supply_ownership(api, pair):
    image, scan, alpha = pair
    alpha["b"][:, 5:] = 0
    assert "a" not in api.propose(scan, image, alpha)


def test_faint_bridge_protects_both_characters(api, pair):
    image, scan, alpha = pair
    ImageDraw.Draw(image).line((39, 13, 40, 25), fill=(233, 233, 233))
    assert not api.propose(scan, image, alpha)


def test_thick_ink_cannot_hide_connectivity(api, pair):
    image, scan, alpha = pair
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 0, 32, 23), fill="black")
    draw.line((32, 23, 40, 25), fill="black")
    assert not api.propose(scan, image, alpha)


def test_long_peripheral_stroke_attached_to_other_character(api, pair):
    image, scan, alpha = pair
    ImageDraw.Draw(image).line((40, 16, 40, 28), fill="black")
    assert "a" not in api.propose(scan, image, alpha)


def test_rejects_unverified_scan(api, pair, tmp_path):
    _, scan, _ = pair
    source = tmp_path / "input.jsonl"
    source.write_text(scan.model_dump_json())
    path = tmp_path / scan.sha256[:2] / (scan.sha256 + ".png")
    path.write_bytes(b"changed")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="digest"):
        api.ink_pass.run(api.process, source, tmp_path, output, opaque=True)
    assert not output.exists()


def test_second_pass_leaves_same_visibility(api, pair, tmp_path):
    _, scan, _ = pair
    source = tmp_path / "input.jsonl"
    source.write_text(scan.model_dump_json())
    initial, repeated = tmp_path / "initial", tmp_path / "repeated"
    api.ink_pass.run(api.process, source, tmp_path, initial, opaque=True)
    api.ink_pass.run(api.process, source, tmp_path, repeated, alpha=initial)
    assert (repeated / "changes.jsonl").read_bytes() == b""
    assert (
        api.ink_pass.plane_path(initial, scan).read_bytes()
        == api.ink_pass.plane_path(repeated, scan).read_bytes()
    )


@pytest.mark.parametrize("contrast", [21, 22, 24, 27, 28])
def test_distant_grain_cannot_break_a_join(api, pair, contrast):
    image, scan, alpha = pair
    paper = np.random.default_rng(9).integers(203, 256, (40, 80), dtype=np.uint8)
    paper[:, 32:48] = 255
    noisy = Image.fromarray(np.minimum(np.asarray(image.convert("L")), paper))
    ImageDraw.Draw(noisy).line((39, 14, 40, 24), fill=255 - contrast)
    assert not api.propose(scan, noisy, alpha)


def test_dot_keeps_its_own_area_even_inside_an_overlapping_core(api, pair):
    image, scan, _ = pair
    scan.cuts[0].box = (0, 0, 48, 40)
    scan.cuts[1].box = (40, 0, 80, 40)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 25, 48, 28), fill="white")
    draw.rectangle((46, 22, 47, 23), fill="black")
    draw.line((48, 24, 49, 24), fill=(233, 233, 233))
    assert not api.propose(scan, image, api.ink_pass.opaque_masks(scan))


def test_dot_hanging_from_faint_bridge_has_no_confirmed_home(api, pair):
    image, scan, alpha = pair
    draw = ImageDraw.Draw(image)
    draw.line((40, 21, 40, 24), fill=(233, 233, 233))
    draw.point((40, 21), fill="black")
    changes = api.propose(scan, image, alpha)
    assert 21 * 42 + 40 not in changes["a"]["b"]
    assert len(changes["a"]["b"]) == 8


def test_one_dimmed_tip_vetoes_the_whole_faintly_joined_stroke(api, pair):
    image, scan, alpha = pair
    draw = ImageDraw.Draw(image)
    draw.line((40, 26, 71, 26), fill=(233, 233, 233))
    assert len(api.propose(scan, image, alpha)["a"]["b"]) == 6
    alpha["b"][25, 2] = 254
    assert "a" not in api.propose(scan, image, alpha)


def test_vetoing_a_dot_cannot_relax_the_crop_limit(api, pair):
    image, scan, alpha = pair
    draw = ImageDraw.Draw(image)
    draw.rectangle((23, 10, 39, 13), fill="white")
    assert len(api.propose(scan, image, alpha)["a"]["b"]) == 8
    # Together the dot and eight edge pixels exceed 12% of the visible ink.
    draw.line((40, 21, 40, 24), fill=(233, 233, 233))
    draw.point((40, 21), fill="black")
    assert not api.propose(scan, image, alpha)


@pytest.fixture
def outside_join(api, pair):
    image, scan, alpha = pair
    # The lower stroke crosses the edge of crop a. Only beyond crop b does
    # a faint bridge connect it to a third character.
    page = Image.new("RGB", (120, 40), "white")
    page.paste(image)
    pen = ImageDraw.Draw(page)
    pen.rectangle((89, 20, 109, 30), fill="black")
    pen.line((72, 26, 88, 26), fill=(233, 233, 233))
    scan.width = 120
    scan.cuts.append(scan.cuts[1].model_copy(update={"id": "c", "box": (80, 0, 120, 40)}))
    alpha["c"] = np.full((40, 40), 255, np.uint8)
    return page, scan, alpha


def test_unrelated_join_outside_the_crop(api, outside_join):
    image, scan, alpha = outside_join
    want = [y * 42 + x for y in range(25, 29) for x in (40, 41)]
    assert api.propose(scan, image, alpha)["a"] == {"b": want}
    assert "a" not in api.propose(scan, image, alpha, {"a"})
    _, masked, _ = api.process(scan, image, alpha, set())
    assert not api.propose(scan, image, masked)
    assert np.all(masked["b"][25:29, 2:4] == 255)


def test_blank_or_dimmed_crop_cannot_claim_an_outside_join(api, outside_join):
    image, scan, alpha = outside_join
    ImageDraw.Draw(image).rectangle((8, 10, 39, 13), fill="white")
    ImageDraw.Draw(image).line((0, 0, 0, 39), fill="black")
    assert "a" not in api.propose(scan, image, alpha)


def test_outside_join_needs_one_visible_home(api, outside_join):
    image, scan, alpha = outside_join
    alpha["b"][25, 2] = 254
    assert "a" not in api.propose(scan, image, alpha)


def test_outside_join_does_not_override_an_interior_connection(api, outside_join):
    image, scan, alpha = outside_join
    ImageDraw.Draw(image).line((39, 14, 40, 24), fill=(233, 233, 233))
    assert not api.propose(scan, image, alpha)


def test_outside_join_cannot_bypass_limit_on_replay(api, outside_join):
    image, scan, alpha = outside_join
    ImageDraw.Draw(image).rectangle((39, 32, 71, 35), fill="black")
    _, masked, _ = api.process(scan, image, alpha, set())
    assert np.count_nonzero(masked["a"] == 0) == 12
    assert not api.propose(scan, image, masked)


def test_outside_join_checks_the_full_span_of_a_broken_stroke(api, outside_join):
    image, scan, alpha = outside_join
    pen = ImageDraw.Draw(image)
    pen.rectangle((8, 10, 39, 13), fill="white")
    pen.rectangle((8, 16, 31, 22), fill="black")
    pen.rectangle((40, 10, 71, 13), fill="black")
    pen.line((60, 14, 60, 24), fill=(233, 233, 233))
    assert "a" not in api.propose(scan, image, alpha)


def test_outside_join_vetoed_dot_cannot_reduce_the_cost(api, outside_join):
    image, scan, alpha = outside_join
    # A second tip at the same edge has its own faint bridge to a separate stroke.
    pen = ImageDraw.Draw(image)
    pen.rectangle((8, 10, 39, 13), fill="white")
    pen.rectangle((8, 16, 32, 19), fill="black")
    pen.rectangle((40, 5, 71, 8), fill="black")
    pen.rectangle((89, 2, 109, 9), fill="black")
    pen.line((72, 6, 88, 6), fill=(233, 233, 233))
    assert "a" not in api.propose(scan, image, alpha)
    pen.line((40, 21, 40, 24), fill=(233, 233, 233))
    pen.point((40, 21), fill="black")
    assert "a" not in api.propose(scan, image, alpha)


def test_outside_join_preserves_semitransparent_ink_and_order(api, outside_join):
    image, scan, alpha = outside_join
    alpha["a"][25, 40] = 128
    first = api.propose(scan, image, alpha)
    assert len(first["a"]["b"]) == 7
    scan.cuts.reverse()
    assert api.propose(scan, image, alpha) == first
    _, masked, _ = api.process(scan, image, alpha, set())
    assert masked["a"][25, 40] == 128
    assert not api.propose(scan, image, masked)


def test_outside_join_rejects_a_large_overlap(api, outside_join):
    image, scan, _ = outside_join
    scan.cuts[1].box = (30, 0, 80, 40)
    # Keep the upper stroke clear of the other crop's interior.
    ImageDraw.Draw(image).rectangle((30, 10, 39, 13), fill="white")
    assert "a" not in api.propose(scan, image, api.ink_pass.opaque_masks(scan))
