from __future__ import annotations

import gzip
import io
import json
import sqlite3
import sys
import tarfile
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import export_open_dataset as exporter
import publish_open_dataset as publisher


def _make_webp_bytes(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buf, format="WEBP")
    return buf.getvalue()


def _build_fixture(tmp_path: Path) -> tuple[Path, Path]:
    atlas3_dir = tmp_path / "atlas-v3"
    out_dir = atlas3_dir / "out"
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True)

    work_dir = tmp_path / "work"
    packs_dir = work_dir / "sample-export" / "packs"
    packs_dir.mkdir(parents=True)

    img1 = _make_webp_bytes((20, 30, 40))
    img2 = _make_webp_bytes((80, 90, 100))
    img3 = _make_webp_bytes((140, 150, 160))
    pack_name = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.bin"
    pack_bytes = img1 + img2 + img3
    (packs_dir / pack_name).write_bytes(pack_bytes)

    off1, sz1 = 0, len(img1)
    off2, sz2 = sz1, len(img2)
    off3, sz3 = sz1 + sz2, len(img3)

    con = sqlite3.connect(out_dir / "atlas.sqlite")
    con.executescript(
        """
        CREATE TABLE codes(field TEXT NOT NULL, code INTEGER NOT NULL, key TEXT NOT NULL);
        CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, title TEXT);
        CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, book INTEGER NOT NULL, rev INTEGER NOT NULL);
        CREATE TABLE graphemes(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE);
        CREATE TABLE crops(
            id INTEGER PRIMARY KEY, kind INTEGER NOT NULL, book INTEGER NOT NULL,
            char INTEGER, production INTEGER, category INTEGER, state INTEGER NOT NULL,
            quiz INTEGER NOT NULL, year INTEGER, cut INTEGER NOT NULL DEFAULT 0,
            flags INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO codes VALUES
            ('category', 1, 'tangut'),
            ('state', 0, 'pending'),
            ('state', 1, 'checked'),
            ('state', 2, 'flagged'),
            ('production', 1, 'printed/woodblock');
        INSERT INTO books VALUES (10, 'ecang-heishuicheng:inv-207', '音同（甲種本）');
        INSERT INTO pages VALUES (5, 'ecang-heishuicheng:7:p001', 10, 2);
        INSERT INTO graphemes VALUES (1, '𗠜'), (2, '𘞆'), (3, '𗩞');
        """
    )
    page_base = 5 << 24
    # slot 0: pending labeled PD -> included
    # slot 1: pending labeled PD -> will be updated by overlay to checked + new char
    # slot 2: pending labeled PD -> will be flagged by overlay -> excluded
    # slot 3: unlabeled -> excluded
    # slot 4: withheld (quiz=0) -> excluded
    # slot 5: restricted licence -> excluded
    crops_rows = [
        (page_base + 0, 0, 10, 1, 1, 1, 0, 1, 1132, 0, 0),
        (page_base + 1, 0, 10, 2, 1, 1, 0, 1, 1132, 0, 0),
        (page_base + 2, 0, 10, 3, 1, 1, 0, 1, 1132, 0, 0),
        (page_base + 3, 0, 10, None, 1, 1, 0, 1, 1132, 0, 0),
        (page_base + 4, 0, 10, 1, 1, 1, 0, 0, 1132, 0, 0),
        (page_base + 5, 0, 10, 1, 1, 1, 0, 1, 1132, 0, 0),
    ]
    con.executemany("INSERT INTO crops VALUES (?,?,?,?,?,?,?,?,?,?,?)", crops_rows)
    con.commit()
    con.close()

    bundle = {
        "key": "ecang-heishuicheng:7:p001",
        "book": 10,
        "rev": 2,
        "page": {
            "id": "ecang-heishuicheng:7:p001",
            "document": "ecang-heishuicheng:inv-207",
            "title": "音同（甲種本）",
            "page_number": 1,
            "licence": "PD",
            "holder": "IOM RAS",
            "rights_url": "https://example.org/rights",
            "attribution": "Example Attribution",
        },
        "crops": [
            {
                "slot": 0,
                "id": "ecang-heishuicheng:inv-207:02A52",
                "box": {"x": 10, "y": 20, "w": 30, "h": 40},
                "image_size": [16, 16],
                "image_sha256": "sha0",
                "image_place": [f"packs/{pack_name}", off1, sz1],
                "licence": "PD",
            },
            {
                "slot": 1,
                "id": "ecang-heishuicheng:inv-207:02A53",
                "box": {"x": 50, "y": 20, "w": 30, "h": 40},
                "image_size": [16, 16],
                "image_sha256": "sha1",
                "image_place": [f"packs/{pack_name}", off2, sz2],
                "licence": "PD",
            },
            {
                "slot": 2,
                "id": "ecang-heishuicheng:inv-207:02A54",
                "box": {"x": 90, "y": 20, "w": 30, "h": 40},
                "image_size": [16, 16],
                "image_sha256": "sha2",
                "image_place": [f"packs/{pack_name}", off3, sz3],
                "licence": "PD",
            },
            {
                "slot": 3,
                "id": "ecang-heishuicheng:inv-207:02A55",
                "image_place": [f"packs/{pack_name}", off1, sz1],
                "licence": "PD",
            },
            {
                "slot": 4,
                "id": "ecang-heishuicheng:inv-207:02A56",
                "image_place": [f"packs/{pack_name}", off1, sz1],
                "licence": "PD",
            },
            {
                "slot": 5,
                "id": "ecang-heishuicheng:inv-207:02A57",
                "image_place": [f"packs/{pack_name}", off1, sz1],
                "licence": "restricted",
            },
        ],
    }
    (pages_dir / "5-2.json.gz").write_bytes(gzip.compress(json.dumps(bundle).encode("utf-8")))
    return atlas3_dir, work_dir


def test_export_open_dataset_filters_and_formats(tmp_path: Path) -> None:
    atlas3_dir, work_dir = _build_fixture(tmp_path)
    out_root = tmp_path / "out"
    page_base = 5 << 24
    overlay = {
        page_base + 1: {"id": page_base + 1, "char": "𗼃", "state": 1, "quiz": 1, "cut": 0},
        page_base + 2: {"id": page_base + 2, "char": "𗩞", "state": 2, "quiz": 1, "cut": 0},
    }

    release = exporter.export_dataset(
        "tangut",
        out_root,
        version="2026-12-03",
        atlas3_dir=atlas3_dir,
        work_dir=work_dir,
        offline=True,
        live_overlay=overlay,
    )

    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["script"] == "tangut"
    assert manifest["version"] == "2026-12-03"
    assert manifest["counts"]["crops"] == 2
    assert manifest["counts"]["checked"] == 1
    assert manifest["counts"]["pending"] == 1
    assert manifest["counts"]["distinct_chars"] == 2
    assert manifest["stats"]["skipped_unlabeled"] == 1
    assert manifest["stats"]["skipped_withheld"] == 1
    assert manifest["stats"]["skipped_flagged"] == 1
    assert manifest["stats"]["skipped_licence"] == 1

    pq_path = release / "data" / "train-00000-of-00001.parquet"
    table = pq.read_table(pq_path)
    assert table.num_rows == 2
    hf_meta = json.loads(table.schema.metadata[b"huggingface"].decode("utf-8"))
    assert hf_meta["info"]["features"]["image"]["_type"] == "Image"

    rows = table.to_pylist()
    assert [r["char"] for r in rows] == ["𗠜", "𗼃"]
    assert [r["state"] for r in rows] == ["pending", "checked"]
    for row in rows:
        im = Image.open(io.BytesIO(row["image"]["bytes"]))
        assert im.size == (16, 16)

    tar_path = release / "tangut-2026-12-03.tar.gz"
    with tarfile.open(tar_path, "r:gz") as tar:
        names = set(tar.getnames())
        assert "metadata.jsonl" in names
        assert "metadata.tsv" in names
        assert "README.md" in names
        assert "ATTRIBUTION.md" in names
        image_members = [n for n in names if n.startswith("images/") and n.endswith(".webp")]
        assert len(image_members) == 2

    # Index merging preserves versions and keeps latest metadata.
    idx1 = publisher.merge_index(None, manifest)
    assert idx1["datasets"]["tangut"]["latest"] == "2026-12-03"
    older = {**manifest, "version": "2026-11-01", "counts": {**manifest["counts"], "crops": 1}}
    idx2 = publisher.merge_index(idx1, older)
    assert idx2["datasets"]["tangut"]["latest"] == "2026-12-03"
    assert idx2["datasets"]["tangut"]["versions"] == ["2026-12-03", "2026-11-01"]
    assert idx2["datasets"]["tangut"]["counts"]["crops"] == 2


def test_export_rejects_traversal_and_invalid_version(tmp_path: Path) -> None:
    atlas3_dir, work_dir = _build_fixture(tmp_path)
    with pytest.raises(ValueError, match="invalid version"):
        exporter.export_dataset("tangut", tmp_path / "out", version="../../escape", atlas3_dir=atlas3_dir, work_dir=work_dir, offline=True)
    with pytest.raises(ValueError, match="invalid script"):
        exporter.export_dataset("../tangut", tmp_path / "out", version="2026-12-03", atlas3_dir=atlas3_dir, work_dir=work_dir, offline=True)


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


def test_skip_unchanged_and_cloud_mirror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = {
        "script": "tangut",
        "version": "2026-12-10",
        "content_sha256": "abc123",
        "counts": {"crops": 2},
        "books": [],
        "files": [],
    }
    existing = publisher.merge_index(None, {**manifest, "version": "2026-12-03"})
    assert publisher.is_unchanged(existing, manifest) is True
    assert publisher.is_unchanged(existing, {**manifest, "content_sha256": "def456"}) is False

    # Exercise fetch_cloud_mirror with mocked D1 API + R2 rclone fetch.
    page_base = 7 << 24
    pack_name = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.bin"
    img = _make_webp_bytes((10, 20, 30))

    def fake_query(sql: str, params=None, **kwargs):
        if "FROM codes" in sql:
            return [{"field": "category", "code": 1, "key": "tangut"}, {"field": "state", "code": 0, "key": "pending"}]
        if "FROM crops" in sql:
            return [
                {
                    "id": page_base + 0, "kind": 0, "book": 10, "char": 1, "char_text": "𗠜",
                    "production": None, "category": 1, "state": 0, "quiz": 1, "year": 1132, "cut": 0, "flags": 0,
                }
            ]
        if "FROM books" in sql:
            return [{"id": 10, "key": "ecang-heishuicheng:inv-207", "title": "音同（甲種本）"}]
        if "FROM pages" in sql:
            return [{"id": 7, "key": "ecang-heishuicheng:7:p001", "book": 10, "rev": 1}]
        return []

    def fake_fetch(remote: str, bucket: str, prefix: str, rel_files: list[str], dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        if prefix == "v3/pages":
            bundle = {
                "key": "ecang-heishuicheng:7:p001", "book": 10, "rev": 1,
                "page": {"licence": "PD", "holder": "IOM RAS", "page_number": 1},
                "crops": [{"slot": 0, "id": "u0", "licence": "PD", "image_place": [f"packs/{pack_name}", 0, len(img)]}],
            }
            (dest / "7-1.json.gz").write_bytes(gzip.compress(json.dumps(bundle).encode("utf-8")))
        elif prefix == "packs":
            (dest / pack_name).write_bytes(img)

    monkeypatch.setattr(exporter, "query_d1_api", fake_query)
    monkeypatch.setattr(exporter, "rclone_fetch_files", fake_fetch)
    atlas3_dir, work_dir = exporter.fetch_cloud_mirror(
        "tangut", tmp_path / "staging", account_id="acct", api_token="tok"
    )
    release = exporter.export_dataset(
        "tangut", tmp_path / "out", version="2026-12-03",
        atlas3_dir=atlas3_dir, work_dir=work_dir, offline=True, live_overlay={},
        r2_pack_source=("r2", "glyph-atlas"), pack_batch_size=1,
    )
    out_manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    assert out_manifest["counts"]["crops"] == 1
    assert out_manifest["content_sha256"]
    assert out_manifest["kaggle_dataset"] == "mkpoli/glyph-atlas-tangut"

    meta = publisher.kaggle_metadata(release, out_manifest, "mkpoli/glyph-atlas-tangut")
    assert meta["id"] == "mkpoli/glyph-atlas-tangut"
    assert meta["licenses"] == [{"name": "CC-BY-SA-4.0"}]
    assert not meta["description"].startswith("---")
    assert publisher.publish_kaggle(release, out_manifest, dry_run=True) == "mkpoli/glyph-atlas-tangut"


def test_d1_query_is_asked_again_after_a_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []
    monkeypatch.setattr(exporter.time, "sleep", pauses.append)
    answers = [httpx.Response(500), httpx.Response(200, json={"success": True, "result": [{"results": [{"n": 1}]}]})]
    with httpx.Client(transport=httpx.MockTransport(lambda request: answers.pop(0))) as client:
        assert exporter.query_d1_api("SELECT 1", account_id="a", api_token="t", client=client) == [{"n": 1}]
    assert len(pauses) == 1

    refused = [httpx.Response(400), httpx.Response(200)]
    with httpx.Client(transport=httpx.MockTransport(lambda request: refused.pop(0))) as client:
        with pytest.raises(httpx.HTTPStatusError):
            exporter.query_d1_api("SELECT", account_id="a", api_token="t", client=client)
    assert len(refused) == 1


def test_images_outside_the_packs_are_located_once_and_kept_in_order(tmp_path: Path) -> None:
    keys = [prefix + digit * 61 for digit in "abc" for prefix in ("5b3", "5b4")]
    objects = {"packs/new.bin": b"".join(b"IMG%d" % i for i in range(len(keys)))}
    for prefix in ("5b3", "5b4"):
        held = {key[3:]: [0, 4 * i, 4] for i, key in enumerate(keys) if key.startswith(prefix)}
        objects[f"v3/media/{prefix}.json.gz"] = gzip.compress(json.dumps({"objects": ["packs/new.bin"], "keys": held}).encode())
    asked: list[str] = []

    class Bucket:
        def get_bytes(self, name: str, *, start: int | None = None, end: int | None = None) -> bytes | None:
            asked.append(name)
            return objects[name] if start is None or end is None else objects[name][start : end + 1]

        def close(self) -> None:
            pass

    pack = tmp_path / "old.bin"
    pack.write_bytes(b"PACK")
    records = [
        {"_recut": True, "_entry": {"id": key, "image": f"/atlas/media/{key}.webp", "image_place": ["packs/old.bin", 0, 4]}}
        for key in keys
    ]
    records.insert(3, {"_recut": False, "_entry": {**records[0]["_entry"]}})
    loader = exporter.ImageLoader({"packs/old.bin": pack}, allow_http=False, media=exporter.MediaStore(Bucket()))
    loader.media.locate(rec["_entry"]["image"] for rec in records if exporter.outside_packs(rec))
    read = list(exporter.with_images(loader, records, window=2))
    loader.close()

    assert [rec for rec, _ in read] == records
    assert [image for _, image in read] == [b"IMG0", b"IMG1", b"IMG2", b"PACK", b"IMG3", b"IMG4", b"IMG5"]
    assert (loader.from_media, loader.from_pack) == (6, 1)
    assert sorted(name for name in asked if name.startswith("v3/media/")) == ["v3/media/5b3.json.gz", "v3/media/5b4.json.gz"]


def test_recut_crop_is_read_from_r2_media() -> None:
    key = "5b3" + "a" * 61
    shard = {"objects": ["packs/other.bin", "packs/new.bin"], "keys": {key[3:]: [1, 4, 5]}}
    objects = {"v3/media/5b3.json.gz": gzip.compress(json.dumps(shard).encode()), "packs/new.bin": b"0123RECUT9"}
    asked: list[str] = []

    class Bucket:
        def get_bytes(self, name: str, *, start: int | None = None, end: int | None = None) -> bytes | None:
            asked.append(name)
            data = objects.get(name)
            return data if data is None or start is None or end is None else data[start : end + 1]

        def close(self) -> None:
            pass

    loader = exporter.ImageLoader({}, allow_http=False, media=exporter.MediaStore(Bucket()))
    entry = {"id": "u0", "image": f"/atlas/media/{key}.webp", "image_place": ["packs/old.bin", 0, 5]}
    assert loader.read_crop(entry, recut=True) == b"RECUT"
    assert loader.read_crop(entry, recut=True) == b"RECUT"
    assert loader.from_media == 2
    assert asked.count("v3/media/5b3.json.gz") == 1
    with pytest.raises(FileNotFoundError):
        loader.read_crop({"id": "u1", "image": f"/atlas/media/{'5b3' + 'b' * 61}.webp"}, recut=True)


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
