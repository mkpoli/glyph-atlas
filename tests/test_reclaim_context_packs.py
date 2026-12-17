"""Tests for scripts/atlas3/reclaim_context_packs.py."""
from __future__ import annotations

import gzip
import hashlib
import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def reclaim(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("reclaim_context_packs")


def _key(ch: str) -> str:
    return ch * 64


def test_rewrite_bundle_strips_hosted_page_contexts_and_keeps_unhosted_and_cuts(reclaim):
    photo_k, crop_k, ctx_k, old_cut_k = _key("a"), _key("b"), _key("c"), _key("d")
    hosted = {
        "key": "doc:0",
        "book": 1,
        "rev": 3,
        "page": {"width": 1500, "height": 2000, "photo": f"/atlas/media/{photo_k}.webp"},
        "crops": [
            {
                "slot": 0,
                "id": "doc:0:0",
                "image": f"/atlas/media/{crop_k}.webp",
                "context_image": f"/atlas/media/{ctx_k}.webp",
                "context_box": {"x": 0, "y": 0, "w": 500, "h": 500},
                "context_image_place": ["packs/old.bin", 10, 200],
                "crop_box": {"x": 100, "y": 100, "w": 40, "h": 50},
                "cuts": [{"cut": 0, "image": f"/atlas/media/{old_cut_k}.webp"}],
            },
            # Retired crop stays untouched.
            {
                "slot": 1,
                "id": "doc:0:1",
                "retired": True,
                "context_image": f"/atlas/media/{_key('e')}.webp",
            },
        ],
    }

    updated, stripped = reclaim.rewrite_bundle(hosted)
    assert updated is not None
    assert updated["rev"] == 4
    assert stripped == {ctx_k}
    entry = updated["crops"][0]
    assert entry["context_basis"] == "page_photo"
    assert "context_image" not in entry
    assert "context_box" not in entry
    assert "context_image_place" not in entry
    assert entry["cuts"] == [{"cut": 0, "image": f"/atlas/media/{old_cut_k}.webp"}]
    assert updated["crops"][1]["retired"] is True

    # Referenced keys after rewrite keep photo, crop, historical cut, and retired crop's context, but not ctx_k.
    refs = reclaim.collect_bundle_keys(updated)
    assert {photo_k, crop_k, old_cut_k, _key("e")} <= refs
    assert ctx_k not in refs

    # Unhosted page (no page.photo) is untouched.
    unhosted = {**hosted, "page": {"width": 1500, "height": 2000}}
    assert reclaim.rewrite_bundle(unhosted) == (None, set())


def test_prune_compact_repoint_and_retire_guard(reclaim, tmp_path):
    media_dir = tmp_path / "media"
    out_dir = tmp_path / "compacted"

    # Build two fake packs in memory: pack_old has 100B live crop + 1000B dead context; pack_clean has only live data.
    crop_bytes = b"RIFF" + b"X" * 96
    ctx_bytes = b"RIFF" + b"Y" * 996
    photo_bytes = b"RIFF" + b"Z" * 296
    pack_old_data = crop_bytes + ctx_bytes
    pack_clean_data = photo_bytes
    backing = {"packs/old.bin": pack_old_data, "packs/clean.bin": pack_clean_data}

    crop_k = "000" + "1" * 61
    ctx_k = "000" + "2" * 61
    photo_k = "001" + "3" * 61

    shards = {
        "000": {
            "objects": ["packs/old.bin"],
            "keys": {
                crop_k[3:]: [0, 0, len(crop_bytes)],
                ctx_k[3:]: [0, len(crop_bytes), len(ctx_bytes)],
            },
        },
        "001": {
            "objects": ["packs/clean.bin"],
            "keys": {
                photo_k[3:]: [0, 0, len(photo_bytes)],
            },
        },
    }
    for prefix, shard in shards.items():
        reclaim.write_shard(media_dir, prefix, shard)

    # 1. Prune unreferenced context key (candidate_keys protects unrelated keys).
    prunable, reclaimable = reclaim.plan_prune(shards, referenced_keys={crop_k, photo_k}, candidate_keys={ctx_k, crop_k})
    assert prunable == [ctx_k]
    assert reclaimable == len(ctx_bytes)
    changed = reclaim.apply_prune(media_dir, shards, prunable)
    assert changed == ["000"]

    # 2. Analyze packs: packs/old.bin now has 100B live out of 100B span? Wait — ctx was after crop,
    # so let's also verify a pack where dead bytes precede a live entry (real interleaved pack).
    live_after_k = "000" + "4" * 61
    interleaved_bytes = b"RIFF" + b"W" * 196
    backing["packs/interleaved.bin"] = ctx_bytes + interleaved_bytes
    shards["000"]["objects"].append("packs/interleaved.bin")
    shards["000"]["keys"][live_after_k[3:]] = [1, len(ctx_bytes), len(interleaved_bytes)]
    reclaim.write_shard(media_dir, "000", shards["000"])

    stats, by_pack = reclaim.analyze_packs(
        shards,
        pack_sizes={"packs/old.bin": len(pack_old_data), "packs/interleaved.bin": len(backing["packs/interleaved.bin"])},
    )
    # Both trailing waste (packs/old.bin) and leading/interior waste (packs/interleaved.bin) are detected.
    assert stats["packs/old.bin"].waste_bytes == len(ctx_bytes)
    assert stats["packs/interleaved.bin"].waste_bytes == len(ctx_bytes)
    selected = reclaim.select_packs_to_compact(stats, min_waste_ratio=0.5, min_waste_bytes=500)
    assert [s.obj for s in selected] == ["packs/interleaved.bin", "packs/old.bin"]
    # Compact only packs/interleaved.bin for the repoint + retire check below.
    selected = [s for s in selected if s.obj == "packs/interleaved.bin"]

    # 3. Compact selected pack into content-addressed pack and verify SHA-256 + repointing.
    written, repoint_map = reclaim.compact_packs(
        [s.obj for s in selected],
        by_pack,
        lambda obj, off, sz: backing[obj][off : off + sz],
        out_dir,
    )
    assert len(written) == 1
    new_obj, new_path, new_size = written[0]
    expected_hash = hashlib.sha256(interleaved_bytes).hexdigest()
    assert new_obj == f"packs/{expected_hash}.bin"
    assert new_size == len(interleaved_bytes)
    assert new_path.read_bytes() == interleaved_bytes

    repointed = reclaim.repoint_shards(media_dir, shards, repoint_map)
    assert repointed == ["000"]
    reloaded = json.loads(gzip.decompress((media_dir / "000.json.gz").read_bytes()))
    assert "packs/interleaved.bin" not in reloaded["objects"]
    assert new_obj in reloaded["objects"]
    idx, off, sz = reloaded["keys"][live_after_k[3:]]
    assert (reloaded["objects"][idx], off, sz) == (new_obj, 0, len(interleaved_bytes))

    # 4. Retire guard blocks packs that are still referenced OR younger than 25h.
    now = 1_700_000_000.0
    retired = [
        {"object": "packs/interleaved.bin", "retired_at": now - 10 * 3600},  # too young
        {"object": "packs/old.bin", "retired_at": now - 30 * 3600},          # still referenced
    ]
    deletable, blocked = reclaim.check_retire_ready(retired, shards, now=now)
    assert deletable == []
    assert len(blocked) == 2

    # Once aged past 25h, unreferenced pack becomes deletable.
    deletable2, blocked2 = reclaim.check_retire_ready(
        [{"object": "packs/interleaved.bin", "retired_at": now - 26 * 3600}],
        shards,
        now=now,
    )
    assert deletable2 == ["packs/interleaved.bin"]
    assert blocked2 == []
