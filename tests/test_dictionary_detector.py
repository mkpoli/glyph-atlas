"""Corpus partition and dictionary detector invariants."""

import hashlib
import json
from io import BytesIO

import pytest
from PIL import Image

from models.dictionary import dataset


def corpus():
    return [
        {"page": f"book:{i}", "edition": "book", "sha256": str(i) * 64, "split": split}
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
    assert len(boxes) == 13 and len(data["cuts"]) == 14
    assert boxes[-1, 4] == dataset.ROLES.index("headword")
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
    from models.dictionary.predict import predict
    from models.dictionary.train import Detector, Windows, loss

    row = fixture_row(tmp_path)
    pages = Windows(tmp_path, [row], "cpu")
    images, labels = pages.draw(4, False)
    assert (labels[:, 0].sum((1, 2)) >= 1).all()
    assert images.count_nonzero() == 0
    model = Detector()
    assert torch.isfinite(loss(model(images), labels))

    class Fixed(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.out = torch.nn.Parameter(torch.zeros(1, 10, 44, 88))

        def forward(self, x):
            result = self.out.clone()
            result[0, 0, 5, 5] = 10
            result[0, 3:5, 5, 5] = 1
            result[0, 6, 5, 5] = 8
            return result

    cuts = predict(Fixed(), Image.new("L", (160, 80)), 10)
    assert len(cuts) == 1 and cuts[0]["role"] == "headword"
    assert cuts[0]["box"] == [5, 5, 15, 15]
