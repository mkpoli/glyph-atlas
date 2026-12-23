"""The page sidecar describes printed regions without editing detector results."""

import csv
import gzip
import json
from copy import deepcopy

import pytest

from models.dictionary.page_types import CONTENTS, ENTRY, MIXED, PROSE, UNCERTAIN, build, classify


def column(x, role="gloss", width=10, count=20, review=None):
    return [
        {"box": [x - width // 2, y, x + width // 2, y + 10], "role": role, "review": review}
        for y in range(0, count * 12, 12)
    ]


def inputs(kind, cuts):
    return (
        {
            "scan": {"page": "book:1", "sha256": "abc", "width": 400, "height": 500, "pitch": 10},
            "proposals": cuts,
        },
        {
            "page": "book:1",
            "source_sha256": "abc",
            "page_type": kind,
            "seal": "visible",
            "proposals": len(cuts),
        },
    )


def answer(kind):
    return {"id": "book:1", "source_sha256": "abc", "page_type": kind, "seal": "", "action": "confirm"}


def test_contents_on_repeated_facsimile_respects_scan_specific_answer():
    cuts = [cut for x in (50, 150, 250, 350) for cut in column(x, "heading", 18, 31)]
    staged, audit = inputs("facsimile cover", cuts + column(20, count=12))
    decision = answer("facsimile cover")
    assert classify(staged, audit)["page_type"] == CONTENTS
    result = classify(staged, audit, decision)
    assert result["automatic"]["page_type"] == CONTENTS
    assert result["decision"] == decision
    assert result["page_type"] == "facsimile cover"
    assert result["seal"] == "" and result["audit_seal"] == "visible"
    assert not result["needs_review"]


def test_title_calibration_prose_and_review_boxes_are_not_tocs():
    grid = [cut for x in (50, 150, 250, 350) for cut in column(x, "heading")]
    for kind in ("calibration cover", PROSE):
        assert classify(*inputs(kind, grid))["page_type"] == kind
    for cuts in (column(40, "heading") * 4, grid + column(50) * 5, [dict(c, review="overlap") for c in grid]):
        assert classify(*inputs("cover", cuts))["page_type"] == "cover"


@pytest.mark.parametrize(
    "body_x,other_x,kind", [(45, 155, CONTENTS), (330, 180, CONTENTS), (300, 100, PROSE), (50, 110, PROSE)]
)
def test_split_preserves_physical_order_and_every_cut(body_x, other_x, kind):
    cuts = column(body_x) * 3 + column(other_x, "heading" if kind == CONTENTS else "gloss", 16, 30)
    cuts += column(390, review="overlap")
    cuts[0].update(id="v25:book:1:0", t="東")
    staged, audit = inputs(MIXED, cuts)
    original = deepcopy(staged)
    result = classify(staged, audit)
    a, b = result["regions"]
    assert (a["page_type"], b["page_type"]) == ((ENTRY, kind) if body_x < other_x else (kind, ENTRY))
    mid = a["box"][2]
    assert abs(mid - (body_x + other_x) / 2) <= 2
    assert a["box"] == [0, 0, mid, 500] and b["box"] == [mid, 0, 400, 500]
    assert result["proposals"] == len(cuts)
    assert staged == original
    assert classify(staged, audit, answer(ENTRY))["regions"] == [
        {"page_type": ENTRY, "box": [0, 0, 400, 500]}
    ]


def test_weak_interleaved_or_untyped_transitions_have_no_invented_half():
    cuts = column(25) + column(320, "heading")
    for kind, boxes in [(UNCERTAIN, cuts), (MIXED, []), (MIXED, cuts + column(25, "heading") + column(320))]:
        result = classify(*inputs(kind, boxes))
        assert result["needs_review"] and result["regions"] == []
    staged, audit = inputs(UNCERTAIN, cuts)
    assert not classify(staged, dict(audit, companion=CONTENTS))["needs_review"]


def test_reviewed_regions_can_include_three_distinct_texts():
    staged, audit = inputs(MIXED, [])
    regions = [
        {"page_type": ENTRY, "box": [0, 0, 55, 500]},
        {"page_type": CONTENTS, "box": [55, 0, 200, 500]},
        {"page_type": PROSE, "box": [200, 0, 400, 500]},
    ]
    assert classify(staged, dict(audit, regions=json.dumps(regions)))["regions"] == regions
    decision = dict(answer(MIXED), regions=regions)
    assert classify(staged, audit, decision)["regions"] == regions
    for bad in ([54, 0, 200, 500], [56, 0, 200, 500], [55, 0, 55, 500], [55, 0, 200, 499]):
        regions[1]["box"] = bad
        with pytest.raises(ValueError, match="partition"):
            classify(staged, audit, decision)


def test_stale_metadata_rejected_even_on_identical_images():
    staged, audit = inputs("entry candidate", [])
    for changed in ({"id": "book:2"}, {"source_sha256": "def"}):
        with pytest.raises(ValueError, match="Stale decision"):
            classify(staged, audit, dict(answer(ENTRY), **changed))
    with pytest.raises(ValueError, match="Stale audit"):
        classify(staged, dict(audit, proposals=1))


def test_build_is_additive_and_rejects_unmatched_answers(tmp_path):
    staged, audit = inputs("not flagged", column(23))
    source = tmp_path / "book:1.json.gz"
    raw = gzip.compress(json.dumps(staged).encode())
    source.write_bytes(raw)
    path, output = tmp_path / "audit.csv", tmp_path / "pages.jsonl"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(audit))
        writer.writeheader()
        writer.writerow(audit)
    with pytest.raises(ValueError, match="outside audit"):
        build(path, tmp_path, output, {"book:2": answer(ENTRY)})
    assert not output.exists()
    build(path, tmp_path, output, {})
    assert json.loads(output.read_text())["page_type"] == ENTRY
    with pytest.raises(FileExistsError):
        build(path, tmp_path, output, {})
    assert source.read_bytes() == raw


def test_crossing_character_cores_block_a_split_even_with_separated_centers():
    inputs_with_overlap = inputs(MIXED, column(100) + column(108, "heading", 20))
    assert classify(*inputs_with_overlap)["needs_review"]
    bridge = column(120, "headword", 48, count=1)
    assert classify(*inputs(MIXED, column(110) + column(130, "heading") + bridge))["needs_review"]


def test_explicit_empty_regions_request_review_without_erasing_the_automatic_split():
    staged, audit = inputs(MIXED, column(100) + column(300, "heading"))
    result = classify(staged, audit, dict(answer(MIXED), regions=[]))
    assert result["layout_source"] == "decision"
    assert result["needs_review"] and result["regions"] == []
    assert len(result["automatic"]["regions"]) == 2


@pytest.mark.parametrize(
    "field,value", [("pitch", 0), ("pitch", float("nan")), ("width", True), ("height", 500.2)]
)
def test_invalid_scan_geometry_rejected(field, value):
    staged, audit = inputs(MIXED, [])
    staged["scan"][field] = value
    with pytest.raises(ValueError):
        classify(staged, audit)
