import copy
import subprocess
import sys
from pathlib import Path

from scripts.atlas3.corpus_pages import fnv1a_shard
from scripts.atlas3.page_volumes import read, settle, write

SCRIPT = Path(__file__).parents[1] / "scripts/atlas3/page_volumes.py"


def book(volume, pages):
    return {"document": f"b:{volume}", "title": "書",
            "pages": [{"id": f"b:{n}", "seq": n, "units": [[u, 1, 2, 3, 4, None] for u in units]}
                      for n, units in pages.items()]}


def shown(lists, document):
    return {p["id"]: [u[0] for u in p["units"]] for p in lists[document]["pages"]}


def lists():
    """Volume 1 has pages 1–4, volume 2 pages 4–20; a crop each of pages 14, 15 and 16 is filed under volume 1."""
    return {"b:1": book(1, {1: [10], 2: [20], 3: [30], 4: [40, 41], 14: [90], 15: [91], 16: [92]}),
            "b:2": book(2, {4: [42, 43, 44]} | {n: [100 + n] for n in range(5, 21)}
                        | {14: range(60, 75), 15: [], 16: [80]})}


def test_a_page_opens_whole_in_the_volume_it_belongs_to():
    got = lists()
    homes = settle(got, {"b:14": "b:1", "b:15": "b:1"})
    assert list(shown(got, "b:1")) == ["b:1", "b:2", "b:3", "b:4"]
    assert shown(got, "b:2")["b:14"] == [*range(60, 75), 90]
    assert shown(got, "b:2")["b:15"] == [91], "a page without other boxes goes by the pages around it"
    assert shown(got, "b:1")["b:4"] == shown(got, "b:2")["b:4"] == [40, 41, 42, 43, 44], "a shared page is whole in both"
    assert {homes[f"b:{n}"] for n in range(5, 21)} == {"b:2"}
    again = copy.deepcopy(got)
    settle(again, homes)
    assert again == got


def test_only_what_changes_is_written(tmp_path):
    live, out = tmp_path / "live", tmp_path / "out"
    whole = {**lists(), "b:3": book(3, {30: [200]}), "other:1": {**book(1, {}), "document": "other:1"}}
    for name, value in whole.items():
        write(live / "books" / f"{name}.json.gz", value)
    named = {"b:14": "b:1", "b:30": "b:3", "other:9": "other:1"} | {f"b:{n}": "b:1" for n in (1, 2, 3)}
    for shard in "0123456789abcdef":
        write(live / "map" / f"{shard}.json.gz", {k: v for k, v in named.items() if fnv1a_shard(k) == shard})
    write(live / "index.json.gz", {"b:1": 7, "b:2": 17, "b:3": 1, "other:1": 4})
    subprocess.run([sys.executable, SCRIPT, live, out, "b"], check=True)
    assert sorted(f.name for f in (out / "books").iterdir()) == ["b:1.json.gz", "b:2.json.gz"]
    assert read(out / "index.json.gz") == {"b:1": 4, "b:2": 17, "b:3": 1, "other:1": 4}
    merged = {k: v for shard in "0123456789abcdef" for folder in (live, out)
              if (f := folder / "map" / f"{shard}.json.gz").exists() for k, v in read(f).items()}
    assert merged["b:14"] == merged["b:15"] == "b:2" and merged["b:30"] == "b:3" and merged["other:9"] == "other:1"
