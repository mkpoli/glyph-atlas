from __future__ import annotations

import json
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

from glyph_atlas import tables
from glyph_atlas.importers.shadowscript import (
    XmlObject,
    group_vertical_columns,
    import_shadowscript_commons_pages,
    import_shadowscript_dir,
    load_iiif_canvases,
    parse_voc_xml,
)
from glyph_atlas.schema import Box, Classification, Document, Licence, Line, Page, Unit


def test_group_vertical_columns_orders_rtl_then_ttb() -> None:
    items = [
        (XmlObject("甲", 0, 0, 10, 10), Box(x=100, y=200, w=40, h=40)),
        (XmlObject("乙", 0, 0, 10, 10), Box(x=200, y=100, w=40, h=40)),
        (XmlObject("丙", 0, 0, 10, 10), Box(x=205, y=200, w=40, h=40)),
        (XmlObject("丁", 0, 0, 10, 10), Box(x=98, y=100, w=40, h=40)),
    ]
    cols = group_vertical_columns(items)
    assert len(cols) == 2
    assert [o.name for o, _ in cols[0]] == ["乙", "丙"]
    assert [o.name for o, _ in cols[1]] == ["丁", "甲"]


def test_import_shadowscript_dir_aligns_and_keeps_all_on_paper_cuts(tmp_path: Path) -> None:
    # Build synthetic 600x400 library scan: purple desk border + warm paper [60..540, 40..360].
    img = Image.new("RGB", (600, 400), (195, 190, 225))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 40, 540, 360], fill=(220, 205, 180))
    # Draw dark character glyphs at known coordinates on the paper (2 columns x 3 rows).
    glyph_coords = [
        ("大", 420, 80, 470, 130),
        ("應", 420, 150, 470, 200),
        ("師", 420, 220, 470, 270),
        ("語", 140, 80, 190, 130),
        ("錄", 140, 150, 190, 200),
        ("7", 140, 220, 190, 270),  # non-CJK OCR noise on paper -> kept unlabelled
    ]
    for _, x1, y1, x2, y2 in glyph_coords:
        draw.rectangle([x1 + 5, y1 + 5, x2 - 5, y2 - 5], fill=(35, 35, 35))

    image_dir = tmp_path / "iiif"
    image_dir.mkdir()
    img.save(image_dir / "0001.jpg", quality=95)

    manifest = {
        "@context": "http://iiif.io/api/presentation/3/context.json",
        "type": "Manifest",
        "id": "https://example.org/manifest.json",
        "items": [
            {
                "id": "https://example.org/canvas/1",
                "type": "Canvas",
                "width": 1200,
                "height": 800,
                "items": [
                    {
                        "type": "AnnotationPage",
                        "items": [
                            {
                                "type": "Annotation",
                                "body": {
                                    "id": "https://example.org/iiif/3/item_0001/full/2000,/0/default.jpg",
                                    "type": "Image",
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }
    manifest_path = image_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    canvases = load_iiif_canvases(manifest_path, image_dir)
    assert len(canvases) == 1
    assert canvases[0].image_url.endswith("/full/max/0/default.jpg")

    # XML is in cropped-paper coordinates scaled 2x: paper (60,40)-(540,360) -> (0,0)-(960,640).
    xml_dir = tmp_path / "xml"
    xml_dir.mkdir()
    objects_xml = []
    for name, x1, y1, x2, y2 in glyph_coords:
        objects_xml.append(
            f"<object><name>{name}</name><bndbox>"
            f"<xmin>{(x1 - 60) * 2}</xmin><ymin>{(y1 - 40) * 2}</ymin>"
            f"<xmax>{(x2 - 60) * 2}</xmax><ymax>{(y2 - 40) * 2}</ymax>"
            f"</bndbox></object>"
        )
    # Add a punctuation mark (skipped) and a PDF watermark below the paper (excluded).
    objects_xml.append(
        "<object><name>。</name><bndbox><xmin>100</xmin><ymin>100</ymin><xmax>140</xmax><ymax>140</ymax></bndbox></object>"
    )
    objects_xml.append(
        "<object><name>K</name><bndbox><xmin>100</xmin><ymin>690</ymin><xmax>160</xmax><ymax>715</ymax></bndbox></object>"
    )
    xml_path = xml_dir / "book_1.xml"
    xml_path.write_text(
        f"<annotation><size><width>960</width><height>640</height></size>{''.join(objects_xml)}</annotation>",
        encoding="utf-8",
    )
    parsed = parse_voc_xml(xml_path)
    assert parsed.page_no == 1
    assert len(parsed.objects) == 8

    source_yaml = tmp_path / "daio.yaml"
    source_yaml.write_text(
        yaml.safe_dump(
            {
                "id": "daio-kokushi-goroku",
                "title": "（圓通）大應國師語錄",
                "work": "大應國師語錄",
                "printing": "應安五年（1372）刊（五山版）",
                "origin": "japan",
                "register": "kanbun",
                "genre": ["buddhism"],
                "licence": "PD",
                "holder": "京都大学附属図書館（谷村文庫）",
                "shelfmark": "RB00010892",
                "url": "https://rmda.kulib.kyoto-u.ac.jp/item/rb00010892",
                "dating": [{"literal": "1372", "start": 1372, "end": 1372, "kind": "publication"}],
                "copies": [
                    {
                        "id": "kyoto",
                        "of": "京都大學附屬圖書館谷村文庫藏",
                        "kind": "iiif-manifests",
                        "manifests": ["https://example.org/manifest.json"],
                        "repository": "https://rmda.kulib.kyoto-u.ac.jp/item/rb00010892",
                        "licence": "PD",
                        "volumes": [{"volume": "1", "label": "全一冊", "item": "RB00010892"}],
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    stats = import_shadowscript_dir(xml_dir, source_yaml, manifest_path, image_dir, out_dir, prefix="daio-ku")
    assert stats["documents"] == 1
    assert stats["pages"] == 1
    assert stats["units"] == 6
    assert stats["labelled"] == 5
    assert stats["unlabelled"] == 1
    assert stats["watermark_skipped"] == 1

    docs = tables.read(out_dir / "documents.parquet", Document)
    assert docs[0].text_rights.licence is Licence.CC_BY_4
    assert docs[0].image_rights.licence is Licence.PUBLIC_DOMAIN
    assert docs[0].title.endswith("）")

    pages = tables.read(out_dir / "pages.parquet", Page)
    assert pages[0].width == 1200 and pages[0].height == 800

    lines = tables.read(out_dir / "lines.parquet", Line)
    assert len(lines) == 2
    assert lines[0].text == "大應師"
    assert lines[1].text == "語錄7"

    units = tables.read(out_dir / "units.parquet", Unit)
    by_src = {u.text_source: u for u in units}
    assert by_src["大"].unicode == f"U+{ord('大'):04X}"
    assert by_src["大"].classification is Classification.IDENTIFIED
    assert by_src["7"].unicode is None
    assert by_src["7"].classification is Classification.AMBIGUOUS
    assert by_src["7"].meta.get("low_confidence") is True


def test_import_shadowscript_commons_pages_matches_1to1(tmp_path: Path) -> None:
    image_dir = tmp_path / "pages"
    image_dir.mkdir()
    Image.new("RGB", (1000, 800), (220, 205, 180)).save(image_dir / "page-03.jpg", quality=90)

    xml_dir = tmp_path / "xml"
    xml_dir.mkdir()
    (xml_dir / "漢書古字類一卷第一册0003.xml").write_text(
        "<annotation><size><width>1000</width><height>800</height></size>"
        "<object><name>漢</name><bndbox><xmin>400</xmin><ymin>100</ymin><xmax>480</xmax><ymax>180</ymax></bndbox></object>"
        "<object><name>書</name><bndbox><xmin>400</xmin><ymin>200</ymin><xmax>480</xmax><ymax>280</ymax></bndbox></object>"
        "<object><name>1</name><bndbox><xmin>100</xmin><ymin>700</ymin><xmax>140</xmax><ymax>740</ymax></bndbox></object>"
        "</annotation>",
        encoding="utf-8",
    )

    source_yaml = tmp_path / "hanshu.yaml"
    source_yaml.write_text(
        yaml.safe_dump(
            {
                "id": "hanshu-guzilei",
                "title": "漢書古字類一卷",
                "work": "漢書古字類",
                "printing": "清光緒二十一年（1895）寶樹堂遺書刊本",
                "origin": "china",
                "register": "kanbun",
                "genre": ["dictionary"],
                "licence": "PD",
                "holder": "中國社會科學院圖書館",
                "url": "https://commons.wikimedia.org/wiki/File:NCPSSD-70042200.pdf",
                "dating": [{"literal": "1895", "start": 1895, "end": 1895, "kind": "publication"}],
                "copies": [
                    {
                        "id": "commons",
                        "of": "Wikimedia Commons",
                        "kind": "commons-pdf",
                        "file": "NCPSSD-70042200 漢書古字類一卷 第一册.pdf",
                        "licence": "PD",
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    stats = import_shadowscript_commons_pages(
        xml_dir, source_yaml, image_dir, out_dir, prefix="hs-gzl", register_images=False
    )
    assert stats == {"documents": 1, "pages": 1, "lines": 2, "units": 3, "labelled": 2, "unlabelled": 1}
    pages = tables.read(out_dir / "pages.parquet", Page)
    assert pages[0].image.endswith("#page=3")
    assert (pages[0].width, pages[0].height) == (1000, 800)
