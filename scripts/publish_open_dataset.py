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
import shutil
import subprocess
import tempfile
import traceback
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
# Releases go to the store of new files; the index, replaced under its name, stays in R2 (docs/file-storage.md).
NEW_REMOTE = os.environ.get("ATLAS_NEW_REMOTE", "b2")
R2_BUCKET = os.environ.get("GLYPH_ATLAS_R2_BUCKET", "glyph-atlas")
R2_PREFIX = "datasets"
HF_MANIFEST_URL = "https://huggingface.co/datasets/{repo}/resolve/main/manifest.json"
KAGGLE_MANIFEST_URL = "https://www.kaggle.com/api/v1/datasets/download/{repo}/manifest.json"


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
        "schema_version": manifest.get("schema_version", 1),
        "latest": latest,
        "versions": versions,
        "huggingface_repo": manifest.get("huggingface_repo"),
        "kaggle_dataset": manifest.get("kaggle_dataset"),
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


def release_stores(remote: str, bucket: str, script: str, version: str) -> list[str]:
    """The remotes a release is sent to: the store of new files, and `remote` as well when it holds files of
    this version, since the site reads those first."""
    probe = subprocess.run(["rclone", "lsf", f"{remote}:{bucket}/{R2_PREFIX}/{script}/{version}/"], capture_output=True, text=True, check=False)
    if probe.returncode not in (0, 3):
        raise RuntimeError(f"rclone lsf of {script}/{version} failed ({probe.returncode}): {probe.stderr.strip()}")
    return list(dict.fromkeys([NEW_REMOTE, remote] if probe.returncode == 0 and probe.stdout.strip() else [NEW_REMOTE]))


def fetch_public_manifest(url: str) -> dict[str, Any] | None:
    """Read the manifest a host serves, or None when it serves none (both hosts refuse unknown and private datasets)."""
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403, 404):
            return None
        raise


def same_content(published: dict[str, Any] | None, manifest: dict[str, Any]) -> bool:
    """True when `published` carries the same deterministic content hash as `manifest`."""
    new_hash = manifest.get("content_sha256")
    return bool(new_hash) and isinstance(published, dict) and published.get("content_sha256") == new_hash


def is_unchanged(existing: dict[str, Any] | None, manifest: dict[str, Any]) -> bool:
    """True when the R2 index lists the content of `manifest` as the script's latest release."""
    return same_content(((existing or {}).get("datasets") or {}).get(str(manifest["script"])), manifest)


def hf_repo_id(manifest: dict[str, Any], repo_id: str | None = None) -> str:
    return repo_id or str(manifest.get("huggingface_repo") or f"mkpoli/glyph-atlas-{manifest['script']}")


def kaggle_dataset_id(manifest: dict[str, Any], dataset_id: str | None = None) -> str:
    return dataset_id or str(manifest.get("kaggle_dataset") or f"mkpoli/glyph-atlas-{manifest['script']}")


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
    dest = f"{NEW_REMOTE}:{bucket}/{R2_PREFIX}/{script}/{version}"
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

    for store in release_stores(remote, bucket, script, version):
        subprocess.run(["rclone", "copy", str(release_dir), f"{store}:{bucket}/{R2_PREFIX}/{script}/{version}"], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        idx_path = Path(tmp) / "index.json"
        idx_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        subprocess.run(
            ["rclone", "copyto", str(idx_path), f"{remote}:{bucket}/{R2_PREFIX}/index.json"],
            check=True,
        )
    print(f"Published release -> {dest} and updated {R2_PREFIX}/index.json", flush=True)
    return merged


def publish_hf(
    release_dir: Path,
    manifest: dict[str, Any],
    *,
    repo_id: str | None = None,
    private: bool = False,
    dry_run: bool = False,
) -> str:
    target_repo = hf_repo_id(manifest, repo_id)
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


def _strip_frontmatter(markdown: str) -> str:
    if markdown.startswith("---\n"):
        end = markdown.find("\n---\n", 4)
        if end != -1:
            return markdown[end + 5 :].lstrip()
    return markdown


def kaggle_metadata(release_dir: Path, manifest: dict[str, Any], dataset_id: str) -> dict[str, Any]:
    """Build Kaggle `dataset-metadata.json` for a Glyph Atlas open-data release."""
    title_part = str(manifest.get("title") or manifest["script"].capitalize())
    title = f"Glyph Atlas — {title_part}"
    counts = manifest["counts"]
    subtitle = (
        f"{counts['crops']:,} historical {title_part} character crops "
        f"({counts['distinct_chars']:,} distinct chars, {counts['books']:,} books)"
    )[:80]
    readme_path = release_dir / "README.md"
    description = _strip_frontmatter(readme_path.read_text(encoding="utf-8")) if readme_path.exists() else subtitle
    return {
        "title": title,
        "id": dataset_id,
        "licenses": [{"name": "CC-BY-SA-4.0"}],
        "subtitle": subtitle,
        "description": description,
        "keywords": ["ocr", "historical-documents", "computer-vision", "glyph-atlas", str(manifest["script"])],
    }


def _link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def publish_kaggle(
    release_dir: Path,
    manifest: dict[str, Any],
    *,
    dataset_id: str | None = None,
    private: bool = False,
    dry_run: bool = False,
) -> str:
    target_id = kaggle_dataset_id(manifest, dataset_id)
    meta = kaggle_metadata(release_dir, manifest, target_id)
    if dry_run:
        print(f"[dry-run] kaggle publish {release_dir} -> {target_id} (private={private})")
        print(json.dumps({k: v for k, v in meta.items() if k != "description"}, ensure_ascii=False, indent=2))
        return target_id

    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()

    with tempfile.TemporaryDirectory(prefix="atlas-kaggle-") as tmp:
        stage = Path(tmp)
        (stage / "dataset-metadata.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        for name in ("ATTRIBUTION.md", "LICENSE-DATA", "manifest.json"):
            src = release_dir / name
            if src.exists():
                _link_or_copy(src, stage / name)
        archive_name = f"{manifest['script']}-{manifest['version']}.tar.gz"
        archive_src = release_dir / archive_name
        if archive_src.exists():
            _link_or_copy(archive_src, stage / archive_name)
        data_dir = release_dir / "data"
        if data_dir.exists():
            for pq_file in sorted(data_dir.glob("*.parquet")):
                _link_or_copy(pq_file, stage / pq_file.name)

        # Check whether the dataset already exists on Kaggle; create new or push a new version.
        owner, _, slug = target_id.partition("/")
        listed = api.dataset_list(user=owner, search=slug) if owner and slug else []
        exists = any(getattr(ds, "ref", None) == target_id for ds in (listed or []))

        if exists:
            notes = f"Publish {manifest['script']} {manifest['version']} ({manifest['counts']['crops']:,} crops)"
            api.dataset_create_version(
                str(stage),
                version_notes=notes,
                dir_mode="zip",
                delete_old_versions=False,
            )
        else:
            api.dataset_create_new(
                str(stage),
                public=not private,
                dir_mode="zip",
            )
    print(f"Published Kaggle dataset -> https://www.kaggle.com/datasets/{target_id}", flush=True)
    return target_id


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("release_dir", type=Path, help="Built release directory containing manifest.json")
    parser.add_argument("--r2", action="store_true", help="Upload release and update index.json on R2")
    parser.add_argument("--hf", action="store_true", help="Upload Parquet and dataset card to Hugging Face Datasets")
    parser.add_argument("--hf-repo", default=None, help="Override Hugging Face dataset repo ID")
    parser.add_argument("--hf-private", action="store_true", help="Create Hugging Face dataset as private")
    parser.add_argument("--kaggle", action="store_true", help="Upload release to Kaggle Datasets")
    parser.add_argument("--kaggle-dataset", default=None, help="Override Kaggle dataset slug (<owner>/<slug>)")
    parser.add_argument("--kaggle-private", action="store_true", help="Create Kaggle dataset as private")
    parser.add_argument("--r2-remote", default=R2_REMOTE, help="rclone remote name for R2")
    parser.add_argument("--r2-bucket", default=R2_BUCKET, help="R2 bucket name")
    parser.add_argument("--write-index", type=Path, default=None, help="Write merged index.json to a local path")
    parser.add_argument("--skip-unchanged", action="store_true", help="Skip each host whose published content_sha256 already matches")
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

    if not args.r2 and not args.hf and not args.kaggle and args.write_index is None:
        raise SystemExit("Pass at least one of --r2, --hf, --kaggle, or --write-index")

    def to_r2() -> None:
        existing = fetch_r2_index(args.r2_remote, args.r2_bucket)
        if args.skip_unchanged and is_unchanged(existing, manifest):
            return skipped("R2")
        publish_r2(
            args.release_dir,
            manifest,
            remote=args.r2_remote,
            bucket=args.r2_bucket,
            dry_run=args.dry_run,
            force=args.force,
            existing=existing,
        )

    def to_hf() -> None:
        url = HF_MANIFEST_URL.format(repo=hf_repo_id(manifest, args.hf_repo))
        if args.skip_unchanged and same_content(fetch_public_manifest(url), manifest):
            return skipped("Hugging Face")
        publish_hf(args.release_dir, manifest, repo_id=args.hf_repo, private=args.hf_private, dry_run=args.dry_run)

    def to_kaggle() -> None:
        url = KAGGLE_MANIFEST_URL.format(repo=kaggle_dataset_id(manifest, args.kaggle_dataset))
        if args.skip_unchanged and same_content(fetch_public_manifest(url), manifest):
            return skipped("Kaggle")
        publish_kaggle(
            args.release_dir,
            manifest,
            dataset_id=args.kaggle_dataset,
            private=args.kaggle_private,
            dry_run=args.dry_run,
        )

    def skipped(host: str) -> None:
        print(f"Skipping {host}: {manifest['script']} content_sha256 unchanged from its published release", flush=True)

    hosts: list[tuple[str, bool, Callable[[], None]]] = [
        ("R2", args.r2, to_r2),
        ("Hugging Face", args.hf, to_hf),
        ("Kaggle", args.kaggle, to_kaggle),
    ]
    failed: list[str] = []
    for host, wanted, publish in hosts:
        if not wanted:
            continue
        # A host that refuses the release must not keep it from the others. The Kaggle client exits on bad credentials.
        try:
            publish()
        except (Exception, SystemExit) as err:
            traceback.print_exc()
            failed.append(f"{host} ({type(err).__name__}: {err})")
    if failed:
        raise SystemExit(f"{manifest['script']} {manifest['version']} not published to: " + "; ".join(failed))


if __name__ == "__main__":
    main()
