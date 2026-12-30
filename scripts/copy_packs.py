"""Copy image packs from R2 to Backblaze B2 and compare the copies. Nothing is deleted.

    python3 scripts/copy_packs.py --gigabytes 10 [--read-back 30] [--dry-run]

Packs (`packs/<sha256>.bin`) are named by their content. Both stores list an MD5 for every pack. The job
takes the packs whose copy in B2 is missing or has another MD5 or size, in name order, up to the given
amount, and copies them from store to store (rclone, remotes `r2` and `b2`). It then lists both stores
again and compares every pack B2 holds, those of earlier runs included, and reads `--read-back` of the new
copies from B2 in full to compare their SHA-256 with their names. A pack that differs ends the job with an
error, and the next run copies it again.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FOLDER = "glyph-atlas/packs"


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gigabytes", type=float, required=True, help="copy at most this much (10^9 bytes)")
    parser.add_argument("--read-back", type=int, default=30, help="files read from B2 in full")
    parser.add_argument("--transfers", type=int, default=16)
    parser.add_argument("--dry-run", action="store_true", help="only say what would be copied")
    args = parser.parse_args()
    source, target = listing("r2"), listing("b2")
    names = chosen(source, target, int(args.gigabytes * 1e9))
    figures = {"packs": len(source), "bytes": sum(size for size, _ in source.values()),
               "to_copy_bytes": sum(source[n][0] for n in source if not same(n, source, target)),
               "files": len(names), "copied_bytes": sum(source[n][0] for n in names)}
    if args.dry_run or not names:
        print(json.dumps(figures))
        return
    with tempfile.TemporaryDirectory() as folder:
        listed = Path(folder) / "names.txt"
        listed.write_text("".join(f"{n}\n" for n in names))
        started = time.monotonic()
        rclone("copy", f"r2:{FOLDER}", f"b2:{FOLDER}", "--files-from-raw", str(listed), "--no-traverse",
               "--ignore-times", "--transfers", str(args.transfers), "--checkers", str(args.transfers), "--s3-upload-cutoff", "200M",
               "--retries", "3", "--stats", "60s", "--stats-one-line", "-v")
        figures["seconds"] = round(time.monotonic() - started)
        figures["differing"] = differing(names, source, listing("b2"))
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
