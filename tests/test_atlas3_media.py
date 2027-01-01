import gzip
import importlib
import json
import sqlite3
import sys
import weakref
from subprocess import CompletedProcess

import pytest
from test_atlas3_publish import catalogue, layout, run, unit  # noqa: F401 -- `layout` is the fixture

KEY = "abc" + "1" * 61
# Packs named by their content (`pack_names`).
A, B, C, N = (f"packs/{c * 64}.bin" for c in "abce")


def shard(root, prefix="abc"):
    return json.loads(gzip.decompress((root / "out" / "media" / f"{prefix}.json.gz").read_bytes()))


def module():
    sys.modules.pop("media_map", None)
    return importlib.import_module("media_map")


def test_the_map_grows_by_new_keys_and_a_mapped_key_keeps_its_place(layout):  # noqa: F811
    root, _publish, _remote = layout
    media_map = module()
    other = "abc" + "2" * 61
    assert media_map.merge([(KEY, A, 10, 5, "image/webp"), (other, B, 0, 7, "image/png")]) == (2, 1)
    assert shard(root) == {"objects": [A, B], "keys": {"1" * 61: [0, 10, 5], "2" * 61: [1, 0, 7, "image/png"]}}
    assert media_map.merge([(KEY, A, 10, 5, "image/webp")]) == (0, 0)
    # A page exported again carries the same image in a new pack: the map keeps the place it serves.
    fresh = "abd" + "0" * 61
    _grown, new, placed = media_map.grow([(fresh, C, 0, 1, None), (KEY, C, 11, 5, None)])
    assert new == [(fresh, C, 0, 1, None)]
    assert placed == {fresh: [C, 0, 1], KEY: [A, 10, 5]}
    assert media_map.merge([(fresh, C, 0, 1, None), (KEY, C, 11, 5, None)]) == (1, 1)
    assert shard(root)["keys"]["1" * 61] == [0, 10, 5]
    assert C not in shard(root)["objects"]



def test_the_index_is_merged_one_shard_at_a_time(layout, monkeypatch):  # noqa: F811
    media_map = module()

    class Shard(dict):
        __hash__ = object.__hash__

    real, alive, most = media_map.read_shard, weakref.WeakSet(), 0

    def read(prefix):
        nonlocal most
        shard = Shard(real(prefix))
        alive.add(shard)
        most = max(most, len(alive))
        return shard

    monkeypatch.setattr(media_map, "read_shard", read)
    rows = [(f"{n:03x}" + "5" * 61, A, n, 1, None) for n in range(40)]
    prefixes, fresh, placed = media_map.grow(rows)
    assert (len(prefixes), len(fresh), len(placed)) == (40, 40, 40)
    assert media_map.merge(rows) == (40, 40) and media_map.merge(rows) == (0, 0)
    assert media_map.remove([row[0] for row in rows]) == 40
    assert most <= 2


def test_a_shard_left_unsent_goes_with_the_next_send(layout):  # noqa: F811
    _root, _publish, _remote = layout
    media_map = module()
    media_map.merge([(KEY, A, 10, 5, None)])
    sent = []

    def failing(files, prefix):
        raise SystemExit("network")

    with pytest.raises(SystemExit):
        media_map.send(failing)
    assert media_map.send(lambda files, prefix: sent.append((prefix, [f.name for f in files]))) == 1
    assert sent == [("v3/media/", ["abc.json.gz"])]
    assert media_map.send(lambda files, prefix: sent.append(prefix)) == 0


def test_a_publish_maps_its_catalogues_images_before_its_bundles(layout, monkeypatch, tmp_path):  # noqa: F811
    from test_atlas3_publish import media_url

    root, publish, remote = layout
    unit_key = media_url("ex:new").rsplit("/", 1)[-1].removesuffix(".webp")
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
    db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (KEY, N))
    db.execute("INSERT INTO media VALUES(?, ?, 9, 9, 'image/webp')", (unit_key, N))
    db.commit()
    remote.packs[N] = 18
    run(publish, monkeypatch, path)
    first_page = remote.prefixes.index("v3/pages/")
    assert first_page > 0 and all(p == "v3/media/" for p in remote.prefixes[:first_page])
    assert "abc.json.gz" in remote.uploaded[:first_page]
    assert shard(root)["keys"]["1" * 61] == [0, 0, 9]


def test_a_page_exported_again_names_its_images_where_the_map_serves_them(layout, monkeypatch, tmp_path):  # noqa: F811
    from test_atlas3_publish import media_url

    root, publish, remote = layout
    image = media_url("ex:new").rsplit("/", 1)[-1].removesuffix(".webp")  # the key `unit` names ex:new's image by
    publish.media_map.merge([(image, A, 10, 9, "image/webp")])
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
    db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (image, N))
    db.commit()
    remote.packs[A] = 19
    run(publish, monkeypatch, path)
    assert shard(root, image[:3]) == {"objects": [A], "keys": {image[3:]: [0, 10, 9]}}
    # The run's own copy of the one page it wrote.
    [page] = (root / "out" / "publish").glob("*/pages/*.json.gz")
    bundle = json.loads(gzip.decompress(page.read_bytes()))
    assert [c.get("image_place") for c in bundle["crops"]] == [[A, 10, 9]]


def test_a_list_naming_a_shard_never_written_stops_the_send(layout):  # noqa: F811
    root, _publish, _remote = layout
    media_map = module()
    (root / "out" / "media").mkdir(parents=True, exist_ok=True)
    (root / "out" / "media" / "unsent").write_text("fff\n")
    with pytest.raises(SystemExit):
        media_map.send(lambda files, prefix: None)


def test_a_new_key_in_a_numbered_pack_stops_the_map(layout):  # noqa: F811
    root, _publish, _remote = layout
    media_map = module()
    assert media_map.merge([(KEY, A, 10, 5, None)]) == (1, 1)
    # A numbered pack may be in the bucket with other bytes: a new key may not be placed in one.
    with pytest.raises(SystemExit, match="numbered pack"):
        media_map.merge([("abc" + "3" * 61, "pack-10001.bin", 0, 4, None)])
    assert "3" * 61 not in shard(root)["keys"]


def test_a_key_mapped_before_keeps_its_numbered_pack(layout):  # noqa: F811
    _root, _publish, _remote = layout
    media_map = module()
    media_map.write({"abc": {"objects": ["pack-10014.bin"], "keys": {"1" * 61: [0, 0, 9]}}})
    assert media_map.merge([(KEY, "pack-10014.bin", 0, 9, None)]) == (0, 0)


def test_a_new_corpus_glyph_in_a_numbered_pack_stops_the_publish(layout, monkeypatch, tmp_path):  # noqa: F811
    _root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [])
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE corpus_units(id, character, family, visual_group, shuffle, object, offset, size, production, "
               "named, style, document, label)")
    db.execute("INSERT INTO corpus_units VALUES('codh:new','が',NULL,NULL,7,'corpus-0001.bin',0,100,'printed',0,'unassessed','codh:b',NULL)")
    db.commit()
    with pytest.raises(SystemExit, match="numbered packs"):
        run(publish, monkeypatch, path)
    assert remote.uploaded == []


def test_a_moved_corpus_glyph_in_a_numbered_pack_stops_the_publish(layout, monkeypatch, tmp_path):  # noqa: F811
    from test_atlas3_publish import media_url, write_pack

    _root, publish, remote = layout
    record = {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1")}
    columns = ("id", "character", "family", "visual_group", "shuffle", "object", "offset", "size", "production", "named",
               "style", "document", "label")
    off, sz = write_pack(tmp_path, C, record)
    first = tmp_path / "first.sqlite"
    db = sqlite3.connect(first)
    db.execute(f"CREATE TABLE corpus_units({','.join(columns)})")
    db.execute("INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,?,?,?,'printed',0,'unassessed','codh:b',NULL)", (C, off, sz))
    db.commit()
    run(publish, monkeypatch, first)
    remote.uploaded = []
    off, sz = write_pack(tmp_path, "corpus-0001.bin", record)
    moved = tmp_path / "moved.sqlite"
    db = sqlite3.connect(moved)
    db.execute(f"CREATE TABLE corpus_units({','.join(columns)})")
    db.execute("INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'corpus-0001.bin',?,?,'printed',0,'unassessed','codh:b',NULL)",
               (off, sz))
    db.commit()
    with pytest.raises(SystemExit, match="moves to corpus-0001.bin"):
        run(publish, monkeypatch, moved)
    assert remote.uploaded == []


@pytest.mark.parametrize("listing,status", [("", 0), (f"{N[6:]} 17\n", 0), (f"{N[6:]} 18\n", 1)])
def test_incomplete_remote_packs_stop_publication(layout, monkeypatch, tmp_path, listing, status):  # noqa: F811
    from test_atlas3_publish import ids, media_url

    root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    key = publish.hosted_media_key(media_url("ex:new"))
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
        db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (KEY, N))
        db.execute("INSERT INTO media VALUES(?, ?, 9, 9, 'image/webp')", (key, N))
    calls = []

    def listed(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, status, listing, "")

    monkeypatch.setattr(publish.subprocess, "run", listed)
    run(publish, monkeypatch, path, "--dry-run")
    assert not calls
    with pytest.raises(SystemExit, match="image pack"):
        run(publish, monkeypatch, path)
    assert len(calls) == 1 and calls[0][:2] == ["rclone", "lsf"]
    assert not remote.uploaded and "ex:new" not in ids(root)
    assert not (root / "out" / "media" / "abc.json.gz").exists()
    assert not sqlite3.connect(root / "out" / "mirror.sqlite").execute("SELECT * FROM pending").fetchall()


def test_map_command_checks_storage_before_writing(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    path = tmp_path / "media.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
        db.execute("INSERT INTO media VALUES(?, ?, 10, 9, 'image/webp')", (KEY, A))
    monkeypatch.setattr(sys, "argv", ["media_map.py", str(path)])
    with pytest.raises(SystemExit, match="image packs missing"):
        publish.media_map.main()
    assert not remote.uploaded and not (root / "out" / "media" / "unsent").exists()
    remote.packs[A] = 19
    publish.media_map.main()
    assert remote.uploaded == ["abc.json.gz"]


def test_existing_image_checked_on_publish_and_resume(layout, monkeypatch, tmp_path):  # noqa: F811
    from test_atlas3_publish import ids, media_url

    root, publish, remote = layout
    path = catalogue(tmp_path / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    key = publish.hosted_media_key(media_url("ex:new"))
    publish.media_map.merge([(key, A, 10, 9, "image/webp")])
    publish.media_map.send(lambda *args: None)
    with pytest.raises(SystemExit, match="image packs missing"):
        run(publish, monkeypatch, path)
    assert "ex:new" not in ids(root)

    def interrupt(*_args, **_options):
        raise RuntimeError("stopped after allocation")

    with monkeypatch.context() as patch:
        patch.setitem(remote.packs, A, 19)
        patch.setattr(publish, "deliver", interrupt)
        with pytest.raises(RuntimeError, match="stopped after allocation"):
            run(publish, patch, path)
    assert "ex:new" in ids(root)
    with pytest.raises(SystemExit, match="image packs missing"):
        run(publish, monkeypatch, path)
    assert not remote.uploaded


def test_map_command_checks_shards_waiting_to_upload(layout, monkeypatch, tmp_path):  # noqa: F811
    root, publish, remote = layout
    publish.media_map.merge([(KEY, A, 0, 10, "image/webp")])
    path = tmp_path / "empty.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
    monkeypatch.setattr(sys, "argv", ["media_map.py", str(path)])
    with pytest.raises(SystemExit, match="image packs missing"):
        publish.media_map.main()
    assert not remote.uploaded and (root / "out" / "media" / "unsent").exists()
    remote.packs[A] = 10
    publish.media_map.main()
    assert remote.uploaded == ["abc.json.gz"]


def test_resume_checks_queued_images_even_without_a_media_table(layout, monkeypatch):  # noqa: F811
    _root, publish, remote = layout
    mirror = publish.Mirror()
    mirror.ids.execute("INSERT INTO pending VALUES('queued')")
    publish.media_map.merge([(KEY, A, 0, 10, "image/webp")])
    monkeypatch.setattr(publish, "deliver", lambda *args: pytest.fail("unchecked delivery"))
    with pytest.raises(SystemExit, match="image packs missing"):
        publish.finish_unfinished(mirror)
    remote.packs[A] = 10
    ends = {}
    publish.verify_media_packs(ends)
    assert not ends


def test_a_publish_sends_the_packs_it_serves_from_and_leaves_the_rest(layout, monkeypatch, tmp_path, capsys):  # noqa: F811
    from test_atlas3_publish import ids, media_url

    root, publish, remote = layout
    export = tmp_path / "export"
    (export / "packs").mkdir(parents=True)
    path = catalogue(export / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    key = publish.hosted_media_key(media_url("ex:new"))
    publish.media_map.merge([(KEY, A, 0, 9, "image/webp")])
    publish.media_map.send(lambda *args: None)
    remote.packs[A] = 9
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
        # KEY is mapped already, so its copy in B is never served; the new key is served from C.
        db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (KEY, B))
        db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (key, C))
    for obj in (B, C):
        (export / obj).write_bytes(b"w" * 9)
    run(publish, monkeypatch, path, "--dry-run")
    assert not getattr(remote, "sent_packs", [])
    assert "Unused packs beside the catalogue: 1" in capsys.readouterr().out
    run(publish, monkeypatch, path)
    assert remote.sent_packs == [C] and B not in remote.packs
    assert "ex:new" in ids(root)
    # Published again, nothing is missing from R2, so nothing goes up.
    remote.sent_packs = []
    run(publish, monkeypatch, path)
    assert remote.sent_packs == []


def test_a_publish_sends_packs_named_only_by_queued_shards(layout, monkeypatch, tmp_path, capsys):  # noqa: F811
    from test_atlas3_publish import media_url

    _root, publish, remote = layout
    export = tmp_path / "export"
    (export / "packs").mkdir(parents=True)
    path = catalogue(export / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    key = publish.hosted_media_key(media_url("ex:new"))
    publish.media_map.merge([(key, A, 0, 9, "image/webp")])
    remote.packs[A] = 9
    # An interrupted command left a shard in out/media/unsent that names B.
    publish.media_map.merge([("abc" + "9" * 61, B, 0, 9, "image/webp")])
    (export / B).write_bytes(b"w" * 9)
    run(publish, monkeypatch, path)
    assert remote.sent_packs == [B] and remote.packs[B] == 9


def test_a_publish_stopped_after_its_checks_began_sends_no_pack(layout, monkeypatch, tmp_path):  # noqa: F811
    from test_atlas3_publish import ids, media_url

    root, publish, remote = layout
    export = tmp_path / "export"
    (export / "packs").mkdir(parents=True)
    path = catalogue(export / "c.sqlite", [unit("ex:new", "hl:p3", {"x": 0, "y": 0, "w": 10, "h": 10})])
    key = publish.hosted_media_key(media_url("ex:new"))
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE media(key, object, offset, size, content_type)")
        db.execute("INSERT INTO media VALUES(?, ?, 0, 9, 'image/webp')", (key, C))
    (export / C).write_bytes(b"w" * 9)

    def stop(*args, **kwargs):
        sys.exit("a later check stops the run")

    # Writing the parts comes after the image checks and before the run is recorded; a check there that stops
    # the run leaves the bucket as it was.
    with monkeypatch.context() as patch:
        patch.setattr(publish, "write_parts", stop)
        with pytest.raises(SystemExit, match="later check"):
            run(publish, patch, path)
    assert not getattr(remote, "sent_packs", []) and C not in remote.packs
    assert "ex:new" not in ids(root)
