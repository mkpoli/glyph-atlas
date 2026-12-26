from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_open_dataset as publisher


def test_publish_r2_guards_existing_version_and_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = {"script": "tangut", "version": "2026-12-03", "counts": {"crops": 1}, "books": [], "files": []}
    existing = {"schema_version": 1, "datasets": {"tangut": {"latest": "2026-12-03", "versions": ["2026-12-03"]}}}
    monkeypatch.setattr(publisher, "fetch_r2_index", lambda remote, bucket: existing)
    with pytest.raises(RuntimeError, match="already published"):
        publisher.publish_r2(tmp_path, manifest, dry_run=True)

    # Non-not-found rclone errors must abort instead of returning an empty index.
    monkeypatch.undo()

    class _FakeProc:
        returncode = 1
        stdout = ""
        stderr = "network timeout"

    monkeypatch.setattr(publisher.subprocess, "run", lambda *a, **kw: _FakeProc())
    with pytest.raises(RuntimeError, match="rclone lsjson"):
        publisher.fetch_r2_index("r2", "glyph-atlas")


def test_index_keeps_the_latest_release_and_tells_unchanged_content(tmp_path: Path) -> None:
    manifest = {
        "script": "tangut", "title": "Tangut", "version": "2026-12-10", "content_sha256": "abc123",
        "counts": {"crops": 2, "distinct_chars": 2, "books": 1}, "books": [], "files": [],
    }
    index = publisher.merge_index(publisher.merge_index(None, manifest), {**manifest, "version": "2026-12-03"})
    assert index["datasets"]["tangut"]["latest"] == "2026-12-10"
    assert publisher.is_unchanged(publisher.merge_index(None, manifest), manifest) is True
    assert publisher.is_unchanged(index, {**manifest, "content_sha256": "def456"}) is False

    (tmp_path / "README.md").write_text("---\nlicense: cc-by-sa-4.0\n---\n\n# Tangut\n", encoding="utf-8")
    meta = publisher.kaggle_metadata(tmp_path, manifest, "mkpoli/glyph-atlas-tangut")
    assert (meta["id"], meta["licenses"], meta["description"]) == ("mkpoli/glyph-atlas-tangut", [{"name": "CC-BY-SA-4.0"}], "# Tangut\n")


def test_each_host_is_compared_and_published_on_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = {"script": "tangut", "version": "2026-12-27", "content_sha256": "new", "counts": {"crops": 1}, "books": [], "files": []}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    served = {"r2": "new", "huggingface": "old", "kaggle": "old"}
    published: list[str] = []

    def fake_manifest(url: str) -> dict[str, str]:
        return {"content_sha256": served["huggingface" if "huggingface.co" in url else "kaggle"]}

    def expired_token(*args, **kwargs) -> None:
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(publisher, "fetch_r2_index", lambda *a: {"datasets": {"tangut": {"content_sha256": served["r2"]}}})
    monkeypatch.setattr(publisher, "fetch_public_manifest", fake_manifest)
    monkeypatch.setattr(publisher, "publish_r2", lambda *a, **kw: published.append("r2"))
    monkeypatch.setattr(publisher, "publish_hf", expired_token)
    monkeypatch.setattr(publisher, "publish_kaggle", lambda *a, **kw: published.append("kaggle"))
    argv = [str(tmp_path), "--r2", "--hf", "--kaggle", "--skip-unchanged"]

    # R2 already holds the content, Hugging Face refuses it, and Kaggle still receives it.
    with pytest.raises(SystemExit, match="Hugging Face"):
        publisher.main(argv)
    assert published == ["kaggle"]

    # The next run leaves Kaggle alone and publishes to Hugging Face once it accepts the release.
    served["kaggle"] = "new"
    monkeypatch.setattr(publisher, "publish_hf", lambda *a, **kw: published.append("hf"))
    publisher.main(argv)
    assert published == ["kaggle", "hf"]
