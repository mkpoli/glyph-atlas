"""Unit tests for the ByteDance/AncientDoc importer."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from PIL import Image

from glyph_atlas import tables
from glyph_atlas.importers.ancientdoc import (
    align_boxes_to_ocr,
    import_ancientdoc,
    is_simplified_dominant,
    suppress_contained,
)
from glyph_atlas.schema import Box, Classification, Document, Line, Page, Unit


class _FakeDetector:
    def __init__(self, boxes: list[tuple[Box, float]]) -> None:
        self._boxes = boxes

    def boxes(self, image: Image.Image) -> list[tuple[Box, float]]:
        return list(self._boxes)


class _FakeClassifier:
    def __init__(self, classes: list[str], top_indices: list[int], top_probs: list[float]) -> None:
        self.classes = classes
        self._top_indices = top_indices
        self._top_probs = top_probs

    def probabilities_many(self, crops: list[Image.Image]) -> np.ndarray:
        out = np.full((len(crops), len(self.classes)), 1e-4, dtype=np.float32)
        for i, (idx, p) in enumerate(zip(self._top_indices, self._top_probs, strict=True)):
            out[i, idx] = p
        return out


def test_suppress_contained_drops_subcomponent() -> None:
    big = (Box(x=10, y=10, w=50, h=50), 0.9)
    inner = (Box(x=15, y=15, w=20, h=20), 0.6)
    other = (Box(x=100, y=10, w=50, h=50), 0.85)
    kept = suppress_contained([big, inner, other])
    assert len(kept) == 2
    assert kept[0][0] == big[0]
    assert kept[1][0] == other[0]


def test_align_boxes_to_ocr_handles_traditional_oov_and_margin() -> None:
    # Classes include shinjitai 蔵 (U+8535) and 書 (U+66F8), NOT 訛 (OOV).
    classes = ["U+8535", "U+66F8", "U+5927"]
    # 4 boxes: box 0 = margin noise (大), box 1 = 藏 (matches 蔵 via align-v1), box 2 = 訛 (OOV), box 3 = 書
    boxes = [
        (Box(x=200, y=10, w=30, h=30), 0.5),
        (Box(x=150, y=10, w=30, h=30), 0.9),
        (Box(x=150, y=50, w=30, h=30), 0.9),
        (Box(x=150, y=90, w=30, h=30), 0.9),
    ]
    probs = np.array(
        [
            [0.0001, 0.0001, 0.99],
            [0.95, 0.01, 0.01],
            [0.05, 0.05, 0.05],
            [0.01, 0.95, 0.01],
        ],
        dtype=np.float32,
    )
    aligned = align_boxes_to_ocr(boxes, probs, classes, "藏訛書")
    assert len(aligned) == 4
    # Margin box kept unlabelled (keep-all-cuts)
    assert aligned[0].unicode is None
    # Traditional 藏 preserved even though classifier predicted shinjitai 蔵
    assert aligned[1].unicode == "U+85CF"
    # OOV char 訛 aligned cleanly between 藏 and 書
    assert aligned[2].unicode == "U+8A1B"
    assert aligned[3].unicode == "U+66F8"


def test_simplified_page_guard() -> None:
    assert is_simplified_dominant("师国为书与义经传")
    assert not is_simplified_dominant("師國爲書與義經傳")


def test_import_ancientdoc_end_to_end(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["type", "name", "OCR"])
        w.writeheader()
        w.writerow({"type": "楚辞类", "name": "楚辭集註page_8.png", "OCR": "藏書"})

    img_dir = tmp_path / "pages"
    book_dir = img_dir / "chuci-jizhu"
    book_dir.mkdir(parents=True)
    Image.new("RGB", (300, 300), (240, 235, 215)).save(book_dir / "p0008.jpg", format="JPEG")

    det = _FakeDetector(
        [
            (Box(x=200, y=20, w=40, h=40), 0.92),
            (Box(x=200, y=80, w=40, h=40), 0.90),
            (Box(x=50, y=20, w=30, h=30), 0.40),
        ]
    )
    clf = _FakeClassifier(
        classes=["U+8535", "U+66F8", "U+4E00"],
        top_indices=[0, 1, 2],
        top_probs=[0.95, 0.94, 0.90],
    )

    out_dir = tmp_path / "out"
    stats = import_ancientdoc(
        label_csv=csv_path,
        source_yaml=Path("data/sources/ancientdoc-chuci.yaml"),
        image_dir=img_dir,
        output_dir=out_dir,
        scale=1.0,
        register_images=False,
        file_map={("楚辞类", "楚辭集註page_8.png"): "imgs/楚辞类/楚辭集註/page_8.png"},
        detector=det,
        classifier=clf,
    )

    assert stats["documents"] == 1
    assert stats["pages"] == 1
    assert stats["units"] == 3
    assert stats["labelled"] == 2
    assert stats["unlabelled"] == 1

    docs = tables.read(out_dir / "documents.parquet", Document)
    pages = tables.read(out_dir / "pages.parquet", Page)
    lines = tables.read(out_dir / "lines.parquet", Line)
    units = tables.read(out_dir / "units.parquet", Unit)

    assert docs[0].id == "ancientdoc-chuci:chuci-jizhu"
    assert len(pages) == 1
    assert len(lines) == 2
    assert [u.unicode for u in units if u.unicode] == ["U+85CF", "U+66F8"]
    unlab = [u for u in units if u.unicode is None]
    assert len(unlab) == 1
    assert unlab[0].classification == Classification.UNIDENTIFIED
