import importlib.util
import io
import json
from itertools import pairwise
from pathlib import Path

import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location("review_sheet", Path(__file__).parents[1] / "scripts/review_sheet.py")
review_sheet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review_sheet)

PAGE = {"document_title": "改併五音類聚四聲篇海卷六（明成化刊本（五冊），國立故宮博物院藏）", "seq": 222}


ENTRY = {"reading": "匹賣切", "gloss": "今改大字"}


def test_a_caption_names_the_place_the_entry_and_the_page_address():
    assert review_sheet.caption(PAGE, {"page": "p:223", "line": 15, "nth": 2, **ENTRY}) == [
        "改併五音類聚四聲篇海卷六", "明成化刊本（五冊）", "第223頁 第15行 第2字頭",
        "反切：匹賣切", "釋文：今改大字", "https://glyphatlas.org/pages/p:223"]


def test_a_picture_without_its_entry_is_refused():
    with pytest.raises(ValueError, match="反切 or 釋文"):
        review_sheet.caption(PAGE, {"page": "p:223", "line": 15})


def test_an_entry_with_no_reading_shows_its_note():
    assert "釋文：籀文" in review_sheet.caption(PAGE, {"page": "p:223", "line": 1, "gloss": "籀文"})


def test_long_text_wraps_and_loses_nothing():
    rows = review_sheet.wrap("釋" * 50, 24, 450)
    assert len(rows) == 3 and "".join(rows) == "釋" * 50


def test_a_label_that_is_a_description_fits_its_column():
    assert review_sheet.label("旡") == (88, ["旡"])
    size, rows = review_sheet.label("⿳亡口⿲月夕几")
    assert "".join(rows) == "⿳亡口⿲月夕几"
    assert all(20 + review_sheet.text_width(row, size) <= review_sheet.LABEL_W for row in rows)


@pytest.mark.parametrize("now, to", [("嬴", "旡"), ("⿳亡口⿲月夕几", "⿳亡口⿲月歹几"), ("⿰⿱一二⿳三四五六七八", None)])
def test_labels_never_run_into_each_other(now, to):
    rows = sorted((top, top + size) for _, top, _, size, _ in review_sheet.label_rows({"n": 1, "now": now, "to": to}))
    assert all(end <= start for (_, end), (start, _) in pairwise(rows))


def test_a_tile_is_tall_enough_for_a_long_label():
    class Pages:
        def record(self, page):
            return PAGE

    place = {"page": "p:223", "line": 1, **ENTRY}
    short, long = ({"n": 1, "now": "嬴", "to": to, "places": [place]} for to in ("旡", "⿰⿱一二⿳三四五六七八九十⿰口木火⿱日月"))
    assert review_sheet.tile_height(short, Pages()) == 262 + 6 * review_sheet.LINE_H
    assert review_sheet.tile_height({**short, "places": []}, Pages()) == 158 + 88 + 88 // 3
    assert review_sheet.tile_height(long, Pages()) > review_sheet.label_rows(long)[-1][1] + 40


def test_a_crop_with_no_known_line_is_named_by_its_id():
    assert review_sheet.caption(PAGE, {"page": "p:223", "id": "aq500000", **ENTRY})[2] == "第223頁 aq500000"


def test_a_place_nobody_could_find_is_refused():
    with pytest.raises(ValueError, match="line or a crop id"):
        review_sheet.caption(PAGE, {"page": "p:223"})


def test_brackets_in_the_book_title_stay_with_the_book():
    assert review_sheet.split_title("書（甲本）卷六（明刊本，某館藏）") == ("書（甲本）卷六", "明刊本")
    assert review_sheet.split_title("書卷六") == ("書卷六", "")


def test_a_linked_picture_is_fetched_from_its_own_address():
    page = {**PAGE, "image_url": "https://iiif.example/full.jpg", "width": None, "height": None}
    asked = []

    def get(path):
        asked.append(path)
        if path.startswith("/atlas"):
            return json.dumps(page).encode()
        out = io.BytesIO()
        Image.new("RGB", (30, 40)).save(out, "PNG")
        return out.getvalue()

    assert review_sheet.Pages(get).picture("p:1").size == (30, 40)
    assert asked[-1] == "https://iiif.example/full.jpg"


def test_the_surroundings_stay_on_the_page():
    assert review_sheet.around([10, 5, 80, 80], (120, 200)) == (0, 0, 120, 200)


def test_the_list_of_places_links_each_page_and_fetches_it_once():
    asked = []

    def get(path):
        asked.append(path)
        return json.dumps(PAGE).encode()

    items = [{"n": "A", "places": [{"page": "p:223", "line": 1, **ENTRY}, {"page": "p:223", "line": 2, **ENTRY}]}]
    text = review_sheet.places_list(items, review_sheet.Pages(get))
    assert text.count("https://glyphatlas.org/pages/p:223") == 2
    assert asked == ["/atlas/pages/p%3A223"]


def test_a_variation_sequence_stays_one_character():
    text = "葛\U000e0100"
    assert review_sheet.characters(text + "城") == [text, "城"]
    assert review_sheet.label(text) == (88, [text])
    assert review_sheet.wrap(text * 3, 24, 48) == [text * 2, text]


def test_a_variation_sequence_no_font_maps_is_refused():
    pen = review_sheet.Pen([])
    pen.fonts = [("font", {"葛"})]
    with pytest.raises(ValueError, match=r"U\+845B U\+E0100"):
        pen.write(None, (0, 0), "葛\U000e0100", 88, "#111")


@pytest.mark.parametrize("item, line", [
    ({"now": "免", "to": "兔"}, "- A: 免 → 兔"), ({"now": "免"}, "- A: 免"), ({"to": "兔"}, "- A: → 兔"),
    ({"now": "免", "to": None}, "- A: 免 → 未識"), ({}, "- A")])
def test_the_list_keeps_every_label_an_item_names(item, line):
    assert review_sheet.places_list([{"n": "A", "places": [], **item}], None) == line + "\n"


def test_a_shorter_run_removes_the_sheets_left_over(tmp_path):
    sheet = Image.new("RGB", (2, 2))
    review_sheet.save(tmp_path, "old", [sheet, sheet])
    (tmp_path / "sheet-notes.png").write_bytes(b"mine")
    review_sheet.save(tmp_path, "new", [sheet])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["places.md", "sheet-1.png", "sheet-notes.png"]
    assert (tmp_path / "places.md").read_text() == "new"


def test_a_holder_is_asked_at_its_own_pace(monkeypatch):
    asked = {}

    def download(url, dest, *, pause, timeout):
        asked[url] = pause
        dest.write_bytes(b"x")
        return dest

    monkeypatch.setattr(review_sheet, "download", download)
    assert review_sheet.fetch("/atlas/pages/p") == review_sheet.fetch("https://iiif.example/full.jpg") == b"x"
    assert asked == {"https://glyphatlas.org/atlas/pages/p": 0, "https://iiif.example/full.jpg": None}
