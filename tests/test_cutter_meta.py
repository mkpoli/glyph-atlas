"""Unit tests for per-book cutter provenance (`cutter_meta`) and `scripts/cutter_audit.py`."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from glyph_atlas import cutter_meta, tables
from glyph_atlas.schema import Box, Document, ReviewState, Script, Unit

AUDIT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "cutter_audit.py"


def _load_audit():
    spec = importlib.util.spec_from_file_location("cutter_audit", AUDIT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_build_and_stamp_cutter_meta_preserves_existing_meta() -> None:
    doc = Document(id="book:1", title="Test Book", meta={"edition": "Song"})
    cm = cutter_meta.build_cutter_meta(
        "cut_stream_headwords",
        segmentation="stream-tape-v1",
        layout=True,
        features=("gutter", "paper-sheet", "gutter"),
        extra={"mode": "tape"},
        cut_at="2026-12-09T15:00:00Z",
    )
    stamped = cutter_meta.stamp_documents([doc], cm)
    assert len(stamped) == 1
    assert stamped[0].meta["edition"] == "Song"
    assert stamped[0].meta["cutter"]["script"] == "cut_stream_headwords"
    assert stamped[0].meta["cutter"]["features"] == ["gutter", "paper-sheet"]
    assert stamped[0].meta["cutter"]["mode"] == "tape"
    assert stamped[0].meta["cutter"]["cut_at"] == "2026-12-09T15:00:00Z"


def test_is_stale_checks_version_and_required_features() -> None:
    assert cutter_meta.is_stale(None) == (True, ["no cutter provenance"])
    cm = {
        "script": "cut_stream_headwords",
        "glyph_cutter_version": "0.3.2",
        "features": ["gutter"],
    }
    stale, reasons = cutter_meta.is_stale(cm, min_cutter_version="0.4.0", required_features=("gutter", "paper-sheet"))
    assert stale is True
    assert "glyph-cutter 0.3.2 < 0.4.0" in reasons
    assert "missing feature:paper-sheet" in reasons

    fresh_cm = {
        "script": "cut_stream_headwords",
        "glyph_cutter_version": "0.4.0",
        "features": ["gutter", "paper-sheet"],
    }
    assert cutter_meta.is_stale(fresh_cm, min_cutter_version="0.4.0", required_features=("gutter", "paper-sheet")) == (
        False,
        [],
    )


def test_cutter_audit_scans_stamped_and_legacy_datasets(tmp_path: Path) -> None:
    audit = _load_audit()

    # 1. Stamped dataset
    d1 = tmp_path / "book-fresh"
    d1.mkdir()
    doc1 = Document(id="book-fresh:1", title="Fresh")
    cm = cutter_meta.build_cutter_meta(
        "cut_stream_headwords",
        segmentation="stream-tape-v1",
        layout=True,
        features=("paper-sheet", "gutter", "gloss-penalty"),
        cut_at="2026-12-09T15:00:00Z",
    )
    cm["glyph_cutter_version"] = "0.4.0"
    tables.write(d1 / "documents.parquet", cutter_meta.stamp_documents([doc1], cm), Document)
    tables.write(
        d1 / "units.parquet",
        [
            Unit(
                id="u:1",
                document_id="book-fresh:1",
                page_id="p:1",
                line_id="l:1",
                seq=0,
                box=Box(x=10, y=10, w=30, h=30),
                unicode="U+4E00",
                script=Script.HAN,
                method="detect-align",
                review=ReviewState.MACHINE,
            )
        ],
        Unit,
    )

    # 2. Legacy unstamped dataset (pre-provenance)
    d2 = tmp_path / "book-legacy"
    d2.mkdir()
    tables.write(d2 / "documents.parquet", [Document(id="book-legacy:1", title="Legacy")], Document)
    tables.write(
        d2 / "units.parquet",
        [
            Unit(
                id="u:2",
                document_id="book-legacy:1",
                page_id="p:2",
                line_id="l:2",
                seq=0,
                box=Box(x=10, y=10, w=30, h=30),
                unicode="U+4E00",
                script=Script.HAN,
                method="detect-align",
                review=ReviewState.MACHINE,
                meta={"segmentation": "stream-tape-v1"},
            )
        ],
        Unit,
    )

    all_rows = audit.scan_datasets(tmp_path, min_cutter_version="0.4.0", required_features=("paper-sheet",))
    by_name = {r["dataset"]: r for r in all_rows}
    assert by_name["book-fresh"]["stale"] is False
    assert by_name["book-fresh"]["units"] == 1
    assert by_name["book-legacy"]["stale"] is True
    assert by_name["book-legacy"]["segmentation"] == "stream-tape-v1"

    stale_rows = audit.scan_datasets(
        tmp_path, min_cutter_version="0.4.0", required_features=("paper-sheet",), stale_only=True
    )
    assert [r["dataset"] for r in stale_rows] == ["book-legacy"]
