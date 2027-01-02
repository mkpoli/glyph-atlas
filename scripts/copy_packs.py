"""Copy image packs from R2 to Backblaze B2 and compare the copies. Nothing is deleted.

    python3 scripts/copy_packs.py --gigabytes 10 [--plan plan.sqlite] [--read-back 30] [--dry-run]

Packs (`packs/<sha256>.bin`) are named by their content. Both stores list an MD5 for every pack. The job
takes the packs whose copy in B2 is missing or has another MD5 or size, in name order, up to the given
amount, and copies them from store to store (rclone, remotes `r2` and `b2`). It then lists both stores
again and compares every pack B2 holds, those of earlier runs included, and reads `--read-back` of the new
copies from B2 in full to compare their SHA-256 with their names. A pack that differs ends the job with an
error, and the next run copies it again.

With `--plan` (`scripts/atlas3/copy_plan.py`) the packs it leaves out stay behind. Once the whole packs are
there, those to be written anew are read one by one from R2, and the pictures still shown go into new packs of
B2. Beside them, `glyph-atlas/pack-moves/<sha256>-<digest>.jsonl.gz` says where each picture of a new pack came from and
where it lies now; the next run goes on from these lists. The image map still names the old packs in R2.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "atlas3"))
import reclaim_context_packs as reclaim

BUCKET = "glyph-atlas"
FOLDER = f"{BUCKET}/packs"
MOVES = f"{BUCKET}/pack-moves"


def rclone(*args: str) -> str:
    return subprocess.run(["rclone", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


def listing(remote: str) -> dict[str, tuple[int, str]]:
    """Each pack of a store with its size and MD5 ("" where the store lists none)."""
    listed = json.loads(rclone("lsjson", f"{remote}:{FOLDER}", "--files-only", "--no-modtime", "--no-mimetype",
                               "--fast-list", "--hash", "--hash-type", "md5"))
    return {f["Path"]: (f["Size"], f.get("Hashes", {}).get("md5", "")) for f in listed}


def same(name: str, source: dict, target: dict) -> bool:
    """Whether the target holds this pack with the size and the MD5 of the source."""
    return bool(source[name][1]) and target.get(name) == source[name]


def chosen(source: dict, target: dict, limit: int) -> list[str]:
    """The packs to copy now: those the target lacks or holds differently, in name order, within `limit` bytes."""
    taken, total = [], 0
    for name in sorted(n for n in source if not same(n, source, target)):
        if total + source[name][0] > limit:
            break
        taken.append(name)
        total += source[name][0]
    return taken


def differing(names: list[str], source: dict, target: dict) -> list[str]:
    """Of the packs just copied and those the target held before, the ones that are not the same as the source's."""
    return sorted(n for n in {*names, *(target.keys() & source.keys())} if not same(n, source, target))


def misnamed(hashes: dict[str, str]) -> list[str]:
    """The files whose content is not what their name says."""
    return [n for n, digest in hashes.items() if n.removesuffix(".bin") != digest]


def read_in_full(names: Path) -> dict[str, str]:
    """The SHA-256 of these packs, computed from what B2 sends."""
    out = rclone("hashsum", "sha256", f"b2:{FOLDER}", "--files-from-raw", str(names), "--no-traverse", "--download")
    return {name: digest for digest, name in (line.split("  ", 1) for line in out.splitlines() if "  " in line)}


class Plan:
    """What `copy_plan.py` decided. A pack it does not know came later and is copied whole."""

    def __init__(self, path: Path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.becomes = {pack.removeprefix("packs/"): becomes for pack, becomes in self.db.execute("SELECT pack, becomes FROM packs")}

    def whole(self, source: dict) -> dict:
        return {name: held for name, held in source.items() if self.becomes.get(name, "whole") == "whole"}

    def entries(self, name: str, moved: set[tuple[str, str]]) -> list[reclaim.LiveEntry]:
        """The pictures of this pack that are still to be carried over, as they lie in it."""
        rows = self.db.execute("SELECT key, pack, offset, size, type FROM entries WHERE pack = ? ORDER BY offset, key", (f"packs/{name}",))
        return [reclaim.LiveEntry(*row) for row in rows if row[:2] not in moved]

    def waiting(self, source: dict, moved: set[tuple[str, str]]) -> dict[str, list[reclaim.LiveEntry]]:
        anew = (name for name in sorted(source) if self.becomes.get(name) == "anew")
        return {name: entries for name in anew if (entries := self.entries(name, moved))}


def within(waiting: dict[str, list[reclaim.LiveEntry]], limit: int) -> dict[str, list[reclaim.LiveEntry]]:
    """The packs to write anew now, in name order, until their pictures make up `limit` bytes; one at least."""
    taken, total = {}, 0
    for name, entries in waiting.items():
        total += sum(entry.size for entry in entries)
        if total > limit and (taken or limit <= 0):
            break
        taken[name] = entries
    return taken


def held_moves(folder: Path, target: dict) -> set[tuple[str, str]]:
    """Each picture already carried over into a pack B2 holds whole, with the pack it came from."""
    rclone("copy", f"b2:{MOVES}", str(folder), "--size-only", "--transfers", "16")
    moves = (json.loads(line) for path in sorted(folder.glob("*.jsonl.gz")) for line in gzip.decompress(path.read_bytes()).splitlines())
    return {(move["key"], move["old"]) for move in moves if target.get(move["new"].removeprefix("packs/")) == (move["pack_size"], move["pack_md5"])}


def whole_pack(name: str) -> bytes:
    """A pack of R2, read in one request and compared with its name where that is its checksum."""
    raw = subprocess.run(["rclone", "cat", f"r2:{FOLDER}/{name}"], check=True, stdout=subprocess.PIPE).stdout
    stem = name.removesuffix(".bin")
    if len(stem) == 64 and hashlib.sha256(raw).hexdigest() != stem:
        raise RuntimeError(f"{name} holds something else than its name says")
    return raw


def write_anew(packs: dict[str, list[reclaim.LiveEntry]], folder: Path, read=whole_pack) -> dict[str, tuple[int, str]]:
    """Carry the pictures of these packs over into new ones, and give the new packs' sizes and MD5. The list of moves
    goes up after its pack, so a list never names a pack that is not there."""
    at: list = [None, b""]
    sent: dict[str, tuple[int, str]] = {}

    def part(obj: str, offset: int, size: int) -> bytes:
        if at[0] != obj:
            at[:] = [obj, read(obj.removeprefix("packs/"))]
        return at[1][offset:offset + size]

    def send(obj: str, path: Path, moves: list[dict]) -> None:
        rclone("copyto", str(path), f"b2:{BUCKET}/{obj}", "--ignore-times", "--s3-upload-cutoff", "200M")
        raw = path.read_bytes()
        sent[obj.removeprefix("packs/")] = held = len(raw), hashlib.md5(raw).hexdigest()
        lines = "".join(json.dumps({**move, "pack_size": held[0], "pack_md5": held[1]}) + "\n" for move in moves).encode()
        # Two packs of the same bytes can hold pictures of different names, so the list has a digest of its own.
        listed = path.with_name(f"{path.stem}-{hashlib.sha256(lines).hexdigest()[:12]}.jsonl.gz")
        listed.write_bytes(gzip.compress(lines, mtime=0))
        rclone("copyto", str(listed), f"b2:{MOVES}/{listed.name}", "--ignore-times")
        path.unlink()
        listed.unlink()

    by_pack = {f"packs/{name}": entries for name, entries in packs.items()}
    for _ in reclaim.compact_packs(list(by_pack), by_pack, part, folder, sink=send):
        pass
    return sent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gigabytes", type=float, required=True, help="copy at most this much (10^9 bytes)")
    parser.add_argument("--plan", type=Path, help="what becomes of each pack, from copy_plan.py")
    parser.add_argument("--read-back", type=int, default=30, help="files read from B2 in full")
    parser.add_argument("--transfers", type=int, default=16)
    parser.add_argument("--dry-run", action="store_true", help="only say what would be copied")
    args = parser.parse_args()
    limit = int(args.gigabytes * 1e9)
    everything, target = listing("r2"), listing("b2")
    plan = Plan(args.plan) if args.plan else None
    source = plan.whole(everything) if plan else everything
    names = chosen(source, target, limit)
    left = [n for n in source if not same(n, source, target)]
    figures = {"packs": len(source), "bytes": sum(size for size, _ in source.values()),
               "to_copy_bytes": sum(source[n][0] for n in left),
               "files": len(names), "copied_bytes": sum(source[n][0] for n in names)}
    with tempfile.TemporaryDirectory() as folder:
        anew: dict[str, list[reclaim.LiveEntry]] = {}
        if plan:
            waiting = plan.waiting(everything, held_moves(Path(folder) / "moves", target))
            # The whole packs go first, so a stopped copy still has every pack that needs no change.
            anew = within(waiting, limit - figures["copied_bytes"]) if len(names) == len(left) else {}
            figures |= {"left_out_packs": sum(plan.becomes.get(n) == "left" for n in everything),
                        "left_out_bytes": sum(size for n, (size, _) in everything.items() if plan.becomes.get(n) == "left"),
                        "to_write_anew": len(waiting), "to_write_anew_bytes": sum(e.size for entries in waiting.values() for e in entries),
                        "written_anew": len(anew), "written_anew_bytes": sum(e.size for entries in anew.values() for e in entries)}
        if args.dry_run or not (names or anew):
            print(json.dumps(figures))
            return
        listed = Path(folder) / "names.txt"
        listed.write_text("".join(f"{n}\n" for n in names))
        started = time.monotonic()
        if names:
            rclone("copy", f"r2:{FOLDER}", f"b2:{FOLDER}", "--files-from-raw", str(listed), "--no-traverse",
                   "--ignore-times", "--transfers", str(args.transfers), "--checkers", str(args.transfers), "--s3-upload-cutoff", "200M",
                   "--retries", "3", "--stats", "60s", "--stats-one-line", "-v")
        written = write_anew(anew, Path(folder) / "anew") if anew else {}
        figures["new_packs"] = len(written)
        figures["seconds"] = round(time.monotonic() - started)
        figures["differing"] = differing([*names, *written], source | written, listing("b2"))
        names = names + sorted(written)
        step = max(1, len(names) // max(1, args.read_back))
        sample = names[::step][:args.read_back]
        listed.write_text("".join(f"{n}\n" for n in sample))
        read = read_in_full(listed) if sample else {}
        figures["read_back"] = len(read)
        figures["misnamed"] = misnamed(read) + [n for n in sample if n not in read]
    print(json.dumps(figures))
    if figures["differing"] or figures["misnamed"]:
        sys.exit("some copies are not the same as their originals")


if __name__ == "__main__":
    main()
