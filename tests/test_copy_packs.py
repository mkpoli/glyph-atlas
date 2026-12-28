import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import copy_packs


def test_takes_what_the_target_lacks_in_name_order_within_the_limit():
    source = {"c.bin": 5, "a.bin": 4, "b.bin": 3, "d.bin": 1}
    # b is there, a is held at another size.
    assert copy_packs.chosen(source, {"b.bin": 3, "a.bin": 2}, 9) == ["a.bin", "c.bin"]
    assert copy_packs.chosen(source, {}, 7) == ["a.bin", "b.bin"]
    assert copy_packs.chosen(source, source, 100) == []


def test_a_missing_or_other_checksum_is_a_difference():
    source = {"a.bin": "1", "b.bin": "2", "c.bin": ""}
    assert copy_packs.differing(["a.bin", "b.bin", "c.bin", "d.bin"], source, {"a.bin": "1", "b.bin": "3", "c.bin": ""}) \
        == ["b.bin", "c.bin", "d.bin"]


def test_a_pack_is_named_by_its_content():
    assert copy_packs.misnamed({"ab.bin": "ab", "cd.bin": "ef"}) == ["cd.bin"]
