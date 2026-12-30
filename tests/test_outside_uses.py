import gzip
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "atlas3"))
import outside_uses

KEYS = ["a" * 64, "b" * 64]
NOW = datetime(2026, 12, 30, tzinfo=UTC)


def release(keys=KEYS, **named):
    raw = gzip.compress("".join(key + "\n" for key in keys).encode())
    listed = {"path": "atlas-images.txt.gz", "sha256": hashlib.sha256(raw).hexdigest(), "count": len(keys),
              "since": (NOW - timedelta(hours=48)).isoformat()} | named
    return {"https://x/build.json": json.dumps({"commit": "c" * 40, "atlas_images": listed}).encode(), "https://x/atlas-images.txt.gz": raw}


def reader(files):
    def read(url):
        if url not in files:
            raise OSError("not found")
        return files[url]
    return read


def shown(files):
    return outside_uses.shown_elsewhere({"x": "https://x/"}, reader(files), NOW)


def test_the_list_of_the_live_release_is_read():
    assert shown(release())["x"].keys == set(KEYS)


def test_a_release_with_the_same_list_changes_nothing_and_another_list_stops():
    files = release()
    held = shown(files)
    again = json.loads(files["https://x/build.json"]) | {"commit": "d" * 40}
    outside_uses.check_current(held, reader(files | {"https://x/build.json": json.dumps(again).encode()}))
    with pytest.raises(SystemExit, match="another list"):
        outside_uses.check_current(held, reader(release(["a" * 64])))
    with pytest.raises(SystemExit, match="cannot be read"):
        outside_uses.check_current(held, reader({}))


def test_a_list_withdrawn_or_replaced_while_the_release_mark_stands_stops():
    files = release()
    held, mark, listed = shown(files), "https://x/build.json", "https://x/atlas-images.txt.gz"
    with pytest.raises(SystemExit, match="withdrawn meanwhile"):
        outside_uses.check_current(held, reader({mark: files[mark]}))
    with pytest.raises(SystemExit, match="other contents"):
        outside_uses.check_current(held, reader(files | {listed: b"<!doctype html>"}))


@pytest.mark.parametrize(("files", "message"), [
    ({}, "cannot be read"),
    ({"https://x/build.json": b'{"commit": "abc"}'}, "hands over no list"),
    ({"https://x/build.json": release()["https://x/build.json"]}, "cannot be read"),
    (release() | {"https://x/atlas-images.txt.gz": release(["a" * 64])["https://x/atlas-images.txt.gz"]}, "does not belong"),
    (release(count=3), "damaged"),
    (release([]), "damaged"),
    (release(since=(NOW - timedelta(hours=47)).isoformat()), "before 2026-12-30 01:00"),
    (release(since=(NOW + timedelta(days=9)).isoformat()), "nothing may be removed before"),
    (release(since=None), "cannot be read"),
    (release(since="2026-12-01T00:00:00"), "cannot be read"),
    (release(["a" * 64, "short"]), "damaged"),
])
def test_a_missing_or_old_list_stops_the_caller(files, message):
    with pytest.raises(SystemExit, match=message):
        shown(files)
