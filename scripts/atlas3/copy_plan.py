"""Say what becomes of each image pack when the packs are copied to another store: copied whole, written
anew without the pictures nothing shows, or left out. Reads only; nothing is deleted or sent.

    python3 scripts/atlas3/copy_plan.py fetch site --remote r2:glyph-atlas
    python3 scripts/atlas3/copy_plan.py plan site plan.sqlite --checkout . [--keep FILE] [--hold FILE] [--drop FILE]

`fetch` copies the site's own files into `site/`: `v3/` with the newest bundle of each page, `stemma/`,
`changelog/` and the list of pack sizes. `plan` counts a picture as shown when its key stands in any of those
files, in a corpus record, in the checkout's text files, in a `--keep` list or in the list another site hands
over (`outside_uses.SITES`). The rest of the image map is shown by nothing.

- A pack all of whose pictures are shown by nothing is left out.
- A pack where such pictures, and bytes the image map names no more, make up `--share` or more is written anew
  with the others.
- Every other pack is copied whole. So is one that holds records, one a `--hold` list names, and one the image
  map does not know: it may wait for a publication. `--drop` names such packs that are left out all the same.

`plan.sqlite` holds `packs` (what becomes of each), `entries` (the pictures of the packs written anew) and
`sample` (pictures left out). The report ends with a check of the finished plan against every list, and a
picture or pack of a list that the plan leaves out ends the run with an error.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
from array import array
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import outside_uses
import reclaim_context_packs as reclaim

KEY = re.compile(rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
# A bundle gives the place of a picture beside its key, and the key is what counts. Any other place is a record's.
PICTURE_PLACE = re.compile(rb'"(?:context_)?image_place":\s*\[\s*"packs/[\w-]+\.bin"')
PLACE = re.compile(rb'\[\s*"(packs/[\w-]+\.bin)",\s*(\d+),\s*(\d+)')
PACK = re.compile(r"packs/[\w-]+\.bin")
BUNDLE = re.compile(r"(\d+)-(\d+)\.json\.gz")
SETTLED = timedelta(hours=48)  # until then the page may still be served from the bundle before
SHARE = 0.2
Read = Callable[[str], bytes]


def short(keys: Iterable[bytes | str]) -> array:
    """The first 16 digits of each key as a number. Two keys that share them are both kept."""
    return array("Q", (int(key[:16], 16) for key in keys))


def plain(raw: bytes) -> bytes:
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def newest(bundles: Iterable[tuple[str, datetime]], now: datetime) -> list[str]:
    """The newest bundle of each page, and those before it while the one that replaced them may not be served everywhere."""
    pages: dict[str, list[tuple[int, str, datetime]]] = defaultdict(list)
    for name, written in bundles:
        if match := BUNDLE.fullmatch(name):
            pages[match[1]].append((int(match[2]), name, written))
    taken: list[str] = []
    for held in pages.values():
        held.sort(reverse=True)
        # A bundle counts until the one after it has settled.
        taken += [name for at, (_, name, _) in enumerate(held) if at == 0 or now - held[at - 1][2] < SETTLED]
    return sorted(taken)


def rclone(*args: str) -> bytes:
    return subprocess.run(["rclone", *args, "--s3-no-check-bucket"], check=True, stdout=subprocess.PIPE).stdout


def bundles_in(remote: str) -> list[tuple[str, datetime]]:
    listed = json.loads(rclone("lsjson", f"{remote}/v3/pages", "--files-only", "--use-server-modtime", "--no-mimetype", "--fast-list"))
    return [(f["Path"], datetime.fromisoformat(f["ModTime"])) for f in listed]


def verify(site: Path, plan_file: Path, stores: list[str], read: Read) -> dict[str, int]:
    """Look for the newest bundle of each page in every store by itself, and check the pictures of those the plan
    never read (published since, or missed), and of the corpus records these name, against the finished plan."""
    held = {store: bundles_in(store) for store in stores}
    now = datetime.now(UTC)
    wanted = newest({name: (name, written) for found in held.values() for name, written in found}.values(), now)
    missed = sorted(set(wanted) - set((site / "bundles.txt").read_text().split()))
    shown = Shown()
    for name in missed:
        store = next(store for store in stores if any(name == other for other, _ in held[store]))
        shown.text(plain(rclone("cat", f"{store}/v3/pages/{name}")))
    for pack, places in shown.records.items():
        shown.keys.extend(record_keys(pack, places, read))
    checked = check(site / "v3/media", plan_file, {"pictures": shown.sorted()}, {"records": set(shown.records)})
    return {**{f"page files in {store}": len(found) for store, found in held.items()}, "newest": len(wanted),
            "not read": len(missed), "pictures left out": checked["pictures"]["left_out"],
            "record packs left out": checked["records"]["left_out"]}


def fetch(site: Path, remote: str, source: str) -> None:
    """The site's files from both stores, since new ones go to B2, and the sizes of the packs to copy."""
    site.mkdir(parents=True, exist_ok=True)
    rclone("copy", f"{remote}/v3", str(site / "v3"), "--exclude", "/pages/**", "--exclude", "/votes/**", "--checksum",
           "--transfers", "32", "--fast-list")
    for folder in ("stemma", "changelog"):
        rclone("copy", f"{remote}/{folder}", str(site / folder), "--checksum", "--transfers", "16")
    names = newest(bundles_in(remote), datetime.now(UTC))
    chosen = site / "bundles.txt"
    chosen.write_text("".join(f"{name}\n" for name in names))
    rclone("copy", f"{remote}/v3/pages", str(site / "v3/pages"), "--files-from-raw", str(chosen), "--no-traverse",
           "--size-only", "--transfers", "32")
    packs = json.loads(rclone("lsjson", f"{source}/packs", "--files-only", "--no-modtime", "--no-mimetype", "--fast-list"))
    (site / "packs.json").write_text(json.dumps({f"packs/{f['Path']}": f["Size"] for f in packs}))


class Shown:
    """The pictures something names, and the packs that hold records."""

    def __init__(self) -> None:
        self.keys = array("Q")
        self.records: dict[str, list[tuple[int, int]]] = defaultdict(list)

    def text(self, raw: bytes) -> None:
        self.keys.extend(short(KEY.findall(raw)))
        for pack, offset, size in PLACE.findall(PICTURE_PLACE.sub(b"", raw)):
            self.records[pack.decode()].append((int(offset), int(size)))

    def sorted(self) -> np.ndarray:
        return np.unique(np.frombuffer(self.keys, np.uint64)) if self.keys else np.empty(0, np.uint64)


def site_files(site: Path) -> Iterator[Path]:
    """Every file of the site that can name a picture. The image map names all it holds, so it says nothing."""
    chosen = site / "bundles.txt"
    bundles = set(chosen.read_text().split()) if chosen.exists() else set(
        newest(((p.name, datetime.min.replace(tzinfo=UTC)) for p in (site / "v3/pages").glob("*.json.gz")), datetime.now(UTC)))
    for folder in ("v3", "stemma", "changelog"):
        walked = os.walk(site / folder, followlinks=True)
        for path in sorted(Path(at) / name for at, _, names in walked for name in names):
            part = path.relative_to(site).parts
            if part[:2] in (("v3", "media"), ("v3", "votes")) or (part[:2] == ("v3", "pages") and path.name not in bundles):
                continue
            yield path


def record_keys(pack: str, places: list[tuple[int, int]], read: Read) -> array:
    """The pictures the corpus records of one pack name."""
    raw, found = read(pack), array("Q")
    for offset, size in sorted(set(places)):
        record = raw[offset:offset + size]
        if len(record) != size or record[:1] not in (b"{", b"\x1f"):
            sys.exit(f"{pack}: no record at {offset}")
        found.extend(short(KEY.findall(plain(record))))
    return found


def numbers(rests: list[str], prefix: str) -> np.ndarray:
    """`short` for the keys of a shard, which lack its prefix."""
    return np.frombuffer(bytes.fromhex("".join(prefix + rest[:16 - len(prefix)] for rest in rests)), ">u8").astype(np.uint64)


def among(asked: np.ndarray, held: np.ndarray) -> np.ndarray:
    """Which of these numbers stand in the sorted array `held`."""
    if not len(held):
        return np.zeros(len(asked), bool)
    at = np.minimum(np.searchsorted(held, asked), len(held) - 1)
    return held[at] == asked


def decide(live: int, size: int, *, mapped: bool, pinned: bool, dropped: bool, share: float) -> str:
    """`whole`, `anew` or `left` for a pack of this size with this many shown bytes."""
    if pinned:
        return "whole"
    if not mapped:
        return "left" if dropped else "whole"
    if not live:
        return "left"
    return "anew" if size > live and (size - live) / size >= share else "whole"


def plan(media: Path, out: Path, shown: np.ndarray, sizes: dict[str, int], records: set[str], hold: set[str],
         drop: set[str], *, share: float = SHARE, sample: int = 200) -> None:
    """Write `plan.sqlite`. `shown` is sorted."""
    count: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for prefix, shard in reclaim.iter_shards(media):
        rests = list(shard["keys"])
        for rest, kept in zip(rests, among(numbers(rests, prefix), shown), strict=True):
            place = shard["keys"][rest]
            held = count[shard["objects"][place[0]]]
            held[0 if kept else 2] += 1
            held[1 if kept else 3] += int(place[2])
    out.unlink(missing_ok=True)
    db = sqlite3.connect(out)
    db.executescript("""
        CREATE TABLE packs(pack TEXT PRIMARY KEY, becomes TEXT NOT NULL, why TEXT NOT NULL, size INTEGER,
                           shown INTEGER, shown_bytes INTEGER, unshown INTEGER, unshown_bytes INTEGER);
        CREATE TABLE entries(pack TEXT, key TEXT, offset INTEGER, size INTEGER, type TEXT);
        CREATE TABLE sample(key TEXT, pack TEXT, size INTEGER);""")
    becomes: dict[str, str] = {}
    for pack in sorted(sizes.keys() | count.keys()):
        shown_n, shown_b, dead_n, dead_b = count.get(pack, (0, 0, 0, 0))
        mapped = pack in count
        pinned = pack in records or pack in hold
        becomes[pack] = decide(shown_b, max(shown_b + dead_b, sizes.get(pack, 0)), mapped=mapped, pinned=pinned, dropped=pack in drop, share=share)
        why = "records" if pack in records else "held" if pack in hold else "mapped" if mapped else "dropped" if pack in drop else "unknown"
        db.execute("INSERT INTO packs VALUES(?,?,?,?,?,?,?,?)", (pack, becomes[pack], why, sizes.get(pack), shown_n, shown_b, dead_n, dead_b))
    pick, seen, taken = random.Random(1), 0, []
    for prefix, shard in reclaim.iter_shards(media):
        rests, rows = list(shard["keys"]), []
        for rest, kept in zip(rests, among(numbers(rests, prefix), shown), strict=True):
            place = shard["keys"][rest]
            pack = shard["objects"][place[0]]
            if kept and becomes[pack] == "anew":
                rows.append((pack, prefix + rest, int(place[1]), int(place[2]), place[3] if len(place) > 3 else None))
            elif not kept and becomes[pack] != "whole":
                seen += 1
                at = len(taken) if len(taken) < sample else pick.randrange(seen)
                if at < sample:
                    taken[at:at + 1] = [(prefix + rest, pack, int(place[2]))]
        db.executemany("INSERT INTO entries VALUES(?,?,?,?,?)", rows)
    db.executemany("INSERT INTO sample VALUES(?,?,?)", taken)
    db.execute("CREATE INDEX entries_pack ON entries(pack, offset)")
    db.commit()
    db.close()


def check(media: Path, plan_file: Path, lists: dict[str, np.ndarray], packs: dict[str, set[str]]) -> dict[str, dict[str, int]]:
    """For each list: how many of its pictures (or packs) the store holds, and how many of these the finished
    plan would not carry over. Reads the plan alone, not how it came about."""
    db = sqlite3.connect(f"file:{plan_file}?mode=ro", uri=True)
    becomes = dict(db.execute("SELECT pack, becomes FROM packs"))
    entries = np.sort(np.array(short(key for key, in db.execute("SELECT key FROM entries")), np.uint64))
    found = {name: {"listed": len(keys), "held": 0, "left_out": 0} for name, keys in lists.items()}
    for prefix, shard in reclaim.iter_shards(media):
        rests = list(shard["keys"])
        keys_here = numbers(rests, prefix)
        carried = among(keys_here, entries)
        for at, rest in enumerate(rests):
            carried[at] |= becomes.get(shard["objects"][shard["keys"][rest][0]]) == "whole"
        for name, keys in lists.items():
            asked = among(keys_here, keys)
            found[name]["held"] += int(asked.sum())
            found[name]["left_out"] += int((asked & ~carried).sum())
    for name, listed in packs.items():
        there = [pack for pack in listed if pack in becomes]
        found[name] = {"listed": len(listed), "held": len(there), "left_out": sum(becomes[pack] != "whole" for pack in there)}
    db.close()
    return found


def report(plan_file: Path) -> dict:
    db = sqlite3.connect(f"file:{plan_file}?mode=ro", uri=True)
    groups = [dict(zip(("becomes", "why", "packs", "bytes", "shown", "shown_bytes", "unshown", "unshown_bytes"), row, strict=True))
              for row in db.execute("""SELECT becomes, why, count(*), sum(size), sum(shown), sum(shown_bytes), sum(unshown), sum(unshown_bytes)
                                       FROM packs GROUP BY 1, 2 ORDER BY 1, 2""")]
    whole = sum(g["bytes"] or 0 for g in groups if g["becomes"] == "whole")
    anew = sum(g["shown_bytes"] for g in groups if g["becomes"] == "anew")
    total = sum(g["bytes"] or 0 for g in groups)
    gone = [pack for pack, in db.execute("SELECT pack FROM packs WHERE size IS NULL")]
    sample = [{"key": key, "pack": pack, "bytes": size} for key, pack, size in db.execute("SELECT * FROM sample LIMIT 20")]
    db.close()
    return {"held_bytes": total, "copied_whole_bytes": whole, "written_anew_bytes": anew, "left_out_bytes": total - whole - anew,
            "groups": groups, "packs_the_store_lacks": len(gone), "sample": sample}


def read_lines(path: Path) -> list[str]:
    return plain(path.read_bytes()).decode().split()


def main(argv: list[str] | None = None, read: Read | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    stages = parser.add_subparsers(dest="stage", required=True)
    get = stages.add_parser("fetch")
    get.add_argument("site", type=Path)
    look = stages.add_parser("verify", help="check a finished plan against the newest page files of each store")
    look.add_argument("site", type=Path)
    look.add_argument("plan", type=Path)
    look.add_argument("--store", action="append", help="repeatable, in the site's order (default: R2, then B2)")
    make = stages.add_parser("plan")
    make.add_argument("site", type=Path)
    make.add_argument("out", type=Path)
    make.add_argument("--checkout", type=Path, help="a checkout whose tracked text files may name pictures")
    make.add_argument("--keep", type=Path, action="append", default=[], help="picture keys to keep, or their first 16 digits, one a line")
    make.add_argument("--hold", type=Path, action="append", default=[], help="packs to copy whole, one a line")
    make.add_argument("--drop", type=Path, action="append", default=[], help="packs the image map does not know, to leave out")
    make.add_argument("--share", type=float, default=SHARE)
    make.add_argument("--records-in-keep", action="store_true", help="the --keep lists cover the corpus records; do not read them")
    for stage in (get, look, make):
        stage.add_argument("--remote", default=f"{os.environ.get('ATLAS_BOTH_REMOTE', 'atlasfiles')}:glyph-atlas",
                           help="both stores, in the site's order (docs/file-storage.md)")
    get.add_argument("--source", default="r2:glyph-atlas", help="the store whose packs are to be copied")
    args = parser.parse_args(argv)
    if args.stage == "fetch":
        fetch(args.site, args.remote, args.source)
        return 0

    if args.stage == "verify":
        found = verify(args.site, args.plan, args.store or ["r2:glyph-atlas", "b2:glyph-atlas"],
                       read or (lambda pack: rclone("cat", f"{args.remote}/{pack}")))
        print(json.dumps(found, indent=1))
        if found["pictures left out"] or found["record packs left out"]:
            sys.exit("pages published since the plan show pictures or records it leaves out; fetch and plan again")
        return 0

    shown, lists = Shown(), {}
    files = 0
    for path in site_files(args.site):
        shown.text(plain(path.read_bytes()))
        files += 1
    if not files or not shown.records:
        sys.exit(f"{args.site} holds no site files, or none that names a record; run fetch first")
    print(json.dumps({"files": files, "pictures": len(shown.sorted()), "record_packs": len(shown.records)}), flush=True)
    if not args.records_in_keep:
        read = read or (lambda pack: rclone("cat", f"{args.remote}/{pack}"))
        with ThreadPoolExecutor(4) as pool:
            for found in pool.map(lambda item: record_keys(*item, read), shown.records.items()):
                shown.keys.extend(found)
    if args.checkout:
        done = subprocess.run(["git", "-C", str(args.checkout), "grep", "-hIoE", "[0-9a-f]{64}"], capture_output=True, check=False)
        if done.returncode not in (0, 1):  # 1: no match
            sys.exit(f"cannot search {args.checkout}: {done.stderr.decode().strip()}")
        shown.keys.extend(short(done.stdout.split()))
    lists["the site"] = shown.sorted()
    for site, base in outside_uses.SITES.items():
        try:
            lists[site] = np.sort(np.array(short(outside_uses.read_list(site, base).keys), np.uint64))
        except outside_uses.NoList as error:
            sys.exit(str(error))
    for path in args.keep:
        lists[path.name] = np.unique(np.array(short(read_lines(path)), np.uint64))
    hold = {path.name: set(read_lines(path)) for path in args.hold}
    drop = {pack for path in args.drop for pack in read_lines(path)}
    for pack in drop.union(*hold.values()):
        if not PACK.fullmatch(pack):
            sys.exit(f"not a pack: {pack}")
    sizes = json.loads((args.site / "packs.json").read_text())
    records = set(shown.records)
    plan(args.site / "v3/media", args.out, np.unique(np.concatenate(list(lists.values()))), sizes, records,
         set().union(*hold.values()), drop, share=args.share)
    checked = check(args.site / "v3/media", args.out, lists, {**hold, "packs with records": records})
    print(json.dumps({**report(args.out), "checked": checked}, indent=1))
    if any(found["left_out"] for found in checked.values()):
        sys.exit("the plan leaves out something a list names")
    return 0


if __name__ == "__main__":
    sys.exit(main())
