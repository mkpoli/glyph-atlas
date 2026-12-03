"""Tests for scripts/cut_stream_headwords.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cut_stream_headwords.py"
_SPEC = importlib.util.spec_from_file_location("cut_stream_headwords_mod", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def test_kanripo_reader_handles_circles_entities_ids_and_colophons(tmp_path: Path) -> None:
    (tmp_path / "KR1j0057_000.txt").write_text("# header\n總目\n", encoding="utf-8")
    (tmp_path / "KR1j0057_001.txt").write_text(
        "# header\n"
        "<pb:1a>\n"
        "欽定四庫全書¶集韻卷一¶"
        "一○東(德紅切)(春方也)二○冬&KR0001;(都宗切)"
        "十一○孺[孑*(焉-正+?)](儒遇切或作[孑*(焉-正+?)]文七)"
        "\u3000集韻卷一\n",
        encoding="utf-8",
    )
    entries = _MOD.read_stream("kanripo", tmp_path)
    chars = [(e.char, e.encoded) for e in entries]
    assert chars == [
        ("東", True),
        ("冬", True),
        ("&KR0001;", False),
        ("孺", True),
        ("[孑*(焉-正+?)]", False),
    ]
    assert entries[0].gloss == len("德紅切春方也")
    assert entries[1].gloss == 0
    assert entries[2].gloss == len("都宗切")
