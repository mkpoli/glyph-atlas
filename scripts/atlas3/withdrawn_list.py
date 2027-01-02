"""The list of images taken off the site, which the Worker reads before it answers from Cloudflare's cache.

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/withdrawn_list.py [--send]

Cloudflare may keep an image for a year and a map shard for a day, so an image that left the image map could
go on being served. `v3/withdrawn/<first digit>.json.gz` holds, for the images whose key begins with that digit,
the next eight hex digits as sorted numbers: `{"keys": [...]}`. All sixteen objects are always there. The Worker
(`atlas3Media.ts`) looks a listed image up in the map as R2 holds it now, so an image that came back is served
although it stays listed.

The list is made from what every finished publish took out (`unmapped.json` in its run folder) and what the
local copy under `out/withdrawn/` already names, so it only grows. A publish adds to it by itself; this command
does it for the publishes made before, and `--send` uploads it.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import json
import os
import sys

PREFIX = "v3/withdrawn/"
DIGITS = "0123456789abcdef"


def path_of(out, digit):
    return out / "withdrawn" / f"{digit}.json.gz"


def taken_out(out):
    """The images each publish that changed the image map took out of it."""
    for path in sorted((out / "publish").glob("*/unmapped.json")):
        journal = path.parent / "journal"
        if journal.exists() and "media merged" in journal.read_text().split("\n"):
            yield from json.loads(path.read_text())


def update(out):
    """Write the objects that changed, each listed in `out/withdrawn/unsent` until it is sent, and count the list."""
    listed = {digit: set() for digit in DIGITS}
    for digit in DIGITS:
        if path_of(out, digit).exists():
            listed[digit].update(json.loads(gzip.decompress(path_of(out, digit).read_bytes()))["keys"])
    before = {digit: len(keys) for digit, keys in listed.items()}
    for key in taken_out(out):
        listed[key[0]].add(int(key[1:9], 16))
    changed = [digit for digit in DIGITS if len(listed[digit]) != before[digit] or not path_of(out, digit).exists()]
    if changed:
        (out / "withdrawn").mkdir(parents=True, exist_ok=True)
        with open(out / "withdrawn" / "unsent", "a") as unsent:
            unsent.write("".join(f"{digit}\n" for digit in changed))
    for digit in changed:
        part = path_of(out, digit).with_suffix(".part")
        part.write_bytes(gzip.compress(json.dumps({"keys": sorted(listed[digit])}, separators=(",", ":")).encode()))
        os.replace(part, path_of(out, digit))
    return sum(map(len, listed.values()))


def send(out, upload):
    """Upload what `unsent` names with `upload(files, prefix)`, then clear it."""
    unsent = out / "withdrawn" / "unsent"
    if not unsent.exists():
        return 0
    digits = sorted(set(unsent.read_text().split()))
    upload([path_of(out, digit) for digit in digits], PREFIX)
    unsent.unlink()
    return len(digits)


def publish(out, upload):
    """Bring the list up to date and send it. A withdrawal goes on whatever fails here; the next publish tries again."""
    try:
        update(out)
        if sent := send(out, upload):
            print(f"{sent} parts of the list of withdrawn images sent", flush=True)
    except (Exception, SystemExit) as error:  # noqa: BLE001 -- a withdrawal is never held back
        print(f"WARNING: the list of withdrawn images was not sent, so Cloudflare may go on serving copies of them; "
              f"the next publish tries again, or run withdrawn_list.py --send: {error}", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--send", action="store_true", help="upload the parts that changed")
    args = parser.parse_args()
    from build import OUT

    lock = open(OUT / "mirror.lock", "w")  # noqa: SIM115 -- held until the process exits
    fcntl.flock(lock, fcntl.LOCK_EX)
    print(f"{update(OUT)} images on the list, {sum(path_of(OUT, digit).stat().st_size for digit in DIGITS):,} bytes", flush=True)
    if args.send:
        from publish import upload  # publish imports this module, so it is read here
        print(f"{send(OUT, upload)} parts sent", flush=True)


if __name__ == "__main__":
    main()
