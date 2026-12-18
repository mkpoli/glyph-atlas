import sys
from pathlib import Path

from glyph_atlas import registry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "atlas3"))

from export_cloudflare_corpus import linked_page
from publish import image_keys, linked_page_image

PAGE = {"image": "https://blob.open-guji.com/sha256/4a/4acf.png", "width": 2801, "height": 2343}


def test_open_guji_links_its_page_images():
    assert "open-guji" in registry.linked_sources()
    assert "codh-char-shape" not in registry.linked_sources()


def test_a_linked_source_takes_the_whole_page_as_context():
    assert linked_page(PAGE, "open-guji:beixing-rilu", {"open-guji"}) == {"x": 0, "y": 0, "w": 2801, "h": 2343}


def test_other_sources_and_incomplete_pages_are_not_linked():
    assert linked_page(PAGE, "codh:200003076", {"open-guji"}) is None
    assert linked_page({**PAGE, "image": "http://blob.open-guji.com/x.png"}, "open-guji:a", {"open-guji"}) is None
    assert linked_page({**PAGE, "width": None}, "open-guji:a", {"open-guji"}) is None
    assert linked_page(None, "open-guji:a", {"open-guji"}) is None


def test_publication_lets_through_only_a_whole_linked_page():
    record = {"context_basis": "page_photo", "context_image": PAGE["image"], "context_box": {"x": 0, "y": 0, "w": 2801, "h": 2343}}
    assert linked_page_image(record)
    assert not linked_page_image({**record, "context_basis": "derived_viewport"})
    assert not linked_page_image({**record, "context_box": {"x": 10, "y": 0, "w": 5, "h": 5}})
    assert not linked_page_image({**record, "context_image": "/atlas/media/" + "a" * 64 + ".webp"})


def test_a_linked_page_image_is_no_media_key():
    key = "b" * 64
    entry = {"image": f"/atlas/media/{key}.webp", "context_image": PAGE["image"]}
    assert image_keys(entry) == {key}
