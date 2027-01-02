from hashlib import sha256

import numpy as np
from PIL import Image

from glyph_atlas import neighbour_check as nc
from glyph_atlas.schema import Box


def test_order_includes_missing_heads_but_limits_distant_search_to_column():
    order = nc.table_order([("a", 1, "崆"), ("b", 1, "涳"), ("c", 1, "空"), ("d", 2, "東")], sparse=True)
    assert order["a"] == ("崆", {1: "涳", 2: "空"})
    assert order["c"][1] == {-1: "涳", -2: "崆", 1: "東"}
    assert order["d"][1] == {-1: "空"}


def test_missing_boxes_do_not_make_false_neighbours(monkeypatch, tmp_path):
    monkeypatch.setattr(nc, "CJK", ())
    reader = nc.HanReader(
        [("a", 1, "崆"), ("b", 1, "涳"), ("c", 2, "空")],
        lambda im: np.array([1.0, 0.0]),
        sparse=True,
        references=tmp_path,
    )
    reader.cache = {c: np.array([value, 0.0]) for c, value in zip("崆涳空", (0.29, 0.77, 0.89))}
    b = Box(x=0, y=0, w=6, h=6)
    hits = reader.check(Image.new("L", (6, 6)), [("a", 1, b), ("c", 2, b)])
    assert set(hits) == {1}
    assert hits[1]["alternative"] == "涳"
    assert hits[1]["source_id"] == "a"


def test_unavailable_or_weak_reference_cannot_overrule_label():
    for scores in ({"鄰": 0.82}, {"本": 0.66, "鄰": 0.78}, {"本": 0.01, "鄰": 0.29}):
        assert nc.conflict("本", {-1: "鄰"}, scores, sparse=True) is None
    scores = {"本": 0.29, "鄰": 0.62}
    assert nc.conflict("本", {-1: "鄰"}, scores, sparse=False)
    assert nc.conflict("本", {-2: "鄰"}, scores, sparse=True) is None
    assert nc.conflict("本", {-1: "鄰"}, scores, sparse=False, fallback={"本"}) is None


def test_optional_reference_only_when_available(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "CJK", ())
    text = "⿰亻貿"
    Image.new("L", (4, 4), 23).save(tmp_path / (sha256(text.encode()).hexdigest() + ".png"))
    reader = nc.HanReader([], lambda im: np.array([im.getpixel((0, 0))]), sparse=False, references=tmp_path)
    assert reader.reference(text)[0] == 23
    assert reader.fallback == {text}
    assert reader.reference("〓") is None


def test_shift_requires_paired_evidence_in_one_direction():
    a = ("A", {"prev": "B", "next": "A"}, {"A": 0.3, "B": 0.39})
    b = ("C", {"prev": "D", "next": None}, {"C": 0.26, "D": 0.34})
    c = ("E", {"next": "F"}, {"E": 0.24, "F": 0.30})
    assert nc.column_shift([a, c]) is None
    assert nc.column_shift([a, b, c]) == {"direction": "prev", "gain": 0.085, "comparisons": 2}
    assert nc.column_shift([a, ("C", b[1], {"C": 0.49, "D": 0.30})]) is None
