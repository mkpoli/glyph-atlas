"""Tests for scripts/atlas3/copy_plan.py and the part of scripts/copy_packs.py that follows its plan."""
import gzip
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / folder) for folder in ("scripts/atlas3", "scripts")]

import copy_packs
import copy_plan


def key(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def pack(name: str) -> str:
    return f"packs/{key(name)}.bin"


class Site:
    """Packs of ten-byte pictures, an image map over them, and one page bundle."""

    def __init__(self, root: Path, packs: dict[str, list[str]], shown: list[str]):
        self.root, self.raw, shards = root, {}, {}
        for folder in ("v3/media", "v3/pages", "v3/review-evidence"):
            (root / folder).mkdir(parents=True)
        for name, pictures in packs.items():
            self.raw[pack(name)] = b"".join(f"{picture:<10}".encode() for picture in pictures)
            for at, picture in enumerate(pictures):
                shard = shards.setdefault(key(picture)[:3], {"objects": [], "keys": {}})
                if pack(name) not in shard["objects"]:
                    shard["objects"].append(pack(name))
                shard["keys"][key(picture)[3:]] = [shard["objects"].index(pack(name)), at * 10, 10]
        for prefix, shard in shards.items():
            self.write(f"v3/media/{prefix}.json.gz", shard)
        record = json.dumps({"image": f"/atlas/media/{key('recorded')}.webp"}).encode()
        self.raw[pack("records")] = b"...." + record
        self.bundle("7-3", shown, [[pack("records"), 4, len(record)]])
        self.write("packs.json", {name: len(raw) for name, raw in self.raw.items()}, packed=False)

    def write(self, name: str, value, *, packed: bool = True) -> None:
        raw = json.dumps(value).encode()
        (self.root / name).write_bytes(gzip.compress(raw) if packed else raw)

    def bundle(self, name: str, shown: list[str], records: list) -> None:
        crops = [{"image": f"/atlas/media/{key(p)}.webp", "image_place": [pack("pictures have places too"), 0, 1]} for p in shown]
        self.write(f"v3/pages/{name}.json.gz", {"crops": crops + [{"record_place": place} for place in records]})


@pytest.fixture
def run(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(copy_plan.outside_uses, "SITES", {})

    def plan(site: Site, *args: str) -> tuple[dict, dict, set]:
        out = tmp_path / "plan.sqlite"
        copy_plan.main(["plan", str(site.root), str(out), *args], read=site.raw.__getitem__)
        report = json.loads(capsys.readouterr().out.split("\n", 1)[1])
        db = sqlite3.connect(out)
        return report, dict(db.execute("SELECT pack, becomes FROM packs")), {k for k, in db.execute("SELECT key FROM entries")}
    return plan


def lines(path: Path, *values: str) -> str:
    path.write_text("\n".join(values))
    return str(path)


def test_leaves_out_writes_anew_and_copies_whole(run, tmp_path):
    site = Site(tmp_path / "site", {"gone": ["a", "b"], "mixed": ["c", "recorded", "d"], "used": ["e"]}, ["c", "e"])
    report, becomes, entries = run(site)
    assert becomes == {pack("gone"): "left", pack("mixed"): "anew", pack("used"): "whole", pack("records"): "whole"}
    assert entries == {key("c"), key("recorded")}
    assert report["left_out_bytes"] == 30
    assert {row["key"] for row in report["sample"]} == {key("a"), key("b"), key("d")}


def test_what_a_review_saw_is_kept(run, tmp_path):
    site = Site(tmp_path / "site", {"seen": ["a"]}, ["x"])
    site.write("v3/review-evidence/1.json.gz", {"context_image": f"/atlas/media/{key('a')}.webp"})
    assert run(site)[1][pack("seen")] == "whole"


def test_little_waste_is_copied_along(run, tmp_path):
    pictures = [str(n) for n in range(10)]
    site = Site(tmp_path / "site", {"nearly": pictures}, pictures[1:])
    assert run(site)[1][pack("nearly")] == "whole"
    assert run(site, "--share", "0.1")[1][pack("nearly")] == "anew"


def test_bytes_the_map_names_no_more_are_waste(run, tmp_path):
    site = Site(tmp_path / "site", {"pruned": ["a"]}, ["a"])
    sizes = json.loads((site.root / "packs.json").read_text())
    site.write("packs.json", sizes | {pack("pruned"): 100}, packed=False)
    report, becomes, entries = run(site)
    assert becomes[pack("pruned")] == "anew" and entries == {key("a")}
    assert report["left_out_bytes"] == 90


def test_lists_keep_pictures_and_hold_packs(run, tmp_path):
    site = Site(tmp_path / "site", {"gone": ["a", "b"], "waits": ["c"]}, ["x"])
    site.raw[pack("unknown")] = site.raw[pack("old")] = b"?"
    site.write("packs.json", {name: len(raw) for name, raw in site.raw.items()}, packed=False)
    report, becomes, entries = run(site, "--keep", lines(tmp_path / "keep.txt", key("a")[:16]),
                                   "--hold", lines(tmp_path / "hold.txt", pack("waits")), "--drop", lines(tmp_path / "drop.txt", pack("old"), pack("waits")))
    assert becomes == {pack("gone"): "anew", pack("waits"): "whole", pack("unknown"): "whole", pack("old"): "left", pack("records"): "whole"}
    assert entries == {key("a")}
    assert report["checked"]["keep.txt"] == {"listed": 1, "held": 1, "left_out": 0}
    assert report["checked"]["hold.txt"] == {"listed": 1, "held": 1, "left_out": 0}


def test_another_site_shows_it(run, tmp_path, monkeypatch):
    site = Site(tmp_path / "site", {"theirs": ["a"]}, ["x"])
    monkeypatch.setattr(copy_plan.outside_uses, "SITES", {"other": "https://example.org/"})
    monkeypatch.setattr(copy_plan.outside_uses, "read_list", lambda *_: copy_plan.outside_uses.Shown({key("a")}, "", {}))
    assert run(site)[1][pack("theirs")] == "whole"

    def missing(*_):
        raise copy_plan.outside_uses.NoList("other: no list")
    monkeypatch.setattr(copy_plan.outside_uses, "read_list", missing)
    with pytest.raises(SystemExit, match="no list"):
        run(site)


def test_the_check_reads_the_plan_alone(tmp_path):
    site = Site(tmp_path / "site", {"gone": ["a"], "mixed": ["b", "c"]}, ["b"])
    out = tmp_path / "plan.sqlite"
    copy_plan.plan(site.root / "v3/media", out, np.array(copy_plan.short([key("b")]), np.uint64), {}, set(), set(), set())
    asked = np.sort(np.array(copy_plan.short([key(c) for c in "abc"]), np.uint64))
    found = copy_plan.check(site.root / "v3/media", out, {"all": asked}, {"packs": {pack("gone"), pack("elsewhere")}})
    assert found == {"all": {"listed": 3, "held": 3, "left_out": 2}, "packs": {"listed": 2, "held": 1, "left_out": 1}}


def test_a_folder_without_records_is_refused(tmp_path):
    (tmp_path / "v3/media").mkdir(parents=True)
    with pytest.raises(SystemExit, match="run fetch first"):
        copy_plan.main(["plan", str(tmp_path), str(tmp_path / "plan.sqlite")])


def test_every_bundle_replaced_lately_counts():
    now = datetime(2027, 1, 2, tzinfo=UTC)
    held = [(f"7-{rev}.json.gz", now - timedelta(hours=hours)) for rev, hours in ((9, 90), (10, 80), (11, 2), (12, 1))]
    assert copy_plan.newest(held, now) == ["7-10.json.gz", "7-11.json.gz", "7-12.json.gz"]


def test_the_bundle_before_counts_while_the_newest_is_fresh():
    now = datetime(2027, 1, 2, tzinfo=UTC)
    old = now - timedelta(days=9)
    held = [("1-1.json.gz", old), ("1-2.json.gz", old), ("2-9.json.gz", old), ("2-10.json.gz", now), ("notes.txt", now)]
    assert copy_plan.newest(held, now) == ["1-2.json.gz", "2-10.json.gz", "2-9.json.gz"]


class Stores:
    """Stands in for rclone over two stores."""

    def __init__(self, r2: dict[str, bytes]):
        self.held = {"r2": dict(r2), "b2": {}}

    def __call__(self, *args: str) -> str:
        if args[0] == "copyto":
            store, name = args[2].split(":", 1)
            self.held[store][name.removeprefix("glyph-atlas/")] = Path(args[1]).read_bytes()
        elif args[0] == "lsjson":
            store = args[1].split(":", 1)[0]
            return json.dumps([{"Path": n.removeprefix("packs/"), "Size": len(raw), "Hashes": {"md5": hashlib.md5(raw).hexdigest()}}
                               for n, raw in self.held[store].items() if n.startswith("packs/")])
        elif args[0] == "hashsum":
            names = Path(args[args.index("--files-from-raw") + 1]).read_text().split()
            return "".join(f"{hashlib.sha256(self.held['b2']['packs/' + n]).hexdigest()}  {n}\n" for n in names)
        elif args[1].endswith("pack-moves"):
            Path(args[2]).mkdir(parents=True, exist_ok=True)
            for name, raw in self.held["b2"].items():
                if name.startswith("pack-moves/"):
                    (Path(args[2]) / name.split("/")[1]).write_bytes(raw)
        else:
            for name in Path(args[args.index("--files-from-raw") + 1]).read_text().split():
                self.held["b2"]["packs/" + name] = self.held["r2"]["packs/" + name]
        return ""


def test_the_copy_follows_the_plan_and_goes_on(run, tmp_path, monkeypatch, capsys):
    site = Site(tmp_path / "site", {"gone": ["a"], "mixed": ["b", "c"], "other": ["d", "e"], "used": ["f"]}, ["b", "e", "f"])
    run(site)
    stores = Stores({**site.raw, pack("new since"): b"new"})
    monkeypatch.setattr(copy_packs, "rclone", stores)
    monkeypatch.setattr(copy_packs.write_anew, "__defaults__", (lambda name: site.raw["packs/" + name],))

    def copy(*args: str) -> dict:
        monkeypatch.setattr(sys, "argv", ["copy_packs.py", "--plan", str(tmp_path / "plan.sqlite"), *args])
        monkeypatch.setattr(copy_packs, "misnamed", lambda _: [])  # these packs are not named by their content
        copy_packs.main()
        return json.loads(capsys.readouterr().out)

    dry = copy("--gigabytes", "1", "--dry-run")
    assert (dry["files"], dry["left_out_packs"], dry["written_anew"], dry["written_anew_bytes"]) == (3, 1, 2, 20)
    assert not stores.held["b2"]
    # Room for the whole packs and one of those written anew, then for the rest.
    whole = sum(len(stores.held["r2"][name]) for name in (pack("used"), pack("records"), pack("new since")))
    first = copy("--gigabytes", str((whole + 15) / 1e9))
    assert (first["files"], first["written_anew"]) == (3, 1)
    second = copy("--gigabytes", "1")
    assert (second["files"], second["written_anew"], second["to_write_anew"]) == (0, 1, 1)
    assert copy("--gigabytes", "1")["to_write_anew"] == 0
    held = stores.held["b2"]
    assert pack("gone") not in held and pack("mixed") not in held
    moves = [json.loads(line) for name, raw in held.items() if name.startswith("pack-moves/") for line in gzip.decompress(raw).splitlines()]
    assert {(m["key"], m["old"]) for m in moves} == {(key("b"), pack("mixed")), (key("e"), pack("other"))}
    for move in moves:
        picture = "b" if move["key"] == key("b") else "e"
        assert held[move["new"]][move["offset"]:move["offset"] + move["size"]] == f"{picture:<10}".encode()


def test_a_move_counts_only_while_its_pack_is_whole_in_b2(tmp_path, monkeypatch):
    stores = Stores({})
    lines = [{"key": key("a"), "old": old, "new": pack("new"), "pack_size": 4, "pack_md5": "sum"} for old in (pack("old"), pack("older"))]
    stores.held["b2"]["pack-moves/x.jsonl.gz"] = gzip.compress("\n".join(map(json.dumps, lines)).encode())
    monkeypatch.setattr(copy_packs, "rclone", stores)
    name = f"{key('new')}.bin"
    assert copy_packs.held_moves(tmp_path / "moves", {}) == set()
    assert copy_packs.held_moves(tmp_path / "moves", {name: (3, "other")}) == set()
    assert copy_packs.held_moves(tmp_path / "moves", {name: (4, "sum")}) == {(key("a"), pack("old")), (key("a"), pack("older"))}


def test_a_checkout_that_cannot_be_searched_stops_the_plan(run, tmp_path):
    site = Site(tmp_path / "site", {"gone": ["a"]}, ["x"])
    with pytest.raises(SystemExit, match="cannot search"):
        run(site, "--checkout", str(tmp_path / "nowhere"))


def test_a_pack_that_is_not_what_its_name_says_stops_the_copy(monkeypatch):
    monkeypatch.setattr(copy_packs.subprocess, "run", lambda *_, **__: type("Done", (), {"stdout": b"other"}))
    with pytest.raises(RuntimeError, match="something else"):
        copy_packs.whole_pack(f"{key('a')}.bin")
    assert copy_packs.whole_pack("pack-10013.bin") == b"other"


class Folders:
    """Two stores and the union over them, as folders behind `rclone`."""

    def __init__(self, root: Path, monkeypatch):
        self.root = root
        monkeypatch.setattr(copy_plan, "rclone", self)

    def folders(self, remote: str) -> list[Path]:
        store, _, path = remote.partition(":glyph-atlas")
        return [self.root / name / path.strip("/") for name in (("r2", "b2") if store == "atlasfiles" else (store,))]

    def __call__(self, verb: str, source: str, *args: str) -> bytes:
        folders = self.folders(source)
        if verb == "cat":
            return next(folder.read_bytes() for folder in folders if folder.exists())
        files = {path.relative_to(folder): path for folder in reversed(folders) for path in folder.rglob("*") if path.is_file()}
        if verb == "lsjson":
            return json.dumps([{"Path": str(name), "Size": path.stat().st_size, "ModTime": "2026-01-01T00:00:00Z"} for name, path in files.items()]).encode()
        wanted = set(Path(args[args.index("--files-from-raw") + 1]).read_text().split()) if "--files-from-raw" in args else None
        for name, path in files.items():
            if str(name) in wanted if wanted is not None else name.parts[0] != "pages":
                (Path(args[0]) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(args[0]) / name).write_bytes(path.read_bytes())
        return b""


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """R2 with a page that shows `old`, and B2 with its newer bundle, which shows `new`."""
    site = Site(tmp_path / "r2", {"a": ["old"], "b": ["new"]}, ["old"])
    (tmp_path / "r2/packs").mkdir()
    for name, raw in site.raw.items():
        (tmp_path / "r2" / name).write_bytes(raw)
    (tmp_path / "b2/v3/pages").mkdir(parents=True)
    held = Folders(tmp_path, monkeypatch)
    site.bundle("7-4", ["new"], [])
    (tmp_path / "r2/v3/pages/7-4.json.gz").rename(tmp_path / "b2/v3/pages/7-4.json.gz")
    return held


def test_a_page_file_in_b2_alone_counts(stores, run, tmp_path, capsys):
    copy_plan.main(["fetch", str(tmp_path / "copy")])
    assert (tmp_path / "copy/bundles.txt").read_text() == "7-4.json.gz\n"
    assert set(json.loads((tmp_path / "copy/packs.json").read_text())) == {pack("a"), pack("b"), pack("records")}


def test_verify_finds_a_page_file_the_plan_did_not_read(stores, run, tmp_path, capsys):
    site = Site(tmp_path / "read", {"a": ["old"], "b": ["new"]}, ["old"])
    (site.root / "bundles.txt").write_text("7-3.json.gz\n")
    _, becomes, _ = run(site)
    assert becomes[pack("b")] == "left"
    with pytest.raises(SystemExit, match="plan again"):
        copy_plan.main(["verify", str(site.root), str(tmp_path / "plan.sqlite")])
    assert '"not read": 1' in capsys.readouterr().out


def test_verify_reads_the_records_a_new_page_file_names(stores, run, tmp_path, capsys):
    site = Site(tmp_path / "read", {"a": ["old"], "b": ["new"]}, ["old"])
    (site.root / "bundles.txt").write_text("7-3.json.gz\n")
    _, becomes, _ = run(site)
    assert becomes[pack("b")] == "left"
    # The newer page file names a record alone, and the record shows the picture.
    record = json.dumps({"image": f"/atlas/media/{key('new')}.webp"}).encode()
    (tmp_path / "b2/packs").mkdir()
    (tmp_path / "b2" / pack("later records")).write_bytes(record)
    site.bundle("7-4", [], [[pack("later records"), 0, len(record)]])
    (site.root / "v3/pages/7-4.json.gz").rename(tmp_path / "b2/v3/pages/7-4.json.gz")
    with pytest.raises(SystemExit, match="plan again"):
        copy_plan.main(["verify", str(site.root), str(tmp_path / "plan.sqlite")])
    assert '"pictures left out": 1' in capsys.readouterr().out
