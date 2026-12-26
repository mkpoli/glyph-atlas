"""Aligned dictionary crops survive uncertain labels and shape scores."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from glyph_atlas import longkan, tables, tape
from glyph_atlas.schema import Box, Classification, Line, Page, ReviewState, Unit, UnitRole


@pytest.mark.parametrize("kind", ["stream", "table"])
def test_aligned_crops_keep_low_scores_ids_blanks_and_doubtful_labels(tmp_path, monkeypatch, kind):
    path = Path(__file__).parents[1] / "scripts" / f"cut_{kind}_headwords.py"
    spec = importlib.util.spec_from_file_location(f"retention_{kind}", path)
    cut = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, cut)
    spec.loader.exec_module(cut)

    chars = ["金", "⿰金⿱コ十", "木", ""]
    boxes = [Box(x=10, y=20 * j, w=10, h=15) for j in range(10)]
    page = SimpleNamespace(pitch=10, candidates=[(20 * j, 0, b) for j, b in enumerate(boxes)])
    features = lambda image: np.ones(2, dtype=np.float32)
    monkeypatch.setattr(cut, "Detector", lambda *a, **kw: SimpleNamespace(boxes_at=lambda *a: []))
    monkeypatch.setattr(cut, "Classifier", lambda *a, **kw: SimpleNamespace(features=features))
    monkeypatch.setattr(cut, "classifier_path", lambda: tmp_path / "model.onnx")
    monkeypatch.setattr(cut.align, "load_run", lambda *a: SimpleNamespace(detector=None, score=0, nms=0))
    monkeypatch.setattr(tape, "Anchors", lambda *a: features)
    monkeypatch.setattr(tape, "half", lambda *a: page)
    monkeypatch.setattr(tape, "recut", lambda *a: page.candidates)
    monkeypatch.setattr(cut, "leaves", lambda *a, **kw: [
        (1, "https://example.org/page.png", None, Image.new("RGB", (200, 300))),
    ])
    similarities = np.full((4, 10), np.nan)
    similarities[0, 0] = -0.2
    similarities[2, 2] = 0.9
    posterior = np.zeros((4, 10))
    posterior[2, 2] = 0.95
    monkeypatch.setattr(tape, "similarity", lambda *a: similarities)
    monkeypatch.setattr(tape, "solve", lambda *a: ({j: j for j in range(4)}, 0.1))
    monkeypatch.setattr(tape, "posterior", lambda *a: posterior)

    if kind == "stream":
        source, copy = "pianhai", "zhiyuan"
        entries = [
            cut.StreamEntry(
                str(j), "2", char, 1, len(char) == 1, {},
                role=UnitRole.SECTION_LABEL if j == 2 else UnitRole.HEADWORD,
            )
            for j, char in enumerate(chars)
        ]
        monkeypatch.setattr(cut, "read_stream", lambda *a, **kw: entries)
        monkeypatch.setattr(cut, "locate", lambda *a: (0, 4, 4, 1.0))
    else:
        source, copy = "longkan-shoujing", "song"
        entries = [longkan.Entry(j, char, "", "2", "金", "去聲", 1)
                   for j, char in enumerate(chars)]
        monkeypatch.setattr(longkan, "read", lambda *a: {1: entries})
        monkeypatch.setattr(longkan, "paged", lambda *a: {
            1: [tape.Slot(char or None, 1, j) for j, char in enumerate(chars)],
        })
        # A component check can doubt even a high-similarity label.
        monkeypatch.setattr(longkan, "unsettled", lambda *a, **kw: {(2, 0)})
        monkeypatch.setattr(longkan, "kin", lambda *a: {})

    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", [str(path), source, copy, str(output),
                                    "--table", str(tmp_path), "--fonts", "unused", "--no-layout"])
    assert cut.main() == 0
    units = list(tables.read(output / "units.parquet", Unit))
    lines = list(tables.read(output / "lines.parquet", Line))
    pages = list(tables.read(output / "pages.parquet", Page))
    assert len(pages) == 1
    if kind == "stream":
        # Under keep-all-cuts, stream mode also retains all 6 unpaired candidate boxes as unlabelled crops.
        assert len(units) == len(lines) == 10
        aligned = [u for u in units if u.meta.get("label") != "unaligned headword candidate"]
        unpaired = [u for u in units if u.meta.get("label") == "unaligned headword candidate"]
        assert len(aligned) == 4 and len(unpaired) == 6
        assert all(u.unicode is None and u.classification == Classification.UNIDENTIFIED and u.role is None for u in unpaired)
        assert [u.role for u in aligned] == [
            UnitRole.HEADWORD, UnitRole.HEADWORD, UnitRole.SECTION_LABEL, UnitRole.HEADWORD,
        ]
        aligned_ids = {u.line_id for u in aligned}
        aligned_lines = [line for line in lines if line.id in aligned_ids]
    else:
        assert len(units) == len(lines) == 4
        aligned = units
        aligned_lines = lines
        assert all(u.role is UnitRole.HEADWORD for u in aligned)
    assert [u.text_source or "" for u in aligned] == chars
    assert [u.unicode for u in aligned] == ["U+91D1", None, "U+6728", None]
    assert [u.classification for u in aligned] == [
        Classification.IDENTIFIED, Classification.UNIDENTIFIED,
        Classification.IDENTIFIED, Classification.UNIDENTIFIED,
    ]
    enlarge = 1 if kind == "stream" else 2
    assert [u.box for u in aligned] == [cut.native(b, enlarge) for b in boxes[:4]]
    assert all(u.page_id == pages[0].id and u.review == ReviewState.MACHINE for u in units)
    assert [u.meta["similarity"] for u in aligned] == [-0.2, 0.0, 0.9, 0.0]
    assert [u.meta["posterior"] for u in aligned] == [0.0, 0.0, 0.95, 0.0]
    assert [line.match_confidence for line in aligned_lines] == [0.0, 0.0, 0.95, 0.0]
    if kind == "table":
        assert aligned[2].meta["unsettled"] is True
