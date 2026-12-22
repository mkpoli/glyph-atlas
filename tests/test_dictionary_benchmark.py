"""Whole-page dictionary benchmark invariants."""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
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


@pytest.mark.parametrize("role", ["mark", "heading", "other_text", "banxin"])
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


def traced(tmp_path, *predictions):
    truth = scan(cut("a"), cut("dot", (100, 70, 110, 80), "mark"))
    found = scan(*predictions)
    ref, pred = tmp_path / "ref", tmp_path / "pred"
    ref.write_text(truth.model_dump_json())
    pred.write_text(found.model_dump_json())
    owners = np.zeros((400, 300), np.uint16)
    owners[50:100, 50:100] = 1
    owners[70:80, 100:110] = 2
    np.save(dictionary.plane_path(tmp_path, truth), owners)
    return ref, pred, dictionary.plane_path(tmp_path, found)


def test_visible_ink_and_isolation_share_the_same_geometric_gate(tmp_path):
    ref, pred, path = traced(tmp_path, cut("one", (50, 50, 102, 100)))
    args = {"ink": tmp_path, "alpha": tmp_path}
    alpha = np.full((50, 52), 255, np.uint8)
    alpha[12, 12] = 254
    alpha[:, 50:] = 0
    alpha[25, 51] = 1
    np.save(path, alpha.ravel())
    result = benchmark(ref, pred, **args)["editions"]["edition"]
    assert result["roles"]["gloss"]["recall"] == 1
    assert result["complete"]["gloss"]["recall"] == result["isolated"]["gloss"]["recall"] == 0
    assert result["issues"] == {"hidden_ink": 1, "foreign_ink": 1}
    assert result["hidden_pixels"] == result["foreign_pixels"] == 1
    alpha[12, 12] = 255
    alpha[25, 51] = 0
    np.save(path, alpha.ravel())
    result = benchmark(ref, pred, **args)["editions"]["edition"]
    assert result["complete"]["gloss"]["correct"] == result["isolated"]["gloss"]["correct"] == 1
    opaque = benchmark(ref, pred, ink=tmp_path, opaque=True)["editions"]["edition"]
    assert opaque["complete"]["gloss"]["correct"] == 1
    assert opaque["isolated"]["gloss"]["correct"] == 0
    assert opaque["foreign_pixels"] == 20


def test_duplicates_use_the_best_visible_cut_only(tmp_path):
    ref, pred, path = traced(tmp_path, cut("dim"), cut("clean"), cut("clipped", (50, 50, 99, 100)))
    alpha = np.full(2500 + 2500 + 2450, 255, np.uint8)
    alpha[:2500] = 0
    np.save(path, alpha)
    page = benchmark(ref, pred, ink=tmp_path, alpha=tmp_path)["pages"]["edition:1"]
    assert page["issues"] == {"clipped": ["clipped"], "duplicate": ["dim"]}
    assert page["isolated"]["gloss"]["precision"] == 1 / 3
    assert page["hidden_pixels"] == 0


def test_pixel_inputs_are_explicit_and_bound_to_the_ordered_cuts(tmp_path):
    ref, pred, path = traced(tmp_path, cut("a"), cut("b"))
    for args in (
        {"ink": tmp_path},
        {"alpha": tmp_path},
        {"ink": tmp_path, "alpha": tmp_path, "opaque": True},
    ):
        with pytest.raises(ValueError, match="pixel scoring"):
            benchmark(ref, pred, **args)
    for alpha in [np.zeros(5000), np.zeros(4999, np.uint8), np.zeros(5001, np.uint8)]:
        np.save(path, alpha)
        with pytest.raises(ValueError, match="alpha"):
            benchmark(ref, pred, ink=tmp_path, alpha=tmp_path)
    np.save(path, np.zeros(5000, np.uint8))
    pred.write_text(scan(cut("b"), cut("a")).model_dump_json())
    with pytest.raises(FileNotFoundError):
        benchmark(ref, pred, ink=tmp_path, alpha=tmp_path)


def test_reject_wrong_or_missing_traces_and_score_empty_scans(tmp_path):
    ref, pred, _ = traced(tmp_path)
    path = dictionary.plane_path(tmp_path, dictionary.read_scans(ref)["edition:1"])
    owners = np.load(path)
    for y, x, value in [(0, 0, 1), (50, slice(50, 100), 0), (0, 0, 3)]:
        bad = owners.copy()
        bad[y, x] = value
        np.save(path, bad)
        with pytest.raises(ValueError, match="ownership|extent"):
            benchmark(ref, pred, ink=tmp_path, opaque=True)
    ref.write_text(scan().model_dump_json())
    np.save(dictionary.plane_path(tmp_path, scan()), np.zeros_like(owners))
    data = benchmark(ref, pred, ink=tmp_path, opaque=True)["editions"]["edition"]
    assert data["roles"] == data["complete"] == data["isolated"]
    assert data["issues"] == {}


def test_equal_loss_duplicate_diagnostics_are_stable(tmp_path):
    for first, second in [("z", "a"), ("a", "z")]:
        ref, pred, path = traced(tmp_path, cut(first), cut(second))
        np.save(path, np.zeros(5000, np.uint8))
        page = benchmark(ref, pred, ink=tmp_path, alpha=tmp_path)["pages"]["edition:1"]
        assert page["issues"] == {"hidden_ink": ["a"], "duplicate": ["z"]}
        assert page["complete"]["gloss"]["correct"] == 0
