import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def test_crops_are_cut_page_by_page():
    module = importlib.import_module("export_cloudflare")
    units = {"a": SimpleNamespace(page_id="p2"), "b": SimpleNamespace(page_id="p1"),
             "c": SimpleNamespace(page_id="p2"), "d": SimpleNamespace(page_id="p1"),
             "e": SimpleNamespace(page_id=None)}
    ordered = module.in_page_order([{"id": i} for i in "abcde"], units)
    assert [item["id"] for item in ordered] == ["e", "b", "d", "a", "c"]
