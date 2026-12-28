"""Copy image packs from R2 to Backblaze B2 and compare the copies. Nothing is deleted.

    python3 scripts/copy_packs.py --gigabytes 10 [--read-back 30] [--dry-run]

Packs (`packs/<sha256>.bin`) are named by their content. The job takes the packs B2 lacks or holds at
another size, in name order, up to the given amount, and copies them from store to store (rclone, remotes
`r2` and `b2`). It then compares the MD5 both stores report for each file, and reads `--read-back` files
from B2 in full to compare their SHA-256 with their names. A file that differs, or that a store gives no
checksum for, ends the job with an error. A later run goes on where this one stopped.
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


def sizes(remote: str) -> dict[str, int]:
    """Each pack of a store with its size."""
    listed = json.loads(rclone("lsjson", f"{remote}:{FOLDER}", "--files-only", "--no-modtime", "--no-mimetype", "--fast-list"))
    return {f["Path"]: f["Size"] for f in listed}


def chosen(source: dict[str, int], target: dict[str, int], limit: int) -> list[str]:
    """The packs to copy now: those the target lacks or holds at another size, in name order, within `limit` bytes."""
    taken, total = [], 0
    for name in sorted(n for n, size in source.items() if target.get(n) != size):
        if total + source[name] > limit:
            break
        taken.append(name)
        total += source[name]
    return taken


def differing(names: list[str], source: dict[str, str], target: dict[str, str]) -> list[str]:
    """The names whose checksums differ or are missing in either store."""
    return [n for n in names if not source.get(n) or source.get(n) != target.get(n)]


def misnamed(hashes: dict[str, str]) -> list[str]:
    """The files whose content is not what their name says."""
    return [n for n, digest in hashes.items() if n.removesuffix(".bin") != digest]


def hashes(kind: str, remote: str, names: Path, *flags: str) -> dict[str, str]:
    out = rclone("hashsum", kind, f"{remote}:{FOLDER}", "--files-from-raw", str(names), "--no-traverse", *flags)
    return {name: digest for digest, name in (line.split("  ", 1) for line in out.splitlines() if "  " in line)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gigabytes", type=float, required=True, help="copy at most this much (10^9 bytes)")
    parser.add_argument("--read-back", type=int, default=30, help="files read from B2 in full")
    parser.add_argument("--transfers", type=int, default=16)
    parser.add_argument("--dry-run", action="store_true", help="only say what would be copied")
    args = parser.parse_args()
    source, target = sizes("r2"), sizes("b2")
    names = chosen(source, target, int(args.gigabytes * 1e9))
    left = sum(size for n, size in source.items() if target.get(n) != size)
    figures = {"packs": len(source), "bytes": sum(source.values()), "to_copy_bytes": left,
               "files": len(names), "copied_bytes": sum(source[n] for n in names)}
    if args.dry_run or not names:
        print(json.dumps(figures))
        return
    with tempfile.TemporaryDirectory() as folder:
        listed = Path(folder) / "names.txt"
        listed.write_text("".join(f"{n}\n" for n in names))
        started = time.monotonic()
        rclone("copy", f"r2:{FOLDER}", f"b2:{FOLDER}", "--files-from-raw", str(listed), "--no-traverse",
               "--transfers", str(args.transfers), "--checkers", str(args.transfers), "--s3-upload-cutoff", "200M",
               "--retries", "3", "--stats", "60s", "--stats-one-line", "-v")
        figures["seconds"] = round(time.monotonic() - started)
        figures["differing"] = differing(names, hashes("md5", "r2", listed), hashes("md5", "b2", listed))
        step = max(1, len(names) // max(1, args.read_back))
        sample = names[::step][:args.read_back]
        listed.write_text("".join(f"{n}\n" for n in sample))
        read = hashes("sha256", "b2", listed, "--download") if sample else {}
        figures["read_back"] = len(read)
        figures["misnamed"] = misnamed(read) + [n for n in sample if n not in read]
    print(json.dumps(figures))
    if figures["differing"] or figures["misnamed"]:
        sys.exit("some copies are not the same as their originals")


if __name__ == "__main__":
    main()
