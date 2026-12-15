"""Unit tests for scripts/export_edition_headwords.py."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import export_edition_headwords as mod  # noqa: E402


def _make_fixture_db(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE codes(field TEXT NOT NULL, code INTEGER NOT NULL, key TEXT NOT NULL);
        INSERT INTO codes VALUES ('state', 0, 'pending'), ('state', 1, 'checked'), ('state', 2, 'flagged');
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, title TEXT);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, book INTEGER NOT NULL, rev INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE);
        CREATE TABLE crops(id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, book INTEGER NOT NULL, char INTEGER, state INTEGER NOT NULL);
        """
    )
    # Two volumes of guangyun-siku, inserted out of numeric order
    db.execute("INSERT INTO books VALUES (1, 'guangyun-siku:2', '廣韻卷二')")
    db.execute("INSERT INTO books VALUES (2, 'guangyun-siku:1', '廣韻卷一')")
    # Non-dictionary book should be ignored
    db.execute("INSERT INTO books VALUES (3, 'codh:200003076', '源氏物語')")

    # Pages: vol 1 has pages 2 and 1; vol 2 has page 1
    db.execute("INSERT INTO pages VALUES (10, 'corpus:gy:guangyun-siku:1:2', 2, 1)")
    db.execute("INSERT INTO pages VALUES (11, 'corpus:gy:guangyun-siku:1:1', 2, 1)")
    db.execute("INSERT INTO pages VALUES (12, 'corpus:gy:guangyun-siku:2:1', 1, 1)")
    db.execute("INSERT INTO pages VALUES (13, 'corpus:codh:1', 3, 1)")

    # Graphemes: encoded scalar, IDS unencoded, PUA unencoded
    db.execute("INSERT INTO graphemes VALUES (1, '東')")
    db.execute("INSERT INTO graphemes VALUES (2, '⿰木東')")
    db.execute("INSERT INTO graphemes VALUES (3, '\uE001')")
    db.execute("INSERT INTO graphemes VALUES (4, '冬')")

    # Crops: id = (page_id << 24) | slot
    rows = [
        ((10 << 24) | 1, 0, 2, 2, 1),     # vol1, page2, slot1, IDS, reviewed
        ((11 << 24) | 0, 0, 2, 1, 0),     # vol1, page1, slot0, 東, machine
        ((11 << 24) | 2, 0, 2, None, 2),  # vol1, page1, slot2, unlabelled, flagged
        ((12 << 24) | 0, 0, 1, 4, 0),     # vol2, page1, slot0, 冬, machine
        ((12 << 24) | 1, 0, 1, 3, 0),     # vol2, page1, slot1, PUA, machine
        ((12 << 24) | 2, 2, 1, 1, 0),     # candidate (kind=2) -> excluded
        ((13 << 24) | 0, 0, 3, 1, 0),     # non-dictionary -> excluded
    ]
    db.executemany("INSERT INTO crops VALUES (?, ?, ?, ?, ?)", rows)
    db.commit()
    db.close()


def test_public_id_crockford():
    assert mod.public_id(0) == "0"
    assert mod.public_id(31) == "z"
    assert mod.public_id(32) == "10"
    assert mod.public_id(10 << 24 | 1) == "500001"


def test_is_encoded_scalar():
    assert mod.is_encoded_scalar("東")
    assert mod.is_encoded_scalar("𢘐")
    assert not mod.is_encoded_scalar("")
    assert not mod.is_encoded_scalar("⿰木東")
    assert not mod.is_encoded_scalar("\uE001")
    assert not mod.is_encoded_scalar("⿰")


def test_export_editions_ordering_tiers_and_manifest(tmp_path: Path):
    db_path = tmp_path / "atlas.sqlite"
    out_dir = tmp_path / "out"
    _make_fixture_db(db_path)

    manifest = mod.export_editions(db_path, out_dir, sources_dir=tmp_path / "none", min_crops=1)
    assert manifest["schema"] == "glyph-atlas-edition-headwords/1"
    assert manifest["editions_count"] == 1

    ed = manifest["editions"][0]
    assert ed["id"] == "guangyun-siku"
    assert ed["work_id"] == "guangyun"
    assert ed["volumes"] == 2
    assert ed["pages"] == 3
    assert ed["total_crops"] == 5
    assert ed["unique_encoded"] == 2
    assert ed["unique_unencoded"] == 2
    assert ed["unlabelled_crops"] == 1
    assert ed["reviewed_crops"] == 1
    assert ed["flagged_crops"] == 1

    tsv_path = out_dir / ed["file"]
    raw = tsv_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ed["sha256"]

    lines = raw.decode("utf-8").splitlines()
    assert lines[0] == "char\tlocator\ttier\tcrop_id"
    # Verify exact reading order: vol1:p1:s0, vol1:p1:s2, vol1:p2:s1, vol2:p1:s0, vol2:p1:s1
    parsed = [line.split("\t") for line in lines[1:]]
    assert [(r[0], r[1], r[2]) for r in parsed] == [
        ("東", "1:1:0", "machine"),
        ("", "1:1:2", "flagged"),
        ("⿰木東", "1:2:1", "reviewed"),
        ("冬", "2:1:0", "machine"),
        ("\uE001", "2:1:1", "machine"),
    ]
    # Manifest file on disk matches return value
    on_disk = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk == manifest


def test_longkan_nlk_label_uses_catalogue_title():
    expected = "(新修)龍龕手鑑（韓國國立中央圖書館）"
    assert mod.EDITION_LABELS["longkan-nlk"] == expected
    stemma_path = Path(__file__).resolve().parent.parent / "apps" / "review" / "static" / "data" / "edition-stemma.json"
    stemma = json.loads(stemma_path.read_text(encoding="utf-8"))
    nlk = next(e for e in stemma["stage1"]["editions"] if e["id"] == "longkan-nlk")
    assert nlk["label"] == expected
    assert nlk["full_label"] == f"龍龕手鏡・{expected}"
    assert "朝鮮刻本" not in nlk["printing"]
    assert "朝鮮刻本" not in stemma_path.read_text(encoding="utf-8")


def test_kangxi_nlk2_bunkyu_1863_metadata_consistency():
    import yaml
    from glyph_atlas.corpus.sources import KNOWN
    from glyph_atlas.schema import Source

    repo = Path(__file__).resolve().parent.parent
    src_yaml = yaml.safe_load((repo / "data/sources/kangxi-zidian.yaml").read_text(encoding="utf-8"))
    Source.model_validate({k: src_yaml[k] for k in Source.model_fields if k in src_yaml})
    nlk2 = next(c for c in src_yaml["copies"] if c["id"] == "nlk2")
    assert nlk2["printing"] == "文久三年（1863）和刻本（三十九冊，上欄附篆文）"
    assert "文久三年" in nlk2["title"]
    assert "清刻" not in nlk2["title"]
    assert nlk2["dating"][0]["start"] == 1863
    assert nlk2["dating"][0]["end"] == 1863

    corpus_entry = next(s for s in KNOWN if s["name"] == "kangxi-zidian-nlk2")
    assert "文久三年（1863）" in corpus_entry["note"]
    assert "清刻" not in corpus_entry["note"]

    assert mod.EDITION_LABELS["kangxi-zidian-nlk2"] == "文久三年和刻附篆本三十九冊（韓國國立中央圖）"

    stemma = json.loads((repo / "apps/review/static/data/edition-stemma.json").read_text(encoding="utf-8"))
    stemma_nlk2 = next(e for e in stemma["stage1"]["editions"] if e["id"] == "kangxi-zidian-nlk2")
    assert stemma_nlk2["label"] == mod.EDITION_LABELS["kangxi-zidian-nlk2"]
    assert stemma_nlk2["printing"] == nlk2["printing"]
    assert stemma_nlk2["witness_start"] == 1863
    assert stemma_nlk2["witness_end"] == 1863
    assert stemma_nlk2["witness_label"] == "1863"
    assert stemma_nlk2["witness_year"] == 1863
    assert stemma_nlk2["witness_year_to"] == 1863
