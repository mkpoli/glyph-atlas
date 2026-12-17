"""Tests for scripts/atlas3/reclaim_context_packs.py."""
from __future__ import annotations

import gzip
import hashlib
import importlib
import json
import sqlite3
from pathlib import Path

import pytest


@pytest.fixture
def reclaim(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("reclaim_context_packs")


def _key(ch: str) -> str:
    return ch * 64


def test_rewrite_bundle_strips_hosted_page_contexts_and_protects_cuts_encodings_and_invalid_scales(reclaim):
    photo_k, crop_k, ctx_k, old_cut_k, enc_k = _key("a"), _key("b"), _key("c"), _key("d"), _key("f")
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
                "source_scale": [2, 2],
                "cuts": [{"cut": 0, "image": f"/atlas/media/{old_cut_k}.webp"}],
                "encodings": [{"image": f"/atlas/media/{enc_k}.webp"}],
            },
            # Invalid source_scale must NOT have its context stripped (Worker pagePhotoContextFor rejects it).
            {
                "slot": 1,
                "id": "doc:0:1",
                "image": f"/atlas/media/{crop_k}.webp",
                "context_image": f"/atlas/media/{_key('e')}.webp",
                "crop_box": {"x": 100, "y": 100, "w": 40, "h": 50},
                "source_scale": [0, 1],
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
    assert updated["crops"][1]["context_image"] == f"/atlas/media/{_key('e')}.webp"

    # Referenced keys keep photo, crop, historical cut, encodings, and untouched slot 1, but not ctx_k.
    refs = reclaim.collect_bundle_keys(updated)
    assert {photo_k, crop_k, old_cut_k, enc_k, _key("e")} <= refs
    assert ctx_k not in refs

    # Unhosted page (no page.photo) is untouched.
    unhosted = {**hosted, "page": {"width": 1500, "height": 2000}}
    assert reclaim.rewrite_bundle(unhosted) == (None, set())


def test_load_live_page_bundles_reads_exact_revision_and_fails_on_missing(reclaim, tmp_path):
    db = tmp_path / "atlas.sqlite"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE pages(id INTEGER PRIMARY KEY, rev INTEGER NOT NULL)")
        con.execute("INSERT INTO pages VALUES (1, 2)")
    bundles_dir = tmp_path / "pages"
    bundles_dir.mkdir()
    # Both rev 1 (stale) and rev 2 (live) exist; loader must read only rev 2.
    (bundles_dir / "1-1.json.gz").write_bytes(gzip.compress(json.dumps({"rev": 1, "crops": []}).encode()))
    (bundles_dir / "1-2.json.gz").write_bytes(gzip.compress(json.dumps({"rev": 2, "crops": []}).encode()))
    loaded = reclaim.load_live_page_bundles(db, bundles_dir)
    assert [(pid, rev, b["rev"]) for pid, rev, b in loaded] == [(1, 2, 2)]

    # Missing live bundle raises FileNotFoundError rather than silently skipping.
    with sqlite3.connect(db) as con:
        con.execute("INSERT INTO pages VALUES (2, 1)")
    with pytest.raises(FileNotFoundError, match="2-1.json.gz"):
        reclaim.load_live_page_bundles(db, bundles_dir)


def test_prune_dead_pack_compact_repoint_and_post_upload_retire_guard(reclaim, tmp_path):
    media_dir = tmp_path / "media"
    out_dir = tmp_path / "compacted"

    crop_bytes = b"RIFF" + b"X" * 96
    ctx_bytes = b"RIFF" + b"Y" * 996
    photo_bytes = b"RIFF" + b"Z" * 296
    interleaved_bytes = b"RIFF" + b"W" * 196
    backing = {
        "packs/old.bin": crop_bytes + ctx_bytes,
        "packs/clean.bin": photo_bytes,
        "packs/interleaved.bin": ctx_bytes + interleaved_bytes,
        "packs/dead.bin": ctx_bytes,
    }

    crop_k = "000" + "1" * 61
    ctx_k = "000" + "2" * 61
    photo_k = "001" + "3" * 61
    live_after_k = "000" + "4" * 61

    shards = {
        "000": {
            "objects": ["packs/old.bin", "packs/interleaved.bin"],
            "keys": {
                crop_k[3:]: [0, 0, len(crop_bytes)],
                ctx_k[3:]: [0, len(crop_bytes), len(ctx_bytes)],
                live_after_k[3:]: [1, len(ctx_bytes), len(interleaved_bytes)],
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
        reclaim.write_shard(media_dir, prefix, shard, queue_unsent=False)

    # 1. Prune candidate context key and verify shard is queued in unsent.
    prunable, reclaimable = reclaim.plan_prune(
        shards,
        referenced_keys={crop_k, photo_k, live_after_k},
        candidate_keys={ctx_k, crop_k},
    )
    assert prunable == [ctx_k]
    assert reclaimable == len(ctx_bytes)
    assert reclaim.apply_prune(media_dir, shards, prunable) == ["000"]
    assert "000" in (media_dir / "unsent").read_text().split()

    # 2. Analyze packs: detects dead pack (packs/dead.bin), trailing waste (packs/old.bin), and leading waste.
    stats, by_pack = reclaim.analyze_packs(shards, pack_sizes={k: len(v) for k, v in backing.items()})
    assert [s.obj for s in reclaim.select_dead_packs(stats)] == ["packs/dead.bin"]
    selected = reclaim.select_packs_to_compact(stats, min_waste_ratio=0.5, min_waste_bytes=500)
    assert [s.obj for s in selected] == ["packs/interleaved.bin", "packs/old.bin"]

    # 3. Compact packs/interleaved.bin and repoint shards.
    written, repoint_map = reclaim.compact_packs(
        ["packs/interleaved.bin"],
        by_pack,
        lambda obj, off, sz: backing[obj][off : off + sz],
        out_dir,
    )
    assert len(written) == 1
    new_obj, new_path, new_size = written[0]
    assert new_obj == f"packs/{hashlib.sha256(interleaved_bytes).hexdigest()}.bin"
    assert new_size == len(interleaved_bytes)
    assert new_path.read_bytes() == interleaved_bytes

    assert reclaim.repoint_shards(media_dir, shards, repoint_map) == ["000"]
    reloaded = json.loads(gzip.decompress((media_dir / "000.json.gz").read_bytes()))
    assert "packs/interleaved.bin" not in reloaded["objects"]
    assert new_obj in reloaded["objects"]

    # 4. Retire guard blocks pending_upload, still-referenced, and <25h post-upload packs.
    now = 1_700_000_000.0
    records = [
        {"object": "packs/interleaved.bin", "status": "pending_upload", "uploaded_at": None},
        {"object": "packs/old.bin", "status": "uploaded", "uploaded_at": now - 30 * 3600},
    ]
    deletable, blocked = reclaim.check_retire_ready(records, shards, now=now)
    assert deletable == []
    assert len(blocked) == 2

    # Mark uploaded starts the 25h clock; after 26h, unreferenced pack is deletable.
    assert reclaim.mark_retired_uploaded(records, uploaded_at=now - 26 * 3600) == 1
    deletable2, blocked2 = reclaim.check_retire_ready(records, shards, now=now)
    assert deletable2 == ["packs/interleaved.bin"]
    assert len(blocked2) == 1


def test_rewrite_iiif_bundle_strips_unit_scale_and_historical_cut_contexts_and_audits_corpus_packs(reclaim):
    crop_k, ctx_k, cut_img_k, cut_ctx_k = _key("1"), _key("2"), _key("3"), _key("4")
    iiif_bundle = {
        "key": "hl:0",
        "book": 1,
        "rev": 2,
        "page": {"width": 5951, "height": 4324, "photo": None, "service": "https://iiif.example.org/iiif/2/p1"},
        "crops": [
            {
                "slot": 0,
                "id": "hl:0:0",
                "image": f"/atlas/media/{crop_k}.webp",
                "context_image": f"/atlas/media/{ctx_k}.webp",
                "context_box": {"x": 0, "y": 0, "w": 500, "h": 500},
                "crop_box": {"x": 100, "y": 100, "w": 50, "h": 50},
                "source_scale": [1, 1],
                "cuts": [{"cut": 0, "image": f"/atlas/media/{cut_img_k}.webp", "context_image": f"/atlas/media/{cut_ctx_k}.webp"}],
            },
            # Non-unit source_scale on IIIF-only page must NOT be stripped (iiifContextFor requires 1:1).
            {
                "slot": 1,
                "id": "hl:0:1",
                "image": f"/atlas/media/{crop_k}.webp",
                "context_image": f"/atlas/media/{_key('5')}.webp",
                "crop_box": {"x": 100, "y": 100, "w": 50, "h": 50},
                "source_scale": [2, 2],
            },
        ],
    }
    updated, stripped = reclaim.rewrite_bundle(iiif_bundle)
    assert updated is not None and updated["rev"] == 3
    assert stripped == {ctx_k, cut_ctx_k}
    assert updated["crops"][0]["context_basis"] == "derived_viewport"
    assert updated["crops"][0]["cuts"] == [{"cut": 0, "image": f"/atlas/media/{cut_img_k}.webp"}]
    assert updated["crops"][1]["context_image"] == f"/atlas/media/{_key('5')}.webp"

    # Corpus pack audit reads record_place pointers and protects referenced corpus media keys.
    corpus_img_k, corpus_ctx_k = _key("6"), _key("7")
    rec_bytes = json.dumps({"image": f"/atlas/media/{corpus_img_k}.webp", "context_image": f"/atlas/media/{corpus_ctx_k}.webp"}).encode()
    corpus_bundle = {"key": "corpus:0", "rev": 1, "page": None, "crops": [{"slot": 0, "record_place": ["packs/c.bin", 0, len(rec_bytes)]}]}
    keys = reclaim.collect_corpus_pack_keys([corpus_bundle], lambda _o, off, sz: rec_bytes[off : off + sz])
    assert keys == {corpus_img_k, corpus_ctx_k}
