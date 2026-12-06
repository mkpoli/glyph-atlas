from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw

from glyph_atlas import tables
from glyph_atlas.importers.kandian import import_kandian_zip, map_rect
from glyph_atlas.schema import Document, Line, Page, Unit


def _make_synthetic_page(w: int, h: int) -> Image.Image:
    rng = np.random.default_rng(42)
    img = Image.new("L", (w, h), 235)
    draw = ImageDraw.Draw(img)
    for y in range(40, h - 40, 28):
        for x in range(40, w - 40, 28):
            r = int(rng.integers(4, 11))
            draw.rectangle([x, y, x + r, y + r], fill=int(rng.integers(20, 100)))
            draw.ellipse([x + 9, y + 9, x + 15, y + 15], outline=int(rng.integers(30, 120)))
    return img


def test_map_rect_clamps_and_rejects_tiny_boxes() -> None:
    mat = np.array([[0.5, 0.0, 10.0], [0.0, 0.5, 20.0]], dtype=np.float64)
    box = map_rect(mat, [20, 40, 120, 160], width=200, height=200)
    assert box is not None
    assert (box.x, box.y, box.w, box.h) == (20, 40, 50, 60)
    assert map_rect(mat, [0, 0, 2, 2], width=200, height=200) is None


def test_import_kandian_zip_aligns_and_filters(tmp_path: Path) -> None:
    # Build synthetic NAJ image (400x300) and a cropped + 2x-upscaled Kandian image.
    naj_img = _make_synthetic_page(400, 300)
    crop = naj_img.crop((50, 30, 350, 270))
    zip_img = crop.resize((600, 480), Image.Resampling.BILINEAR)

    cache_dir = tmp_path / "cache" / "naj" / "1001"
    cache_dir.mkdir(parents=True)
    naj_img.save(cache_dir / "0001.jpg", quality=95)
    manifest = {
        "label": "雅余１",
        "sequences": [
            {
                "canvases": [
                    {
                        "@id": "https://example.org/canvas/1",
                        "images": [{"resource": {"@id": "https://example.org/img/1.jpg"}}],
                    }
                ]
            }
        ],
    }
    (cache_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    source_yaml = tmp_path / "yayu.yaml"
    source_yaml.write_text(
        yaml.safe_dump(
            {
                "id": "yayu-zilanguan",
                "title": "雅余",
                "work": "雅余",
                "printing": "明萬曆二十五年滋蘭館刊本",
                "register": "kanbun",
                "licence": "PD",
                "licence_evidence": "https://www.digital.archives.go.jp/secondary-use",
                "holder": "国立公文書館（内閣文庫）",
                "shelfmark": "子１３５－０００５",
                "url": "https://www.digital.archives.go.jp/file/1078963",
                "dating": [{"literal": "1597", "start": 1597, "end": 1597, "kind": "publication"}],
                "copies": [
                    {
                        "id": "naj",
                        "of": "內閣文庫藏",
                        "kind": "iiif-manifests",
                        "manifests": ["https://www.digital.archives.go.jp/api/iiif/1001/manifest.json"],
                        "repository": "https://www.digital.archives.go.jp/file/1078963",
                        "licence": "PD",
                        "volumes": [{"volume": "1", "label": "雅余１"}],
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    buf = io.BytesIO()
    zip_img.save(buf, format="JPEG", quality=95)
    page_json = {
        "width": 600,
        "height": 480,
        "text_lines": [
            {
                "position": [[100, 40], [160, 40], [160, 200], [100, 200]],
                "words": [
                    {
                        "text": "雅",
                        "confidence": 0.99,
                        "det_confidence": 0.92,
                        "position": [100, 40, 160, 100],
                        "choices": "雅鴉",
                    },
                    {
                        "text": "餘",
                        "confidence": 0.60,
                        "det_confidence": 0.90,
                        "position": [100, 120, 160, 180],
                        "choices": "餘余",
                    },
                    {
                        "text": "。",
                        "confidence": 0.99,
                        "det_confidence": 0.95,
                        "position": [100, 180, 130, 200],
                    },
                ],
            }
        ],
    }

    zip_path = tmp_path / "kandian.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("book/._1.json", b"appledouble")
        zf.writestr("book/._1.jpg", b"appledouble")
        zf.writestr("book/1.jpg", buf.getvalue())
        zf.writestr("book/1.json", json.dumps(page_json, ensure_ascii=False))

    out_dir = tmp_path / "out"
    stats = import_kandian_zip(zip_path, source_yaml, tmp_path / "cache" / "naj", out_dir)
    assert stats["documents"] == 1
    assert stats["pages"] == 1
    assert stats["lines"] == 1
    assert stats["units"] == 2
    assert stats["sift_aligned"] == 1
    assert stats["low_confidence"] == 1

    docs = list(tables.read(out_dir / "documents.parquet", Document))
    pages = list(tables.read(out_dir / "pages.parquet", Page))
    lines = list(tables.read(out_dir / "lines.parquet", Line))
    units = list(tables.read(out_dir / "units.parquet", Unit))
    assert docs[0].id == "yayu-zilanguan:1"
    assert docs[0].title == "雅余 雅余１（明萬曆二十五年滋蘭館刊本，內閣文庫藏）"
    assert pages[0].image == "https://example.org/img/1.jpg"
    assert len(lines) == 1
    assert units[0].unicode == "U+96C5"
    assert units[0].classification.value == "identified"
    assert units[1].unicode is None
    assert units[1].text_source == "餘"
    assert units[1].classification.value == "ambiguous"
    assert units[1].meta["low_confidence"] is True
    # [100, 40, 160, 100] in 2x-upscaled crop [50:, 30:] -> [100, 50, 130, 80] in NAJ coords (w=30, h=30)
    assert abs(units[0].box.x - 100) <= 4
    assert abs(units[0].box.y - 50) <= 4
    assert abs(units[0].box.w - 30) <= 4
    assert abs(units[0].box.h - 30) <= 4
