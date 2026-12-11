"""Tests for merging same-lineage cross-edition suggestions into v3 vote shards."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/atlas3/publish_edition_suggestions.py"
VOTES = Path(__file__).resolve().parents[1] / "scripts/atlas3/votes.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _encode_crockford(n: int) -> str:
    alphabet = "0123456789abcdefghjkmnpqrstvwxyz"
    if n == 0:
        return "0"
    out = []
    while n:
        n, rem = divmod(n, 32)
        out.append(alphabet[rem])
    return "".join(reversed(out))


def test_merge_preserves_visual_and_context_and_deduplicates(tmp_path: Path):
    votes_mod = _load("votes", VOTES)
    pub_mod = _load("publish_edition_suggestions", SCRIPT)

    page_id = 42
    crop_a = (page_id << 24) | 3
    crop_b = (page_id << 24) | 9
    cid_a = _encode_crockford(crop_a)
    cid_b = _encode_crockford(crop_b)
    assert pub_mod.decode_crop_id(cid_a) == crop_a

    atlas = tmp_path / "atlas.sqlite"
    conn = sqlite3.connect(atlas)
    conn.execute("CREATE TABLE codes(field TEXT, code INTEGER, key TEXT)")
    conn.execute("CREATE TABLE crops(id INTEGER PRIMARY KEY, cut INTEGER NOT NULL)")
    conn.execute("INSERT INTO codes VALUES ('build', 0, '20261211T000000')")
    conn.execute("INSERT INTO crops VALUES (?, 1)", (crop_a,))
    conn.execute("INSERT INTO crops VALUES (?, 0)", (crop_b,))
    conn.commit()
    conn.close()

    votes_dir = tmp_path / "votes"
    existing_visual = {"candidates": [{"text": "折", "score": 0.7, "engine": 0}], "votes": []}
    votes_mod.write(votes_dir, page_id, {3: {"cut": 1, "models": 2, "visual": existing_visual}})

    suggestions = [
        {"target_crop_id": cid_a, "suggested_char": "析", "source_edition": "guangyun-naj", "source_crop_id": "src1", "match_kind": "bracketed-substitution"},
        {"target_crop_id": cid_a, "suggested_char": "析", "source_edition": "guangyun-naj", "source_crop_id": "src1", "match_kind": "bracketed-substitution"},
        {"target_crop_id": cid_b, "suggested_char": "東", "source_edition": "guangyun-naj", "source_crop_id": "src2", "match_kind": "exact-anchor"},
    ]

    build, paths, stats = pub_mod.merge_suggestions(suggestions, atlas, votes_dir, apply=True)
    assert build == "20261211T000000"
    assert len(paths) == 1
    assert stats["updated_crops"] == 2 and stats["missing_in_atlas"] == 0

    stored = votes_mod.read(votes_dir, page_id)
    assert stored[3]["visual"] == existing_visual
    assert stored[3]["models"] == 2
    assert stored[3]["edition"] == {"candidates": [["析", "guangyun-naj", "src1", "bracketed-substitution"]]}
    assert stored[9] == {"cut": 0, "models": None, "edition": {"candidates": [["東", "guangyun-naj", "src2", "exact-anchor"]]}}

    # Idempotent second run changes nothing
    _, paths2, stats2 = pub_mod.merge_suggestions(suggestions, atlas, votes_dir, apply=True)
    assert paths2 == [] and stats2["updated_crops"] == 0

    # Dry-run CLI works
    sugg_file = tmp_path / "sugg.json"
    sugg_file.write_text(json.dumps({"suggestions": suggestions}), encoding="utf-8")
    assert pub_mod.main(["--suggestions", str(sugg_file), "--atlas", str(atlas), "--votes", str(votes_dir)]) == 0
