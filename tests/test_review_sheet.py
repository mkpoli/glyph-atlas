import importlib.util
import io
import json
from pathlib import Path

import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location("review_sheet", Path(__file__).parents[1] / "scripts/review_sheet.py")
review_sheet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review_sheet)

PAGE = {"document_title": "改併五音類聚四聲篇海卷六（明成化刊本（五冊），國立故宮博物院藏）", "seq": 222}


def test_a_caption_names_the_book_edition_page_line_and_place():
    assert review_sheet.caption(PAGE, {"page": "p:223", "line": 15, "nth": 2}) == [
        "改併五音類聚四聲篇海卷六", "明成化刊本（五冊）", "第223頁 第15行 第2字頭"]


def test_a_crop_with_no_known_line_is_named_by_its_id():
    assert review_sheet.caption(PAGE, {"page": "p:223", "id": "aq500000"})[-1] == "第223頁 aq500000"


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

    items = [{"n": "A", "places": [{"page": "p:223", "line": 1}, {"page": "p:223", "line": 2}]}]
    text = review_sheet.places_list(items, review_sheet.Pages(get))
    assert text.count("https://glyphatlas.org/pages/p%3A223") == 2
    assert asked == ["/atlas/pages/p%3A223"]
