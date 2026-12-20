"""Unit tests for scripts/collate_guangyun_glosses.py."""
from __future__ import annotations

import io
import json
import sqlite3
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import collate_guangyun_glosses as mod  # noqa: E402
from collate_guangyun_glosses import (  # noqa: E402
    crop_double_column_gloss,
    extract_fanqie,
    extract_fanqie_match,
    gloss_similarity,
    load_guangyun_reference,
    render_html_report,
    run_pilot,
)


def test_extract_fanqie():
    assert extract_fanqie("小飲也子芮切一") == "子芮"
    assert extract_fanqie("德紅反十七") == "德紅"
    assert extract_fanqie("東風菜義見上注") is None
    assert extract_fanqie_match("小飲也子芮切一") == ("子芮", "切")
    assert extract_fanqie_match("德紅反十七") == ("德紅", "反")
    assert extract_fanqie_match("東風菜義見上注") is None


def test_gloss_similarity():
    assert gloss_similarity("小飲也子芮切一", "小飲也子芮切一") == 1.0
    assert gloss_similarity("小歌也子苗切一", "小飲也子芮切一") > 0.7
    assert gloss_similarity("", "小飲也") == 0.0


def test_crop_double_column_gloss_splits_right_and_left():
    im = Image.new("L", (400, 1000), color=255)
    ctx = {"x": 0, "y": 0, "w": 400, "h": 1000}
    box = {"x": 100, "y": 100, "w": 100, "h": 100}
    res = crop_double_column_gloss(im, ctx, box, height_mult=3.0)
    assert res is not None
    full, right_col, left_col = res
    assert full.size == (100, 300)
    assert right_col.size == (50, 300)
    assert left_col.size == (50, 300)


def test_crop_double_column_gloss_applies_source_scale():
    # Context image is 1:1 with source pixels: context_box covers [0..800, 0..1600].
    # Page-space headword box is (100, 100, 50, 50) with source_scale=[2.0, 1.5],
    # so in source pixels the headword sits at x=[200..300], y=[150..225]
    # and the gloss strip directly beneath it sits at x=[200..300], y=[225..450] (height_mult=3.0).
    im = Image.new("L", (800, 1600), color=255)
    draw = ImageDraw.Draw(im)
    # Paint left half [200..250) dark (30) and right half [250..300) medium (120) in the expected gloss region.
    draw.rectangle((200, 225, 249, 449), fill=30)
    draw.rectangle((250, 225, 299, 449), fill=120)

    ctx = {"x": 0, "y": 0, "w": 800, "h": 1600}
    box = {"x": 100, "y": 100, "w": 50, "h": 50}
    res = crop_double_column_gloss(im, ctx, box, height_mult=3.0, source_scale=(2.0, 1.5))
    assert res is not None
    full, right_col, left_col = res
    assert full.size == (100, 225)
    assert left_col.size == (50, 225)
    assert right_col.size == (50, 225)
    assert left_col.getpixel((25, 100)) == 30
    assert right_col.getpixel((25, 100)) == 120


def test_crop_double_column_gloss_rejects_invalid_source_scale():
    im = Image.new("L", (400, 1000), color=255)
    ctx = {"x": 0, "y": 0, "w": 400, "h": 1000}
    box = {"x": 100, "y": 100, "w": 100, "h": 100}
    assert crop_double_column_gloss(im, ctx, box, source_scale=(0.0, 1.0)) is None
    assert crop_double_column_gloss(im, ctx, box, source_scale=(1.0, -2.0)) is None
    assert crop_double_column_gloss(im, ctx, box, source_scale=(1.0,)) is None


def test_load_guangyun_reference_keeps_unique_entries(tmp_path: Path):
    csv_file = tmp_path / "gy.csv"
    csv_file.write_text(
        "小韻號,小韻字號,韻目原貌,音韻地位,反切,直音,字頭,字頭說明,釋義,釋義參照\n"
        "1,1,東,端一東平,德紅,,東,,春方也德紅切,\n"
        "1,2,東,端一東平,德紅,,菄,,東風菜,\n"
        "2,1,冬,端一冬平,都宗,,東,,重複字頭,\n",
        encoding="utf-8",
    )
    ref = load_guangyun_reference(csv_file)
    assert "菄" in ref
    assert "東" not in ref  # duplicate headword excluded
    assert ref["菄"]["fanqie"] == "德紅"


def test_render_html_report_fanqie_suffix_empty_ref_and_api_base(tmp_path: Path):
    report = {
        "editions": [{"id": "guangyun-song", "label": "宋刊本（日本國會）"}],
        "entries": [
            {
                "char": "菄",
                "rhyme": "東",
                "phonology": "端一東平",
                "fanqie": "",
                "gloss": "東風菜義見上注",
                "witnesses": {
                    "guangyun-song": {
                        "crop_id": "abc123",
                        "strip_file": "abc123.png",
                        "ocr_text": "德紅反十七",
                        "ocr_fanqie": "德紅",
                        "ocr_fanqie_suffix": "反",
                        "similarity": 0.4,
                    },
                    "guangyun-jusong": {
                        "crop_id": "def456",
                        "error": "meta fetch failed: URLError: timed out",
                    },
                },
            }
        ],
    }
    render_html_report(report, tmp_path, api_base="https://preview.example.test/")
    html_out = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "反切：—" in html_out
    assert "反切：切" not in html_out
    assert "德紅反</span>" in html_out
    assert "https://preview.example.test/zh-Hant/crop/abc123" in html_out
    assert 'class="err"' in html_out
    assert "def456" in html_out


def _make_pilot_fixtures(tmp_path: Path) -> tuple[Path, Path]:
    csv_file = tmp_path / "gy.csv"
    csv_file.write_text(
        "小韻號,小韻字號,韻目原貌,音韻地位,反切,直音,字頭,字頭說明,釋義,釋義參照\n"
        "1,1,東,端一東平,德紅,,菄,,小飲也德紅反,\n",
        encoding="utf-8",
    )
    db_file = tmp_path / "atlas.sqlite"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE books (id INTEGER PRIMARY KEY, key TEXT NOT NULL);
        CREATE TABLE graphemes (id INTEGER PRIMARY KEY, text TEXT);
        CREATE TABLE crops (id INTEGER PRIMARY KEY, book INTEGER NOT NULL, char INTEGER, kind INTEGER NOT NULL);
        INSERT INTO books (id, key) VALUES (1, 'guangyun-song:1'), (2, 'guangyun-jusong:1');
        INSERT INTO graphemes (id, text) VALUES (1, '菄');
        INSERT INTO crops (id, book, char, kind) VALUES (101, 1, 1, 1), (102, 2, 1, 1);
        """
    )
    conn.commit()
    conn.close()
    return db_file, csv_file


class _FakeRecognizer:
    def __init__(self, *, has_ndl: bool = True, text: str = "德紅反"):
        self.engines = [{"name": "NDLkotenOCR"}] if has_ndl else [{"name": "Atlas classifier"}]
        self.text = text
        self.seen_pixels: list[int] = []

    def read(self, image: Image.Image) -> dict[str, Any]:
        self.seen_pixels.append(int(image.getpixel((image.width // 2, image.height // 2))))
        return {"candidates": [{"engine": "NDLkotenOCR", "text": self.text, "score": 0.9}]}


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_run_pilot_raises_when_ndl_engine_missing(tmp_path: Path):
    db_file, csv_file = _make_pilot_fixtures(tmp_path)
    with pytest.raises(RuntimeError, match="NDLkotenOCR"):
        run_pilot(
            db_file,
            csv_file,
            tmp_path / "out",
            min_editions=1,
            recognizer=_FakeRecognizer(has_ndl=False),
        )


def test_run_pilot_surfaces_network_and_json_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file, csv_file = _make_pilot_fixtures(tmp_path)

    def fail_network(req, timeout=15):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fail_network)
    with pytest.raises(RuntimeError, match="Failed to fetch or crop 2/2 witness"):
        run_pilot(
            db_file,
            csv_file,
            tmp_path / "out-net",
            min_editions=1,
            recognizer=_FakeRecognizer(),
        )

    def bad_json(req, timeout=15):
        return _FakeResponse(b"not-valid-json")

    monkeypatch.setattr(mod.urllib.request, "urlopen", bad_json)
    with pytest.raises(RuntimeError, match="JSONDecodeError"):
        run_pilot(
            db_file,
            csv_file,
            tmp_path / "out-json",
            min_editions=1,
            recognizer=_FakeRecognizer(),
        )


def test_run_pilot_applies_source_scale_and_surfaces_partial_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_file, csv_file = _make_pilot_fixtures(tmp_path)

    # Synthetic context image with distinct pixel values in the scaled gloss strip (scale=2.0).
    im = Image.new("L", (800, 1600), color=255)
    draw = ImageDraw.Draw(im)
    draw.rectangle((200, 300, 249, 619), fill=40)  # left subcolumn
    draw.rectangle((250, 300, 299, 619), fill=90)  # right subcolumn
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    cid_ok = mod.public_id(101)
    cid_bad = mod.public_id(102)

    def fake_urlopen(req, timeout=15):
        url = req.full_url
        if url.endswith(f"/atlas/characters/{cid_ok}"):
            payload = {
                "context_image": "/atlas/media/ctx101.png",
                "context_box": {"x": 0, "y": 0, "w": 800, "h": 1600},
                "box": {"x": 100, "y": 100, "w": 50, "h": 50},
                "source_scale": [2.0, 2.0],
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))
        if url.endswith(f"/atlas/characters/{cid_bad}"):
            payload = {
                "context_image": "/atlas/media/ctx102.png",
                "context_box": {"x": 0, "y": 0, "w": 800, "h": 1600},
                "box": {"x": 100, "y": 100, "w": 50, "h": 50},
                "source_scale": [2.0, 2.0],
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))
        if url.endswith("/atlas/media/ctx101.png"):
            return _FakeResponse(png_bytes)
        if url.endswith("/atlas/media/ctx102.png"):
            return _FakeResponse(b"corrupt-image-bytes")
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    # Default strict mode aborts on corrupt image fetch.
    with pytest.raises(RuntimeError, match=cid_bad):
        run_pilot(
            db_file,
            csv_file,
            tmp_path / "out-strict",
            api_base="https://preview.example.test",
            min_editions=1,
            recognizer=_FakeRecognizer(),
        )

    # Explicit allow_partial records the error on the witness and completes the valid witness.
    rec = _FakeRecognizer(text="德紅反")
    report = run_pilot(
        db_file,
        csv_file,
        tmp_path / "out-partial",
        api_base="https://preview.example.test",
        min_editions=1,
        allow_partial=True,
        recognizer=rec,
    )
    assert cid_bad in report["errors"]
    witnesses = report["entries"][0]["witnesses"]
    assert witnesses["guangyun-song"]["ocr_fanqie"] == "德紅"
    assert witnesses["guangyun-song"]["ocr_fanqie_suffix"] == "反"
    assert rec.seen_pixels == [90, 40]  # right subcol then left subcol from scaled coords
    assert "error" in witnesses["guangyun-jusong"]
    assert witnesses["guangyun-jusong"]["crop_id"] == cid_bad
