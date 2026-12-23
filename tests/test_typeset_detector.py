"""Unit tests for Typeset Detector v2, outer-margin HeaderHead, and gap-fill integration."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from models.typeset.header_head import HeaderHead


def test_detector_forward_shape_and_positive_size() -> None:
    torch = pytest.importorskip("torch")
    from models.typeset.model import ROLES, Detector

    model = Detector(pretrained=False).eval()
    x = torch.rand(1, 3, 128, 128)
    with torch.inference_mode():
        out = model(x)
    assert out.shape == (1, 5 + len(ROLES), 32, 32)
    assert (out[:, 3:5] > 0).all()


def test_page_contrast_normalize_stretches_faded_ink_and_handles_flat() -> None:
    pytest.importorskip("torch")
    from models.typeset.predict import page_contrast_normalize

    arr = np.full((100, 100, 3), 210, dtype=np.uint8)
    arr[20:40, 20:40] = 60  # foreground ink
    arr[60:80, 60:80] = 165  # pale show-through
    norm = page_contrast_normalize(arr)
    assert int(norm[25, 25, 0]) <= 10
    assert int(norm[70, 70, 0]) >= 165
    assert int(norm[5, 5, 0]) == 255

    flat = np.full((64, 64, 3), 180, dtype=np.uint8)
    assert np.array_equal(page_contrast_normalize(flat), flat)


def _synthetic_spread() -> tuple[list[dict], int, int]:
    """Synthetic two-leaf spread: 6 dense main columns per leaf + outer-margin 柱/ノンブル + ruby."""
    w, h = 2000, 1400
    cuts: list[dict] = []
    # Left leaf: main cols at x=300, 380, 460, 540, 620, 700 (20 chars each)
    for cx in (300, 380, 460, 540, 620, 700):
        for r in range(20):
            y = 150 + r * 55
            cuts.append({"box": [cx - 24, y, cx + 24, y + 48], "role": "main"})
    # Left outer-margin 柱 (4 smaller chars) + ノンブル (2 chars) at x=160
    for r in range(6):
        y = 200 + r * 42
        cuts.append({"box": [142, y, 178, y + 36], "role": "header"})
    # Right leaf: main cols at x=1200, 1280, 1360, 1440, 1520, 1600
    for cx in (1200, 1280, 1360, 1440, 1520, 1600):
        for r in range(20):
            y = 150 + r * 55
            cuts.append({"box": [cx - 24, y, cx + 24, y + 48], "role": "main"})
    # Right outer-margin 柱 (4 chars at x=1760) + slightly inward ノンブル (2 chars at x=1720)
    for r in range(4):
        y = 200 + r * 42
        cuts.append({"box": [1742, y, 1778, y + 36], "role": "header"})
    for r in range(2):
        y = 1000 + r * 42
        cuts.append({"box": [1702, y, 1738, y + 36], "role": "header"})
    # Ruby beside right-leaf column
    cuts.append({"box": [1630, 200, 1648, 218], "role": "ruby"})
    return cuts, w, h


def test_header_head_fit_save_load_and_apply(tmp_path: Path) -> None:
    pytest.importorskip("torch")
    cuts, w, h = _synthetic_spread()
    head = HeaderHead.fit([(cuts, w, h)])
    out_path = tmp_path / "header-head.json"
    head.save(out_path)
    loaded = HeaderHead.load(out_path)

    # Reset all non-ruby roles to main and verify HeaderHead recovers the 8 outer-margin headers cleanly
    preds = [
        {"box": list(c["box"]), "role": "ruby" if c["role"] == "ruby" else "main", "score": 0.9}
        for c in cuts
    ]
    loaded.apply(preds, w, h)
    pred_hdrs = [i for i, c in enumerate(preds) if c["role"] == "header"]
    gt_hdrs = [i for i, c in enumerate(cuts) if c["role"] == "header"]
    assert pred_hdrs == gt_hdrs
    assert preds[-1]["role"] == "ruby"


def test_select_typeset_gap_boxes_preserves_roles_and_skips_overlaps() -> None:
    pytest.importorskip("glyph_cutter.typeset")
    from glyph_cutter.schema import Box as CutterBox

    from scripts.fill_honkoku_gaps import select_typeset_gap_boxes

    existing = [CutterBox(100.0, 100.0, 40.0, 40.0)]
    cuts = [
        {"box": [102, 101, 139, 138], "role": "main", "score": 0.95},  # overlaps existing -> skip
        {"box": [200, 100, 240, 140], "role": "warichu", "score": 0.88},  # keep
        {"box": [40, 100, 72, 132], "role": "header", "score": 0.82},  # keep outer header
        {"box": [242, 105, 258, 121], "role": "ruby", "score": 0.76},  # keep ruby
    ]
    selected = select_typeset_gap_boxes(cuts=cuts, existing_boxes=existing, width=1000, height=800)
    assert len(selected) == 3
    assert [meta["role"] for _, meta in selected] == ["warichu", "header", "ruby"]


def test_inverse_rotate_box_encloses_all_four_corners_and_blank_skew_is_zero() -> None:
    pytest.importorskip("torch")
    import cv2
    from PIL import Image

    from models.typeset.predict import _inverse_rotate_box, estimate_skew

    # Blank page must return 0.0 instead of scanning to -4.0
    assert estimate_skew(Image.new("RGB", (400, 500), "white")) == 0.0

    # 40x80 box rotated back by 4 degrees must expand to enclose all 4 corners (~45.5x82.6)
    m_inv = cv2.getRotationMatrix2D((250.0, 250.0), -4.0, 1.0)
    mapped = _inverse_rotate_box([100, 100, 140, 180], m_inv, x_off=0, width=1000, height=1000)
    assert mapped is not None
    assert (mapped[2] - mapped[0]) >= 45
    assert (mapped[3] - mapped[1]) >= 82


def test_dedupe_overlapping_cuts_removes_stacked_ruby_and_ruby_inside_main() -> None:
    pytest.importorskip("torch")
    from models.typeset.predict import _dedupe_overlapping_cuts

    cuts = [
        {"box": [100, 100, 160, 160], "role": "main", "score": 0.92},
        {"box": [140, 105, 158, 125], "role": "ruby", "score": 0.80},  # inside main -> drop
        {"box": [165, 100, 185, 122], "role": "ruby", "score": 0.85},  # clean ruby -> keep
        {"box": [167, 104, 184, 120], "role": "ruby", "score": 0.60},  # duplicate stacked ruby -> drop
        {"box": [165, 124, 185, 144], "role": "ruby", "score": 0.82},  # adjacent ruby -> keep
    ]
    out = _dedupe_overlapping_cuts(cuts)
    assert len(out) == 3
    assert [c["box"] for c in out] == [
        [100, 100, 160, 160],
        [165, 100, 185, 122],
        [165, 124, 185, 144],
    ]


def test_filter_ruby_speckles_drops_dust_dots_and_keeps_real_kana() -> None:
    pytest.importorskip("torch")
    from models.typeset.predict import _filter_ruby_speckles

    arr = np.full((200, 200, 3), 255, dtype=np.uint8)
    # 4x4 dust dot inside a 20x20 ruby box
    arr[28:32, 28:32] = 10
    # Real kana stroke (16px tall L-shape) inside a 22x22 ruby box
    arr[62:78, 65:68] = 10
    arr[75:78, 65:76] = 10
    cuts = [
        {"box": [20, 20, 40, 40], "role": "ruby", "score": 0.55},
        {"box": [60, 60, 82, 82], "role": "ruby", "score": 0.65},
        {"box": [100, 100, 150, 150], "role": "main", "score": 0.90},
    ]
    out = _filter_ruby_speckles(cuts, arr, pitch=60.0)
    assert [c["box"] for c in out] == [[60, 60, 82, 82], [100, 100, 150, 150]]



