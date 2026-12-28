import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import copy_packs


def test_takes_what_the_target_lacks_in_name_order_within_the_limit():
    source = {"c.bin": (5, "c"), "a.bin": (4, "a"), "b.bin": (3, "b"), "d.bin": (1, "d")}
    # b is there, a is held at another size.
    assert copy_packs.chosen(source, {"b.bin": (3, "b"), "a.bin": (2, "a")}, 9) == ["a.bin", "c.bin"]
    assert copy_packs.chosen(source, {}, 7) == ["a.bin", "b.bin"]
    assert copy_packs.chosen(source, source, 100) == []


def test_a_bad_copy_of_the_right_size_is_copied_again():
    assert copy_packs.chosen({"a.bin": (4, "a")}, {"a.bin": (4, "other")}, 9) == ["a.bin"]


def test_a_missing_or_other_checksum_is_a_difference():
    source = {"a.bin": (1, "a"), "b.bin": (1, "b"), "c.bin": (1, ""), "e.bin": (1, "e"), "f.bin": (1, "f")}
    target = {"a.bin": (1, "a"), "b.bin": (1, "x"), "c.bin": (1, ""), "new.bin": (1, "n")}
    # b came with an earlier run, e was copied now and is not there, f waits for a later run.
    assert copy_packs.differing(["a.bin", "e.bin"], source, target) == ["b.bin", "c.bin", "e.bin"]


def test_a_pack_is_named_by_its_content():
    assert copy_packs.misnamed({"ab.bin": "ab", "cd.bin": "ef"}) == ["cd.bin"]
