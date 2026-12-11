"""Tests for merging same-lineage cross-edition suggestions into v3 vote shards."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest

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


def _make_atlas(path: Path, crops: list[tuple[int, int]], build: str = "20261211T000000") -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE codes(field TEXT, code INTEGER, key TEXT)")
    conn.execute("CREATE TABLE crops(id INTEGER PRIMARY KEY, cut INTEGER NOT NULL)")
    conn.execute("INSERT INTO codes VALUES ('build', 0, ?)", (build,))
    conn.executemany("INSERT INTO crops VALUES (?, ?)", crops)
    conn.commit()
    conn.close()


def test_decode_crop_id_validation():
    _load("votes", VOTES)
    pub_mod = _load("publish_edition_suggestions", SCRIPT)

    valid = (42 << 24) | 3
    assert pub_mod.decode_crop_id(_encode_crockford(valid)) == valid

    for bad in ["", "0abc", "oabc", "1" * 12, "abc$def", _encode_crockford(5)]:
        with pytest.raises(ValueError):
            pub_mod.decode_crop_id(bad)


def test_merge_preserves_visual_and_context_and_deduplicates(tmp_path: Path):
    votes_mod = _load("votes", VOTES)
    pub_mod = _load("publish_edition_suggestions", SCRIPT)

    page_id = 42
    crop_a = (page_id << 24) | 3
    crop_b = (page_id << 24) | 9
    crop_missing = (page_id << 24) | 99
    cid_a = _encode_crockford(crop_a)
    cid_b = _encode_crockford(crop_b)
    cid_missing = _encode_crockford(crop_missing)

    atlas = tmp_path / "atlas.sqlite"
    _make_atlas(atlas, [(crop_a, 1), (crop_b, 0)])

    votes_dir = tmp_path / "votes"
    existing_visual = {"candidates": [{"text": "折", "score": 0.7, "engine": 0}], "votes": []}
    votes_mod.write(votes_dir, page_id, {3: {"cut": 1, "models": 2, "visual": existing_visual}})

    suggestions = [
        {"target_crop_id": cid_a, "suggested_char": "析", "source_edition": "guangyun-naj", "source_crop_id": "src1", "match_kind": "bracketed-substitution"},
        {"target_crop_id": cid_a, "suggested_char": "析", "source_edition": "guangyun-naj", "source_crop_id": "src1", "match_kind": "bracketed-substitution"},
        {"target_crop_id": cid_b, "suggested_char": "東", "source_edition": "guangyun-naj", "source_crop_id": "src2", "match_kind": "exact-anchor"},
        {"target_crop_id": cid_missing, "suggested_char": "西", "source_edition": "guangyun-naj", "source_crop_id": "src3", "match_kind": "exact-anchor"},
    ]

    build, paths, stats = pub_mod.merge_suggestions(suggestions, atlas, votes_dir, apply=True)
    assert build == "20261211T000000"
    assert len(paths) == 1
    assert stats["updated_crops"] == 2 and stats["missing_in_atlas"] == 1

    stored = votes_mod.read(votes_dir, page_id)
    assert stored[3]["visual"] == existing_visual
    assert stored[3]["models"] == 2
    assert stored[3]["edition"] == {"candidates": [["析", "guangyun-naj", "src1", "bracketed-substitution"]]}
    assert stored[9] == {"cut": 0, "models": None, "edition": {"candidates": [["東", "guangyun-naj", "src2", "exact-anchor"]]}}

    # Idempotent second run changes nothing
    _, paths2, stats2 = pub_mod.merge_suggestions(suggestions, atlas, votes_dir, apply=True)
    assert paths2 == [] and stats2["updated_crops"] == 0


def test_cut_guard_and_prune(tmp_path: Path):
    votes_mod = _load("votes", VOTES)
    pub_mod = _load("publish_edition_suggestions", SCRIPT)

    page_id = 7
    crop_newer = (page_id << 24) | 1
    crop_older = (page_id << 24) | 2
    atlas = tmp_path / "atlas.sqlite"
    _make_atlas(atlas, [(crop_newer, 3), (crop_older, 1)])

    votes_dir = tmp_path / "votes"
    visual = {"candidates": [{"text": "甲", "score": 0.9, "engine": 0}], "votes": []}
    votes_mod.write(votes_dir, page_id, {
        1: {"cut": 2, "models": 0, "visual": visual},
        2: {"cut": 4, "models": 0, "visual": visual},
        5: {"cut": 0, "models": 0, "visual": visual, "edition": {"candidates": [["舊", "ed", "s", "exact-anchor"]]}},
        6: {"cut": 0, "models": None, "edition": {"candidates": [["孤", "ed", "s2", "exact-anchor"]]}},
    })

    suggestions = [
        {"target_crop_id": _encode_crockford(crop_newer), "suggested_char": "新", "source_edition": "ed", "source_crop_id": "s1", "match_kind": "exact-anchor"},
        {"target_crop_id": _encode_crockford(crop_older), "suggested_char": "降", "source_edition": "ed", "source_crop_id": "s2", "match_kind": "exact-anchor"},
    ]
    _, paths, stats = pub_mod.merge_suggestions(suggestions, atlas, votes_dir, apply=True, prune=True)
    assert len(paths) == 1
    assert stats["stale_cut"] == 1
    assert stats["updated_crops"] == 1
    assert stats["pruned_crops"] == 2

    stored = votes_mod.read(votes_dir, page_id)
    # Slot 1 upgraded from cut 2 -> 3 (stale visual dropped)
    assert stored[1] == {"cut": 3, "models": None, "edition": {"candidates": [["新", "ed", "s1", "exact-anchor"]]}}
    # Slot 2 kept newer cut 4 + visual intact
    assert stored[2] == {"cut": 4, "models": 0, "visual": visual}
    # Slot 5 had edition pruned but kept visual
    assert stored[5] == {"cut": 0, "models": 0, "visual": visual}
    # Slot 6 was edition-only and removed completely
    assert 6 not in stored


def test_upload_staging_and_empty_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    votes_mod = _load("votes", VOTES)
    pub_mod = _load("publish_edition_suggestions", SCRIPT)

    page_id = 12
    crop = (page_id << 24) | 4
    atlas = tmp_path / "atlas.sqlite"
    _make_atlas(atlas, [(crop, 0)])
    sugg_file = tmp_path / "sugg.json"
    sugg_file.write_text(json.dumps({"suggestions": [
        {"target_crop_id": _encode_crockford(crop), "suggested_char": "天", "source_edition": "ed", "source_crop_id": "s", "match_kind": "exact-anchor"},
    ]}), encoding="utf-8")

    votes_dir = tmp_path / "votes"
    # Refuses --upload when votes_dir is missing/empty
    with pytest.raises(SystemExit):
        pub_mod.main(["--suggestions", str(sugg_file), "--atlas", str(atlas), "--votes", str(votes_dir), "--upload"])

    # Seed existing shard
    votes_mod.write(votes_dir, page_id, {})

    uploaded_calls: list[tuple[list[str], str]] = []
    fake_publish = types.ModuleType("publish")

    def fail_upload(files, prefix):
        raise RuntimeError("rclone transient error")

    fake_publish.upload = fail_upload
    monkeypatch.setitem(sys.modules, "publish", fake_publish)

    # Failed upload must not mutate votes_dir
    with pytest.raises(RuntimeError):
        pub_mod.main(["--suggestions", str(sugg_file), "--atlas", str(atlas), "--votes", str(votes_dir), "--upload"])
    assert votes_mod.read(votes_dir, page_id) == {}

    # Retry succeeds and commits staged shard into votes_dir
    def ok_upload(files, prefix):
        uploaded_calls.append(([f.name for f in files], prefix))

    fake_publish.upload = ok_upload
    assert pub_mod.main(["--suggestions", str(sugg_file), "--atlas", str(atlas), "--votes", str(votes_dir), "--upload"]) == 0
    assert uploaded_calls == [(["12.json.gz"], "v3/votes/20261211T000000/")]
    assert votes_mod.read(votes_dir, page_id)[4]["edition"] == {"candidates": [["天", "ed", "s", "exact-anchor"]]}
