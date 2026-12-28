import pytest
from PIL import Image

from glyph_atlas.page_cut import PageSizeError, cut, page_frame

PAGE = {"id": "p", "width": 400, "height": 200}
BOX = {"x": 300, "y": 100, "w": 40, "h": 40}


def page(scale=1.0):
    """A white page with one red character in `BOX`, stored at `scale`."""
    image = Image.new("RGB", (400, 200), "white")
    image.paste("red", (300, 100, 340, 140))
    return image.resize((round(400 * scale), round(200 * scale)), Image.Resampling.NEAREST)


@pytest.mark.parametrize("scale", [1, 0.5, 2])
def test_a_crop_is_its_box_whatever_size_the_page_is_stored_at(scale):
    crop = cut(page(scale), page_frame(PAGE), BOX, margin=(0, 0))
    assert crop.size == (40 * scale, 40 * scale)
    assert crop.getcolors() == [(crop.width * crop.height, (255, 0, 0))]


def test_a_context_cutout_is_measured_from_its_own_corner():
    frame = (200, 50, 200, 100)
    crop = cut(page().crop((200, 50, 400, 150)).resize((100, 50), Image.Resampling.NEAREST), frame, BOX, margin=(0, 0))
    assert crop.size == (20, 20)
    assert crop.getcolors() == [(400, (255, 0, 0))]


def test_a_page_with_no_size_is_an_error():
    with pytest.raises(PageSizeError, match="records no size"):
        page_frame({"id": "p", "width": 400, "height": None})


def test_a_picture_of_another_shape_is_an_error():
    with pytest.raises(PageSizeError, match="not the shape"):
        cut(Image.new("RGB", (400, 400)), page_frame(PAGE), BOX)


def test_a_box_leaving_the_picture_is_an_error():
    with pytest.raises(PageSizeError, match="leaves"):
        cut(page(), page_frame(PAGE), {**BOX, "x": 380})
