"""Unit tests for the changelog upload."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import publish


def test_manifest_goes_last_and_names_its_shards(tmp_path):
    (tmp_path / "manifest.json").write_text('{"projects": []}')
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "en.json").write_text("{}")
    shards = publish.iter_shards(tmp_path)
    assert [key for _, key in shards] == ["changelog/a/en.json", "changelog/manifest.json"]

    first = json.loads(publish.with_digest(tmp_path / "manifest.json", shards))
    assert first["projects"] == []
    (tmp_path / "a" / "en.json").write_text('{"entries": []}')
    assert json.loads(publish.with_digest(tmp_path / "manifest.json", shards))["digest"] != first["digest"]
