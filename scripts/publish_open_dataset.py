"""Publish a built open-data release to Cloudflare R2 and/or Hugging Face Datasets.

    python3 scripts/publish_open_dataset.py out/datasets/tangut/2026-12-03 --r2 --hf --dry-run
    python3 scripts/publish_open_dataset.py out/datasets/tangut/2026-12-03 --r2
    python3 scripts/publish_open_dataset.py out/datasets/tangut/2026-12-03 --hf

R2 layout (under bucket `glyph-atlas`, served at `/atlas/datasets/`):
  - `datasets/index.json` (summary of every published script and its versions)
  - `datasets/<script>/<version>/manifest.json`
  - `datasets/<script>/<version>/<script>-<version>.tar.gz`
  - `datasets/<script>/<version>/data/train-00000-of-0000N.parquet`
  - `datasets/<script>/<version>/README.md`, `ATTRIBUTION.md`, `LICENSE-DATA`
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
R2_BUCKET = os.environ.get("GLYPH_ATLAS_R2_BUCKET", "glyph-atlas")
R2_PREFIX = "datasets"


def merge_index(existing: dict[str, Any] | None, manifest: dict[str, Any]) -> dict[str, Any]:
    """Insert or update a release entry in `datasets/index.json`."""
    index: dict[str, Any] = {
        "schema_version": 1,
        "updated_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datasets": {},
    }
    if existing and isinstance(existing.get("datasets"), dict):
        index["datasets"] = dict(existing["datasets"])

    script = str(manifest["script"])
    version = str(manifest["version"])
    prev = index["datasets"].get(script) or {}
    versions = sorted({*(prev.get("versions") or []), version}, reverse=True)
    latest = versions[0]

    entry: dict[str, Any] = {
        "script": script,
        "title": manifest.get("title", script.capitalize()),
        "latest": latest,
        "versions": versions,
        "huggingface_repo": manifest.get("huggingface_repo"),
        "counts": manifest["counts"],
        "books": [
            {
                "id": b["id"],
                "title": b["title"],
                "crops": b["crops"],
                "distinct_chars": b["distinct_chars"],
                "licence": b["licence"],
            }
            for b in manifest.get("books", [])
        ],
        "files": manifest.get("files", []),
        "content_sha256": manifest.get("content_sha256"),
        "generated_at": manifest.get("generated_at"),
    }
    # Preserve the latest version's metadata if publishing an older backfilled version.
    if latest != version and prev:
        entry = {**prev, "versions": versions}

    index["datasets"][script] = entry
    return index


def fetch_r2_index(remote: str, bucket: str) -> dict[str, Any] | None:
    """Read datasets/index.json from R2, returning None only when the object is confirmed absent."""
    target = f"{remote}:{bucket}/{R2_PREFIX}/index.json"
    probe = subprocess.run(["rclone", "lsjson", target], capture_output=True, text=True, check=False)
    if probe.returncode != 0:
        err = (probe.stderr or "").lower()
        if probe.returncode == 3 or "not found" in err or "doesn't exist" in err:
            return None
        raise RuntimeError(f"rclone lsjson {target} failed ({probe.returncode}): {probe.stderr.strip()}")
    entries = json.loads(probe.stdout or "[]")
    if not entries:
        return None
    proc = subprocess.run(["rclone", "cat", target], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"rclone cat {target} failed ({probe.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def is_unchanged(existing: dict[str, Any] | None, manifest: dict[str, Any]) -> bool:
    """True when `manifest` has the same deterministic content hash as the latest published release."""
    if not existing:
        return False
    prev = (existing.get("datasets") or {}).get(str(manifest["script"]))
    if not isinstance(prev, dict):
        return False
    new_hash = manifest.get("content_sha256")
    return bool(new_hash) and prev.get("content_sha256") == new_hash


def publish_r2(
    release_dir: Path,
    manifest: dict[str, Any],
    *,
    remote: str = R2_REMOTE,
    bucket: str = R2_BUCKET,
    dry_run: bool = False,
    force: bool = False,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    script = str(manifest["script"])
    version = str(manifest["version"])
    dest = f"{remote}:{bucket}/{R2_PREFIX}/{script}/{version}"
    if existing is None:
        existing = fetch_r2_index(remote, bucket)
    existing_versions = (existing or {}).get("datasets", {}).get(script, {}).get("versions") or []
    if version in existing_versions and not force:
        raise RuntimeError(
            f"{script}/{version} is already published in {R2_PREFIX}/index.json (served immutable); "
            "use a new version tag (e.g. YYYY-MM-DD-r2) or pass --force"
        )
    merged = merge_index(existing, manifest)

    if dry_run:
        print(f"[dry-run] rclone copy {release_dir} -> {dest}")
        print(f"[dry-run] upload {remote}:{bucket}/{R2_PREFIX}/index.json:")
        print(json.dumps(merged, ensure_ascii=False, indent=2))
        return merged

    subprocess.run(["rclone", "copy", str(release_dir), dest], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        idx_path = Path(tmp) / "index.json"
        idx_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        subprocess.run(
            ["rclone", "copyto", str(idx_path), f"{remote}:{bucket}/{R2_PREFIX}/index.json"],
            check=True,
        )
    print(f"Published R2 release -> {dest} and updated {R2_PREFIX}/index.json", flush=True)
    return merged


def publish_hf(
    release_dir: Path,
    manifest: dict[str, Any],
    *,
    repo_id: str | None = None,
    private: bool = False,
    dry_run: bool = False,
) -> str:
    target_repo = repo_id or str(manifest.get("huggingface_repo") or f"mkpoli/glyph-atlas-{manifest['script']}")
    allow_patterns = ["README.md", "ATTRIBUTION.md", "LICENSE-DATA", "manifest.json", "data/*.parquet"]
    if dry_run:
        print(f"[dry-run] huggingface upload_folder {release_dir} -> {target_repo} (patterns={allow_patterns}, private={private})")
        return target_repo

    from huggingface_hub import HfApi

    api = HfApi()
    api.create_repo(repo_id=target_repo, repo_type="dataset", private=private, exist_ok=True)
    api.upload_folder(
        folder_path=str(release_dir),
        repo_id=target_repo,
        repo_type="dataset",
        allow_patterns=allow_patterns,
        delete_patterns=["data/*.parquet"],
        commit_message=f"Publish {manifest['script']} {manifest['version']} ({manifest['counts']['crops']:,} crops)",
    )
    print(f"Published Hugging Face dataset -> https://huggingface.co/datasets/{target_repo}", flush=True)
    return target_repo


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("release_dir", type=Path, help="Built release directory containing manifest.json")
    parser.add_argument("--r2", action="store_true", help="Upload release and update index.json on R2")
    parser.add_argument("--hf", action="store_true", help="Upload Parquet and dataset card to Hugging Face Datasets")
    parser.add_argument("--hf-repo", default=None, help="Override Hugging Face dataset repo ID")
    parser.add_argument("--hf-private", action="store_true", help="Create Hugging Face dataset as private")
    parser.add_argument("--r2-remote", default=R2_REMOTE, help="rclone remote name for R2")
    parser.add_argument("--r2-bucket", default=R2_BUCKET, help="R2 bucket name")
    parser.add_argument("--write-index", type=Path, default=None, help="Write merged index.json to a local path")
    parser.add_argument("--skip-unchanged", action="store_true", help="Exit 0 without publishing when content_sha256 matches latest R2 release")
    parser.add_argument("--force", action="store_true", help="Allow overwriting an already-published immutable R2 version")
    parser.add_argument("--dry-run", action="store_true", help="Print planned uploads without writing remotely")
    args = parser.parse_args(argv)

    manifest_path = args.release_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"manifest.json not found in {args.release_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if args.write_index is not None:
        existing_local = json.loads(args.write_index.read_text(encoding="utf-8")) if args.write_index.exists() else None
        merged = merge_index(existing_local, manifest)
        args.write_index.parent.mkdir(parents=True, exist_ok=True)
        args.write_index.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote local index -> {args.write_index}")

    if not args.r2 and not args.hf and args.write_index is None:
        raise SystemExit("Pass at least one of --r2, --hf, or --write-index")

    existing_r2 = fetch_r2_index(args.r2_remote, args.r2_bucket) if (args.r2 or args.skip_unchanged) else None
    if args.skip_unchanged and is_unchanged(existing_r2, manifest):
        print(f"Skipping {manifest['script']} {manifest['version']}: content_sha256 unchanged from latest published release", flush=True)
        return

    if args.r2:
        publish_r2(
            args.release_dir,
            manifest,
            remote=args.r2_remote,
            bucket=args.r2_bucket,
            dry_run=args.dry_run,
            force=args.force,
            existing=existing_r2,
        )
    if args.hf:
        publish_hf(args.release_dir, manifest, repo_id=args.hf_repo, private=args.hf_private, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
