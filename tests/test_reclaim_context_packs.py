"""Tests for scripts/atlas3/reclaim_context_packs.py."""
from __future__ import annotations

import argparse
import gzip
import importlib
import json
import re
import sqlite3
import time
from pathlib import Path

import pytest


@pytest.fixture
def reclaim(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    module = importlib.import_module("reclaim_context_packs")
    monkeypatch.setattr(module, "shown_elsewhere", dict)
    return module


def key(ch: str) -> str:
    return ch * 64


def shown(*chars: str) -> argparse.Namespace:
    return argparse.Namespace(keys={key(ch) for ch in chars})


def url(ch: str) -> str:
    return f"/atlas/media/{key(ch)}.webp"


def crop(slot: int, image: str, context: str | None, pack: str = "packs/old.bin", **more) -> dict:
    entry = {"slot": slot, "id": f"c{slot}", "image": url(image), "image_place": [pack, 0, 100],
             "crop_box": {"x": 1, "y": 1, "w": 5, "h": 5}, "source_scale": [1, 1]}
    if context:
        entry |= {"context_image": url(context), "context_box": {"x": 0, "y": 0, "w": 9, "h": 9},
                  "context_image_place": [pack, 100, 1000]}
    return entry | more


HOSTED = {"photo": url("f"), "width": 100, "height": 100}
IIIF = {"service": "https://example.org/iiif/1", "width": 100, "height": 100}


class Store:
    """A local copy with bundles, an image map and packs, and the calls a `Site` makes."""

    def __init__(self, reclaim, root: Path):
        self.reclaim, self.out, self.work = reclaim, root / "out", root / "out" / "reclaim"
        (self.out / "pages").mkdir(parents=True)
        self.db = sqlite3.connect(self.out / "atlas.sqlite")
        self.db.execute("CREATE TABLE pages(id INTEGER PRIMARY KEY, rev INTEGER NOT NULL)")
        self.d1: dict[int, int] = {}
        self.stamps: set[str] = set()
        self.bucket: dict[str, bytes] = {}
        self.uploaded: list[str] = []
        self.objects: dict[str, bytes] = {}
        self.fail_sql_after: int | None = None
        self.sent_shards = 0
        self.deleted: list[str] = []
        self.reviews = root / "reviews"
        self.review("evidence", None)
        self.review("legacy", None)

    def review(self, kind: str, context: str | None) -> None:
        """Store one review whose reviewer saw `context`."""
        folder = self.reviews / f"review-{kind}"
        folder.mkdir(parents=True, exist_ok=True)
        body = {"reviews": {"crop:1": {"reviewed": {"context_image": url(context) if context else None}}}}
        (folder / f"{context}.json.gz").write_bytes(gzip.compress(json.dumps(body).encode()))

    def page(self, pid: int, rev: int, page: dict, crops: list[dict]) -> None:
        body = {"key": f"p{pid}", "book": 1, "rev": rev, "page": page, "crops": crops}
        (self.out / "pages" / f"{pid}-{rev}.json.gz").write_bytes(gzip.compress(json.dumps(body).encode()))
        self.db.execute("INSERT OR REPLACE INTO pages VALUES(?,?)", (pid, rev))
        self.db.commit()
        self.d1[pid] = rev

    def bundle(self, pid: int) -> dict:
        rev = self.db.execute("SELECT rev FROM pages WHERE id=?", (pid,)).fetchone()[0]
        return json.loads(gzip.decompress((self.out / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))

    def pack(self, name: str, images: dict[str, bytes]) -> None:
        """Lay `images` (key letter to bytes) out in one pack and map them."""
        blob = b""
        for ch, raw in images.items():
            shard = self.reclaim.read_shard(self.out / "media", key(ch)[:3]) or {"objects": [], "keys": {}}
            if name not in shard["objects"]:
                shard["objects"].append(name)
            shard["keys"][key(ch)[3:]] = [shard["objects"].index(name), len(blob), len(raw)]
            self.reclaim.write_shard(self.out / "media", key(ch)[:3], shard, queue_unsent=False)
            blob += raw
        self.bucket[name] = blob

    def place(self, ch: str):
        return self.reclaim.shard_place(self.reclaim.read_shard(self.out / "media", key(ch)[:3]), key(ch)[3:])

    def read(self, obj: str, offset: int, size: int) -> bytes:
        return self.bucket[obj][offset:offset + size]

    def args(self, **more) -> argparse.Namespace:
        base = {"out": str(self.out), "work": str(self.work), "apply": True, "records_dir": None, "pack_sizes": None,
                "min_waste_ratio": 0.3, "min_waste_bytes": 500, "remote": "r2:none", "dead_keys_file": None,
                "reviews_dir": str(self.reviews)}
        return argparse.Namespace(**(base | more))

    # Site
    def page_revisions(self, ids):
        return {pid: self.d1[pid] for pid in ids if pid in self.d1}

    def applied(self, stamp):
        return stamp in self.stamps

    def send_sql(self, path, stamp):
        if self.fail_sql_after is not None:
            if self.fail_sql_after == 0:
                return False
            self.fail_sql_after -= 1
        for line in path.read_text().splitlines():
            if line.startswith("UPDATE pages SET rev="):
                new, pid, old = (int(part) for part in line.replace("UPDATE pages SET rev=", "").replace(" WHERE id=", " ")
                                 .replace(" AND rev=", " ").rstrip(";").split())
                if self.d1[pid] == old:
                    self.d1[pid] = new
        self.stamps.add(stamp)
        return True

    def upload_bundles(self, files):
        for f in files:
            held = self.objects.get(f.name)
            if held is not None and held != f.read_bytes():
                raise SystemExit("the bucket holds another bundle under one of these revisions")
            self.objects[f.name] = f.read_bytes()
        self.uploaded += [f.name for f in files]

    def send_shards(self):
        unsent = self.out / "media" / "unsent"
        count = len(set(unsent.read_text().split())) if unsent.exists() else 0
        unsent.unlink(missing_ok=True)
        self.sent_shards += count
        return count

    def pack_sizes(self):
        return {name: len(blob) for name, blob in self.bucket.items()}

    def delete_packs(self, objects):
        self.deleted += objects
        for obj in objects:
            del self.bucket[obj]


def test_rewrite_strips_only_on_hosted_pages_and_moves_pointers_anywhere(reclaim):
    cut = {"cut": 1, "image": url("5"), "image_place": ["packs/old.bin", 7, 9], "context_image": url("6")}
    hosted = {"rev": 3, "page": HOSTED, "crops": [
        crop(0, "1", "2", cuts=[cut], encodings=[{"image": url("7")}]),
        crop(1, "3", "4", source_scale=[0, 1]),
        crop(2, "8", "9", record_place=["packs/rec.bin", 0, 5]),
    ]}
    updated, stripped = reclaim.rewrite_bundle(hosted)
    assert stripped == {key("2"), key("6")}
    first, scaled, corpus = updated["crops"]
    assert updated["rev"] == 4 and first["context_basis"] == "page_photo"
    assert not {"context_image", "context_box", "context_image_place"} & set(first)
    assert first["cuts"] == [{"cut": 1, "image": url("5"), "image_place": ["packs/old.bin", 7, 9]}]
    assert first["encodings"] == [{"image": url("7")}]
    assert scaled == hosted["crops"][1] and corpus == hosted["crops"][2]

    iiif = {"rev": 1, "page": IIIF, "crops": [crop(0, "1", "2", cuts=[cut])]}
    assert reclaim.rewrite_bundle(iiif) == (None, set())

    def place_of(k, place):
        return ("packs/new.bin", 40, place[2]) if k in (key("1"), key("5")) else None

    moved, stripped = reclaim.rewrite_bundle(iiif, place_of)
    assert stripped == set() and moved["rev"] == 2
    assert moved["crops"][0]["image_place"] == ["packs/new.bin", 40, 100]
    assert moved["crops"][0]["cuts"][0]["image_place"] == ["packs/new.bin", 40, 9]
    assert moved["crops"][0]["context_image"] == url("2")
    assert iiif["crops"][0]["image_place"] == ["packs/old.bin", 0, 100]


def test_missing_bundle_stops_before_anything_is_read(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    store.page(1, 2, HOSTED, [])
    store.db.execute("INSERT INTO pages VALUES(2, 5), (3, 0)")
    store.db.commit()
    with pytest.raises(FileNotFoundError, match="2-5.json.gz"):
        next(reclaim.iter_live_page_bundles(store.out / "atlas.sqlite", store.out / "pages"))


def test_audit_keeps_a_context_another_bundle_or_a_corpus_record_names(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    record = json.dumps({"id": "r", "context_image": url("c")}).encode()
    store.page(1, 1, HOSTED, [crop(0, "1", "a"), crop(1, "2", "b"), crop(2, "3", "c")])
    store.page(2, 1, IIIF, [crop(0, "4", "b"), {"slot": 1, "id": "r", "record_place": ["packs/rec.bin", 0, len(record)]}])
    dead, counts = reclaim.audit(store.out / "atlas.sqlite", store.out / "pages", None)
    assert dead == {key("a"), key("c")} and counts["records_read"] == 0 and counts["records"] == 1
    dead, counts = reclaim.audit(store.out / "atlas.sqlite", store.out / "pages", lambda obj, off, size: record)
    assert dead == {key("a")} and counts["still_named"] == 2


def test_only_packs_holding_dead_keys_are_chosen(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    store.pack("packs/mixed.bin", {"1": b"x" * 100, "a": b"y" * 1000})
    store.pack("packs/alldead.bin", {"b": b"y" * 1000})
    store.pack("packs/clean.bin", {"2": b"x" * 100})
    sizes = store.pack_sizes() | {"packs/records.bin": 5000, "packs/unmapped.bin": 9000}
    usage = reclaim.pack_usage(reclaim.iter_shards(store.out / "media"), {key("a"), key("b")}, sizes)
    assert set(usage) == {"packs/mixed.bin", "packs/alldead.bin"}
    dead, compact = reclaim.choose_packs(usage, min_waste_ratio=0.3, min_waste_bytes=500)
    assert [s.obj for s in dead] == ["packs/alldead.bin"] and [s.obj for s in compact] == ["packs/mixed.bin"]
    assert reclaim.choose_packs(usage, min_waste_ratio=0.95, min_waste_bytes=500)[1] == []


def test_plan_takes_dead_keys_no_live_bundle_or_record_names(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    store.pack("packs/mixed.bin", {"1": b"x" * 100, "a": b"y" * 1000})
    store.pack("packs/clean.bin", {"b": b"y" * 1000})
    store.page(1, 1, IIIF, [crop(0, "1", None), crop(1, "b", "b", pack="packs/clean.bin")])
    keys = tmp_path / "keys.txt"
    keys.write_text(key("a") + "\n" + key("b") + "\n")
    sizes = tmp_path / "sizes.txt"
    sizes.write_text("".join(f"{name.removeprefix('packs/')} {len(blob)}\n" for name, blob in store.bucket.items()))
    records = tmp_path / "records"
    records.mkdir()
    assert reclaim._cmd_plan(store.args(apply=True, pack_sizes=str(sizes), records_dir=str(records),
                                        dead_keys_file=str(keys))) == 0
    plan = json.loads((store.work / "plan.json").read_text())
    assert plan["compact"] == ["packs/mixed.bin"] and plan["dead"] == []
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a")]
    with pytest.raises(SystemExit, match="--records-dir"):
        reclaim._cmd_plan(store.args(apply=False, pack_sizes=str(sizes), dead_keys_file=str(keys)))


def test_retired_pack_waits_for_the_prune_the_hold_and_every_pointer(reclaim):
    now = 1_700_000_000.0
    retired = [{"object": "packs/a.bin", "pruned_at": None}, {"object": "packs/b.bin", "pruned_at": now - 3600},
               {"object": "packs/c.bin", "pruned_at": now - 26 * 3600}, {"object": "packs/d.bin", "pruned_at": now - 26 * 3600},
               {"object": "packs/e.bin", "pruned_at": now - 26 * 3600, "deleted_at": now}]
    deletable, blocked = reclaim.check_retire_ready(retired, {"packs/d.bin"}, now=now)
    assert deletable == ["packs/c.bin"]
    assert [obj for obj, _reason in blocked] == ["packs/a.bin", "packs/b.bin", "packs/d.bin"]


def test_stages_end_to_end(reclaim, tmp_path, monkeypatch):
    store = Store(reclaim, tmp_path)
    crop_bytes, context_bytes, photo_bytes = b"c" * 100, b"x" * 1000, b"p" * 300
    store.pack("packs/old.bin", {"1": crop_bytes, "a": context_bytes, "3": crop_bytes, "b": context_bytes})
    store.pack("packs/alldead.bin", {"c": context_bytes})
    store.pack("packs/clean.bin", {"f": photo_bytes, "4": crop_bytes, "d": context_bytes})
    store.page(1, 4, HOSTED, [crop(0, "1", "a"), crop(1, "3", "c", pack="packs/alldead.bin")])
    store.page(2, 1, IIIF, [crop(0, "3", "b"), crop(1, "4", "d", pack="packs/clean.bin")])
    store.page(3, 2, IIIF, [crop(0, "4", None, pack="packs/clean.bin")])
    sizes = tmp_path / "sizes.txt"
    sizes.write_text("".join(f"{name.removeprefix('packs/')} {len(blob)}\n" for name, blob in store.bucket.items()))

    assert reclaim._cmd_plan(store.args(apply=True, pack_sizes=str(sizes))) == 0
    plan = json.loads((store.work / "plan.json").read_text())
    assert plan["dead"] == ["packs/alldead.bin"] and plan["compact"] == ["packs/old.bin"]
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a"), key("c")]

    # Compaction reads the bucket through a folder here; nothing shared changes.
    packs = tmp_path / "bucket"
    (packs / "packs").mkdir(parents=True)
    for name, blob in store.bucket.items():
        (packs / name).write_bytes(blob)
    assert reclaim._cmd_compact(store.args(media_dir=str(store.out / "media"), packs_dir=str(packs), upload=False,
                                           max_pack_bytes=1 << 20)) == 0
    (new_pack, new_size), = json.loads((store.work / "new-packs.json").read_text()).items()
    assert new_size == 100 + 100 + 1000  # both crops and the context the IIIF page still shows
    assert store.place("1")[0] == "packs/old.bin"

    with pytest.raises(SystemExit, match="missing or short"):
        reclaim._cmd_switch(store.args(), site=store)
    store.bucket[new_pack] = (store.work / "packs" / new_pack.removeprefix("packs/")).read_bytes()

    assert reclaim._cmd_switch(store.args(), site=store) == 0
    assert store.d1 == {1: 5, 2: 2, 3: 2} and store.uploaded == ["1-5.json.gz", "2-2.json.gz"]
    assert store.db.execute("SELECT id, rev FROM pages ORDER BY id").fetchall() == [(1, 5), (2, 2), (3, 2)]
    first, second = store.bundle(1)["crops"]
    assert "context_image" not in first and first["context_basis"] == "page_photo"
    assert first["image_place"][0] == new_pack and store.read(*first["image_place"]) == crop_bytes
    # The crop whose pointer named the all-dead pack follows the image map to where its image is.
    assert second["image_place"] == list(store.place("3")[:3]) and second["image_place"][0] == new_pack
    kept = store.bundle(2)["crops"][0]
    assert kept["context_image"] == url("b") and store.read(*kept["context_image_place"]) == context_bytes
    assert store.place("a")[0] == "packs/old.bin"  # cached entries still find the context
    assert store.sent_shards > 0 and not (store.out / "media" / "unsent").exists()

    # A second switch finds nothing to do and writes nothing to D1.
    stamps = set(store.stamps)
    assert reclaim._cmd_switch(store.args(), site=store) == 0
    assert store.stamps == stamps and store.d1[1] == 5

    with pytest.raises(SystemExit, match="another"):
        reclaim._cmd_prune(store.args(records_dir=str(packs)), site=store)
    state = json.loads((store.work / "state.json").read_text())
    state["switched_at"] -= 25 * 3600
    (store.work / "state.json").write_text(json.dumps(state))
    assert reclaim._cmd_prune(store.args(records_dir=str(packs)), site=store) == 0
    assert store.place("a") is None and store.place("c") is None and store.place("b")[0] == new_pack

    assert reclaim._cmd_delete(store.args(), site=store) == 0
    assert store.deleted == []
    retired = json.loads((store.work / "retired.json").read_text())
    for item in retired:
        item["pruned_at"] = time.time() - 26 * 3600
    (store.work / "retired.json").write_text(json.dumps(retired))
    state["switched_at"] = time.time() - 3600
    (store.work / "state.json").write_text(json.dumps(state))
    with pytest.raises(SystemExit, match="last switch"):
        reclaim._cmd_delete(store.args(), site=store)
    state["switched_at"] = time.time() - 60 * 3600
    (store.work / "state.json").write_text(json.dumps(state))
    assert reclaim._cmd_delete(store.args(), site=store) == 0
    assert sorted(store.deleted) == ["packs/alldead.bin", "packs/old.bin"]
    assert set(store.bucket) == {"packs/clean.bin", new_pack}
    for ch, raw in (("1", crop_bytes), ("3", crop_bytes), ("b", context_bytes), ("4", crop_bytes), ("f", photo_bytes)):
        assert store.read(*store.place(ch)[:3]) == raw


def hosted_store(reclaim, tmp_path, pages: int) -> Store:
    store = Store(reclaim, tmp_path)
    store.pack("packs/old.bin", {"1": b"c" * 100, "a": b"x" * 1000})
    for pid in range(1, pages + 1):
        store.page(pid, 1, HOSTED, [crop(0, "1", "a")])
    store.work.mkdir(parents=True)
    (store.work / "plan.json").write_text(json.dumps({"dead": [], "compact": [], "sizes": {}}))
    return store


def test_switch_stopped_between_parts_finishes_on_the_next_run(reclaim, tmp_path, monkeypatch):
    store = hosted_store(reclaim, tmp_path, 5)
    send = reclaim.send_page_revisions
    monkeypatch.setattr(reclaim, "send_page_revisions", lambda *a, **k: send(*a, chunk=2, **k))
    store.fail_sql_after = 1
    with pytest.raises(SystemExit, match="did not apply"):
        reclaim._cmd_switch(store.args(), site=store)
    assert store.d1 == {1: 2, 2: 2, 3: 1, 4: 1, 5: 1}
    assert dict(store.db.execute("SELECT id, rev FROM pages")) == store.d1  # the local copy follows each part

    store.fail_sql_after = None
    assert reclaim._cmd_switch(store.args(), site=store) == 0
    assert store.d1 == {pid: 2 for pid in range(1, 6)} == dict(store.db.execute("SELECT id, rev FROM pages"))


def test_switch_takes_from_d1_what_a_stop_left_out_of_the_local_copy(reclaim, tmp_path):
    store = hosted_store(reclaim, tmp_path, 2)
    stripped, _keys = reclaim.rewrite_bundle(store.bundle(1))
    (store.out / "pages" / "1-2.json.gz").write_bytes(reclaim.encode_bundle(stripped))
    store.d1[1] = 2  # D1 took the row, then the run died
    (store.work / "switch-rows.jsonl").write_text("[1, 1, 2]\n")
    assert reclaim._cmd_switch(store.args(), site=store) == 0
    assert store.d1 == {1: 2, 2: 2} == dict(store.db.execute("SELECT id, rev FROM pages"))
    assert store.uploaded == ["2-2.json.gz"]


def test_switch_refuses_beside_an_unfinished_publish_or_another_revision(reclaim, tmp_path):
    store = hosted_store(reclaim, tmp_path, 2)
    mirror = sqlite3.connect(store.out / "mirror.sqlite")
    mirror.execute("CREATE TABLE pending(run TEXT PRIMARY KEY)")
    mirror.execute("INSERT INTO pending VALUES('20261218-run')")
    mirror.commit()
    with pytest.raises(SystemExit, match="unfinished"):
        reclaim._cmd_switch(store.args(), site=store)
    mirror.execute("DELETE FROM pending")
    mirror.commit()

    store.d1[2] = 7
    with pytest.raises(SystemExit, match="another revision"):
        reclaim._cmd_switch(store.args(), site=store)
    assert store.uploaded == [] and store.d1[1] == 1

    store.d1[2] = 1
    store.objects["1-2.json.gz"] = b"a publish put this here"
    with pytest.raises(SystemExit, match="another bundle"):
        reclaim._cmd_switch(store.args(), site=store)
    assert store.d1 == {1: 1, 2: 1}


def test_switch_checks_new_packs_by_what_the_moves_need(reclaim, tmp_path):
    store = hosted_store(reclaim, tmp_path, 1)
    (store.work / "plan.json").write_text(json.dumps({"dead": [], "compact": ["packs/old.bin"], "sizes": {}}))
    move = {"key": key("1"), "old": "packs/old.bin", "new": "packs/new.bin", "offset": 0, "size": 100, "type": None}
    (store.work / "moves.jsonl").write_text(json.dumps(move) + "\n")  # no new-packs.json: the compaction stopped
    with pytest.raises(SystemExit, match="missing or short"):
        reclaim._cmd_switch(store.args(), site=store)
    assert store.uploaded == [] and store.place("1")[0] == "packs/old.bin"


def test_legacy_packs_and_content_types_survive(reclaim, tmp_path):
    media = tmp_path / "media"
    one, two, dead = ("111" + ch * 61 for ch in "12a")
    shard = {"objects": ["pack-0002.bin", "packs/old.bin"],
             "keys": {one[3:]: [0, 0, 100], two[3:]: [1, 0, 100, "image/png"], dead[3:]: [1, 100, 1000]}}
    reclaim.write_shard(media, "111", shard, queue_unsent=False)
    usage = reclaim.pack_usage(reclaim.iter_shards(media), {dead}, {"packs/old.bin": 1100})
    assert set(usage) == {"packs/old.bin"}
    move = {"key": two, "old": "packs/old.bin", "new": "packs/new.bin", "offset": 5, "size": 100, "type": "image/png"}
    assert reclaim.repoint_shards(media, {two: move})[1:] == (1, 0)
    reclaim.prune_keys(media, [dead], apply=True)
    after = reclaim.read_shard(media, "111")
    assert reclaim.shard_place(after, one[3:]) == ("pack-0002.bin", 0, 100, None)
    assert reclaim.shard_place(after, two[3:]) == ("packs/new.bin", 5, 100, "image/png")
    assert dead[3:] not in after["keys"] and after["objects"] == ["pack-0002.bin", "packs/new.bin"]


def test_a_switch_that_stops_before_sending_its_shards_still_starts_the_hold(reclaim, tmp_path):
    store = hosted_store(reclaim, tmp_path, 1)
    (store.work / "plan.json").write_text(json.dumps({"dead": [], "compact": ["packs/old.bin"], "sizes": {}}))
    move = {"key": key("1"), "old": "packs/old.bin", "new": "packs/new.bin", "offset": 0, "size": 100, "type": None}
    (store.work / "moves.jsonl").write_text(json.dumps(move) + "\n")
    store.bucket["packs/new.bin"] = b"c" * 100
    store.send_shards = lambda: (_ for _ in ()).throw(SystemExit("upload to v3/media/ failed"))
    before = time.time()
    with pytest.raises(SystemExit, match="v3/media"):
        reclaim._cmd_switch(store.args(), site=store)
    assert json.loads((store.work / "state.json").read_text())["switched_at"] >= before
    assert (store.out / "media" / "unsent").exists() and store.place("1")[0] == "packs/new.bin"


def test_prune_goes_on_past_pages_published_since_the_switch_and_keeps_what_they_name(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    store.pack("packs/old.bin", {"1": b"c" * 100, "a": b"x" * 1000, "b": b"x" * 1000})
    store.pack("packs/new.bin", {"2": b"c" * 100, "d": b"x" * 1000})
    store.page(1, 1, HOSTED, [crop(0, "1", None)])
    # Since the switch: one page brings a new context, another names a planned one again.
    store.page(2, 1, HOSTED, [crop(0, "2", "d", pack="packs/new.bin")])
    store.page(3, 1, HOSTED, [crop(0, "2", "b", pack="packs/new.bin")])
    store.work.mkdir(parents=True, exist_ok=True)
    (store.work / "plan.json").write_text(json.dumps({"dead": [], "compact": ["packs/old.bin"], "sizes": {}}))
    (store.work / "dead-keys.txt").write_text(f"{key('a')}\n{key('b')}\n")
    (store.work / "state.json").write_text(json.dumps({"switched_at": time.time() - 25 * 3600}))
    assert reclaim._cmd_prune(store.args(records_dir=str(tmp_path)), site=store) == 0
    assert store.place("a") is None
    assert store.place("b")[0] == "packs/old.bin" and store.place("d")[0] == "packs/new.bin"
    # The pack that holds the kept context is named, so no delete takes it.
    named = reclaim.referenced_packs(store.out / "media", store.out / "atlas.sqlite", store.out / "pages")
    assert "packs/old.bin" in named


def test_a_context_a_review_names_keeps_its_address(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    seen, unseen = b"s" * 1000, b"u" * 1000
    store.pack("packs/old.bin", {"1": b"c" * 100, "a": unseen, "b": seen})
    store.page(1, 1, HOSTED, [crop(0, "1", "a"), crop(1, "1", "b")])
    sizes = tmp_path / "sizes.txt"
    sizes.write_text("old.bin 2100\n")
    packs = tmp_path / "bucket"
    (packs / "packs").mkdir(parents=True)
    (packs / "packs" / "old.bin").write_bytes(store.bucket["packs/old.bin"])
    copy = {"media_dir": str(store.out / "media"), "packs_dir": str(packs), "upload": False, "max_pack_bytes": 1 << 20, "max_kept_ratio": 0.5}

    def upload() -> None:
        for path in (store.work / "packs").glob("*.bin"):
            store.bucket[f"packs/{path.name}"] = path.read_bytes()

    def later(name: str, field: str) -> None:
        state = json.loads((store.work / name).read_text())
        for item in state if isinstance(state, list) else [state]:
            item[field] -= 60 * 3600
        (store.work / name).write_text(json.dumps(state))

    assert reclaim._cmd_plan(store.args(pack_sizes=str(sizes))) == 0
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a"), key("b")]
    assert reclaim._cmd_compact(store.args(**copy)) == 0
    upload()
    assert reclaim._cmd_switch(store.args(), site=store) == 0

    # The plan was made, and then a review that names one of its contexts is read.
    store.review("evidence", "b")
    # Where much of a pack is in use, the pack stays whole and nothing in it is planned any more.
    before = (store.work / "dead-keys.txt").read_text()
    assert reclaim._cmd_keep(store.args(**(copy | {"max_kept_ratio": 0.25}))) == 0
    assert (store.work / "dead-keys.txt").read_text() == ""
    (store.work / "dead-keys.txt").write_text(before)
    assert reclaim._cmd_keep(store.args(**copy)) == 0
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a")]
    upload()
    assert reclaim._cmd_switch(store.args(), site=store) == 0
    assert store.place("b")[0] not in ("packs/old.bin", None) and store.read(*store.place("b")[:3]) == seen
    later("state.json", "switched_at")
    assert reclaim._cmd_prune(store.args(records_dir=str(packs)), site=store) == 0
    later("retired.json", "pruned_at")
    assert reclaim._cmd_delete(store.args(), site=store) == 0
    assert store.deleted == ["packs/old.bin"] and store.place("a") is None
    assert store.read(*store.place("b")[:3]) == seen and store.read(*store.place("1")[:3]) == b"c" * 100


def test_plan_and_prune_leave_a_reviewed_context_alone(reclaim, tmp_path):
    store = Store(reclaim, tmp_path)
    store.pack("packs/old.bin", {"1": b"c" * 100, "a": b"x" * 1000, "b": b"x" * 1000})
    store.page(1, 1, HOSTED, [crop(0, "1", "a"), crop(1, "1", "b")])
    store.review("legacy", "b")
    sizes = tmp_path / "sizes.txt"
    sizes.write_text("old.bin 2100\n")
    assert reclaim._cmd_plan(store.args(pack_sizes=str(sizes))) == 0
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a")]
    # A review saved after the plan still protects what it names.
    store.review("evidence", "a")
    (store.work / "state.json").write_text(json.dumps({"switched_at": time.time() - 25 * 3600}))
    assert reclaim._cmd_prune(store.args(records_dir=str(tmp_path)), site=store) == 0
    assert store.place("a")[0] == "packs/old.bin"
    # A prune broke off before it sent the map, and what it took out is named by now.
    reclaim.prune_keys(store.out / "media", [key("a")], apply=True)
    with pytest.raises(SystemExit, match="already lacks 1 images"):
        reclaim._cmd_prune(store.args(records_dir=str(tmp_path)), site=store)
    # The prune has begun: what a review names may be out of the map, so nothing is copied any more.
    with pytest.raises(SystemExit, match="already began"):
        reclaim._cmd_keep(store.args())
    with pytest.raises(SystemExit, match="reviews"):
        reclaim._cmd_prune(store.args(records_dir=str(tmp_path), reviews_dir=None), site=store)


def test_an_image_another_site_shows_is_neither_planned_nor_deleted(reclaim, tmp_path, monkeypatch):
    store = Store(reclaim, tmp_path)
    store.pack("packs/old.bin", {"1": b"c" * 100, "a": b"x" * 1000, "b": b"x" * 1000})
    store.page(1, 1, HOSTED, [crop(0, "1", "a"), crop(1, "1", "b")])
    (tmp_path / "sizes.txt").write_text("old.bin 2100\n")
    monkeypatch.setattr(reclaim, "shown_elsewhere", lambda: {"dictionary": shown("b")})
    assert reclaim._cmd_plan(store.args(pack_sizes=str(tmp_path / "sizes.txt"))) == 0
    assert (store.work / "dead-keys.txt").read_text().split() == [key("a")]
    monkeypatch.setattr(reclaim, "shown_elsewhere", lambda: {"dictionary": shown("b", "9")})
    with pytest.raises(SystemExit, match="lacks images another site shows: dictionary 1"):
        reclaim._cmd_delete(store.args(), site=store)


def test_deleting_stops_between_batches_when_another_list_goes_live(reclaim, tmp_path, monkeypatch):
    store = Store(reclaim, tmp_path)
    store.page(1, 1, HOSTED, [])
    for ch in "abc":
        store.bucket[f"packs/{ch}.bin"] = b"x"
    store.work.mkdir(parents=True, exist_ok=True)
    pruned = {"size": 1, "pruned_at": time.time() - 26 * 3600, "deleted_at": None}
    (store.work / "retired.json").write_text(json.dumps([{"object": f"packs/{ch}.bin", **pruned} for ch in "abc"]))
    looks = []

    def check(_shown):
        looks.append(1)
        if len(looks) == 2:
            raise SystemExit("another list")

    monkeypatch.setattr(reclaim, "DELETE_BATCH", 2)
    monkeypatch.setattr(reclaim, "check_current", check)
    with pytest.raises(SystemExit, match="another list"):
        reclaim._cmd_delete(store.args(), site=store)
    assert store.deleted == ["packs/a.bin", "packs/b.bin"]
    done = [item["deleted_at"] is not None for item in json.loads((store.work / "retired.json").read_text())]
    assert done == [True, True, False]


def test_only_known_tools_delete_from_the_bucket():
    """A new tool that deletes is added here with what it deletes; one that can delete a pack calls
    `shown_elsewhere` first. `publish.py` deletes nothing, but takes withdrawn images out of the image map."""
    root = Path(__file__).parents[1]
    deletes = re.compile(r"""["'](?:delete|deletefile|purge|move|moveto)["'],|rclone (?:delete|deletefile|purge|move)|delete_object""")
    found = {str(path.relative_to(root)) for folder in ("scripts", "src") for path in (root / folder).rglob("*")
             if path.suffix in {".py", ".sh", ".mjs", ".ts"} and deletes.search(path.read_text(errors="replace"))}
    assert found == {
        "scripts/atlas3/reclaim_context_packs.py",  # images and packs, behind the guard
        "scripts/atlas3/answers.py",  # superseded answer lists, v3/pub/
        "scripts/atlas3/crop_facts.py",  # superseded crop facts
        "scripts/atlas3/reference.py",  # superseded reference entries, v3/reference/
        "scripts/atlas3/rubies.py",  # superseded rubies, v3/rubies/
        "scripts/export_atlas_index.py",  # old dated index files, datasets/atlas/
        "src/glyph_atlas/similar_sync.py",  # superseded similarity lists, similar/
    }
