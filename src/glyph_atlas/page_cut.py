"""Cutting a character out of a picture of its page, at whatever size the picture is stored.

A box is recorded in the page's own pixels. The picture it is cut from is often smaller: a hosted page
photo is at most 3,000 pixels long and a context cutout at most 1,280. The picture's scale is therefore
always measured against the part of the page it shows, and a page whose size is unknown is an error."""
from __future__ import annotations

from PIL import Image

from .context import reach

#: The margin a published crop keeps around its box, in character sizes.
MARGIN = (0.08, 0.08)
#: How far the two directions' scales may differ, in picture pixels over the whole picture: a reduced
#: picture's sides are rounded.
ROUNDING = 2


class PageSizeError(ValueError):
    """A page with no recorded size, or a picture that cannot be the part of the page it is said to be."""


def page_frame(page: dict) -> tuple[float, float, float, float]:
    """The whole page as a frame in its own pixels."""
    width, height = page.get("width"), page.get("height")
    if not width or not height:
        raise PageSizeError(f"page {page.get('id')} records no size, so a box on it cannot be scaled to its picture")
    return 0, 0, width, height


def scale_of(picture: tuple[int, int], frame: tuple[float, float, float, float]) -> tuple[float, float]:
    """The picture's pixels for each page pixel, across and down, for a picture showing `frame` of the page."""
    _, _, w, h = frame
    if not w or not h or w < 0 or h < 0:
        raise PageSizeError(f"a picture showing no part of its page: {frame}")
    sx, sy = picture[0] / w, picture[1] / h
    if abs(sx - sy) * min(w, h) > ROUNDING:
        raise PageSizeError(f"a {picture[0]}×{picture[1]} picture is not the shape of the {w:g}×{h:g} region it is said to show")
    return sx, sy


def cut(picture: Image.Image, frame: tuple[float, float, float, float], box: dict, margin=MARGIN) -> Image.Image:
    """The crop of `box` (page pixels) from `picture`, which shows `frame` (x, y, w, h in page pixels)."""
    sx, sy = scale_of(picture.size, frame)
    x, y, w, h = (box[k] for k in "xywh")
    if w <= 0 or h <= 0 or x < frame[0] or y < frame[1] or x + w > frame[0] + frame[2] or y + h > frame[1] + frame[3]:
        raise PageSizeError(f"box {x},{y},{w},{h} leaves the {frame[2]:g}×{frame[3]:g} region its picture shows")
    left, top, right, bottom = reach((x - frame[0]) * sx, (y - frame[1]) * sy, w * sx, h * sy, *picture.size, margin)
    return picture.crop((left, top, max(right, left + 1), max(bottom, top + 1)))
