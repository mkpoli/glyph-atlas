"""Unit tests for the Aerbote88/nom-ocr-data Hán-Nôm importer."""

from __future__ import annotations

import io
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from glyph_atlas import tables
from glyph_atlas.importers.nom_ocr_data import (
    import_nom_ocr_data,
    is_pua,
    is_standard_cjk,
)
from glyph_atlas.schema import Classification, Document, Line, Page, ReviewState, Unit


def _make_png_bytes(width: int = 200, height: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (245, 240, 225)).save(buf, format="PNG")
    return buf.getvalue()


def _write_sample_parquet(path: Path) -> None:
    img_bytes = _make_png_bytes()
    rows = [
        {
            "slug": "ai-nam-quoc-su-dien-ca-moq436rw",
            "page": 1,
            "width": 200,
            "height": 300,
            "image": {"bytes": img_bytes, "path": "p1.png"},
            "chars": [
                # Standard BMP CJK
                {"text": "大", "bbox_px": [150, 20, 30, 30], "confidence": 0.99, "offset": 0, "uncertain": False, "ids": "", "note": ""},
                # Ext B with trailing space (whitespace should be stripped)
                {"text": "𢚸 ", "bbox_px": [150, 60, 30, 30], "confidence": 0.92, "offset": 1, "uncertain": False, "ids": "", "note": ""},
                # Ext I SIP character
                {"text": "\U0003281e", "bbox_px": [150, 100, 30, 30], "confidence": 0.85, "offset": 2, "uncertain": False, "ids": "", "note": ""},
                # Plane 15 PUA (NomNaTong) -> kept unlabelled with nom_pua metadata
                {"text": "\U000f0b3e", "bbox_px": [150, 140, 30, 30], "confidence": 0.80, "offset": 3, "uncertain": False, "ids": "⿰口巴", "note": "pua-nom"},
                # Uncertain flag -> kept unlabelled even if text is CJK
                {"text": "南", "bbox_px": [100, 20, 30, 30], "confidence": 0.45, "offset": 4, "uncertain": True, "ids": "", "note": "smudged"},
                # Multi-char box -> kept unlabelled
                {"text": "馱𠊛", "bbox_px": [100, 60, 30, 30], "confidence": 0.50, "offset": 5, "uncertain": False, "ids": "", "note": ""},
            ],
        },
        {
            # Excluded watermarked work -> skipped completely
            "slug": "thanh-giao-yeu-ly-quoc-ngu-mtr7trnm",
            "page": 8,
            "width": 200,
            "height": 300,
            "image": {"bytes": img_bytes, "path": "p8.png"},
            "chars": [
                {"text": "主", "bbox_px": [150, 20, 30, 30], "confidence": 0.99, "offset": 0, "uncertain": False, "ids": "", "note": ""},
            ],
        },
    ]
    pq.write_table(pa.Table.from_pylist(rows), path)


def test_char_classification_helpers() -> None:
    assert is_standard_cjk("大")
    assert is_standard_cjk("𢚸")
    assert is_standard_cjk("\U0003281e")
    assert is_standard_cjk("\U0002edf6")  # Ext I
    assert not is_standard_cjk("；")
    assert not is_standard_cjk("\U000f0b3e")
    assert not is_standard_cjk("馱𠊛")
    assert is_pua("\U000f0b3e")
    assert is_pua("\ue001")
    assert not is_pua("大")


def test_import_nom_ocr_data_keep_all_cuts_and_exclusions(tmp_path: Path) -> None:
    parquet_path = tmp_path / "pages.parquet"
    _write_sample_parquet(parquet_path)

    source_yaml = Path("data/sources/nom-ocr-data.yaml")
    image_dir = tmp_path / "images"
    output_dir = tmp_path / "corpus"

    stats = import_nom_ocr_data(
        parquet_path=parquet_path,
        source_yaml=source_yaml,
        image_dir=image_dir,
        output_dir=output_dir,
        register_images=False,
    )

    assert stats["documents"] == 1
    assert stats["pages"] == 1
    assert stats["units"] == 6
    assert stats["labelled"] == 3
    assert stats["unlabelled"] == 3
    assert stats["pua"] == 1
    assert stats["uncertain"] == 1

    docs = tables.read(output_dir / "documents.parquet", Document)
    pages = tables.read(output_dir / "pages.parquet", Page)
    lines = tables.read(output_dir / "lines.parquet", Line)
    units = tables.read(output_dir / "units.parquet", Unit)

    assert len(docs) == 1
    assert docs[0].id == "nom-ocr-data:dai-nam-quoc-su-dien-ca"
    assert docs[0].origin == "vietnam"
    assert docs[0].shelfmark == "R.267"
    assert len(pages) == 1
    assert len(lines) == 2
    assert len(units) == 6

    by_text = {u.text_source: u for u in units}
    assert by_text["大"].unicode == "U+5927"
    assert by_text["大"].review == ReviewState.TRANSCRIBER
    assert by_text["𢚸"].unicode == "U+226B8"
    assert by_text["\U0003281e"].unicode == "U+3281E"

    pua_unit = by_text["\U000f0b3e"]
    assert pua_unit.unicode is None
    assert pua_unit.classification == Classification.AMBIGUOUS
    assert pua_unit.meta["nom_pua"] == "U+F0B3E"
    assert pua_unit.meta["nom_ocr_ids"] == "⿰口巴"
    assert pua_unit.meta["nom_ocr_note"] == "pua-nom"

    unc_unit = by_text["南"]
    assert unc_unit.unicode is None
    assert unc_unit.meta["uncertain"] is True
    assert unc_unit.review == ReviewState.MACHINE

    multi_unit = by_text["馱𠊛"]
    assert multi_unit.unicode is None
    assert multi_unit.meta["low_confidence"] is True
