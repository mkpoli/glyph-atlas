"""Whole-page dictionary benchmark invariants."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "dictionary_benchmark", Path(__file__).resolve().parents[1] / "models/benchmark/dictionary.py"
)
assert _spec is not None and _spec.loader is not None
dictionary = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = dictionary
_spec.loader.exec_module(dictionary)
Cut, Scan = dictionary.Cut, dictionary.Scan
benchmark, report, score_scan = dictionary.benchmark, dictionary.report, dictionary.score_scan


def scan(*cuts, page="edition:1", digest="a"):
    return Scan(edition="edition", page=page, sha256=digest * 64, width=300, height=400, cuts=list(cuts))


def cut(name, box=(50, 50, 100, 100), role="gloss"):
    return Cut(id=name, box=box, role=role)


def test_complete_ink_and_role_required_even_at_high_iou():
    counts, issues = score_scan(
        scan(cut("a")),
        scan(cut("left", (51, 50, 100, 100)), cut("right", (50, 50, 99, 100)), cut("wrong", role="headword")),
    )
    assert issues["clipped"] == ["left", "right"]
    assert issues["wrong_role"] == ["wrong"]
    assert report(counts)["gloss"]["recall"] == 0
    assert report(counts)["headword"]["precision"] == 0


def test_one_credit_and_slight_overlap_allowed():
    truth = scan(cut("a"), cut("b", (100, 50, 150, 100)))
    counts, issues = score_scan(truth, scan(cut("1", (45, 45, 105, 105)), cut("2")))
    assert issues == {"duplicate": ["2"], "omitted": ["b"]}
    assert report(counts)["gloss"] == {
        "correct": 1,
        "predicted": 2,
        "reference": 2,
        "precision": 0.5,
        "recall": 0.5,
    }


def test_partial_pairs_and_merges_get_no_credit():
    truth = scan(cut("a"), cut("b", (100, 50, 150, 100)))
    counts, issues = score_scan(
        truth,
        scan(
            cut("top", (50, 50, 100, 75)), cut("bottom", (50, 75, 100, 100)), cut("both", (50, 50, 150, 100))
        ),
    )
    assert issues == {"clipped": ["top", "bottom"], "possible_split": ["a"], "merge": ["both"]}
    assert report(counts)["gloss"]["correct"] == 0


def test_thin_glyph_can_have_whitespace():
    counts, issues = score_scan(
        scan(cut("a", (50, 70, 100, 78))), scan(cut("square"), cut("page", (0, 0, 300, 400)))
    )
    assert report(counts)["gloss"]["correct"] == 1
    assert issues == {"oversized": ["page"]}


@pytest.mark.parametrize("role", ["mark", "heading"])
def test_non_entry_and_uncertain_roles(role):
    truth = scan(cut("a", role=role), cut("b", (50, 150, 100, 200)))
    counts, issues = score_scan(
        truth, scan(cut("1", role="headword"), cut("2", (50, 150, 100, 200), "unknown"))
    )
    assert issues == {f"{role}_as_headword": ["1"], "other_role": ["b"]}
    assert report(counts)["headword"]["precision"] == 0
    assert report(counts)["gloss"]["recall"] == 0


def test_no_predictions_and_no_reference():
    counts, issues = score_scan(scan(), scan(cut("noise")))
    assert issues == {"extra": ["noise"]}
    assert report(counts)["gloss"]["recall"] is None
    counts, issues = score_scan(scan(cut("x")), scan())
    assert issues == {"omitted": ["x"]}
    assert report(counts)["gloss"]["precision"] is None


def test_invalid_reference_or_frame_rejected():
    with pytest.raises(ValueError, match="duplicate cut"):
        scan(cut("a"), cut("a"))
    with pytest.raises(ValueError, match="invalid box"):
        scan(cut("a", (0, 0, 301, 300)))
    with pytest.raises(ValueError, match="identity"):
        score_scan(scan(), scan(digest="b"))
    with pytest.raises(ValueError, match="unresolved"):
        score_scan(scan(cut("a", role="unknown")), scan())


def test_edition_totals_include_every_scan(tmp_path):
    ref, pred = tmp_path / "ref", tmp_path / "pred"
    first = scan(cut("1"))
    second = scan(cut("1"), cut("2", (50, 110, 100, 160)), page="edition:2", digest="b")
    ref.write_text(first.model_dump_json() + "\n" + second.model_dump_json())
    pred.write_text(first.model_dump_json())
    with pytest.raises(ValueError, match="scan sets differ"):
        benchmark(ref, pred)
    pred.write_text(first.model_dump_json() + "\n" + scan(page="edition:2", digest="b").model_dump_json())
    result = json.loads(json.dumps(benchmark(ref, pred)))["editions"]["edition"]
    assert result["roles"]["gloss"]["recall"] == 1 / 3
    assert result["issues"] == {"omitted": 2}
    pred.write_text(first.model_dump_json() + "\n" + first.model_dump_json())
    with pytest.raises(ValueError, match="repeats"):
        benchmark(ref, pred)


def test_identical_clipped_fragments_are_not_a_split():
    half = (50, 50, 100, 75)
    _, issues = score_scan(scan(cut("a")), scan(cut("x", half), cut("y", half)))
    assert issues == {"clipped": ["x", "y"]}


def test_exact_character_with_nested_mark():
    truth = scan(cut("a"), cut("mark", (55, 55, 65, 65), "mark"))
    counts, issues = score_scan(truth, truth)
    assert issues == {}
    assert report(counts)["gloss"]["correct"] == 1
