import json
from hashlib import sha256

import numpy as np
import pytest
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
    hits = reader.check(Image.new("L", (6, 6), 100), [("a", 1, b), ("c", 2, b)])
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


def _reference(directory, text, /, *, level=23, **fields):
    path = directory / (sha256(text.encode()).hexdigest() + ".png")
    im = Image.new("L", (4, 4), 255)
    im.putpixel((0, 0), level)
    im.save(path)
    drawing = {
        "text": text,
        "png_sha256": sha256(path.read_bytes()).hexdigest(),
        "missing": [],
        "slots": [],
        "pua": [],
        "parts": [{"d": "M0 0H1V1Z"}, {"d": "M2 2H3V3Z"}],
    }
    path.with_suffix(".json").write_text(json.dumps(drawing | fields))
    return path


@pytest.mark.parametrize("incomplete", ["⿰亻貿", "⿰亻⿱⿰口口貝", None])
def test_only_complete_references_vote(tmp_path, monkeypatch, incomplete):
    monkeypatch.setattr(nc, "CJK", ())
    assigned, rival = "⿰亻貿", "⿰亻⿱⿰口口貝"
    for text in [assigned, rival]:
        if text == incomplete:
            _reference(tmp_path, text, parts=[{"d": "M0 0H1V1Z"}, {"d": ""}])
        else:
            _reference(tmp_path, text, level=10 if text == assigned else 90)
    reader = nc.HanReader(
        [("a", 1, assigned), ("b", 1, rival)],
        lambda im: np.array([im.getpixel((0, 0)) / 100]),
        sparse=False,
        references=tmp_path,
    )
    holds = reader.check(Image.new("L", (6, 6), 100), [("a", 1, Box(x=0, y=0, w=6, h=6))])
    assert reader.fallback == {assigned, rival} - {incomplete}
    if incomplete:
        assert reader.reference(incomplete) is None
        assert reader.unchecked == 1
        assert not holds
    else:
        assert holds[1]["alternative"] == rival
        assert reader.unchecked == 0


@pytest.mark.parametrize(
    "fields",
    [
        {"missing": ["貿"]},
        {"slots": [{"index": 0}]},
        {"pua": [{"part": 1}]},
        {"parts": [{"d": "M1 1H2V2Z"}, {"cut": True, "d": ""}]},
        {"parts": [{"d": "nonsense"}]},
        {"parts": []},
        {"parts": [{"d": "  "}]},
        {"parts": [{"cut": True}, {"operandOnly": True}]},
        {"parts": [{"d": "M1 2"}, {"cut": "false"}]},
        {"text": "他"},
        {"png_sha256": "stale"},
    ],
)
def test_unverifiable_drawings_are_missing(tmp_path, fields):
    _reference(tmp_path, "例", **fields)
    assert nc._fallback(tmp_path, "例") is None


def test_require_sidecar_and_visible_ink(tmp_path):
    path = _reference(tmp_path, "例")
    meta = path.with_suffix(".json")
    data = json.loads(meta.read_text())
    meta.unlink()
    assert nc._fallback(tmp_path, "例") is None
    meta.write_text("{")
    assert nc._fallback(tmp_path, "例") is None
    Image.new("RGBA", (4, 4), (0, 0, 0, 0)).save(path)
    data["png_sha256"] = sha256(path.read_bytes()).hexdigest()
    meta.write_text(json.dumps(data))
    assert nc._fallback(tmp_path, "例") is None


def test_native_first_and_nonprinting_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "CJK", ())
    reader = nc.HanReader([], lambda im: np.array([im.getpixel((0, 0))]), sparse=False, references=tmp_path)
    monkeypatch.setattr(reader, "anchor", lambda c: np.array([7]) if c == "本" else None)
    _reference(tmp_path, "本", parts=[{"d": ""}])
    assert reader.reference("本")[0] == 7
    _reference(
        tmp_path, "例", parts=[{"d": "M1 1H2V2Z"}, {"cut": True, "d": "M1 1H2V2Z"}, {"operandOnly": True}]
    )
    assert reader.reference("例")[0] == 23
    assert reader.fallback == {"例"}
    assert reader.reference("〓") is None


def test_shift_requires_paired_evidence_in_one_direction():
    a = ("A", {"prev": "B", "next": "A"}, {"A": 0.3, "B": 0.39})
    b = ("C", {"prev": "D", "next": None}, {"C": 0.26, "D": 0.34})
    c = ("E", {"next": "F"}, {"E": 0.24, "F": 0.30})
    assert nc.column_shift([a, c]) is None
    assert nc.column_shift([a, b, c]) == {"direction": "prev", "gain": 0.085, "comparisons": 2}
    assert nc.column_shift([a, ("C", b[1], {"C": 0.49, "D": 0.30})]) is None


def test_bad_rival_does_not_silence_another_native_pair(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "CJK", ())
    reader = nc.HanReader(
        [("a", 1, "本"), ("b", 1, "缺"), ("c", 1, "鄰")],
        lambda im: np.array([1.0]),
        sparse=True,
        references=tmp_path,
    )
    monkeypatch.setattr(reader, "anchor", {"本": np.array([0.1]), "鄰": np.array([0.8])}.get)
    _reference(tmp_path, "缺", parts=[{"d": ""}])
    hits = reader.check(Image.new("L", (6, 6)), [("a", 1, Box(x=0, y=0, w=6, h=6))])
    assert hits[1]["alternative"] == "鄰"
    assert reader.fallback == set()
    assert reader.unchecked == 0
