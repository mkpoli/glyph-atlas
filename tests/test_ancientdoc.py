"""Unit tests for the ByteDance/AncientDoc importer."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from glyph_atlas import date_claims, tables
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.importers.ancientdoc import (
    align_boxes_to_ocr,
    import_ancientdoc,
    is_simplified_dominant,
    native_boxes,
    native_gaps,
    reading_order,
    relabel_ancientdoc,
    suppress_contained,
)
from glyph_atlas.schema import Box, Classification, Document, Line, Page, Unit


class _FakeDetector:
    def __init__(self, boxes: list[tuple[Box, float]], lower: list[tuple[Box, float]] | None = None) -> None:
        self._boxes = boxes
        self._lower = lower or []

    def boxes(self, image: Image.Image) -> list[tuple[Box, float]]:
        return list(self._boxes)

    def boxes_twice(self, image: Image.Image, lower: float) -> tuple[list[tuple[Box, float]], ...]:
        return list(self._boxes), [*self._boxes, *self._lower]


class _FakeClassifier:
    def __init__(self, classes: list[str], top_indices: list[int], top_probs: list[float]) -> None:
        self.classes = classes
        self._top_indices = top_indices
        self._top_probs = top_probs

    def probabilities_many(self, crops: list[Image.Image]) -> np.ndarray:
        out = np.full((len(crops), len(self.classes)), 1e-4, dtype=np.float32)
        for i, (idx, p) in enumerate(zip(self._top_indices, self._top_probs, strict=True)):
            out[i, idx] = p
        return out


def test_suppress_contained_drops_subcomponent() -> None:
    big = (Box(x=10, y=10, w=50, h=50), 0.9)
    inner = (Box(x=15, y=15, w=20, h=20), 0.6)
    other = (Box(x=100, y=10, w=50, h=50), 0.85)
    kept = suppress_contained([big, inner, other])
    assert len(kept) == 2
    assert kept[0][0] == big[0]
    assert kept[1][0] == other[0]


def _four_boxes() -> tuple[list[tuple[Box, float]], np.ndarray, list[str]]:
    # Classes include shinjitai 蔵 (U+8535) and 書 (U+66F8), NOT 訛 (OOV).
    classes = ["U+8535", "U+66F8", "U+5927"]
    # box 0 = margin noise (大), box 1 = 藏 (matches 蔵 via align-v1), box 2 = 訛 (OOV), box 3 = 書
    boxes = [
        (Box(x=200, y=10, w=30, h=30), 0.5),
        (Box(x=150, y=10, w=30, h=30), 0.9),
        (Box(x=150, y=50, w=30, h=30), 0.9),
        (Box(x=150, y=90, w=30, h=30), 0.9),
    ]
    probs = np.array(
        [
            [0.0001, 0.0001, 0.99],
            [0.95, 0.01, 0.01],
            [0.05, 0.05, 0.05],
            [0.01, 0.95, 0.01],
        ],
        dtype=np.float32,
    )
    return boxes, probs, classes


def test_align_boxes_to_ocr_keeps_traditional_text_and_margin_unlabelled() -> None:
    boxes, probs, classes = _four_boxes()
    aligned = align_boxes_to_ocr(boxes, probs, classes, "藏訛書")
    assert len(aligned) == 4
    # Margin box kept unlabelled (keep-all-cuts)
    assert aligned[0].unicode is None
    # Traditional 藏 preserved even though classifier predicted shinjitai 蔵
    assert aligned[1].unicode == "U+85CF"
    assert aligned[1].basis == "text"
    # OOV 訛 is placed but nothing in the image confirms it: no label, and no source text either
    assert aligned[2].unicode is None
    assert aligned[2].text_source is None
    assert aligned[2].aligned_text == "訛"
    assert aligned[3].unicode == "U+66F8"


def test_align_boxes_to_ocr_takes_text_a_reading_confirms() -> None:
    boxes, probs, classes = _four_boxes()
    readings = [None, [("藏", 0.9)], [("訛", 0.8), ("化", 0.1)], [("書", 0.97)]]
    aligned = align_boxes_to_ocr(boxes, probs, classes, "藏訛書", readings=readings)
    assert aligned[2].unicode == "U+8A1B"
    assert aligned[2].text_source == "訛"
    assert aligned[2].basis == "text"


def test_align_boxes_to_ocr_does_not_take_text_the_image_contradicts() -> None:
    # The text names 天 where the page prints 書: the cut is labelled by its two readers instead.
    classes = ["U+66F8", "U+5929"]
    boxes = [(Box(x=150, y=10, w=30, h=30), 0.9)]
    probs = np.array([[0.97, 0.001]], dtype=np.float32)
    aligned = align_boxes_to_ocr(boxes, probs, classes, "天", readings=[[("書", 0.95)]])
    assert aligned[0].unicode == "U+66F8"
    assert aligned[0].basis == "readers"
    assert aligned[0].text_source is None
    assert aligned[0].aligned_text == "天"
    # With one reader only, the cut stays unlabelled.
    alone = align_boxes_to_ocr(boxes, probs, classes, "天")
    assert alone[0].unicode is None


def test_reading_order_reads_a_two_line_note_right_line_first() -> None:
    # One column: a large character, then a two-line note (right line 0-1, left line 2-3), then large.
    boxes = [
        Box(x=100, y=0, w=40, h=40),
        Box(x=100, y=50, w=18, h=18),  # left line, top
        Box(x=122, y=50, w=18, h=18),  # right line, top
        Box(x=100, y=70, w=18, h=18),  # left line, bottom
        Box(x=122, y=70, w=18, h=18),  # right line, bottom
        Box(x=100, y=100, w=40, h=40),
        Box(x=40, y=0, w=40, h=40),  # the next column, to the left
    ]
    assert reading_order(boxes) == [0, 2, 4, 1, 3, 5, 6]


def test_simplified_page_guard() -> None:
    assert is_simplified_dominant("师国为书与义经传")
    assert not is_simplified_dominant("師國爲書與義經傳")


def test_import_ancientdoc_end_to_end(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["type", "name", "OCR"])
        w.writeheader()
        w.writerow({"type": "楚辞类", "name": "楚辭集註page_8.png", "OCR": "藏書"})

    img_dir = tmp_path / "pages"
    book_dir = img_dir / "chuci-jizhu"
    book_dir.mkdir(parents=True)
    Image.new("RGB", (300, 300), (240, 235, 215)).save(book_dir / "p0008.jpg", format="JPEG")

    det = _FakeDetector(
        [
            (Box(x=200, y=20, w=40, h=40), 0.92),
            (Box(x=200, y=80, w=40, h=40), 0.90),
            (Box(x=50, y=20, w=30, h=30), 0.40),
        ]
    )
    clf = _FakeClassifier(
        classes=["U+8535", "U+66F8", "U+4E00"],
        top_indices=[0, 1, 2],
        top_probs=[0.95, 0.94, 0.90],
    )

    out_dir = tmp_path / "out"
    stats = import_ancientdoc(
        label_csv=csv_path,
        source_yaml=Path("data/sources/ancientdoc-chuci.yaml"),
        image_dir=img_dir,
        output_dir=out_dir,
        scale=1.0,
        register_images=False,
        file_map={("楚辞类", "楚辭集註page_8.png"): "imgs/楚辞类/楚辭集註/page_8.png"},
        detector=det,
        classifier=clf,
    )

    assert stats["documents"] == 1
    assert stats["pages"] == 1
    assert stats["units"] == 3
    assert stats["labelled"] == 2
    assert stats["unlabelled"] == 1

    docs = tables.read(out_dir / "documents.parquet", Document)
    pages = tables.read(out_dir / "pages.parquet", Page)
    lines = tables.read(out_dir / "lines.parquet", Line)
    units = tables.read(out_dir / "units.parquet", Unit)

    assert docs[0].id == "ancientdoc-chuci:chuci-jizhu"
    assert docs[0].shelfmark == "T 5240 2943"
    assert docs[0].source_refs["hollis"] == "990077794380203941"
    assert docs[0].source_refs["catalogue"] == "https://nrs.harvard.edu/urn-3:FHCL:13610983"
    assert len(docs[0].dating) == 1
    assert (docs[0].dating[0].start, docs[0].dating[0].end) == (1465, 1620)
    assert len(pages) == 1
    assert len(lines) == 2
    assert [u.unicode for u in units if u.unicode] == ["U+85CF", "U+66F8"]
    unlab = [u for u in units if u.unicode is None]
    assert len(unlab) == 1
    assert unlab[0].classification == Classification.UNIDENTIFIED


def test_relabel_ancientdoc_keeps_unit_ids(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["type", "name", "OCR"])
        w.writeheader()
        w.writerow({"type": "楚辞类", "name": "楚辭集註page_8.png", "OCR": "藏書"})
    img_dir = tmp_path / "pages"
    (img_dir / "chuci-jizhu").mkdir(parents=True)
    Image.new("RGB", (300, 300), (240, 235, 215)).save(img_dir / "chuci-jizhu" / "p0008.jpg", format="JPEG")
    det = _FakeDetector([(Box(x=200, y=20, w=40, h=40), 0.92), (Box(x=200, y=80, w=40, h=40), 0.90)])
    source = Path("data/sources/ancientdoc-chuci.yaml")
    out_dir = tmp_path / "out"
    import_ancientdoc(
        label_csv=csv_path,
        source_yaml=source,
        image_dir=img_dir,
        output_dir=out_dir,
        scale=1.0,
        register_images=False,
        file_map={("楚辞类", "楚辭集註page_8.png"): "imgs/楚辞类/楚辭集註/page_8.png"},
        detector=det,
        classifier=_FakeClassifier(["U+8535", "U+66F8"], [0, 1], [0.95, 0.94]),
    )
    before = tables.read(out_dir / "units.parquet", Unit)

    # The second cut really prints 子: the classifier and the reading both say so.
    clf = _FakeClassifier(["U+8535", "U+66F8", "U+5B50"], [0, 2], [0.95, 0.9])
    readings = {before[1].id: [("子", 0.96)]}
    stats = relabel_ancientdoc(out_dir, csv_path, source, img_dir, readings=readings, classifier=clf)

    after = tables.read(out_dir / "units.parquet", Unit)
    assert [u.id for u in after] == [u.id for u in before]
    assert [u.box for u in after] == [u.box for u in before]
    assert after[0].unicode == "U+85CF"
    assert after[1].unicode == "U+5B50"
    assert after[1].text_source is None
    assert after[1].meta["label_basis"] == "readers"
    assert stats["changed"] == 1
    lines = tables.read(out_dir / "lines.parquet", Line)
    assert "".join(ln.text for ln in lines) == "藏"

    # A second run keeps the readers' label as theirs: it is not page text.
    again = relabel_ancientdoc(out_dir, csv_path, source, img_dir, readings=readings, classifier=clf)
    rerun = tables.read(out_dir / "units.parquet", Unit)
    assert rerun[1].unicode == "U+5B50"
    assert rerun[1].text_source is None
    assert rerun[1].meta["label_basis"] == "readers"
    assert again["changed"] == 0


def test_a_cut_of_the_second_pass_is_marked_and_stays_marked(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["type", "name", "OCR"])
        w.writeheader()
        w.writerow({"type": "楚辞类", "name": "楚辭集註page_8.png", "OCR": "藏書"})
    img_dir = tmp_path / "pages"
    (img_dir / "chuci-jizhu").mkdir(parents=True)
    page = Image.new("RGB", (300, 300), (240, 235, 215))
    for y in (20, 80):
        page.paste((20, 20, 20), (210, y + 10, 230, y + 30))
    page.save(img_dir / "chuci-jizhu" / "p0008.jpg", format="JPEG")
    source = Path("data/sources/ancientdoc-chuci.yaml")
    out_dir = tmp_path / "out"
    import_ancientdoc(
        label_csv=csv_path,
        source_yaml=source,
        image_dir=img_dir,
        output_dir=out_dir,
        scale=1.0,
        register_images=False,
        file_map={("楚辞类", "楚辭集註page_8.png"): "imgs/楚辞类/楚辭集註/page_8.png"},
        # The second box holds writing and stands clear; the third is bare paper.
        detector=_FakeDetector(
            [(Box(x=200, y=20, w=40, h=40), 0.92)],
            [(Box(x=200, y=80, w=40, h=40), 0.018), (Box(x=200, y=180, w=40, h=40), 0.017)],
        ),
        classifier=_FakeClassifier(["U+8535", "U+66F8"], [0, 1], [0.95, 0.94]),
    )
    units = tables.read(out_dir / "units.parquet", Unit)
    assert [(u.box.y, u.unicode, u.meta.get("detection_pass")) for u in units] == [
        (20, "U+85CF", None),
        (80, "U+66F8", 2),
    ]

    relabel_ancientdoc(
        out_dir, csv_path, source, img_dir, classifier=_FakeClassifier(["U+8535", "U+66F8"], [0, 1], [0.95, 0.94])
    )
    after = tables.read(out_dir / "units.parquet", Unit)
    assert [u.meta.get("detection_pass") for u in after] == [None, 2]


def test_align_boxes_to_ocr_writes_the_printed_form_the_reading_sees() -> None:
    # The text gives simplified 参; the block prints 參, which the classifier knows only as 参.
    classes = ["U+53C2"]
    boxes = [(Box(x=150, y=10, w=30, h=30), 0.9)]
    probs = np.array([[0.9]], dtype=np.float32)
    aligned = align_boxes_to_ocr(boxes, probs, classes, "参", readings=[[("參", 0.9)]])
    assert aligned[0].unicode == "U+53C3"
    assert aligned[0].text_source == "参"
    # A rare form only an IDS table offers is not taken for the printed one.
    rare = align_boxes_to_ocr(boxes, probs, classes, "参", readings=[[("𠫭", 0.9)]])
    assert rare[0].unicode == "U+53C2"


def test_align_boxes_to_ocr_takes_an_earlier_placement_one_reader_confirms() -> None:
    classes = ["U+751F", "U+5929"]
    boxes = [(Box(x=150, y=10, w=30, h=30), 0.9)]
    probs = np.array([[0.8, 0.01]], dtype=np.float32)
    # The page text has nothing for this cut; an earlier alignment placed 生 on it.
    aligned = align_boxes_to_ocr(boxes, probs, classes, "", earlier=["生"])
    assert aligned[0].unicode == "U+751F"
    assert aligned[0].basis == "text"
    # An earlier placement neither reader names is not taken.
    unread = align_boxes_to_ocr(boxes, probs, classes, "", earlier=["天"])
    assert unread[0].unicode is None


def test_reading_order_keeps_a_slanting_column_in_order() -> None:
    boxes = [Box(x=100 + 4 * i, y=50 * i, w=40, h=40) for i in range(6)]
    assert reading_order(boxes) == [0, 1, 2, 3, 4, 5]


def test_ancientdoc_categories_are_wired() -> None:
    sources = sorted(Path("data/sources").glob("ancientdoc-*.yaml"))
    assert len(sources) == 14
    known = {entry["name"] for entry in KNOWN}
    genres = {entry["id"] for entry in yaml.safe_load(Path("data/vocab/genre.yaml").read_text(encoding="utf-8"))}
    short_ids: list[str] = []
    for path in sources:
        source = yaml.safe_load(path.read_text(encoding="utf-8"))
        source_id = source["id"]
        assert source_id in known
        assert source_id in ID_FAMILIES
        assert source_id in UNIT_CORPORA
        assert date_claims.CORPORA[source_id] == source_id
        assert source_id in date_claims.OWN_DATING
        assert UNIT_ID_PREFIXES[source["prefix"] + ":"] == source_id
        assert source["category"]
        assert source["works"]
        for genre in source.get("genre") or []:
            assert genre in genres
        for work in source["works"].values():
            assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", work["short_id"])
            short_ids.append(work["short_id"])
    assert len(short_ids) == len(set(short_ids)) == 132


def test_a_work_states_its_own_production(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    csv_path.write_text("type,name,OCR\n兵家类,兵法集要page_4.png,兵\n兵家类,兵鏡page_9.png,兵\n", encoding="utf-8-sig")
    for book, page in (("bingfajiyao", "p0004"), ("bingjing", "p0009")):
        (tmp_path / "pages" / book).mkdir(parents=True)
        Image.new("RGB", (300, 300), (240, 235, 215)).save(tmp_path / "pages" / book / f"{page}.jpg")
    import_ancientdoc(
        label_csv=csv_path,
        source_yaml=Path("data/sources/ancientdoc-bingjia.yaml"),
        image_dir=tmp_path / "pages",
        output_dir=tmp_path / "out",
        scale=1.0,
        register_images=False,
        file_map={("兵家类", "兵法集要page_4.png"): "a.png", ("兵家类", "兵鏡page_9.png"): "b.png"},
        detector=_FakeDetector([(Box(x=200, y=20, w=40, h=40), 0.92)]),
        classifier=_FakeClassifier(classes=["U+5175"], top_indices=[0], top_probs=[0.95]),
    )
    made = {d.id.split(":")[1]: d.production for d in tables.read(tmp_path / "out" / "documents.parquet", Document)}
    assert made == {"bingfajiyao": "handwritten", "bingjing": "printed/woodblock"}


def test_a_work_states_its_own_holder_and_credit(tmp_path: Path) -> None:
    csv_path = tmp_path / "label.csv"
    csv_path.write_text("type,name,OCR\n医家类,温疫方論page_4.png,兵\n医家类,思濟堂方書page_9.png,兵\n", encoding="utf-8-sig")
    for book, page in (("wenyi-fanglun", "p0004"), ("sijitang-fangshu", "p0009")):
        (tmp_path / "pages" / book).mkdir(parents=True)
        Image.new("RGB", (300, 300), (240, 235, 215)).save(tmp_path / "pages" / book / f"{page}.jpg")
    import_ancientdoc(
        label_csv=csv_path,
        source_yaml=Path("data/sources/ancientdoc-yijia.yaml"),
        image_dir=tmp_path / "pages",
        output_dir=tmp_path / "out",
        scale=1.0,
        register_images=False,
        file_map={("医家类", "温疫方論page_4.png"): "a.png", ("医家类", "思濟堂方書page_9.png"): "b.png"},
        detector=_FakeDetector([(Box(x=200, y=20, w=40, h=40), 0.92)]),
        classifier=_FakeClassifier(classes=["U+5175"], top_indices=[0], top_probs=[0.95]),
    )
    docs = {d.id.split(":")[1]: d for d in tables.read(tmp_path / "out" / "documents.parquet", Document)}
    unproven, proven = docs["wenyi-fanglun"], docs["sijitang-fangshu"]
    assert "Harvard" not in unproven.holder + unproven.image_rights.attribution + unproven.text_rights.attribution
    assert "哈佛" not in unproven.title
    assert "Harvard" in proven.holder and "Harvard" in proven.image_rights.attribution


def test_native_gaps_reserve_published_margins_and_require_a_column() -> None:
    page = Image.new("RGB", (200, 280), "white")
    anchor = Box(x=100, y=10, w=40, h=40)
    near = Box(x=100, y=52, w=40, h=40)
    one = Box(x=100, y=100, w=40, h=6)
    other = Box(x=10, y=100, w=40, h=40)
    blank = Box(x=100, y=145, w=40, h=40)
    rule = Box(x=100, y=120, w=10, h=70)
    below = Box(x=100, y=220, w=40, h=40)
    for box in (anchor, near, one, other, rule, below):
        page.paste("black", (box.x, box.y, box.x + box.w, box.y + box.h // 2))
    proposals = [(b, 0.5) for b in (anchor, near, one, other, blank, rule, one)]
    assert not native_gaps(page, [], proposals)
    assert not native_gaps(page, [anchor], proposals)
    assert not native_gaps(page, [anchor, near], [(one, 0.5)])
    strip = Box(x=100, y=105, w=40, h=90)
    page.paste("black", (110, 113, 130, 142))
    page.paste("white", (100, 145, 140, 185))
    assert not native_gaps(page, [anchor, below], [(strip, 0.9)])
    assert native_gaps(page, [anchor, below], [*proposals, (one, 0.9)]) == [(one, 0.9)]


def test_native_import_tracks_frame_confidence_and_refuses_existing_units(
    tmp_path: Path, monkeypatch
) -> None:
    pytest.importorskip("glyph_cutter")
    csv_path = tmp_path / "label.csv"
    csv_path.write_text("type,name,OCR\n楚辞类,楚辭集註page_8.png,藏書\n", encoding="utf-8")
    img_dir = tmp_path / "pages"
    (img_dir / "chuci-jizhu").mkdir(parents=True)
    page = Image.new("RGB", (300, 300), "white")
    for y in (20, 80, 140):
        page.paste("black", (210, y + 10, 230, y + 30))
    page.save(img_dir / "chuci-jizhu" / "p0008.jpg")
    source = Path("data/sources/ancientdoc-chuci.yaml")
    output = tmp_path / "out"
    second = Box(x=200, y=80, w=40, h=40)
    third = Box(x=200, y=140, w=40, h=40)
    classifier = _FakeClassifier(["U+8535", "U+66F8"], [0, 1, 1], [0.95, 0.94, 0.01])

    def native(image, detector, clf, framing):
        assert image.size == page.size and clf is classifier and framing is not None
        return [(second, 0.91), (third, 0.03)]

    monkeypatch.setattr("glyph_atlas.importers.ancientdoc.native_boxes", native)

    def run():
        import_ancientdoc(
            csv_path,
            source,
            img_dir,
            output,
            scale=1,
            register_images=False,
            native_frame=Path("models/cutter/frame.json"),
            file_map={("楚辞类", "楚辭集註page_8.png"): "imgs/楚辞类/楚辭集註/page_8.png"},
            detector=_FakeDetector([(Box(x=200, y=20, w=40, h=40), 0.92)], [(second, 0.018)]),
            classifier=classifier,
        )

    run()
    before = tables.read(output / "units.parquet", Unit)
    with pytest.raises(FileExistsError):
        run()
    relabel_ancientdoc(output, csv_path, source, img_dir, classifier=classifier)
    after = tables.read(output / "units.parquet", Unit)
    assert [u.id for u in before] == [u.id for u in after]
    for units in (before, after):
        assert [u.meta.get("detection_pass", 1) for u in units] == [1, 2, 3]
        assert units[1].confidence.detection == 0.018
        assert units[2].box == third
        assert units[2].confidence.detection is None
        assert units[2].confidence.segmentation == units[2].meta["frame_score"] == 0.03
        assert "det_score" not in units[2].meta


def test_native_gap_cannot_take_page_text_but_two_readers_can_label_it() -> None:
    boxes = [(Box(x=50, y=y, w=30, h=30), 0.9) for y in (10, 60)]
    probs = np.array([[0.6], [0.99]])
    classes = ["U+66F8"]
    result = align_boxes_to_ocr(boxes, probs, classes, "書", detection_passes=[1, 3])
    assert [a.text_source for a in result] == ["書", None]
    assert result[1].unicode is None
    reread = align_boxes_to_ocr(
        boxes, probs, classes, "書", detection_passes=[1, 3], readings=[None, [("書", 0.99)]]
    )
    assert reread[1].basis == "readers"
    assert reread[1].unicode == "U+66F8"


def test_native_page_cut_uses_the_installed_cutter() -> None:
    pytest.importorskip("glyph_cutter")
    from glyph_cutter.cut import Logistic

    class Detector:
        def boxes_sized(self, image):
            return [(Box(x=40, y=y, w=40, h=40), 0.9) for y in range(40, 241, 50)]

    class Classifier:
        classes = ("U+66F8", "U+4E00")

        def probabilities_many(self, crops):
            return np.tile([0.95, 0.05], (len(crops), 1))

    page = Image.new("RGB", (120, 320), "white")
    for y in range(40, 241, 50):
        page.paste("black", (45, y + 7, 75, y + 12))
        page.paste("black", (55, y + 5, 60, y + 35))
    framing = Logistic(Path("models/cutter/frame.json"))
    framing.weights[:] = 0
    framing.bias = 5.0
    result = native_boxes(page, Detector(), Classifier(), framing)
    assert len(result) == 5
    box, probability = result[0]
    assert box.x <= 45 and box.x + box.w >= 75
    assert 0 <= probability <= 1
