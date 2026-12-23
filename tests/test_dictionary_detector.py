"""Corpus partition and dictionary detector invariants."""

import hashlib
import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from models.dictionary import dataset


def corpus():
    return [
        {
            "page": f"book:{i}",
            "edition": "book",
            "sha256": str(i) * 64,
            "split": split,
            "image": "page.png",
            **({"labels": "cuts.json", "labels_sha256": "a" * 64} if split != "blind" else {}),
        }
        for i, split in enumerate(("train", "dev", "blind"))
    ]


def parse(rows):
    return dataset.manifest(json.dumps({"version": 1, "scans": rows}).encode())


@pytest.mark.parametrize("field", ["page", "sha256"])
def test_alias_cannot_leak_into_blind(field):
    rows = corpus()
    assert parse(rows)["train"] == rows[:1]
    rows[2][field] = rows[0][field]
    with pytest.raises(ValueError, match="Duplicate"):
        parse(rows)


def test_reserved_data_cannot_supply_training_labels(tmp_path):
    rows = corpus()
    rows[2]["labels"] = "hidden.json"
    with pytest.raises(ValueError, match="Blind labels"):
        parse(rows)
    with pytest.raises(ValueError, match="Reserved"):
        dataset.sample(tmp_path, rows[2])


def scan():
    return {
        "page": "book:0",
        "edition": "book",
        "width": 160,
        "height": 80,
        "cuts": [{"box": [i * 10, 0, i * 10 + 10, 10], "role": "gloss"} for i in range(12)]
        + [{"box": [10, 30, 30, 50], "role": "headword"}, {"box": [5, 15, 45, 55], "role": "unknown"}],
    }


def test_pitch_uses_gloss_size_and_retains_unresolved_records():
    data = scan()
    boxes, scale = dataset.targets(data)
    assert len(boxes) == 14 and len(data["cuts"]) == 14
    assert boxes[-2, 4] == dataset.ROLES.index("headword")
    assert boxes[-1, 4] == -1
    assert scale == pytest.approx(2.2)
    data["cuts"] = [{"box": [0, 0, 24, 24], "role": "heading"}]
    assert dataset.targets(data)[1] == pytest.approx(22 * 36 / 160)
    data["cuts"][0]["box"][2] = 161
    with pytest.raises(ValueError, match="Invalid box"):
        dataset.targets(data)


def fixture_row(root):
    data = scan()
    image = BytesIO()
    Image.new("L", (160, 80), 255).save(image, format="PNG")
    (root / "scan.png").write_bytes(image.getvalue())
    data["sha256"] = hashlib.sha256(image.getvalue()).hexdigest()
    raw = json.dumps(data).encode()
    (root / "cuts.json").write_bytes(raw)
    return dict(
        corpus()[0],
        image="scan.png",
        sha256=data["sha256"],
        labels="cuts.json",
        labels_sha256=hashlib.sha256(raw).hexdigest(),
    )


def test_checksums_and_identity(tmp_path):
    row = fixture_row(tmp_path)
    with pytest.raises(ValueError, match="identity"):
        dataset.sample(tmp_path, dict(row, page="book:4"))
    for field in ["labels_sha256", "sha256"]:
        if field == "sha256":
            (tmp_path / "scan.png").write_bytes(b"changed")
        else:
            row = dict(row, labels_sha256="a" * 64)
        with pytest.raises(ValueError, match="Checksum"):
            dataset.sample(tmp_path, row)
        row = fixture_row(tmp_path)


def test_training_windows_and_decoding(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary.predict import predict
    from models.dictionary.train import Detector, Windows, loss

    row = fixture_row(tmp_path)
    pages = Windows(tmp_path, [row], "cpu")
    images, labels = pages.draw(4, False)
    assert (labels[:3, 0].amax((1, 2)) == 1).all()
    assert images.shape == (4, 3, 512, 512)
    assert (images == 1).all()
    model = Detector()
    output = model(images)
    assert output.shape == (4, 10, 128, 128)
    assert torch.isfinite(loss(output, labels))

    class Fixed(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.out = torch.nn.Parameter(torch.zeros(1, 10, 44, 88))

        def forward(self, x):
            result = self.out.clone()
            result[0, 0, 5, 5] = 10
            result[0, 3:5, 5, 5] = 1
            result[0, 6, 5, 5] = 8
            # Two adjacent, non-overlapping marks and two tied proposals for the same headword.
            result[0, 0, 5, 6] = 10
            result[0, 1, 5, 6] = -1
            result[0, 3:5, 5, 6] = 1
            result[0, 6, 5, 6] = 8
            # A competing gloss centered on the headword survives for review.
            result[0, 0, 5, 4] = 9.5
            result[0, 1, 5, 4] = 1
            result[0, 3:5, 5, 4] = 1
            result[0, 5, 5, 4] = 8
            result[0, 0, 10, 10:12] = 9
            result[0, 3:5, 10, 10:12] = 0.15
            result[0, 9, 10, 10:12] = 8
            return result

    results = predict(Fixed(), Image.new("L", (160, 80)), 10)
    cuts = [r for r in results if r["view"] == "page"]
    assert [c["role"] for c in cuts] == ["headword", "gloss", "mark", "mark"]
    assert cuts[0]["box"] == cuts[1]["box"] == [5, 5, 15, 15]
    # The left mark extends from 18.34 to 19.84 in source pixels.
    assert sorted(c["box"] for c in cuts[2:]) == [[18, 18, 20, 20], [20, 18, 22, 20]]


def test_unresolved_centers_are_neither_positive_nor_negative():
    torch = pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary.train import loss

    output = torch.zeros((1, 10, 3, 3), requires_grad=True)
    target = torch.zeros((1, 6, 3, 3))
    target[0, 0, 0, 0] = -1
    target[0, 0, 1, 1] = 1
    loss(output, target).backward()
    assert output.grad[0, :, 0, 0].count_nonzero() == 0
    assert output.grad[0, 0, 1, 1] < 0
    assert output.grad[0, 0, 2, 2] > 0


def test_dataset_boundaries(tmp_path):
    rows = corpus()
    rows[2]["labels_sha256"] = "e" * 64
    with pytest.raises(ValueError, match="Blind"):
        parse(rows)
    row = fixture_row(tmp_path)
    with pytest.raises(ValueError, match="relative"):
        dataset.sample(tmp_path, dict(row, labels="../cuts.json"))
    with pytest.raises(ValueError, match="version"):
        dataset.manifest(b'{"version":true}')


def test_rgb_retains_seal_color_and_solid_ink():
    pytest.importorskip("cv2")
    img = Image.new("RGB", (64, 64), (170, 23, 45))
    img.paste("black", (0, 0, 32, 64))
    rgb = dataset.normalize(img, 1)
    assert rgb[32, 16].tolist() == [0, 0, 0]
    assert rgb[32, 48].tolist() == [170, 23, 45]


def test_checked_targets_take_priority_and_receive_focused_windows(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary.train import Windows, loss

    row = fixture_row(tmp_path)
    data = json.loads((tmp_path / row["labels"]).read_bytes())
    data["cuts"].append(dict(data["cuts"][0], role="character", verified=True))
    raw = json.dumps(data).encode()
    row["labels_sha256"] = hashlib.sha256(raw).hexdigest()
    (tmp_path / row["labels"]).write_bytes(raw)
    windows = Windows(tmp_path, [row], "cpu")
    _, dev = windows.draw(4, False)
    assert dev[:, 0].max() == 1
    _, target = windows.draw(4, True)
    mask = target[0, 0] == 2
    assert mask.sum() == 1
    assert target[0, 5][mask].item() == dataset.CHARACTER
    out = torch.ones(4, 10, 128, 128, requires_grad=True)
    loss(out, target).backward()
    assert out.grad[0, 5:, mask].count_nonzero() == 0
    assert out.grad[0, 3:5, mask].count_nonzero() > 0


def test_giou_accounts_for_offset_and_has_disjoint_gradient():
    torch = pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary.train import giou_loss

    truth = torch.tensor([[0.0, 0.0, 1, 1]])
    assert giou_loss(truth, truth).item() == 0
    doubled = torch.tensor([[0.0, 0.0, 2, 2]])
    assert giou_loss(doubled, truth).item() == pytest.approx(0.75)
    assert giou_loss(doubled, truth, clipping_weight=2.5).item() == pytest.approx(0.75)
    assert giou_loss(truth, doubled, clipping_weight=2.5).item() == pytest.approx(3.25)
    shifted = torch.tensor([[11.0, 0.0, 1, 1]], requires_grad=True)
    value = giou_loss(shifted, truth)
    assert value.item() == pytest.approx(4 / 3)
    value.backward()
    assert shifted.grad[0, 0] > 0


def test_geometry_only_labels_do_not_dilute_role_gradients():
    torch = pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary.train import loss

    target = torch.zeros(1, 6, 1, 2)
    target[:, 0, 0, 0] = 1
    target[:, 3:5] = 1

    def gradient():
        output = torch.ones(1, 10, 1, 2, requires_grad=True)
        loss(output, target).backward()
        return output.grad[0, 5:, 0, 0]

    original = gradient()
    target[:, 0, 0, 1] = 2
    target[:, 5, 0, 1] = dataset.CHARACTER
    assert torch.equal(original, gradient())


def test_checkpoint_version_and_offline_round_trip(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from safetensors.torch import save_file

    from models.dictionary.model import FORMAT, Detector
    from models.dictionary.predict import load

    def offline(*args, **kwargs):
        pytest.fail("Loading a local model attempted a download")

    monkeypatch.setattr("torchvision.models._api.load_state_dict_from_url", offline)
    file = tmp_path / "detector.safetensors"
    save_file({}, file, metadata={"format": "dictionary-v1"})
    with pytest.raises(ValueError, match="format"):
        load(file, "cpu")
    model = Detector().eval()
    save_file(model.state_dict(), file, metadata={"format": FORMAT, "roles": ",".join(dataset.ROLES)})
    restored = load(file, "cpu")
    image = torch.rand(1, 3, 97, 109)
    with torch.no_grad():
        output = restored(image)
        assert output.shape == (1, 10, 25, 28)
        torch.testing.assert_close(output, model(image))


def test_training_preserves_existing_checkpoint(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    pytest.importorskip("cv2")
    pytest.importorskip("safetensors")
    from models.dictionary.train import train

    checkpoint = tmp_path / "cells.safetensors"
    checkpoint.write_bytes(b"previous checkpoint")
    with pytest.raises(FileExistsError, match="checkpoint"):
        train(tmp_path / "manifest.json", checkpoint, 20)
    assert checkpoint.read_bytes() == b"previous checkpoint"


def test_only_one_run_can_publish_the_first_checkpoint(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    pytest.importorskip("cv2")
    pytest.importorskip("safetensors")
    from safetensors.torch import load_file

    from models.dictionary.train import save_checkpoint

    file = tmp_path / "model.safetensors"
    save_checkpoint(file, {"step": torch.tensor(1)}, {}, first=True)
    with pytest.raises(FileExistsError):
        save_checkpoint(file, {"step": torch.tensor(2)}, {}, first=True)
    assert load_file(file)["step"].item() == 1
    save_checkpoint(file, {"step": torch.tensor(3)}, {}, first=False)
    assert load_file(file)["step"].item() == 3
    assert list(tmp_path.iterdir()) == [file]


@pytest.fixture
def decoder():
    pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    pytest.importorskip("safetensors")
    from models.dictionary import predict

    return predict


def candidate(x, role="gloss", score=0.9, confidence=0.9):
    return {
        "box": [x - 3, 4, x + 3, 12],
        "score": score,
        "role_score": confidence,
        "body_score": confidence,
        "role": role,
    }


def test_layout_supplements_only_uncovered_centers(decoder, monkeypatch):
    layout = {"frame": [[1]], "spread": 0.9, "support": 0.8, "line": [0.5, 0.5]}
    calls = []
    batches = iter(
        [
            [candidate(15), candidate(65, confidence=0.42), candidate(80, "heading")],
            [candidate(14), candidate(50)],
            [candidate(10), candidate(25, "headword"), candidate(40, score=0.52)],
        ]
    )

    def detect(model, image, pitch, threshold):
        calls.append((image.size, pitch))
        return next(batches)

    monkeypatch.setattr(decoder, "_detect", detect)
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10, layout=layout)
    assert calls == [((100, 80), 10), ((60, 80), 10), ((60, 80), 10)]
    assert [c["review"] for c in cuts] == [
        None,
        "low_confidence",
        None,
        "overlap",
        "seam",
        None,
        None,
        "low_confidence",
    ]
    assert cuts[1]["joint_score"] == pytest.approx(0.378)
    assert cuts[5]["box"] == [47, 4, 53, 12]
    assert cuts[6]["box"] == [62, 4, 68, 12]


def test_empty_mask_and_empty_primary_use_reduced_scan(decoder, monkeypatch):
    def detect(model, image, pitch, threshold):
        return [] if pitch == 20 else [candidate(40)]

    monkeypatch.setattr(decoder, "_detect", detect)
    page = Image.new("RGB", (200, 100))
    for layout in (None, {"frame": [[0]]}, {"frame": [[1]], "spread": 0}):
        (cut,) = decoder.predict(None, page, 20, layout=layout)
        assert cut["view"] == "reduced" and cut["review"] is None


def test_single_frame_is_padded_and_translated(decoder, monkeypatch):
    monkeypatch.setattr(
        decoder,
        "_detect",
        lambda model, image, pitch, threshold: [candidate(10)] if image.size == (120, 120) else [],
    )
    layout = {"frame": [[0, 0, 0], [0, 1, 0], [0, 0, 0]], "spread": 0.0}
    page = Image.new("RGB", (300, 300))
    (cut,) = decoder.predict(None, page, 10, layout=layout)
    assert cut["box"] == [97, 94, 103, 102]
    with pytest.raises(ValueError, match="frame"):
        decoder.predict(None, page, 10, layout={"frame": [[float("nan")]]})


@pytest.mark.parametrize("left,right", [(49, 51), (51, 49)])
def test_seam_jitter_keeps_one_body_cut(decoder, monkeypatch, left, right):
    layout = {"frame": [[1]], "spread": 1, "support": 1, "line": [0.5, 0.5]}
    views = iter([[], [candidate(left), candidate(54, "heading")], [candidate(right - 40, score=0.8)]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10, layout=layout)
    assert len(cuts) == 3
    assert cuts[1]["review"] == ("overlap" if left == 51 else None)
    assert sum(c["review"] is None for c in cuts if c["role"] == "gloss") == 1


def test_reduced_view_retains_distinct_nearby_glyph(decoder, monkeypatch):
    views = iter([[candidate(30)], [candidate(38), candidate(31)]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 20)
    assert [c["review"] for c in cuts] == [None, None, "overlap"]


def test_tilted_seam_uses_row_position(decoder, monkeypatch):
    layout = {"frame": [[1]], "spread": 1, "support": 1, "line": [0.4, 0.6]}
    sizes = []
    views = iter([[], [candidate(95)], [candidate(25)]])

    def detect(model, image, pitch, threshold):
        sizes.append(image.size)
        return next(views)

    monkeypatch.setattr(decoder, "_detect", detect)
    cuts = decoder.predict(None, Image.new("RGB", (200, 100)), 10, layout=layout)
    assert sizes == [(200, 100), (130, 100), (130, 100)]
    assert [c["review"] for c in cuts] == ["seam", None]
    assert cuts[1]["box"] == [92, 4, 98, 12]


def test_center_with_split_body_votes_keeps_one_reading(decoder, monkeypatch):
    page = dict(candidate(20, score=0.57, confidence=0.65), body_score=0.984)
    rival = dict(candidate(21, "headword", 0.566, 0.675), body_score=0.987)
    leaf = dict(candidate(20, "headword", 0.71, 0.535), body_score=0.984)
    views = iter([[page, rival], [leaf]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10)
    assert cuts == [page, rival, leaf]
    assert page["review"] is None
    assert rival["review"] == "overlap"
    assert leaf["review"] == "low_confidence"
    assert page["body_joint"] == pytest.approx(0.57 * 0.984)


@pytest.mark.parametrize("role", ["gloss", "heading", "banxin", "mark"])
def test_only_corresponding_body_view_can_support_a_weak_page(decoder, monkeypatch, role):
    page = dict(candidate(20, score=0.401, confidence=0.973), body_score=0.988)
    other = candidate(20, role, 0.424, 0.73)
    views = iter([[page], [other]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10)
    assert (cuts[0]["review"] is None) == (role == "gloss")
    assert cuts[1]["review"] == {"gloss": "low_confidence", "heading": None}.get(role, "non_body")


def test_view_agreement_cannot_activate_high_nonbody_mass(decoder, monkeypatch):
    page = dict(candidate(20, score=0.93, confidence=0.63), body_score=0.66)
    other = dict(candidate(20, score=0.91, confidence=0.68), body_score=0.72)
    views = iter([[page], [other]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10)
    assert all(c["review"] == "low_confidence" for c in cuts)


def test_containment_preserves_center_and_respects_neighbor(decoder):
    page = dict(candidate(20), view="page")
    other = dict(candidate(20), view="leaf", box=[14, 2, 26, 14])
    neighbor = dict(candidate(26), view="page")
    image = Image.new("L", (50, 50), 255)
    decoder._contain([page, neighbor], [other], 20, image)
    assert "detected_box" not in page
    image.putpixel((22, 11), 0)
    decoder._contain([page, neighbor], [other], 20, image)
    assert page["detected_box"] == [17, 4, 23, 12]
    assert page["box"] == [17, 3, 23, 13]
    assert neighbor["box"] == [23, 4, 29, 12]


def test_heading_and_mark_negatives_have_stronger_role_gradients():
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    pytest.importorskip("cv2")
    pytest.importorskip("safetensors")
    from models.dictionary.train import loss

    target = torch.zeros(1, 6, 1, len(dataset.ROLES))
    target[:, 0] = 1
    target[:, 3:5] = 1
    target[:, 5] = torch.arange(len(dataset.ROLES))
    output = torch.ones(1, 10, 1, len(dataset.ROLES), requires_grad=True)
    loss(output, target).backward()
    gradient = output.grad[0, 5:, 0].diagonal().abs()
    for role in ("heading", "mark"):
        torch.testing.assert_close(
            gradient[dataset.ROLES.index(role)], 3 * gradient[dataset.ROLES.index("gloss")]
        )


def test_leaf_only_body_split_keeps_original_joint_threshold(decoder, monkeypatch):
    leaf = dict(candidate(20, score=0.8, confidence=0.8), body_score=0.99)
    views = iter([[], [leaf]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10)
    assert cuts[0]["review"] is None


def test_growth_requires_ink_on_the_supported_side(decoder):
    page = dict(candidate(20), view="page")
    other = dict(candidate(20), view="leaf", box=[17, 4, 24, 12])
    image = Image.new("L", (50, 50), 255)
    image.putpixel((17, 7), 0)
    decoder._contain([page], [other], 20, image)
    assert page["box"] == [17, 4, 23, 12]


def test_front_matter_keeps_text_and_title_active(decoder, monkeypatch):
    views = iter(
        [
            [candidate(15), candidate(40, "heading"), candidate(60, "banxin"), candidate(80, "mark")],
            [candidate(42, "heading"), candidate(92, "heading")],
        ]
    )
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    cuts = decoder.predict(None, Image.new("RGB", (100, 80)), 10, front_matter=True)
    assert [c["role"] for c in cuts if c["review"] is None] == ["other_text", "heading", "heading"]
    assert cuts[0]["detected_role"] == "gloss"
    assert [c["review"] for c in cuts[2:5]] == ["non_body", "non_body", "overlap"]
    assert len(cuts) == 6


def test_separator_preserved_as_mark(decoder):
    cut = dict(candidate(20), review="separator")
    assert decoder._finish([cut], 10, Image.new("L", (100, 80))) == [cut]
    assert (cut["role"], cut["detected_role"], cut["review"]) == ("mark", "gloss", "separator")


def _wide_votes(decoder, monkeypatch, page, leaf, pitch=45.18):
    views = iter([page, leaf])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    image = Image.new("L", (160, 160), 190)
    for vote in page:
        x, y, r, b = vote["box"]
        middle = (y + b) // 2
        ImageDraw.Draw(image).line((x + 5, middle, r - 5, middle), fill=20, width=2)
    cuts = decoder.predict(None, image, pitch)
    assert cuts == page + leaf
    return [c for c in cuts if c["review"] is None]


def test_zecuntang_4_44_lone_gloss_inside_compound(decoder, monkeypatch):
    # ⿰力左 between 又切 and 副也. Both views see the whole entry, only one reads 力 separately.
    head = dict(candidate(0, "headword", 0.674, 0.995), box=[28, 38, 116, 99])
    part = dict(candidate(0, score=0.58, confidence=0.997), box=[27, 42, 74, 96])
    leaf = dict(candidate(0, "headword", 0.686, 0.991), box=[28, 39, 114, 97])
    assert _wide_votes(decoder, monkeypatch, [head, part], [leaf]) == [head]
    assert part["review"] == leaf["review"] == "overlap"
    assert part["role"] == "gloss" and part["box"] == [27, 42, 74, 96]


@pytest.mark.parametrize(
    ("whole", "corner"),
    [
        ([25, 30, 97, 98], [60, 30, 95, 69]),
        ([25, 30, 103, 105], [28, 69, 65, 106]),
    ],
)
def test_jusong_108_headword_corner(decoder, monkeypatch, whole, corner):
    # Upper right and lower left components translated to the test window.
    head = dict(candidate(0, "headword", 0.71, 1), box=whole)
    part = dict(candidate(0, score=0.54, confidence=1), box=corner)
    leaf = dict(head, score=0.74)
    assert _wide_votes(decoder, monkeypatch, [head, part], [leaf], pitch=37.32) == [head]
    assert part["review"] == leaf["review"] == "overlap"
    assert part["role"] == "gloss" and part["box"] == corner


@pytest.mark.parametrize(
    ("height", "box"),
    [
        (80, [55, 30, 95, 67]),  # A full gloss cell, as in 龍龕高麗本127.
        (80, [56, 30, 89, 67]),  # Narrow reading near the column center.
        (80, [59, 30, 95, 76]),  # Taller than a corner even on a tall headword.
        (80, [59, 24, 95, 57]),  # Overhang exceeds 15% of the gloss.
        (66, [59, 30, 95, 61]),  # Compact rows can contain two short readings.
        (80, [59, 22, 95, 61]),  # Reaches into the preceding row.
        (80, [59, 38, 95, 70]),  # Detached from both ends.
        (80, [59, 30, 95, 80]),  # Spans most of the headword.
    ],
)
def test_offset_gloss_near_headword_stays_active(decoder, monkeypatch, height, box):
    head = dict(candidate(0, "headword", 0.75, 1), box=[20, 30, 100, 30 + height])
    gloss = dict(candidate(0, score=0.55, confidence=1), box=box)
    assert _wide_votes(decoder, monkeypatch, [head, gloss], [dict(head)], pitch=40) == [head, gloss]


@pytest.mark.parametrize("conflict", ["mate", "stronger gloss", "weak page", "weak leaf", "shifted leaf"])
def test_headword_corner_requires_consensus(decoder, monkeypatch, conflict):
    head = dict(candidate(0, "headword", 0.7, 1), box=[20, 30, 100, 110])
    part = dict(
        candidate(0, score=0.75 if conflict == "stronger gloss" else 0.55, confidence=1), box=[59, 30, 95, 69]
    )
    leaf = [dict(head, score=0.72)]
    if conflict == "weak page":
        head["score"] = 0.59
    if conflict == "weak leaf":
        leaf[0]["role_score"] = 0.8
    if conflict == "shifted leaf":
        leaf[0]["box"] = [12, 30, 92, 110]
    if conflict == "mate":
        leaf.append(dict(part, score=0.44, box=[22, 30, 58, 69]))
    assert _wide_votes(decoder, monkeypatch, [head, part], leaf, pitch=40) == [head, part]
    if conflict == "mate":
        assert leaf[1]["review"] == "low_confidence"


def test_tall_headword_protects_distant_gloss_mate(decoder, monkeypatch):
    head = dict(candidate(0, "headword", 0.7, 1), box=[20, 30, 100, 140])
    part = dict(candidate(0, score=0.55, confidence=1), box=[59, 36, 95, 80])
    mate = dict(candidate(0, score=0.44, confidence=1), box=[22, 110, 58, 140])
    leaf = [dict(head, score=0.72), mate]
    assert _wide_votes(decoder, monkeypatch, [head, part], leaf, pitch=40) == [head, part]
    assert mate["review"] == "low_confidence"


@pytest.mark.parametrize(("glyph", "height"), [("吅", 53), ("一", 15), ("二", 35), ("三", 49)])
def test_zecuntang_4_7_full_column_headword(decoder, monkeypatch, glyph, height):
    page = dict(candidate(0, score=0.533, confidence=0.639), body_score=0.999, box=[32, 43, 114, 43 + height])
    leaf = dict(candidate(0, "headword", 0.63, 0.785), body_score=0.999, box=[32, 43, 114, 44 + height])
    assert _wide_votes(decoder, monkeypatch, [page], [leaf]) == [page]
    assert page["role"] == "headword", glyph
    assert page["detected_role"] == "gloss" and page["box"] == [32, 43, 114, 43 + height]
    assert leaf["review"] == "low_confidence"


@pytest.mark.parametrize("split", [True, False])
def test_secondary_gloss_pair_requires_one_crop(decoder, monkeypatch, split):
    # The fold can separate votes into two crops even though both are tagged "leaf".
    head = dict(candidate(0, "headword", 0.7, 1), box=[80, 20, 160, 75])
    parts = [dict(candidate(0, score=0.55, confidence=1), box=[x, 22, x + 40, 73]) for x in (80, 120)]
    left, right = [dict(c, score=0.85) for c in parts]
    layout = None
    if split:
        layout = {"frame": [[1]], "spread": 1, "support": 1, "line": [0.5, 0.5]}
        right["box"] = [40, 22, 80, 73]
    views = iter([[head, *parts], [left], [right]] if split else [[head, *parts], [left, right]])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(views))
    page = Image.new("L", (240, 100), 225)
    for x in (80, 120):
        ImageDraw.Draw(page).rectangle((x + 7, 29, x + 33, 66), fill=20)
    cuts = decoder.predict(None, page, 40, layout=layout)
    assert cuts == [head, *parts, left, right]
    assert [c["review"] for c in cuts] == [None if split else "overlap", None, None, "overlap", "overlap"]


def test_paired_glosses_are_not_partial_headwords(decoder, monkeypatch):
    head = dict(candidate(0, "headword", 0.68, 0.99), box=[28, 38, 116, 99])
    parts = [dict(candidate(0, score=0.55), box=[x, 42, x + 45, 96]) for x in (28, 71)]
    assert _wide_votes(decoder, monkeypatch, [head, *parts], [dict(head)]) == [head, *parts]


@pytest.mark.parametrize(
    ("index", "page", "leaf"),
    [
        # 廣韻・倉石文庫5:16, 黦 and 炢. Coordinates relative to each scan crop.
        (
            636,
            [([32, 42, 87, 87], 0.701), ([54, 45, 86, 84], 0.470), ([29, 45, 58, 87], 0.446)],
            [([31, 42, 87, 88], 0.662), ([29, 45, 59, 87], 0.426)],
        ),
        (
            739,
            [([33, 39, 92, 88], 0.659), ([30, 43, 62, 85], 0.449), ([56, 41, 92, 85], 0.429)],
            [([33, 41, 92, 87], 0.641), ([30, 44, 64, 83], 0.581), ([55, 41, 93, 86], 0.397)],
        ),
    ],
)
def test_kuraishi_split_headwords(decoder, monkeypatch, index, page, leaf):
    def votes(rows):
        return [
            dict(candidate(0, "gloss" if i else "headword", score, 1), box=box.copy())
            for i, (box, score) in enumerate(rows)
        ]

    primary, secondary = votes(page), votes(leaf)
    batches = iter([primary, secondary])
    monkeypatch.setattr(decoder, "_detect", lambda *args: next(batches))
    with Image.open(Path(__file__).parent / f"fixtures/dictionary-kuraishi-{index}.png") as image:
        cuts = decoder.predict(None, image, 30.496)
    assert cuts == primary + secondary
    assert [c.get("detected_box", c["box"]) for c in cuts] == [box for box, _ in page + leaf]
    assert [c["review"] for c in cuts] == [None, "overlap", "overlap", "overlap"] + [
        "overlap" if score >= 0.5 else "low_confidence" for _, score in leaf[1:]
    ]


@pytest.mark.parametrize(
    "conflict",
    [
        "weak head",
        "weak leaf",
        "strong part",
        "secondary pair",
        "strong secondary",
        "third center",
        "extra active",
        "offset",
        "stacked",
        "short pair",
        "paper gap",
        "tight gap",
        "edge rule",
        "single stroke",
        "stray stroke",
        "crossing rule",
        "faint smudge",
        "slanted gap",
        "fragmented slanted gap",
    ],
)
def test_split_headword_preserves_uncertain_glosses(decoder, conflict):
    def vote(role, box, score, view="page", review=None):
        return {
            "role": role,
            "box": box,
            "joint_score": score,
            "body_score": 1,
            "view": view,
            "review": review,
        }

    head = vote("headword", [33, 39, 92, 88], 0.659)
    left = vote("gloss", [30, 43, 62, 85], 0.449)
    right = vote("gloss", [56, 41, 92, 85], 0.429)
    whole = vote("headword", [33, 41, 92, 87], 0.641, "leaf", "overlap")
    mate = vote("gloss", [30, 44, 64, 83], 0.581, "leaf", "overlap")
    cuts = [head, left, right, whole, mate]
    with Image.open(Path(__file__).parent / "fixtures/dictionary-kuraishi-739.png") as scan:
        image = scan.copy()
    pen = ImageDraw.Draw(image)
    if conflict == "weak head":
        head["joint_score"] = 0.59
    if conflict == "weak leaf":
        whole["joint_score"] = 0.59
    if conflict == "strong part":
        right["joint_score"] = 0.51
    if conflict == "secondary pair":
        cuts.append(dict(mate, box=right["box"]))
    if conflict == "strong secondary":
        mate["joint_score"] = 0.61
    if conflict in ("third center", "extra active"):
        cuts.append(
            vote("gloss", [35, 44, 65, 65], 0.44, "leaf", "overlap" if conflict == "third center" else None)
        )
    if conflict == "offset":
        left["box"] = [25, 43, 62, 85]
    if conflict == "stacked":
        right["box"] = [31, 62, 60, 87]
    if conflict == "short pair":
        right["box"] = [56, 46, 92, 81]
    if conflict in ("paper gap", "edge rule"):
        pen.rectangle((55, 39, 65, 88), fill=255)
    if conflict == "edge rule":
        pen.line((33, 84, 92, 84), fill=0, width=2)
    if conflict == "tight gap":
        pen.line((60, 39, 60, 88), fill=255)
    if conflict == "single stroke":
        pen.rectangle(head["box"], fill=255)
        pen.line((36, 64, 90, 64), fill=0, width=2)
    if conflict == "crossing rule":
        pen.rectangle(head["box"], fill=255)
        pen.rectangle((36, 51, 54, 80), fill=35)
        pen.rectangle((70, 51, 88, 80), fill=35)
        pen.line((41, 66, 80, 66), fill=35, width=2)
    if conflict in ("stray stroke", "faint smudge"):
        # A separate crossing stroke and two closely spaced characters.
        pen.rectangle(head["box"], fill=255)
        pen.rectangle((36, 54, 59, 80), fill=35)
        pen.rectangle((61, 54, 88, 80), fill=35)
        if conflict == "stray stroke":
            pen.line((50, 49, 70, 49), fill=35)
        else:
            pen.line((60, 56, 60, 76), fill=220)
    if conflict in ("slanted gap", "fragmented slanted gap"):
        pen.rectangle(head["box"], fill=255)
        pen.polygon([(37, 50), (55, 50), (65, 78), (37, 78)], fill=35)
        pen.polygon([(60, 50), (87, 50), (87, 78), (70, 78)], fill=35)
        if conflict == "fragmented slanted gap":
            for y, end in ((59, 58), (69, 62)):
                pen.line((37, y, end, y), fill=220)
                pen.line((end + 5, y, 87, y), fill=220)
        pen.line((59, 64, 66, 64), fill=220)
    expected = [dict(c) for c in cuts]
    decoder._wide_headwords(cuts, 30.496, image)
    assert cuts == expected


def test_weak_whole_reading_keeps_possible_gloss(decoder, monkeypatch):
    # 倉石文庫3:41 has a separate gloss center in the point reference.
    head = dict(candidate(0, "headword", 0.53, 1.0), box=[31, 39, 92, 88])
    part = dict(candidate(0, score=0.46, confidence=1.0), box=[30, 40, 63, 80])
    leaf = dict(candidate(0, "headword", 0.61, 1.0), box=[31, 40, 91, 87])
    _wide_votes(decoder, monkeypatch, [head, part], [leaf], pitch=30)
    assert head["review"] is part["review"] is None


@pytest.mark.parametrize("mate", [False, True])
def test_component_votes_are_counted_by_center(decoder, monkeypatch, mate):
    head = dict(candidate(0, "headword", 0.68, 0.99), box=[28, 38, 116, 99])
    part = dict(candidate(0, score=0.58, confidence=0.997), box=[27, 42, 74, 96])
    x = 69 if mate else 28
    alternate = dict(candidate(0, score=0.44), box=[x, 43, x + 47, 97])
    active = _wide_votes(decoder, monkeypatch, [head, part], [dict(head), alternate])
    assert active == ([head, part] if mate else [head])
    assert alternate["review"] == "low_confidence"


@pytest.mark.parametrize("conflict", ["strong gloss", "two centers", "weak body"])
def test_wide_headword_requires_unambiguous_evidence(decoder, monkeypatch, conflict):
    page = dict(candidate(0, score=0.41, confidence=0.95), body_score=0.999, box=[32, 43, 114, 96])
    leaf = dict(candidate(0, "headword", 0.8, 0.55), body_score=0.999, box=[32, 43, 114, 97])
    row = [page]
    if conflict != "strong gloss":
        page.update(score=0.53, role_score=0.64)
        leaf.update(role_score=0.78, score=0.63)
    if conflict == "two centers":
        row.extend(dict(candidate(0), box=[x, 43, x + 40, 96]) for x in (32, 74))
    if conflict == "weak body":
        leaf["body_score"] = 0.8
    _wide_votes(decoder, monkeypatch, row, [leaf])
    assert page["role"] == "gloss" and page["review"] is None


def test_asymmetric_tip_after_identical_page_and_leaf_votes(decoder, monkeypatch):
    image = Image.new("L", (180, 150), 255)
    ImageDraw.Draw(image).line((52, 70, 101, 70), fill=0, width=3)
    box = [50, 45, 100, 95]
    monkeypatch.setattr(decoder, "_detect", lambda *args: [dict(candidate(75), box=box.copy())])
    page, duplicate = decoder.predict(None, image, 50)
    assert page["box"] == [50, 45, 102, 95]
    assert page["detected_box"] == duplicate["box"] == box
    assert (page["review"], duplicate["review"]) == (None, "overlap")


def test_zecuntang_5_005_component_of_gloss(decoder, monkeypatch):
    # 𦝫 and its lower component, translated into the test window.
    whole = dict(candidate(0, score=0.69, confidence=1), box=[46, 32, 92, 94])
    part = dict(candidate(0, score=0.42, confidence=1), box=[48, 59, 90, 98])
    leaf = dict(candidate(0, score=0.64, confidence=1), box=[45, 33, 93, 94])
    assert _wide_votes(decoder, monkeypatch, [whole, part], [leaf]) == [whole]
    assert part["review"] == leaf["review"] == "overlap"
    assert part["box"] == [48, 59, 90, 98]


def _gloss(box, score, view="page", review=None):
    return dict(candidate(0, score=score, confidence=1), box=box, joint_score=score, view=view, review=review)


def _gloss_scan(index):
    # 鉅宋・內閣文庫191, 119, 170 at original scale.
    with Image.open(Path(__file__).parent / "fixtures/dictionary-gloss-ink.png") as scan:
        return scan.crop((index * 100, 0, index * 100 + 100, 160))


@pytest.mark.parametrize("conflict", ["none", "split", "missing", "weak", "inactive", "tie", "detached"])
def test_jusong_191_gloss_over_paper_gap(decoder, conflict):
    # The extra leaf box spans the bottom of 惡 and the top of 瘡.
    top = _gloss([22, 12, 77, 78], 0.610)
    bottom = _gloss([20, 78, 77, 148], 0.705)
    part = _gloss([22, 60, 77, 110], 0.656, "leaf")
    first = _gloss([22, 14, 78, 79], 0.792, "leaf", "overlap")
    last = _gloss([21, 72, 78, 146], 0.702, "leaf", "overlap")
    if conflict == "weak":
        top["joint_score"] = 0.55
    if conflict == "inactive":
        bottom["review"] = "blank"
    if conflict == "tie":
        last["joint_score"] = part["joint_score"]
    leaf = [part, first, last] if conflict != "missing" else [part, first]
    views = [[part], [first, last]] if conflict == "split" else [leaf]
    cuts = [top, bottom, *leaf]
    expected = [dict(c) for c in cuts]
    if conflict == "none":
        expected[2]["review"] = "overlap"
    image = _gloss_scan(0)
    if conflict == "detached":
        ImageDraw.Draw(image).line((0, 59, 99, 59), 255)
    decoder._review_gloss_overlaps(cuts, 57.49, image, views=views)
    assert cuts == expected


@pytest.mark.parametrize("conflict", ["none", "split", "strong", "disputed", "blank", "rule", "separate"])
def test_jusong_119_gloss_crossing_joined_ink(decoder, conflict):
    top = _gloss([19, 9, 82, 79], 0.780)
    bottom = _gloss([19, 69, 84, 150], 0.693)
    part = _gloss([20, 65, 80, 114], 0.517)
    first = _gloss([20, 11, 82, 80], 0.715, "leaf", "overlap")
    last = _gloss([19, 69, 82, 154], 0.565, "leaf", "overlap")
    alt = _gloss([21, 64, 79, 117], 0.553, "leaf", "overlap")
    if conflict in ("strong", "disputed"):
        alt["joint_score"] = 0.66
    if conflict == "disputed":
        alt["review"] = "low_confidence"
    views = [[first], [last, alt]] if conflict == "split" else [[first, last, alt]]
    image = _gloss_scan(1)
    if conflict in ("blank", "rule", "separate"):
        image.paste(255, (0, 0, 100, 160))
        pen = ImageDraw.Draw(image)
        if conflict == "rule":
            pen.line([(30, 30), (50, 30), (50, 140), (70, 140)], 0, width=5)
        if conflict == "separate":
            # Two independent strokes, no clear gap or shared ink.
            pen.line([(25, 35), (45, 95)], 0, width=5)
            pen.line([(75, 135), (55, 70)], 0, width=5)
    cuts = [top, bottom, part, first, last, alt]
    expected = [dict(c) for c in cuts]
    if conflict == "none":
        expected[2]["review"] = "overlap"
    decoder._review_gloss_overlaps(cuts, 57.49, image, views=views)
    assert cuts == expected


def test_jusong_170_preserves_compressed_two(decoder):
    # 章貢二水. The strokes of 二 are detached even though both neighbors overlap.
    top = _gloss([20, 7, 81, 80], 0.785)
    bottom = _gloss([21, 73, 84, 145], 0.817)
    numeral = _gloss([22, 50, 80, 101], 0.428)
    leaf = [_gloss(c["box"], 0.74, "leaf", "overlap") for c in (top, bottom)]
    leaf.append(_gloss(numeral["box"], 0.54, "leaf", "overlap"))
    cuts = [top, bottom, numeral, *leaf]
    expected = [dict(c) for c in cuts]
    decoder._review_gloss_overlaps(cuts, 57.49, _gloss_scan(2), views=[leaf])
    assert cuts == expected


@pytest.mark.parametrize("conflict", ["none", "tie", "confirmed", "missing", "mate", "compact"])
def test_shaoxing_0200_requires_one_confirmed_gloss(decoder, conflict):
    # Two readings of 膏. A second short character in the same cell protects both.
    whole = _gloss([452, 2471, 567, 2640], 0.64)
    part = _gloss([457, 2555, 560, 2647], 0.52)
    leaf = _gloss([450, 2472, 567, 2641], 0.74, "leaf", "overlap")
    alt = _gloss([456, 2552, 561, 2645], 0.74 if conflict == "tie" else 0.59, "leaf", "overlap")
    if conflict == "confirmed":
        alt["joint_score"] = 0.62
    cuts = [part, whole, alt]
    if conflict != "missing":
        cuts.append(leaf)
    if conflict == "mate":
        cuts.append(_gloss([456, 2474, 559, 2550], 0.58))
    if conflict == "compact":
        cuts.append(_gloss([457, 2660, 560, 2730], 0.81))
        cuts.extend(_gloss([1000, y, 1100, y + 100], 0.8) for y in (0, 200))
    expected = [dict(c) for c in cuts]
    if conflict == "none":
        expected[0]["review"] = "overlap"
    decoder._review_gloss_overlaps(cuts, 118.93)
    assert cuts == expected


@pytest.mark.parametrize("conflict", ["none", "inactive", "unconfirmed", "third", "gap", "tip"])
def test_jusong_185_stacked_glosses(decoder, conflict):
    # 玉篇 and a weaker box across their boundary.
    top = _gloss([469, 718, 503, 752], 0.83)
    bottom = _gloss([468, 746, 506, 792], 0.64)
    across = _gloss([468, 722, 505, 775], 0.49)
    cuts = [top, bottom, across, _gloss([469, 719, 504, 753], 0.82, "leaf", "overlap")]
    if conflict == "inactive":
        bottom["review"] = "blank"
    if conflict == "gap":
        top["box"][3] = 735
        cuts[-1]["box"][3] = 736
    if conflict != "unconfirmed":
        cuts.append(_gloss([468, 745, 506, 794], 0.75, "leaf", "overlap"))
    if conflict == "third":
        cuts.append(_gloss(across["box"], 0.61, "leaf", "overlap"))
    if conflict == "tip":
        across["detected_box"] = [468, 726, 505, 771]
        cuts.append(_gloss([468, 730, 505, 767], 0.53, "leaf", "overlap"))
    expected = [dict(c) for c in cuts]
    if conflict == "none":
        expected[2]["review"] = "overlap"
    decoder._review_gloss_overlaps(cuts, 37.32)
    assert cuts == expected


@pytest.mark.parametrize(
    ("pitch", "top", "bottom", "fragment"),
    [
        # 鉅宋・上海圖書館108 忍切, 鉅宋・內閣文庫191 草說 and 119 又音.
        (37.32, [457, 878, 495, 918], [455, 913, 493, 951], [456, 898, 491, 929]),
        (57.49, [2608, 1476, 2665, 1540], [2610, 1527, 2668, 1598], [2611, 1518, 2667, 1564]),
        (57.49, [2548, 471, 2605, 523], [2547, 515, 2605, 583], [2548, 502, 2605, 556]),
    ],
)
def test_jusong_short_gloss_across_row_boundary(decoder, pitch, top, bottom, fragment):
    cuts = [_gloss(fragment, 0.46), _gloss(top, 0.70), _gloss(bottom, 0.69)]
    # Include the surrounding normal-sized type for the page compactness check.
    cuts.append(_gloss([0, 0, 35, 42], 0.8))
    cuts.extend(_gloss(box, 0.71, "leaf", "overlap") for box in (top, bottom))
    expected = [dict(c) for c in cuts]
    expected[0]["review"] = "overlap"
    decoder._review_gloss_overlaps(cuts, pitch)
    assert cuts == expected


@pytest.mark.parametrize("conflict", ["gap", "third vote", "missing vote", "overhang", "tie", "compact"])
def test_possible_short_gloss_between_neighbors(decoder, conflict):
    middle = _gloss([10, 37, 50, 73], 0.46)
    top = _gloss([10, 10, 50, 60], 0.72)
    bottom = _gloss([10, 54, 50, 100], 0.73)
    if conflict == "gap":
        top["box"][3] = 53
    if conflict == "overhang":
        middle["box"][0] = 6
    if conflict == "tie":
        middle["joint_score"] = top["joint_score"]
    cuts = [top, middle, bottom, _gloss(top["box"], 0.74, "leaf", "overlap")]
    if conflict != "missing vote":
        cuts.append(_gloss(bottom["box"], 0.78, "leaf", "overlap"))
    if conflict == "third vote":
        cuts.append(_gloss(middle["box"], 0.54, "leaf", "overlap"))
    if conflict == "compact":
        cuts.extend(_gloss([100, y, 140, y + 26], 0.78) for y in (10, 35))
    expected = [dict(c) for c in cuts]
    decoder._review_gloss_overlaps(cuts, 40)
    assert cuts == expected


def test_jusong_170_numeral_between_glosses(decoder):
    # The compressed 二 in 章貢二水 sits between two slightly overlapping cells.
    top = _gloss([2755, 887, 2816, 960], 0.785)
    numeral = _gloss([2757, 930, 2815, 981], 0.428)
    bottom = _gloss([2756, 953, 2819, 1025], 0.817)
    cuts = [top, numeral, bottom]
    cuts.extend(_gloss(c["box"], 0.75, "leaf", "overlap") for c in (top, bottom))
    decoder._review_gloss_overlaps(cuts, 57.49)
    assert top["review"] is numeral["review"] is bottom["review"] is None


def test_kuraishi_5_16_keeps_cut_and_numeral(decoder):
    # 切一 at the foot of the column. Both short readings have their own ink.
    top = _gloss([844, 969, 870, 1000], 0.56)
    bottom = _gloss([844, 982, 869, 1008], 0.495)
    leaf = [_gloss([844, 968, 869, 994], 0.487, "leaf", "low_confidence")]
    cuts = [top, bottom, *leaf]
    decoder._prefer_stacked_glosses(cuts, [leaf], 30.5)
    decoder._review_gloss_overlaps(cuts, 30.5)
    assert top["review"] is bottom["review"] is None


def test_jusong_191_tighter_stacked_gloss_pair(decoder, monkeypatch):
    # 拔略 translated into the test window. The leaf sees 略 on its own.
    first = dict(candidate(0, score=0.815, confidence=1), box=[36, 12, 91, 62])
    across = dict(candidate(0, score=0.621, confidence=1), box=[31, 16, 93, 99])
    match = dict(candidate(0, score=0.632, confidence=1), box=[36, 11, 91, 63])
    second = dict(candidate(0, score=0.632, confidence=1), box=[31, 45, 91, 101])
    assert _wide_votes(decoder, monkeypatch, [first, across], [match, second], 57.49) == [first, second]
    assert across["review"] == match["review"] == "overlap"
    assert across["box"] == [31, 16, 93, 99]


def test_jusong_108_tall_single_gloss(decoder):
    # The two weaker leaf readings fall inside 蒼 in 埤蒼云.
    page = [_gloss([451, 316, 488, 352], 0.597), _gloss([449, 319, 489, 379], 0.48)]
    leaf = [
        _gloss([450, 316, 487, 350], 0.589, "leaf", "overlap"),
        _gloss([450, 338, 486, 382], 0.557, "leaf", "overlap"),
    ]
    cuts = page + leaf
    expected = [dict(c) for c in cuts]
    decoder._prefer_stacked_glosses(cuts, [leaf], 37.32)
    assert cuts == expected


@pytest.mark.parametrize(
    "conflict", ["split", "seam", "weak", "confirmed", "occupied", "ambiguous", "side", "agree"]
)
def test_stacked_gloss_requires_one_uncontested_pair(decoder, conflict):
    first = _gloss([36, 12, 91, 62], 0.815)
    across = _gloss([31, 16, 93, 99], 0.621)
    match = _gloss(first["box"], 0.632, "leaf", "overlap")
    second = _gloss([31, 45, 91, 101], 0.632, "leaf", "overlap")
    leaf = [match, second]
    views = [leaf]
    if conflict == "seam":
        second["review"] = "seam"
    if conflict == "weak":
        match["body_score"] = 0.8
    if conflict == "confirmed":
        leaf.append(_gloss(across["box"], 0.47, "leaf", "low_confidence"))
    if conflict == "split":
        views = [[match], [second]]
    if conflict == "side":
        second["box"] = [51, 45, 111, 101]
    if conflict == "agree":
        views.append([dict(match), dict(second, joint_score=0.71)])
    if conflict == "ambiguous":
        leaf.append(_gloss([31, 42, 91, 113], 0.72, "leaf", "overlap"))
    cuts = [first, across] + [c for view in views for c in view]
    if conflict == "occupied":
        cuts.append(_gloss(second["box"], 0.7))
    expected = [dict(c) for c in cuts]
    if conflict == "agree":
        expected[1]["review"], expected[-1]["review"] = "overlap", None
    decoder._prefer_stacked_glosses(cuts, views, 57.49)
    assert cuts == expected


def test_short_gloss_with_weak_support_for_combined_box(decoder):
    # 此 above 水. Only the page view confidently supports the combined box.
    cuts = [
        _gloss([92, 3304, 220, 3474], 0.73),
        _gloss([101, 3301, 212, 3395], 0.56),
        _gloss([93, 3302, 218, 3469], 0.56, "leaf", "overlap"),
    ]
    decoder._review_gloss_overlaps(cuts, 117.49)
    assert [c["review"] for c in cuts] == [None, None, "overlap"]


def test_shaoxing_0038_separator_above_song_keeps_headword(decoder):
    # Source coordinates relative to (700, 3200). A pale streak crosses the lower arc above 松.
    image = Image.new("L", (940, 400), 205)
    pen = ImageDraw.Draw(image)
    heads = []
    for offset in (0, 300, 600):
        pen.line((offset + 135, 203, offset + 266, 203), fill=35, width=7)
        pen.line((offset + 176, 172, offset + 176, 297), fill=35, width=8)
        pen.ellipse((offset + 194, 134, offset + 234, 174), outline=35, width=5)
        heads.append(dict(candidate(0, "headword"), box=[offset + 103, 174, offset + 301, 344], review=None))
    pen.line((157, 191, 326, 136), fill=128, width=14)
    ring = dict(candidate(0, score=0.639), box=[183, 98, 307, 197], review=None)
    cuts = [ring, *heads]
    before = [dict(c) for c in cuts]
    decoder._review_standalone(cuts, 116.84, image)
    assert cuts == [dict(before[0], role="mark", detected_role="gloss", review="separator"), *before[1:]]
