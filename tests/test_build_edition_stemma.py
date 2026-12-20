"""Tests for scripts/edition_stemma.py and scripts/build_edition_stemma.py."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_edition_stemma as build
import edition_stemma as es

REPO = Path(__file__).resolve().parent.parent


def test_classify_unicode_ref_and_rows():
    assert es.classify_unicode_ref("廣") == "ref-uro"
    assert es.classify_unicode_ref("\u3400") == "ref-ext-a"
    assert es.classify_unicode_ref("𠻜") == "ref-ext-bj"
    assert es.classify_unicode_ref("⿰口率") == "ref-unencoded"
    by_id = {r["id"]: r["values"] for r in es.compute_unicode_refs([{"廣", "\u3400", "𠻜", "⿰口率"}, {"廣", "韻"}])}
    assert by_id == {"ref-uro": [0.25, 1.0], "ref-ext-a": [0.25, 0.0], "ref-ext-bj": [0.25, 0.0], "ref-unencoded": [0.25, 0.0]}


def test_outgroup_prefers_surviving_witnesses():
    w = {
        "a": {"witness_year": 1704, "witness_year_to": 1704, "witness_label": "1704", "witness_kind": "witness"},
        "b": {"witness_year": 1169, "witness_year_to": 1169, "witness_label": "1169", "witness_kind": "witness"},
        "c": {"witness_year": 1008, "witness_year_to": 1008, "witness_label": "1008", "witness_kind": "composed"},
    }
    assert es.pick_outgroup(["a", "b", "c"], w) == ("b", "1169")
    assert es.pick_outgroup(["c"], w) == ("c", "1008")
    assert es.witness_of([(1008, None, "1008", "composed"), (1169, 1170, "1169", "witness")]) == {
        "witness_year": 1169, "witness_year_to": 1170, "witness_label": "1169", "witness_kind": "witness"}


def test_coverage_safe_parsimony_ignores_shared_absence():
    eds = ["a", "b", "c", "d"]
    mat, informative = es.compute_coverage_safe_parsimony(eds, {"a": {"a", "b", "c"}, "b": {"a", "b", "d"}, "c": {"c", "e"}, "d": {"d", "e"}})
    assert informative == 5
    assert mat[0][1] == 0.5
    assert mat[2][3] == 0.6667


def test_variant_substitutions_follow_grapheme_heads():
    heads = {"体": "體", "岭": "嶺"}
    crops = {"e1": {"體": "c1", "嶺": "c2"}, "e2": {"體": "c3", "嶺": "c4"}, "e3": {"体": "c5", "岭": "c6"}}
    res = es.compute_variant_substitutions(["e1", "e2", "e3"], crops, lambda ch: heads.get(ch, ch), outgroup="e1")
    assert res["variant_sub_count"] == 2
    assert res["variant_sub_dist"][0][1] == 0.0
    assert res["variant_sub_dist"][0][2] == 1.0
    assert [c["head"] for c in res["critical_variants"]] == ["嶺", "體"]
    assert res["nj_variant"]["children"][0]["name"] == "e1"


def test_registry_takes_unlisted_copies_into_their_siblings_work():
    reg = es.edition_registry(REPO / "data/sources", {"yupian-jin", "yupian-jin-nlc", "guangyun-shaoxing", "hdic-krm", "nowhere-x"})
    assert reg["yupian-jin-nlc"].work_id == "yupian"
    assert reg["yupian-jin-nlc"].label == "金刻本（十二冊）（中國國家圖書館）"
    assert reg["guangyun-shaoxing"].work_id == "guangyun"
    assert reg["hdic-krm"].holder.startswith("平安時代漢字字書")
    assert "nowhere-x" not in reg
    assert es.book_base("yupian-jin-nlc:3") == "yupian-jin-nlc"


def test_visual_sample_moves_little_when_headwords_are_added():
    pool = [chr(0x4E00 + k) for k in range(500)]
    before = es.visual_sample(pool, 80)
    after = es.visual_sample(pool + ["丁"], 80)
    assert len(set(before) - set(after)) <= 1


def test_crop_box_from_context_scales_and_validates():
    from PIL import Image

    im = Image.new("L", (500, 1000), color=255)
    ctx = {"x": 100, "y": 0, "w": 1000, "h": 2000}
    assert build.crop_box_from_context(im, ctx, {"x": 300, "y": 400, "w": 200, "h": 200}).size == (100, 100)
    assert build.crop_box_from_context(im, ctx, {"x": 0, "y": 0, "w": 50, "h": 50}) is None


def _fixture(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, title TEXT);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, book INTEGER NOT NULL, rev INTEGER NOT NULL);
        CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE, head INTEGER);
        CREATE TABLE crops(id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, book INTEGER NOT NULL, char INTEGER,
          state INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0, cut INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE book_dates(book INTEGER NOT NULL, axis TEXT NOT NULL, start INTEGER, end INTEGER, label TEXT NOT NULL);
        """
    )
    chars = [chr(0x4E00 + k) for k in range(150)]
    db.executemany("INSERT INTO graphemes VALUES (?, ?, NULL)", [(k + 1, c) for k, c in enumerate(chars)])
    db.execute("INSERT INTO graphemes VALUES (999, '体', 1000)")
    db.execute("INSERT INTO graphemes VALUES (1000, '體', NULL)")
    eds = ["jiyun-song", "jiyun-wul", "jiyun-tianyige"]
    for b, ed in enumerate(eds, start=1):
        db.execute("INSERT INTO books VALUES (?, ?, '')", (b, f"{ed}:1"))
        db.execute("INSERT INTO book_dates VALUES (?, 'witness', ?, NULL, ?)", (b, 1000 + 100 * b, str(1000 + 100 * b)))
        # Page 10b holds the first half, page 10b+1 the second; ids go out of reading order across pages.
        db.execute("INSERT INTO pages VALUES (?, ?, ?, 1)", (10 * b, f"corpus:{ed}:1:2", b))
        db.execute("INSERT INTO pages VALUES (?, ?, ?, 1)", (10 * b + 1, f"corpus:{ed}:1:1", b))
        order = list(range(150))
        if b == 2:
            order[10], order[11] = order[11], order[10]  # one order inversion in jiyun-wul
        for k, g in enumerate(order):
            page = 10 * b + (1 if k < 75 else 0)
            db.execute("INSERT INTO crops(id, kind, book, char) VALUES (?, 1, ?, ?)", ((page << 24) | k, b, g + 1))
        db.execute("INSERT INTO crops(id, kind, book, char) VALUES (?, 0, ?, 1)", (((10 * b) << 24) | 500, b))  # body text
        db.execute("INSERT INTO crops(id, kind, book, char) VALUES (?, 1, ?, NULL)", (((10 * b) << 24) | 501, b))  # unlabelled
    db.execute("INSERT INTO crops(id, kind, book, char) VALUES (?, 1, 3, 999)", ((30 << 24) | 502,))
    db.commit()
    db.close()


def test_build_from_a_database(tmp_path):
    path = tmp_path / "atlas.sqlite"
    _fixture(path)
    atlas = build.Atlas(build.LocalReader(path), REPO / "data/sources", log=lambda *_: None)
    song = next(e for e in atlas.editions if e.info.id == "jiyun-song")
    assert song.crops == 151  # body text left out, the unlabelled headword counted
    assert [h.char for h in song.stream[:2]] == ["一", "丁"]  # page keyed :1 reads before page keyed :2
    assert atlas.head_of("体") == "體"

    plan = es.plan(atlas.editions)
    req = plan.requests["jiyun"]
    assert set(req) == {"jiyun-song", "jiyun-wul", "jiyun-tianyige"}
    assert len(req["jiyun-song"]) == es.VISUAL_SAMPLE

    rng = np.random.default_rng(0)
    glyphs = {}
    for ed, chars in req.items():
        for cid in chars.values():
            v = rng.normal(size=8) + (5 if ed == "jiyun-tianyige" else 0)
            glyphs[cid] = es.Glyph(v / np.linalg.norm(v), v / np.linalg.norm(v), f"/atlas/media/{cid}.webp")
    doc = es.assemble(plan, atlas.editions, atlas.head_of, glyphs)
    s3 = doc["stage3"]["jiyun"]
    ids = s3["editions"]
    wul, song_i = ids.index("jiyun-wul"), ids.index("jiyun-song")
    assert s3["order_kendall_dist"][song_i][wul] > 0
    assert doc["stage1"]["per_work"]["jiyun"]["outgroup"] == "jiyun-song"
    assert s3["nj_structural"]["children"][0]["name"] == "jiyun-song"
    pair = doc["stage2"]["jiyun"]["pair_diffs"]["jiyun-song|jiyun-tianyige"]
    assert pair["n_compared"] == es.VISUAL_SAMPLE
    assert pair["divergent"][0]["crop_a"] == es.public_id(req["jiyun-song"][pair["divergent"][0]["char"]])
    assert s3["concordance"]["mantel_combined_vs_visual"] is not None

    # An edition without glyphs leaves the work out of the glyph comparison; it never reads as identical.
    no_song = {cid: g for cid, g in glyphs.items() if cid not in set(req["jiyun-song"].values())}
    partial = es.assemble(plan, atlas.editions, atlas.head_of, no_song)
    assert "jiyun" not in partial["stage2"]
    assert partial["stage3"]["jiyun"]["concordance"]["anomalies"] == []

    out = tmp_path / "edition-stemma.json"
    assert build.write_document({"generated_at": "2026-12-19T00:00:00Z", **doc}, out)
    first = out.read_bytes()
    assert not build.write_document({"generated_at": "2026-12-20T00:00:00Z", **doc}, out)
    assert out.read_bytes() == first
    assert json.loads(first)["generated_at"] == "2026-12-19T00:00:00Z"


def test_glyph_cache_round_trip(tmp_path):
    path = tmp_path / "cache.npz"
    cache = build.GlyphCache(path)
    dino = np.ones(768, np.float32) / np.sqrt(768)
    ink = np.linspace(0, 1, 4096, dtype=np.float32)
    cache.add("5:0:0", dino, ink, "/atlas/media/a.webp")
    cache.add("6:0:0", dino, ink, "/atlas/media/b.webp")
    cache.fail("7:0:0")
    cache.prune({"5:0:0", "7:0:0"})
    cache.save()
    again = build.GlyphCache(path)
    assert set(again.items) == {"5:0:0"}
    assert again.failed == {"7:0:0"}
    assert again.items["5:0:0"].image == "/atlas/media/a.webp"
    # A glyph reads the same fresh as from the cache, so a rebuild from the cache changes no distance.
    assert np.array_equal(again.items["5:0:0"].ink, cache.items["5:0:0"].ink)
    assert np.array_equal(again.items["5:0:0"].dino, cache.items["5:0:0"].dino)
    # Nothing new: the file is left alone.
    before = path.stat().st_mtime_ns
    again.prune({"5:0:0", "7:0:0"})
    again.save()
    assert path.stat().st_mtime_ns == before
