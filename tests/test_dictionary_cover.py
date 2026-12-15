"""Cover layout suggestions keep all original cuts available for review."""

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

pytest.importorskip("cv2")

from glyph_atlas.dictionary_cover import cover_regions
from glyph_atlas.schema import Box


def photograph(*, ruler=True, label=True):
    page = Image.new("RGB", (600, 400), "#393939")
    draw = ImageDraw.Draw(page)
    draw.rectangle((180, 20, 420, 380), fill="#c2a269")
    if ruler:
        draw.rectangle((490, 8, 509, 391), fill="silver")
        for y in range(10, 390, 6):
            draw.line((490, y, 500, y), fill="black")
    if label:
        draw.rectangle((340, 314, 369, 355), fill="white")
    items = [
        Box(x=352, y=130, w=20, h=22),
        Box(x=492, y=54, w=10, h=10),
        Box(x=351, y=100, w=18, h=21),
        Box(x=344, y=320, w=12, h=16),
        Box(x=351, y=160, w=18, h=19),
    ]
    return page, items


@pytest.mark.parametrize("scale", [1, 1.75, 2, 3])
def test_order_independent_of_scale_and_column_order(scale):
    page, boxes = photograph()
    scaled = [Box(**{k: round(v * scale) for k, v in b.model_dump().items()}) for b in boxes]
    assert cover_regions(page.resize((round(600 * scale), round(400 * scale))), scaled) == [
        "title",
        "ruler",
        "title",
        "label",
        "title",
    ]


def test_abstain_on_incomplete_or_ambiguous_layout():
    for options in [{"ruler": False}, {"label": False}]:
        page, boxes = photograph(**options)
        assert cover_regions(page, boxes) is None
    page, boxes = photograph()
    assert cover_regions(page.convert("L"), boxes) is None
    assert cover_regions(page, boxes[:2]) is None
    assert cover_regions(page, boxes + [Box(x=231, y=120, w=20, h=20)]) is None
    assert cover_regions(page, boxes + [boxes[0]]) is None
    assert cover_regions(page, boxes + [Box(x=130, y=310, w=12, h=12)]) is None
    assert cover_regions(page, boxes + [Box(x=176, y=310, w=12, h=12)]) is None
    assert cover_regions(page, boxes + [Box(x=349, y=189, w=36, h=24)]) is None
    assert cover_regions(page, boxes + [Box(x=351, y=176, w=18, h=20)]) is None
    # A box straddling the label must never complete a plausible title column.
    low = [Box(x=350, y=y, w=18, h=21) for y in (242, 270, 298)]
    assert cover_regions(page, low) is None
    ImageDraw.Draw(page).rectangle((105, 5, 122, 392), fill="silver")
    assert cover_regions(page, boxes) is None


def test_cover_roles_round_trip(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from refine_dictionary import run

    page, boxes = photograph()
    path = tmp_path / "photo.png"
    page.save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = tmp_path / digest[:2]
    folder.mkdir()
    path.rename(folder / f"{digest}.png")
    cuts = [
        {"id": str(i), "role": role, "box": [b.x, b.y, b.x + b.w, b.y + b.h]}
        for i, (b, role) in enumerate(
            zip(boxes, ["unknown", "gloss", "unknown", "gloss", "heading"], strict=True)
        )
    ]
    scan = {"edition": "book", "page": "cover", "width": 600, "height": 400, "sha256": digest, "cuts": cuts}
    source = tmp_path / "input.jsonl"
    source.write_text(json.dumps(scan))
    out = tmp_path / "out"
    run(source, tmp_path, out, review_covers=True)
    assert json.loads((out / "unflagged.jsonl").read_text()) == scan
    result = json.loads((out / "predictions.jsonl").read_text())
    expected = ["heading", "mark", "heading", "unknown", "heading"]
    assert result == dict(scan, cuts=[dict(c, role=r) for c, r in zip(cuts, expected, strict=True)])
    review = [json.loads(row) for row in (out / "review.jsonl").read_text().splitlines()]
    assert [r["proposed_role"] for r in review] == expected
    assert [r["role"] for r in review] == [c["role"] for c in cuts]
    run(source, tmp_path, tmp_path / "default")
    default = json.loads((tmp_path / "default" / "predictions.jsonl").read_text())
    assert [c["role"] for c in default["cuts"]] == [c["role"] for c in cuts]


@pytest.mark.parametrize("role", ["headword", "gloss", "mark", "heading"])
def test_protect_existing_roles(monkeypatch, role):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "models/benchmark"))
    from dictionary import Cut, Scan
    from refine_dictionary import refine

    page, boxes = photograph()
    for b in boxes[::2]:
        ImageDraw.Draw(page).line((b.x, b.y, b.x + b.w, b.y + b.h), fill="black", width=3)
    cuts = [Cut(id=str(i), role="unknown", box=(b.x, b.y, b.x + b.w, b.y + b.h)) for i, b in enumerate(boxes)]
    index = {"heading": 1, "mark": 3}.get(role, 0)
    cuts[index].role = role
    scan = Scan(edition="book", page="one", width=600, height=400, sha256="a" * 64, cuts=cuts)
    output, rows = refine(scan, page, review_covers=True)
    assert output.cuts[index].role == role
    if role in ("headword", "gloss"):
        assert (output, rows) == refine(scan, page)
    else:
        assert "role_preserved" in rows[index]["flags"]
