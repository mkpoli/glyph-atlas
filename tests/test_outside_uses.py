import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "atlas3"))
import outside_uses

KEYS = ["a" * 64, "b" * 64]


def release(keys=KEYS, **named):
    raw = gzip.compress("".join(key + "\n" for key in keys).encode())
    listed = {"path": "atlas-images.txt.gz", "sha256": hashlib.sha256(raw).hexdigest(), "count": len(keys)} | named
    return {"https://x/build.json": json.dumps({"commit": "c" * 40, "atlas_images": listed}).encode(), "https://x/atlas-images.txt.gz": raw}


def shown(files):
    def read(url):
        if url not in files:
            raise OSError("not found")
        return files[url]
    return outside_uses.shown_elsewhere({"x": "https://x/"}, read)


def test_the_list_of_the_live_release_is_read():
    assert shown(release()) == {"x": set(KEYS)}


@pytest.mark.parametrize(("files", "message"), [
    ({}, "cannot be read"),
    ({"https://x/build.json": b'{"commit": "abc"}'}, "hands over no list"),
    ({"https://x/build.json": release()["https://x/build.json"]}, "cannot be read"),
    (release() | {"https://x/atlas-images.txt.gz": release(["a" * 64])["https://x/atlas-images.txt.gz"]}, "does not belong"),
    (release(count=3), "damaged"),
    (release(["a" * 64, "short"]), "damaged"),
])
def test_a_missing_or_old_list_stops_the_caller(files, message):
    with pytest.raises(SystemExit, match=message):
        shown(files)
