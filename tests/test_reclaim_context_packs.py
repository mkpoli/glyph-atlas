"""Tests for scripts/atlas3/reclaim_context_packs.py."""
from __future__ import annotations

import argparse
import gzip
import importlib
import json
import sqlite3
import time
from pathlib import Path

import pytest


@pytest.fixture
def reclaim(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts/atlas3").resolve()))
    return importlib.import_module("reclaim_context_packs")


def key(ch: str) -> str:
    return ch * 64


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
        self.sent_shards = 0
        self.deleted: list[str] = []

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
                "min_waste_ratio": 0.3, "min_waste_bytes": 500, "remote": "r2:none"}
        return argparse.Namespace(**(base | more))

    # Site
    def page_revisions(self, ids):
        return {pid: self.d1[pid] for pid in ids if pid in self.d1}

    def applied(self, stamp):
        return stamp in self.stamps

    def send_sql(self, path, stamp):
        for line in path.read_text().splitlines():
            if line.startswith("UPDATE pages SET rev="):
                new, pid, old = (int(part) for part in line.replace("UPDATE pages SET rev=", "").replace(" WHERE id=", " ")
                                 .replace(" AND rev=", " ").rstrip(";").split())
                if self.d1[pid] == old:
                    self.d1[pid] = new
        self.stamps.add(stamp)
        return True

    def upload_bundles(self, files):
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
    assert reclaim._cmd_delete(store.args(), site=store) == 0
    assert sorted(store.deleted) == ["packs/alldead.bin", "packs/old.bin"]
    assert set(store.bucket) == {"packs/clean.bin", new_pack}
    for ch, raw in (("1", crop_bytes), ("3", crop_bytes), ("b", context_bytes), ("4", crop_bytes), ("f", photo_bytes)):
        assert store.read(*store.place(ch)[:3]) == raw
