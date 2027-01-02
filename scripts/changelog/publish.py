#!/usr/bin/env python3
"""Upload built changelog shards to the glyph-atlas R2 bucket under changelog/.

Dry-run by default; pass --upload to write objects to R2 via wrangler. The manifest goes last and
carries a digest of the shards: its ETag is the version `/api/changelog` keeps its answers under.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def iter_shards(data_dir: Path) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for proj_dir in sorted(p for p in data_dir.iterdir() if p.is_dir()):
        for shard in sorted(proj_dir.glob("*.json")):
            files.append((shard, f"changelog/{proj_dir.name}/{shard.name}"))
    manifest = data_dir / "manifest.json"
    if manifest.exists():
        files.append((manifest, "changelog/manifest.json"))
    return files


def with_digest(manifest: Path, shards: list[tuple[Path, str]]) -> bytes:
    """The manifest with the digest of every shard it stands for."""
    digest = hashlib.sha256()
    for local_path, r2_key in shards:
        if local_path != manifest:
            digest.update(r2_key.encode() + b"\0" + local_path.read_bytes() + b"\0")
    return json.dumps({**json.loads(manifest.read_bytes()), "digest": digest.hexdigest()}, ensure_ascii=False).encode()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload changelog JSON shards to R2.")
    parser.add_argument("--data-dir", type=Path, default=Path("data/changelog"))
    parser.add_argument("--bucket", default="glyph-atlas")
    parser.add_argument("--upload", action="store_true", help="Actually upload to remote R2")
    args = parser.parse_args(argv)

    shards = iter_shards(args.data_dir)
    if not shards:
        print(f"No shards found under {args.data_dir}", file=sys.stderr)
        return 1

    for local_path, r2_key in shards:
        size_kb = local_path.stat().st_size / 1024
        cmd = [
            "bunx", "wrangler", "r2", "object", "put",
            f"{args.bucket}/{r2_key}",
            "--file", str(local_path),
            "--content-type", "application/json; charset=utf-8",
            "--remote",
        ]
        if not args.upload:
            print(f"[dry-run] {r2_key} ({size_kb:.1f} KB) <- {local_path}")
        else:
            print(f"Uploading {r2_key} ({size_kb:.1f} KB)...", file=sys.stderr)
            with tempfile.NamedTemporaryFile(suffix=".json") as stamped:
                if r2_key == "changelog/manifest.json":
                    stamped.write(with_digest(local_path, shards))
                    stamped.flush()
                    cmd[cmd.index("--file") + 1] = stamped.name
                subprocess.run(cmd, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
