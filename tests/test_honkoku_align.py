"""Tests for Honkoku transcription alignment and blind-OCR guards."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from glyph_atlas import honkoku_align


def _write_page_texts(root: Path, doc_id: str, rows: list[tuple[int, str]]) -> None:
    doc_dir = root / doc_id
    doc_dir.mkdir(parents=True, exist_ok=True)
    table = pa.table(
        {
            "page_id": [f"hk:{doc_id}:{p}" for p, _ in rows],
            "source": ["honkoku-api"] * len(rows),
            "revision": ["2025-08-08T05:38:57Z"] * len(rows),
            "text_raw": [txt for _, txt in rows],
        }
    )
    pq.write_table(table, doc_dir / "page_texts.parquet")


def test_parse_honkoku_page_key() -> None:
    assert honkoku_align.parse_honkoku_page_key("hl:0B334CE8C1E66994B5442D53CCA993C0:64") == (
        "0B334CE8C1E66994B5442D53CCA993C0",
        65,
    )
    assert honkoku_align.parse_honkoku_page_key("hk:0B334CE8C1E66994B5442D53CCA993C0:65") == (
        "0B334CE8C1E66994B5442D53CCA993C0",
        65,
    )
    assert honkoku_align.parse_honkoku_page_key("ws:zh:scan:foo:1") is None


def test_honkoku_transcription_lookup_and_guard(tmp_path: Path) -> None:
    doc = "0B334CE8C1E66994B5442D53CCA993C0"
    _write_page_texts(tmp_path, doc, [(65, "吟遊意不在温潮。　楼上吾嫌浴客囂。　好買\n"), (66, "   \n")])
    honkoku_align._load_doc_page_texts.cache_clear()

    assert honkoku_align.has_ground_truth_transcription(f"hl:{doc}:64", honkoku_root=tmp_path) is True
    assert honkoku_align.has_ground_truth_transcription(f"hk:{doc}:65", honkoku_root=tmp_path) is True
    assert honkoku_align.has_ground_truth_transcription(f"hl:{doc}:65", honkoku_root=tmp_path) is False
    assert honkoku_align.has_ground_truth_transcription(f"hl:{doc}:99", honkoku_root=tmp_path) is False


def test_extract_honkoku_lines_strips_punctuation_and_ruby() -> None:
    raw = "　　　蒲郡雑詩\n\n吟遊意不在温潮。　楼上吾嫌浴客囂。　好買\n《振り仮名：浴客｜よくかく》\n"
    lines = honkoku_align.extract_honkoku_lines(raw)
    assert lines == [
        "蒲郡雑詩",
        "吟遊意不在温潮楼上吾嫌浴客囂好買",
        "浴客",
    ]


def test_align_honkoku_page_fixes_ocr_misread_and_preserves_kyujitai() -> None:
    # Reproduce 東参名勝案内 page 65 column (c1000cs: 囂 misread by OCR as 器) with a '。' box after 囂.
    chars = ["樓", "上", "吾", "嫌", "浴", "客", "器", "", "好", "買"]
    crops = []
    for idx, ch in enumerate(chars):
        is_punct = ch == ""
        crops.append(
            {
                "id": f"hl-gap:hl:DOC:64:{idx}",
                "label": ch,
                "box": {
                    "x": 2910,
                    "y": 1890 + idx * 48,
                    "w": 22 if is_punct else 42,
                    "h": 22 if is_punct else 44,
                },
            }
        )

    vocab = ["U+697C", "U+4E0A", "U+543E", "U+5ACC", "U+6D74", "U+5BA2", "U+597D", "U+8CB7", "other"]
    cls_index = {cp: i for i, cp in enumerate(vocab)}
    other_idx = cls_index["other"]

    def _one_hot(cp: str, p: float = 0.9) -> np.ndarray:
        arr = np.full(len(vocab), (1.0 - p) / (len(vocab) - 1), dtype=np.float32)
        arr[cls_index[cp]] = p
        return arr

    # 囂 (U+56C2) is OOV -> classifier puts probability on 'other'.
    probs_by_id = {
        crops[0]["id"]: _one_hot("U+697C"),  # 楼/樓
        crops[1]["id"]: _one_hot("U+4E0A"),  # 上
        crops[2]["id"]: _one_hot("U+543E"),  # 吾
        crops[3]["id"]: _one_hot("U+5ACC"),  # 嫌
        crops[4]["id"]: _one_hot("U+6D74"),  # 浴
        crops[5]["id"]: _one_hot("U+5BA2"),  # 客
        crops[6]["id"]: _one_hot("other", p=0.6),  # 囂 (misread by OCR as 器)
        crops[7]["id"]: _one_hot("other", p=0.1),  # 。
        crops[8]["id"]: _one_hot("U+597D"),  # 好
        crops[9]["id"]: _one_hot("U+8CB7"),  # 買
    }
    family_head = {"樓": "楼", "楼": "楼", "器": "器", "囂": "囂"}
    target_ids = {c["id"] for c in crops}

    aligned = honkoku_align.align_honkoku_page(
        crops,
        ["楼上吾嫌浴客囂好買"],
        probs_by_id,
        cls_index,
        other_idx,
        target_ids=target_ids,
        family_head=family_head,
        preserve_variants=True,
    )
    by_id = {c["id"]: ch for c, ch, _ in aligned}
    # 器 -> 囂 MUST be fixed, while 樓 (variant of 楼) is preserved.
    assert by_id.get(crops[6]["id"]) == "囂"
    assert crops[0]["id"] not in by_id


def test_ocr_type_books_skips_transcribed_honkoku_pages(tmp_path: Path, capsys) -> None:
    import sys

    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import ocr_type_books

    doc = "0B334CE8C1E66994B5442D53CCA993C0"
    honkoku_root = tmp_path / "honkoku"
    _write_page_texts(honkoku_root, doc, [(65, "楼上吾嫌浴客囂")])
    honkoku_align._load_doc_page_texts.cache_clear()

    atlas_db = tmp_path / "atlas.sqlite"
    conn = sqlite3.connect(atlas_db)
    conn.executescript(
        """
        CREATE TABLE graphemes (id INTEGER PRIMARY KEY, text TEXT);
        CREATE TABLE books (id INTEGER PRIMARY KEY, key TEXT, title TEXT);
        CREATE TABLE pages (id INTEGER PRIMARY KEY, key TEXT, book INTEGER, rev INTEGER);
        INSERT INTO graphemes VALUES (1, '囂');
        INSERT INTO books VALUES (1, 'hl:0B334CE8C1E66994B5442D53CCA993C0', '東参名勝案内');
        INSERT INTO pages VALUES (770, 'hl:0B334CE8C1E66994B5442D53CCA993C0:64', 1, 1);
        """
    )
    conn.commit()
    conn.close()

    pages_dir = tmp_path / "pages"
    pages_dir.mkdir()
    (pages_dir / "770-1.json.gz").write_bytes(gzip.compress(json.dumps({"crops": []}).encode()))
    out_json = tmp_path / "out.json"

    rc = ocr_type_books.main(
        [
            str(out_json),
            "--atlas-db",
            str(atlas_db),
            "--pages-dir",
            str(pages_dir),
            "--honkoku-root",
            str(honkoku_root),
            "--book",
            f"hl:{doc}",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr().out
    assert "Skipped 1 page(s) with existing Honkoku transcriptions" in captured
    assert not out_json.exists()
