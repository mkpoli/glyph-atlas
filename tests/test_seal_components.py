"""Tests of `scripts/build_seal_components.py` and Small Seal component lookup."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from glyph_atlas import han_components, refs, structures

ROOT = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "build_seal_components", ROOT / "scripts" / "build_seal_components.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_seal_components"] = module
    spec.loader.exec_module(module)
    return module


build = _module()


def test_seal_ids_rows_parse_valid_rows():
    text = (
        "# format=ids-input/seal-ids@1\n"
        "# license=Unicode-3.0 / OFL-1.1 / MIT\n"
        "char\tids\ttier\tbasis\tmin_sim\tmodern\n"
        "𽀁\t⿹𿕗𽀀\tderived\tsealie-cut\t0.649\t弌\n"
        "𽀔\t⿰𽀒𽙻\tderived\tsealie-cut\t0.859\t祜\n"
    )
    assert build.seal_ids_rows(text) == [
        ("U+3D001", "𽀁", "⿹𿕗𽀀", "derived", "sealie-cut", "0.649", "弌"),
        ("U+3D014", "𽀔", "⿰𽀒𽙻", "derived", "sealie-cut", "0.859", "祜"),
    ]


def test_seal_ids_rows_reject_bad_format_and_non_seal_chars():
    with pytest.raises(ValueError, match="unsupported seal-ids format"):
        build.seal_ids_rows("# format=other@2\nchar\tids\ttier\tbasis\tmin_sim\tmodern\n")

    with pytest.raises(ValueError, match="non-Small-Seal"):
        build.seal_ids_rows(
            "# format=ids-input/seal-ids@1\n"
            "char\tids\ttier\tbasis\tmin_sim\tmodern\n"
            "明\t⿰日月\tderived\tsealie-cut\t1.000\t明\n"
        )

    with pytest.raises(ValueError, match="unreadable Small Seal IDS"):
        build.seal_ids_rows(
            "# format=ids-input/seal-ids@1\n"
            "char\tids\ttier\tbasis\tmin_sim\tmodern\n"
            "𽀁\t⿰𽀀\tderived\tsealie-cut\t0.500\t弌\n"
        )


def test_committed_seal_ids_cover_over_8000_small_seal_characters():
    seals = han_components._seal_sequences()
    assert len(seals) >= 8000
    assert all(len(char) == 1 and 0x3D000 <= ord(char) <= 0x3FC3F for char in seals)
    assert refs.ids_sequences("𽀔") == ["⿰𽀒𽙻"]


def test_small_seal_component_search_and_direct_parts():
    assert han_components.direct("𽀔") == frozenset({"𽀒", "𽙻"})
    assert han_components.components("𽀔")["𽀒"] == 1
    assert han_components.query("𽀒𽙻") is not None
    assert "𽀔" in han_components.search("𽀒𽙻")
    assert "𽀇" in han_components.search("𽀀𽀀")


def test_seal_ids_leave_han_structure_policy_unchanged():
    # 𽀔 (祜) keeps its kSEAL_MCJK-proposed Han structure while gaining its Small Seal IDS sequence.
    assert refs.ids_sequences("𽀔") == ["⿰𽀒𽙻"]
    structure = structures.for_character("𽀔")
    assert structure is not None
    assert structure.label == "⿰示古"
