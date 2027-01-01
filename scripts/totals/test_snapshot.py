import gzip
import io
import json
import sys
import tarfile
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import snapshot

ROW = {"id": "a", "project": "p", "counts": "things"}
COMMIT = {"sha": "c" * 40, "timestamp": "2026-12-01T00:00:00Z", "parents": []}


def missing(url):
    raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO())


def test_paths_count_members_and_read_numbers():
    data = {"n": 5, "rows": [{"parts": [1, 2]}, {"parts": [3]}], "none": []}
    assert snapshot.count_json(data, {"path": "rows.*.parts.*"}) == 3
    assert snapshot.count_json(data, {"path": "n"}) == 5
    assert snapshot.count_json(data, {"path": "none.*"}) == 0
    assert snapshot.count_json([1, 2], {"path": "*"}) == 2


@pytest.mark.parametrize("path", ["gone.*", "gone", "rows", "rows.*.gone.*", "text.*", "mixed.*.parts.*"])
def test_a_changed_shape_is_an_error_and_not_a_zero(path):
    with pytest.raises(ValueError):
        snapshot.count_json(
            {"rows": [{"parts": [1]}], "text": "unknown", "mixed": [{"parts": [1]}, {}]}, {"path": path})


def test_lines_leave_out_comments_and_the_header():
    body = b"# note\nhead\na\nb\n\n"
    assert snapshot.count(body, {"lines": True, "header": 1}) == 2
    assert snapshot.count(b"x: 1\ny: 2\n", {"lines": "^x"}) == 1
    assert snapshot.count(b"head\n", {"lines": True, "header": 1}) == 0
    with pytest.raises(ValueError):
        snapshot.count(b"", {"lines": True, "header": 1})
    with pytest.raises(ValueError):
        snapshot.count(b"# note\n", {"lines": True})
    with pytest.raises(ValueError):
        snapshot.count(b"<!doctype html>\n<p>\n", {"lines": True})


def test_a_body_packed_twice_is_unpacked():
    assert snapshot.unpack(gzip.compress(gzip.compress(b"a"))) == b"a"


def test_the_head_at_a_time_follows_the_main_line():
    history = [
        {"sha": "3", "parents": ["1", "2"], "timestamp": "2026-12-03T00:00:00Z"},
        {"sha": "2", "parents": ["1"], "timestamp": "2026-12-01T12:00:00Z"},
        {"sha": "1", "parents": [], "timestamp": "2026-12-01T00:00:00Z"},
    ]
    assert snapshot.head_at(history, None)["sha"] == "3"
    assert snapshot.head_at(history, "2026-12-02T00:00:00Z")["sha"] == "1"
    assert snapshot.head_at(history, "2026-11-01T00:00:00Z") is None
    with pytest.raises(LookupError):
        snapshot.head_at(history[:1], "2026-12-02T00:00:00Z")
    with pytest.raises(LookupError):
        snapshot.head_at([], None)


def test_a_file_that_is_not_there():
    recipe = {**ROW, "file": "a.json", "path": "*"}
    assert snapshot.file_row(recipe, "o/p", None, True)["value"] == 0
    assert snapshot.file_row(recipe, "o/p", COMMIT, True, missing)["value"] == 0
    assert snapshot.file_row({**recipe, "earlier": "unknown"}, "o/p", COMMIT, True, missing)["value"] is None
    assert snapshot.file_row({**recipe, "earlier": "unknown"}, "o/p", None, True)["value"] is None
    # Today a missing file is a fault of the recipe.
    assert snapshot.file_row(recipe, "o/p", COMMIT, False, missing)["value"] is None


def test_a_site_names_its_time_of_counting_and_a_broken_one_gives_no_number():
    site = {"url": "https://x", "counted_at": "at", "rows": [{**ROW, "path": "n"}]}
    [row] = snapshot.site_rows(site, lambda url: b'{"at":"2026-12-25T14:33:06Z","n":7}')
    assert (row["value"], row["counted_at"]) == (7, "2026-12-25T14:33:06Z")
    for body in (b"<html>", b"{}", b"[]"):
        [row] = snapshot.site_rows(site, lambda url, body=body: body)
        assert row["value"] is None and row["note"].startswith("not counted")


def test_the_past_of_a_site_is_a_recorded_fact_a_date_or_unknown():
    at = "2026-11-27T15:00:00Z"
    records = {"entries": [{"created_at": "2026-11-27T14:59:59.900Z"}, {"created_at": "2026-11-27T15:00:00.900Z"}]}
    sources = {
        "sites": [{"url": "https://x", "rows": [
            {**ROW, "id": "dated", "path": "entries.*", "created": "created_at"},
            {**ROW, "id": "known", "path": "n"}, {**ROW, "id": "range", "path": "n"}, {**ROW, "id": "lost", "path": "n"}]}],
        "rebuilt": [{"id": "known", "at": at, "value": 3, "how": "backup"},
                    {"id": "range", "at": at, "low": 1, "high": 9, "how": "two totals"}],
    }
    rows = {r["id"]: r for r in snapshot.rebuilt_site_rows(sources, at, lambda url: json.dumps(records).encode())}
    assert rows["dated"]["value"] == 1
    assert rows["known"]["value"] == 3
    assert (rows["range"]["value"], rows["range"]["low"], rows["range"]["high"]) == (None, 1, 9)
    assert rows["lost"]["value"] is None and rows["lost"]["note"].startswith("unknown")
    assert all(r["rebuilt"] for r in rows.values())
    changed = snapshot.rebuilt_site_rows(sources, at, lambda url: b'{"items":[]}')
    assert changed[0]["value"] is None


def test_days_begin_in_japan_and_unknown_has_no_difference():
    assert snapshot.moment("2026-11-28") == "2026-11-27T15:00:00Z"
    old = {"rows": [{**ROW, "value": 2}, {**ROW, "id": "b", "value": None}]}
    new = {"rows": [{**ROW, "value": 5}, {**ROW, "id": "b", "value": 4}, {**ROW, "id": "c", "value": 1}]}
    assert [r["difference"] for r in snapshot.compare(old, new)] == [3, None, None]
    old["rows"][0]["rebuilt"] = True
    assert [r["rebuilt"] for r in snapshot.compare(old, new)] == [True, False, False]


def test_every_recipe_names_a_public_project_and_an_id_of_its_own():
    here = Path(snapshot.HERE)
    sources = json.loads((here / "sources.json").read_text())
    projects = {p["id"] for p in json.loads((here.parent / "changelog/projects.json").read_text())["projects"]}
    recipes = [r for s in sources["sites"] for r in s["rows"]] + sources["files"] + sources["releases"]
    assert {r["project"] for r in recipes} <= projects
    assert len({r["id"] for r in recipes}) == len(recipes)
    assert {r["id"] for r in sources["rebuilt"]} <= {r["id"] for r in recipes}


def test_a_table_in_many_files_is_added_up():
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for name, body in {"p-c/data/a.tsv": b"1\n2\n", "p-c/data/b.tsv": b"3\n", "p-c/other.tsv": b"4\n"}.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    recipe = {**ROW, "files": "^data/.*tsv$", "lines": True}
    assert snapshot.file_row(recipe, "o/p", COMMIT, False, lambda url: packed.getvalue())["value"] == 3
    gone = {**recipe, "files": "^moved/"}
    assert snapshot.file_row(gone, "o/p", COMMIT, False, lambda url: packed.getvalue())["value"] is None
    assert snapshot.file_row(gone, "o/p", COMMIT, True, lambda url: packed.getvalue())["value"] == 0


def test_one_broken_repository_leaves_the_others(monkeypatch):
    def history(repo):
        if repo == "o/bad":
            raise ValueError("o/bad is not public")
        return [COMMIT]

    monkeypatch.setattr(snapshot.collect, "fetch_history", history)
    monkeypatch.setattr(snapshot, "file_row", lambda recipe, *rest: snapshot.row_of(recipe, value=1))
    sources = {"sites": [], "releases": [], "rebuilt": [], "files": [{**ROW, "project": "bad"}, {**ROW, "id": "b"}]}
    rows = snapshot.snapshot(sources, {"bad": "o/bad", "p": "o/p"})["rows"]
    assert [r["value"] for r in rows] == [None, 1]
