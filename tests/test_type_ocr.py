"""Unit tests for `glyph_atlas.type_ocr`."""

from __future__ import annotations

from glyph_atlas.type_ocr import (
    CropItem,
    EnsembleCropRecognizer,
    OcrLine,
    align_page_crops,
    assign_crops_to_lines,
    cut_line_characters,
    cut_typeset_page,
    enrich_lines_with_honkoku_koji,
    is_han_or_kana,
    koji_line_text,
    parse_ndlocr_json,
)


def test_is_han_or_kana_filters_non_cjk_digits_and_punctuation():
    assert is_han_or_kana("豐") is True
    assert is_han_or_kana("あ") is True
    assert is_han_or_kana("ア") is True
    assert is_han_or_kana("ゝ") is True
    assert is_han_or_kana("々") is True
    assert is_han_or_kana("9") is False
    assert is_han_or_kana("。") is False
    assert is_han_or_kana("AB") is False
    assert is_han_or_kana("") is False


def test_align_page_crops_anchors_spaced_vertical_line_without_drift():
    # Vertical line with a blank gap between '仝' and '白井直次' — visual scores prevent off-by-one shift.
    line = OcrLine(x1=100, y1=100, x2=160, y2=500, text="仝白井直次", vertical=True, confidence=0.95)
    crops = [
        CropItem(id="c0", x=105, y=105, w=50, h=50),  # 仝
        # Blank gap around y=170..230
        CropItem(id="c1", x=105, y=240, w=50, h=50),  # 白
        CropItem(id="c2", x=105, y=300, w=50, h=50),  # 井
        CropItem(id="c3", x=105, y=360, w=50, h=50),  # 直
        CropItem(id="c4", x=105, y=420, w=50, h=50),  # 次
    ]
    single = {
        "c0": ("仝", 0.96),
        "c1": ("白", 0.98),
        "c2": ("井", 0.97),
        "c3": ("直", 0.99),
        "c4": ("次", 0.95),
    }
    preds = align_page_crops(crops, [line], single, use_existing_anchors=False)
    assert {cid: p.grapheme for cid, p in preds.items()} == {
        "c0": "仝",
        "c1": "白",
        "c2": "井",
        "c3": "直",
        "c4": "次",
    }


def test_align_page_crops_overrides_rare_line_typo_when_single_crop_is_near_certain():
    line = OcrLine(x1=100, y1=100, x2=160, y2=340, text="大字東山", vertical=True, confidence=0.92)
    crops = [
        CropItem(id="c0", x=105, y=105, w=50, h=50),
        CropItem(id="c1", x=105, y=165, w=50, h=50),
        CropItem(id="c2", x=105, y=225, w=50, h=50),
        CropItem(id="c3", x=105, y=285, w=50, h=50),
    ]
    single = {
        "c0": ("大", 0.99),
        "c1": ("字", 0.99),
        "c2": ("東", 0.99),
        "c3": ("田", 0.999),  # line OCR misread 田 as 山
    }
    preds = align_page_crops(crops, [line], single, use_existing_anchors=False)
    assert preds["c3"].grapheme == "田"
    assert preds["c3"].source == "line+single"


def test_align_page_crops_falls_back_to_single_crop_for_uncovered_diagram_and_keeps_uncertain_unlabeled():
    crops = [
        CropItem(id="diag_hi", x=400, y=200, w=45, h=45),
        CropItem(id="diag_lo", x=400, y=260, w=45, h=45),
        CropItem(id="diag_digit", x=400, y=320, w=45, h=45),
    ]
    single = {
        "diag_hi": ("豐", 0.94),
        "diag_lo": ("橋", 0.45),  # below threshold -> stay unlabeled
        "diag_digit": ("8", 0.99),  # non-Han/kana -> stay unlabeled
    }
    preds = align_page_crops(crops, [], single)
    assert set(preds) == {"diag_hi"}
    assert preds["diag_hi"].grapheme == "豐"
    assert preds["diag_hi"].source == "single"


def test_assign_crops_to_lines_excludes_narrow_ruby_crops_but_keeps_full_height_kana():
    line = OcrLine(x1=100, y1=100, x2=160, y2=450, text="多く古層", vertical=True, confidence=0.95)
    crops = [
        CropItem(id="c0", x=105, y=110, w=52, h=52),
        CropItem(id="ku", x=118, y=180, w=21, h=50),  # narrow full-height く -> MUST KEEP
        CropItem(id="c2", x=105, y=250, w=52, h=52),
        CropItem(id="c3", x=105, y=320, w=52, h=52),
        CropItem(id="ruby", x=158, y=115, w=18, h=18),  # tiny ruby in both dims -> exclude
    ]
    assigned = assign_crops_to_lines(crops, [line])
    assert [c.id for c in assigned[0]] == ["c0", "ku", "c2", "c3"]


def test_cut_line_characters_segments_thin_yi_split_er_and_narrow_ku():
    import numpy as np
    from PIL import Image, ImageDraw

    img = Image.new("L", (200, 400), 255)
    dr = ImageDraw.Draw(img)
    # 1. 一 (thin horizontal bar)
    dr.rectangle([65, 40, 125, 48], fill=20)
    # 2. 二 (two horizontal bars with a small vertical gap)
    dr.rectangle([72, 100, 118, 108], fill=20)
    dr.rectangle([65, 116, 125, 124], fill=20)
    # 3. く (narrow full-height hiragana)
    dr.rectangle([85, 175, 105, 225], fill=20)
    gray = np.asarray(img, dtype=np.uint8)
    line = OcrLine(x1=60, y1=30, x2=130, y2=240, text="一二く", vertical=True, confidence=0.95)

    boxes = cut_line_characters(gray, line)
    assert len(boxes) == 3
    # cut_typeset_page skips only boxes overlapping existing crops
    new_only = cut_typeset_page(img.convert("RGB"), [line], existing_boxes=[boxes[0]])
    assert len(new_only) == 2


def test_ensemble_crop_recognizer_prefers_cjk_over_punctuation_noise():
    from PIL import Image

    class _Stub:
        def __init__(self, preds):
            self._preds = preds

        def recognize_crops(self, image, crops, *, pad=4):
            return self._preds

    ens = EnsembleCropRecognizer([_Stub({"c0": ("<", 0.91)}), _Stub({"c0": ("く", 0.84)})])
    res = ens.recognize_crops(Image.new("RGB", (64, 64), (255, 255, 255)), [CropItem("c0", 4, 4, 20, 50)])
    assert res["c0"] == ("く", 0.84)


def test_parse_ndlocr_json_extracts_lines():
    raw = {
        "contents": [
            [
                {
                    "boundingBox": [[1556, 523], [1556, 2346], [1624, 523], [1624, 2346]],
                    "isVertical": "true",
                    "text": "豐橋市は愛知縣の管内に屬し",
                    "confidence": 0.946,
                }
            ]
        ]
    }
    lines = parse_ndlocr_json(raw)
    assert len(lines) == 1
    assert (lines[0].x1, lines[0].y1, lines[0].x2, lines[0].y2) == (1556.0, 523.0, 1624.0, 2346.0)
    assert lines[0].vertical is True
    assert lines[0].text == "豐橋市は愛知縣の管内に屬し"


def test_cut_line_characters_splits_pixel_only_warichu_and_parenthesized_warichu():
    import numpy as np
    from PIL import Image, ImageDraw

    # Build a synthetic vertical column: 壁 + [於保 | 加倍] + ︵[和地な | らんか]︶
    img = Image.new("L", (120, 480), 255)
    dr = ImageDraw.Draw(img)
    # Full-width main kanji 壁 (y=10..68, x=28..88)
    dr.rectangle([28, 10, 88, 68], fill=20)
    # 2x2 warichū 於保 | 加倍 (left col x=24..52, right col x=60..88)
    dr.rectangle([60, 84, 88, 114], fill=20)  # 於 (right top)
    dr.rectangle([60, 126, 88, 156], fill=20)  # 保 (right bottom)
    dr.rectangle([24, 84, 52, 114], fill=20)  # 加 (left top)
    dr.rectangle([24, 126, 52, 156], fill=20)  # 倍 (left bottom)
    # Parenthesized 3x2 warichū: curved ︵ arc touching top row ら和
    dr.arc([22, 180, 90, 212], start=180, end=360, fill=20, width=4)
    for row_i, y0 in enumerate((198, 236, 274)):
        dr.rectangle([60, y0, 86, y0 + 28], fill=20)  # right: 和, 地, な
        dr.rectangle([24, y0, 50, y0 + 28], fill=20)  # left: ら, ん, か
    dr.arc([22, 304, 90, 330], start=0, end=180, fill=20, width=4)

    gray = np.asarray(img, dtype=np.uint8)
    line = OcrLine(x1=20, y1=0, x2=92, y2=350, text="", vertical=True)
    boxes = cut_line_characters(gray, line)

    # First box is 壁 (wide), next 4 are 於, 保, 加, 倍 in right-then-left reading order
    assert boxes[0][2] >= 55
    warichu_4 = boxes[1:5]
    # Right column (x >= 55) comes before left column (x < 55)
    assert warichu_4[0][0] >= 55 and warichu_4[1][0] >= 55
    assert warichu_4[2][0] < 55 and warichu_4[3][0] < 55
    assert warichu_4[0][1] < warichu_4[1][1]
    assert warichu_4[2][1] < warichu_4[3][1]

    # Parenthesized 3x2 warichū: 6 small boxes (3 right then 3 left) between the 2 paren arcs
    small_after = [b for b in boxes[5:] if b[2] <= 42 and b[3] <= 42]
    assert len(small_after) == 6
    assert all(b[0] >= 55 for b in small_after[:3])
    assert all(b[0] < 55 for b in small_after[3:])


def test_koji_line_text_and_enrich_lines_preserve_warichu_reading_order():
    assert koji_line_text("壁《割書：於保｜加倍》と記載せり") == "壁於保加倍と記載せり"
    assert koji_line_text("和太(《割書：和地な｜らんか》)渥美") == "和太和地ならんか渥美"

    ocr = [OcrLine(x1=2315, y1=600, x2=2395, y2=2400, text="壁加於倍保と記載せり", vertical=True, confidence=0.9)]
    hl = [{"box": {"x": 2310, "y": 590, "w": 90, "h": 1820}, "text_raw": "壁《割書：於保｜加倍》と記載せり"}]
    enriched = enrich_lines_with_honkoku_koji(ocr, hl)
    assert enriched[0].text == "壁於保加倍と記載せり"
    assert enriched[0].confidence >= 0.99

    # Also supports honkoku-lines jsonl.gz `bbox: [x, y, w, h]` + `text` schema.
    hl_bbox = [{"bbox": [2310, 590, 90, 1820], "text": "壁《割書：於保｜加倍》と記載せり"}]
    enriched_bbox = enrich_lines_with_honkoku_koji(ocr, hl_bbox)
    assert enriched_bbox[0].text == "壁於保加倍と記載せり"
    assert enriched_bbox[0].confidence >= 0.99


def test_find_line_warichu_blocks_strips_edge_bleed_and_skips_single_kanji():
    import numpy as np
    from PIL import Image, ImageDraw

    from glyph_atlas.type_ocr import find_line_warichu_blocks

    # Wide skewed strip (x=0..115) with a 5px neighbor-column bleed on far left (x=0..4),
    # a single left-right kanji like 海/距 (two halves separated by a central gutter, h=58),
    # a kanji with a flat top bar like 五 (h=52), and a genuine 2x2 warichū block (x=52..112).
    img = Image.new("L", (140, 420), 255)
    dr = ImageDraw.Draw(img)

    # Single left-right kanji (e.g. 海/距): h=56, left radical + right component
    dr.rectangle([52, 20, 72, 76], fill=20)
    dr.rectangle([80, 20, 112, 76], fill=20)

    # Single kanji with flat horizontal top bar (e.g. 五): h=50
    dr.rectangle([54, 100, 110, 106], fill=20)
    dr.rectangle([60, 106, 74, 150], fill=20)
    dr.rectangle([88, 106, 104, 150], fill=20)

    # Genuine 2x2 warichū block with neighbor-column bleed at x=2..6 on top row
    dr.rectangle([2, 182, 6, 212], fill=20)  # neighbor-column bleed
    dr.rectangle([86, 182, 114, 214], fill=20)  # 於
    dr.rectangle([86, 232, 114, 264], fill=20)  # 保
    dr.rectangle([52, 182, 80, 214], fill=20)  # 加
    dr.rectangle([52, 232, 80, 264], fill=20)  # 倍

    gray = np.asarray(img, dtype=np.uint8)
    line = OcrLine(x1=0, y1=0, x2=116, y2=300, text="海五於保加", vertical=True)
    blocks = find_line_warichu_blocks(gray, line)

    # Only the genuine 2x2 warichū block is detected (neither 海/距 nor 五 is split, and bleed is ignored).
    assert len(blocks) == 1
    blk = blocks[0]
    assert len(blk.boxes) == 4
    assert blk.x >= 48
    assert blk.boxes[0][0] >= 80 and blk.boxes[1][0] >= 80
    assert blk.boxes[2][0] < 80 and blk.boxes[3][0] < 80


def test_sort_vertical_line_crops_warichu_handles_wide_skewed_line():
    from glyph_atlas.type_ocr import _sort_vertical_line_crops_warichu

    # Normal kanji are w=58 inside a skewed line box of line_width=116; warichū chars are w=34.
    crops = [
        CropItem(id="k1", x=2700, y=1900, w=58, h=58),
        CropItem(id="k2", x=2700, y=1965, w=58, h=58),
        CropItem(id="w_rt", x=2722, y=2030, w=36, h=33),  # 和 (right top)
        CropItem(id="w_lt", x=2692, y=2029, w=32, h=35),  # 無 (left top)
        CropItem(id="w_rb", x=2722, y=2064, w=36, h=35),  # 多 (right bottom)
        CropItem(id="w_lb", x=2692, y=2062, w=33, h=36),  # 都 (left bottom)
        CropItem(id="k3", x=2700, y=2115, w=58, h=58),
    ]
    ordered = [c.id for c in _sort_vertical_line_crops_warichu(crops, line_width=116.0)]
    assert ordered == ["k1", "k2", "w_rt", "w_rb", "w_lt", "w_lb", "k3"]
