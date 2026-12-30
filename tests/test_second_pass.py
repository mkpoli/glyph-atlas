"""The second detection pass on a page of three books, from the detector's own saved output.

Each fixture is a grey page corner at the size the AncientDoc importer reads and the detector's boxes on
it, enlarged 1.5 times, at every score from 0.01, so no model is needed. The pages:

- `caoshi-molin`: 曹氏墨林, Harvard-Yenching Library, from ByteDance/AncientDoc (CC0 1.0).
- `siku-zongmu`: 四庫全書總目, page image from Wikimedia Commons (public domain) through 開源古籍 (Open Guji).
- `butsurui-shoko`: 物類称呼, 日本古典籍くずし字データセット (国文研所蔵ほか／CODH加工, CC BY-SA 4.0).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from glyph_atlas.detect import Detector, fill_empty
from glyph_atlas.importers.ancientdoc import DETECT, DETECT_AGAIN, page_boxes
from glyph_atlas.schema import Box

FIXTURES = Path(__file__).parent / "fixtures" / "second-pass"


class _Saved:
    """A session that answers its one tile with saved detections."""

    def __init__(self, detections: list[list[float]]) -> None:
        self.detections = np.asarray([detections], dtype=np.float32)
        self.runs = 0

    def run(self, _names: object, _feed: object) -> list[np.ndarray]:
        self.runs += 1
        return [self.detections]


def _page(name: str) -> tuple[Image.Image, Detector, _Saved]:
    saved = _Saved(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["detections"])
    with Image.open(FIXTURES / f"{name}.webp") as image:
        page = image.convert("RGB")
    return page, Detector("saved.onnx", score=DETECT, nms=0.2, session=saved), saved


def _corners(found: list[tuple[Box, float]]) -> set[tuple[int, int]]:
    return {(box.x, box.y) for box, _ in found}


@pytest.mark.parametrize(
    ("name", "first", "added"),
    [("caoshi-molin", 71, 22), ("siku-zongmu", 166, 0), ("butsurui-shoko", 97, 4)],
)
def test_the_second_pass_only_adds(name: str, first: int, added: int) -> None:
    page, detector, saved = _page(name)
    enlarged = page.resize((round(page.width * 1.5), round(page.height * 1.5)), Image.Resampling.BICUBIC)
    alone = detector.boxes(enlarged)
    saved.runs = 0
    assert detector.boxes_twice(enlarged, DETECT_AGAIN)[0] == alone
    assert saved.runs == 1

    standing, more = page_boxes(detector, page)
    assert (len(standing), len(more)) == (first, added)
    assert all(DETECT_AGAIN <= score < DETECT for _, score in more)
    for box, _ in more:
        for other, _ in standing:
            across = min(box.x + box.w, other.x + other.w) - max(box.x, other.x)
            down = min(box.y + box.h, other.y + other.h) - max(box.y, other.y)
            assert max(0, across) * max(0, down) <= 0.1 * min(box.w * box.h, other.w * other.h)


def test_the_second_pass_finds_characters_the_first_dropped() -> None:
    page, detector, _ = _page("caoshi-molin")
    standing, more = page_boxes(detector, page)
    # 侯赴試 at the head of one column, 纚纚欽 in another.
    column = {(291, 82), (291, 127), (291, 171), (101, 125), (101, 170), (99, 213)}
    assert column <= _corners(more)
    assert not column & _corners(standing)


def test_bare_paper_is_not_added(monkeypatch: pytest.MonkeyPatch) -> None:
    blank = {"siku-zongmu": (201, 615), "caoshi-molin": (281, 29)}
    for name, corner in blank.items():
        page, detector, _ = _page(name)
        assert corner not in _corners(page_boxes(detector, page)[1])
    monkeypatch.setattr("glyph_atlas.detect.written", lambda _page, _standing, boxes: [True] * len(boxes))
    for name, corner in blank.items():
        page, detector, _ = _page(name)
        assert corner in _corners(page_boxes(detector, page)[1])


def test_a_ruling_line_and_an_empty_page_take_no_box() -> None:
    page = Image.new("RGB", (200, 200), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((20, 20, 50, 50), fill="black")
    draw.rectangle((100, 20, 106, 120), fill="black")
    draw.rectangle((150, 20, 180, 50), fill="black")
    standing = [(Box(x=15, y=15, w=40, h=40), 0.5)]
    line, character = (Box(x=98, y=20, w=12, h=100), 0.019), (Box(x=145, y=15, w=40, h=40), 0.018)
    assert fill_empty(page, standing, [*standing, line, character]) == [character]
    assert fill_empty(page, [], [line, character]) == []


def test_two_added_boxes_do_not_overlap() -> None:
    page = Image.new("RGB", (200, 200), "white")
    draw = ImageDraw.Draw(page)
    for x, y in ((20, 20), (65, 100), (97, 100)):
        draw.rectangle((x, y, x + 20, y + 20), fill="black")
    standing = [(Box(x=10, y=10, w=40, h=40), 0.9)]
    better, worse = (Box(x=60, y=90, w=40, h=40), 0.019), (Box(x=92, y=90, w=40, h=40), 0.018)
    assert fill_empty(page, standing, [better, worse]) == [better]


def test_the_lower_score_must_not_exceed_the_first() -> None:
    page, detector, _ = _page("siku-zongmu")
    with pytest.raises(ValueError, match="lower"):
        detector.boxes_twice(page, 0.5)
