"""Corpus-only page bundle builder (`scripts/atlas3/corpus_pages.py`) tests."""

from __future__ import annotations

import gzip
import importlib
import json
import sqlite3
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from glyph_atlas import images
from glyph_atlas.review.media import MediaCache


@pytest.fixture
def corpus_pages_mod(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("corpus_pages")


def _make_atlas_and_mirror(
    root: Path,
    books: list[tuple[int, str, str]],
    unit_ids: dict[str, int],
) -> tuple[Path, Path]:
    atlas_path = root / "atlas.sqlite"
    atlas = sqlite3.connect(atlas_path)
    atlas.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, key TEXT NOT NULL, title TEXT)")
    atlas.execute("CREATE TABLE pages (id INTEGER PRIMARY KEY, key TEXT NOT NULL, book INTEGER NOT NULL)")
    for bid, key, title in books:
        atlas.execute("INSERT INTO books VALUES (?, ?, ?)", (bid, key, title))
        atlas.execute("INSERT INTO pages VALUES (?, ?, ?)", (bid, f"corpus:{key}:0", bid))
    atlas.commit()
    atlas.close()

    mirror_path = root / "mirror.sqlite"
    mirror = sqlite3.connect(mirror_path)
    mirror.execute("CREATE TABLE ids (text TEXT PRIMARY KEY, id INTEGER NOT NULL)")
    mirror.executemany("INSERT INTO ids VALUES (?, ?)", unit_ids.items())
    mirror.commit()
    mirror.close()
    return atlas_path, mirror_path


def _write_parquet(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


def _read_gz_json(path: Path):
    return json.loads(gzip.decompress(path.read_bytes()))


def test_build_emits_iiif_hosted_non_iiif_and_plain_corpus_pages(
    tmp_path: Path, monkeypatch, corpus_pages_mod
):
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))

    # Register a non-IIIF scan in the local image cache.
    scan_file = tmp_path / "nlc_p1.jpg"
    Image.new("RGB", (320, 240), "white").save(scan_file)
    held = images.register(scan_file, "https://nlc.example/scans/p1.jpg")

    corpus_root = tmp_path / "work"
    cdir = corpus_root / "test-corpus"
    cdir.mkdir(parents=True)

    direct_photo = "/atlas/media/" + "a" * 64 + ".webp"
    _write_parquet(
        cdir / "documents.parquet",
        [
            {
                "id": "iiif:book",
                "title": "IIIF Book",
                "holder": "CODH",
                "shelfmark": "SM-1",
                "production": "woodblock",
                "image_rights": json.dumps({"licence": "CC-BY-SA-4.0", "attribution": "CODH"}),
            },
            {
                "id": "nlc:hosted",
                "title": "Hosted NLC Book",
                "holder": "NLC",
                "shelfmark": None,
                "production": None,
                "image_rights": json.dumps({"licence": "PD", "attribution": "NLC"}),
            },
            {
                "id": "nlc:restricted",
                "title": "Restricted NLC Book",
                "holder": "NLC",
                "shelfmark": None,
                "production": None,
                "image_rights": json.dumps({"licence": "CC-BY-NC-4.0", "attribution": "NLC"}),
            },
            {
                "id": "nlc:unlisted",
                "title": "Opted-Out NLC Book",
                "holder": "NLC",
                "shelfmark": None,
                "production": None,
                "image_rights": json.dumps({"licence": "PD", "attribution": "NLC"}),
            },
            {
                "id": "ecang-heishuicheng:inv-207",
                "title": "Opted-Out Source Book",
                "holder": "IOM RAS",
                "shelfmark": None,
                "production": None,
                "image_rights": json.dumps({"licence": "PD", "attribution": "IOM RAS"}),
            },
        ],
    )
    _write_parquet(
        cdir / "pages.parquet",
        [
            {
                "id": "iiif:book:p1",
                "document_id": "iiif:book",
                "seq": 0,
                "canvas": "https://codh.example/canvas/1",
                "image": "https://dl.ndl.go.jp/api/iiif/2540585/R0000003",
                "width": 2000,
                "height": 3000,
                "sha256": None,
                "photo": direct_photo,  # ignored because IIIF-served corpus pages use IIIF only
            },
            {
                "id": "nlc:hosted:p1",
                "document_id": "nlc:hosted",
                "seq": 0,
                "canvas": "https://nlc.example/view/1",
                "image": held.url,
                "width": 320,
                "height": 240,
                "sha256": held.sha256,
                "photo": None,
            },
            {
                "id": "nlc:hosted:p2",
                "document_id": "nlc:hosted",
                "seq": 1,
                "canvas": None,
                "image": "https://nlc.example/scans/missing.jpg",
                "width": 320,
                "height": 240,
                "sha256": None,
                "photo": direct_photo,
            },
            {
                "id": "nlc:hosted:p3",
                "document_id": "nlc:hosted",
                "seq": 2,
                "canvas": None,
                "image": "https://nlc.example/scans/uncached.jpg",
                "width": 320,
                "height": 240,
                "sha256": None,
                "photo": "https://evil.example/not-hosted.webp",  # rejected
            },
            {
                "id": "nlc:restricted:p1",
                "document_id": "nlc:restricted",
                "seq": 0,
                "canvas": None,
                "image": held.url,
                "width": 320,
                "height": 240,
                "sha256": held.sha256,
                "photo": None,
            },
            {
                "id": "nlc:unlisted:p1",
                "document_id": "nlc:unlisted",
                "seq": 0,
                "canvas": None,
                "image": held.url,
                "width": 320,
                "height": 240,
                "sha256": held.sha256,
                "photo": direct_photo,  # suppressed because document opted out
            },
            {
                "id": "ecang-heishuicheng:inv-207:p1",
                "document_id": "ecang-heishuicheng:inv-207",
                "seq": 0,
                "canvas": None,
                "image": held.url,
                "width": 320,
                "height": 240,
                "sha256": held.sha256,
                "photo": None,
            },
        ],
    )
    damage = {"cause": "insect", "unrecoverable": True, "attribution": "Editor"}
    _write_parquet(
        cdir / "units.parquet",
        [
            {
                "id": "u-iiif-1",
                "document_id": "iiif:book",
                "page_id": "iiif:book:p1",
                "line_id": "l1", "role": "gloss", "meta": json.dumps({"source_damage": damage}),
                "seq": 0,
                "box": {"x": 10, "y": 20, "w": 30, "h": 40},
            },
            {
                "id": "u-nlc-1",
                "document_id": "nlc:hosted",
                "page_id": "nlc:hosted:p1",
                "line_id": "l2",
                "seq": 0,
                "box": {"x": 5, "y": 6, "w": 25, "h": 35},
            },
        ],
    )

    atlas_path, mirror_path = _make_atlas_and_mirror(
        tmp_path,
        [
            (1, "iiif:book", "IIIF Book"),
            (2, "nlc:hosted", "Hosted NLC Book"),
            (3, "nlc:restricted", "Restricted NLC Book"),
            (4, "nlc:unlisted", "Opted-Out NLC Book"),
            (5, "ecang-heishuicheng:inv-207", "Opted-Out Source Book"),
        ],
        {"u-iiif-1": 101, "u-nlc-1": 202},
    )

    out_dir = tmp_path / "out" / "corpus-pages"
    pack_dir = tmp_path / "packs-out"
    media = MediaCache(corpus_root=corpus_root, directory=tmp_path / "display-crops")
    stats = corpus_pages_mod.build(
        corpus_root,
        atlas_path,
        mirror_path,
        out_dir,
        unhosted={"nlc:unlisted"},
        unhosted_sources={"ecang-heishuicheng"},
        media=media,
        pack_dir=pack_dir,
    )

    assert stats == {
        "books": 5,
        "pages": 7,
        "units": 2,
        "hosted_photos": 2,
        "packed_photos": 1,
    }

    # IIIF corpus book uses IIIF only and omits photo to avoid duplicating huge page scans in R2.
    iiif_bundle = _read_gz_json(out_dir / "books" / "iiif:book.json.gz")
    assert len(iiif_bundle["pages"]) == 1
    assert iiif_bundle["pages"][0]["service"] == "https://dl.ndl.go.jp/api/iiif/2540585/R0000003"
    assert "photo" not in iiif_bundle["pages"][0]
    assert iiif_bundle["pages"][0]["units"] == [[101, 10, 20, 30, 40, "l1", "gloss", damage]]

    # Non-IIIF book not opted out: p1 gets MediaCache photo, p2 keeps direct valid photo, p3 rejects invalid photo.
    hosted_bundle = _read_gz_json(out_dir / "books" / "nlc:hosted.json.gz")
    p1, p2, p3 = hosted_bundle["pages"]
    assert p1["service"] is None
    assert p1["photo"].startswith("/atlas/media/") and p1["photo"].endswith(".webp")
    assert p1["units"] == [[202, 5, 6, 25, 35, "l2"]]
    assert p2["service"] is None
    assert p2["photo"] == direct_photo
    assert p3["service"] is None
    assert "photo" not in p3

    # Restricted licence and opted-out books still emit their pages (never skipped), without photo.
    restricted_bundle = _read_gz_json(out_dir / "books" / "nlc:restricted.json.gz")
    assert restricted_bundle["pages"][0]["service"] is None
    assert "photo" not in restricted_bundle["pages"][0]

    unlisted_bundle = _read_gz_json(out_dir / "books" / "nlc:unlisted.json.gz")
    assert unlisted_bundle["pages"][0]["service"] is None
    assert "photo" not in unlisted_bundle["pages"][0]

    opted_out_source_bundle = _read_gz_json(out_dir / "books" / "ecang-heishuicheng:inv-207.json.gz")
    assert opted_out_source_bundle["pages"][0]["service"] is None
    assert "photo" not in opted_out_source_bundle["pages"][0]

    # Packed photo bytes and media.sqlite match the key emitted on nlc:hosted:p1.
    expected_key = p1["photo"].removeprefix("/atlas/media/").removesuffix(".webp")
    mdb = sqlite3.connect(pack_dir / "media.sqlite")
    media_rows = mdb.execute("SELECT key, object, offset, size, content_type FROM media").fetchall()
    mdb.close()
    assert len(media_rows) == 1
    key, obj, offset, size, content_type = media_rows[0]
    assert key == expected_key
    assert obj.startswith("packs/") and obj.endswith(".bin")
    assert content_type == "image/webp"
    pack_bytes = (pack_dir / obj).read_bytes()[offset : offset + size]
    assert pack_bytes[:4] == b"RIFF" and pack_bytes[8:12] == b"WEBP"


def test_build_links_a_holders_page_image_for_a_linked_source(tmp_path: Path, monkeypatch, corpus_pages_mod):
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))

    # The page is in our local image cache, yet a linked source still hosts only the link.
    scan_file = tmp_path / "guji_p1.png"
    Image.new("RGB", (320, 240), "white").save(scan_file)
    held = images.register(scan_file, "https://blob.open-guji.example/sha256/aa/p1.png")

    corpus_root = tmp_path / "work"
    cdir = corpus_root / "open-guji"
    cdir.mkdir(parents=True)
    _write_parquet(
        cdir / "documents.parquet",
        [
            {
                "id": "open-guji:linked-book",
                "title": "Linked Book",
                "holder": "Holder",
                "shelfmark": None,
                "production": "woodblock",
                "image_rights": json.dumps({"licence": "PD", "attribution": "Holder"}),
            }
        ],
    )
    direct_photo = "/atlas/media/" + "b" * 64 + ".webp"
    _write_parquet(
        cdir / "pages.parquet",
        [
            {
                "id": "open-guji:linked-book:p1",
                "document_id": "open-guji:linked-book",
                "seq": 0,
                "canvas": "https://data.openguji.example/canvas/1",
                "image": held.url,
                "width": 320,
                "height": 240,
                "sha256": held.sha256,
                "photo": direct_photo,
            },
            {
                "id": "open-guji:linked-book:p2",
                "document_id": "open-guji:linked-book",
                "seq": 1,
                "canvas": None,
                "image": "http://blob.open-guji.example/sha256/bb/p2.png",
                "width": 320,
                "height": 240,
                "sha256": None,
                "photo": None,
            },
            {
                "id": "open-guji:linked-book:p3",
                "document_id": "open-guji:linked-book",
                "seq": 2,
                "canvas": None,
                "image": "https://blob.open-guji.example/sha256/cc/p3.png",
                "width": None,
                "height": None,
                "sha256": None,
                "photo": None,
            },
        ],
    )
    _write_parquet(cdir / "units.parquet", [])

    atlas_path, mirror_path = _make_atlas_and_mirror(
        tmp_path,
        [(1, "open-guji:linked-book", "Linked Book")],
        {},
    )
    out_dir = tmp_path / "out" / "corpus-pages"
    stats = corpus_pages_mod.build(corpus_root, atlas_path, mirror_path, out_dir)

    assert stats == {"books": 1, "pages": 3, "units": 0, "hosted_photos": 0, "packed_photos": 0}
    pages = _read_gz_json(out_dir / "books" / "open-guji:linked-book.json.gz")["pages"]
    assert pages[0]["service"] is None
    assert pages[0]["link"] == held.url
    assert "photo" not in pages[0]
    for page in pages[1:]:
        assert page["service"] is None
        assert "link" not in page
        assert "photo" not in page


def test_build_skips_null_typed_document_id_units(
    tmp_path: Path, monkeypatch, corpus_pages_mod
):
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))
    corpus_root = tmp_path / "work"
    cdir = corpus_root / "null-doc-corpus"
    cdir.mkdir(parents=True)

    _write_parquet(
        cdir / "pages.parquet",
        [
            {
                "id": "demo:book:p1",
                "document_id": "demo:book",
                "seq": 0,
                "canvas": None,
                "image": None,
                "width": 100,
                "height": 100,
                "sha256": None,
                "photo": None,
            }
        ],
    )
    _write_parquet(
        cdir / "units.parquet",
        [{"id": "u1", "document_id": None, "page_id": "demo:book:p1"}],
    )

    atlas_path, mirror_path = _make_atlas_and_mirror(
        tmp_path,
        [(1, "demo:book", "Demo Book")],
        {"u1": 1},
    )
    out_dir = tmp_path / "out" / "corpus-pages"
    stats = corpus_pages_mod.build(corpus_root, atlas_path, mirror_path, out_dir)
    assert stats == {"books": 1, "pages": 1, "units": 0, "hosted_photos": 0, "packed_photos": 0}


def test_prepare_first_book_preserves_live_index_and_refuses_conflicts(tmp_path, monkeypatch, corpus_pages_mod):
    import page_lists

    atlas, mirror = _make_atlas_and_mirror(tmp_path, [], {})
    key = "codh:new"
    scan = "codh:new:scan"
    source = tmp_path / "work"
    _write_parquet(source / "codh/pages.parquet", [
        {"id": scan, "document_id": key, "seq": 0, "width": 100, "height": 80,
         "image": "https://example.org/iiif/abc/full/full/0/default.jpg"},
        {"id": "elsewhere", "document_id": "other", "seq": 0},
    ])
    out = tmp_path / "new"
    with pytest.raises(ValueError, match="no scans"):
        corpus_pages_mod.build(source, atlas, mirror, out, new_book="missing")
    result = corpus_pages_mod.build(source, atlas, mirror, out, new_book=key)
    assert result["pages"] == 1 and result["units"] == 0
    assert list((out / "books").iterdir()) == [out / "books" / f"{key}.json.gz"]

    sent = {}
    monkeypatch.setattr(page_lists.unlisted, "rclone", lambda *args: b"other.json.gz")
    monkeypatch.setattr(page_lists, "read", lambda name: {"other": 4} if name.endswith("/index") else {"old": "other"})

    def upload(files, prefix):
        for path in files:
            sent[prefix + path.name] = _read_gz_json(path)

    corpus_pages_mod.prepare_book(out, key, upload)
    assert len(sent) == 3
    assert sent["v3/corpus-pages/index.json.gz"] == {"other": 4, key: 1}
    shard = corpus_pages_mod.fnv1a_shard(scan)
    assert sent[f"v3/corpus-pages/map/{shard}.json.gz"] == {"old": "other", scan: key}
    sent.clear()
    monkeypatch.setattr(page_lists, "read", lambda name: {scan: "another"})
    with pytest.raises(ValueError, match="another book"):
        corpus_pages_mod.prepare_book(out, key, upload)
    assert not sent


def test_first_send_before_publisher_initializes_the_mirror(tmp_path, monkeypatch, corpus_pages_mod):
    import sys

    _, mirror = _make_atlas_and_mirror(tmp_path, [], {})
    monkeypatch.setattr(corpus_pages_mod, "OUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["corpus_pages.py", "--send"])
    sent = []
    monkeypatch.setattr(corpus_pages_mod, "upload_dir", lambda folder, prefix: sent.append(folder))
    monkeypatch.setattr(corpus_pages_mod, "build", lambda *args, **kw: dict.fromkeys(
        ["books", "pages", "units", "hosted_photos", "packed_photos"], 0))
    corpus_pages_mod.main()
    assert sent == [tmp_path / "corpus-pages"]
    with sqlite3.connect(mirror) as db:
        db.execute("CREATE TABLE pending(run TEXT)")
        db.execute("INSERT INTO pending VALUES('waiting')")
    with pytest.raises(SystemExit):
        corpus_pages_mod.main()
    assert len(sent) == 1


def test_new_book_send_refuses_a_different_upload_bucket(tmp_path, monkeypatch, corpus_pages_mod):
    import sys

    import page_lists

    _make_atlas_and_mirror(tmp_path, [], {})
    monkeypatch.setattr(page_lists.unlisted, "LISTS", "r2:other/v3")
    monkeypatch.setattr(corpus_pages_mod, "OUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["corpus_pages.py", "--new-book", "codh:b", "--send"])
    monkeypatch.setattr(corpus_pages_mod, "build", lambda *args, **kw: dict.fromkeys(
        ["books", "pages", "units", "hosted_photos", "packed_photos"], 0))
    monkeypatch.setattr(corpus_pages_mod, "prepare_book", lambda *args: pytest.fail("wrong store"))
    with pytest.raises(SystemExit, match="page list store"):
        corpus_pages_mod.main()
