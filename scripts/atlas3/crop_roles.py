"""Prepare missing structural roles from explicit crop bindings in the local Atlas mirror."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from build import OUT, PAGE
from pack_names import addressed
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from glyph_atlas.schema import UnitRole


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    page: str = Field(min_length=1)
    image: str = Field(pattern=r"^/atlas/media/[0-9a-f]{64}\.webp$")
    cut: StrictInt = Field(ge=0)
    box: tuple[StrictInt, StrictInt, StrictInt, StrictInt]
    role: UnitRole
    pack_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def valid_box(self):
        left, top, right, bottom = self.box
        if not (0 <= left < right and 0 <= top < bottom):
            raise ValueError(f"{self.id}: invalid box")
        return self

    def update(self, record: dict, page: str, cut: int) -> dict | None:
        left, top, right, bottom = self.box
        expected = {"x": left, "y": top, "w": right - left, "h": bottom - top}
        if (
            record.get("id") != self.id
            or record.get("retired")
            or page != self.page
            or record.get("image") != self.image
            or record.get("box") != expected
            or cut != self.cut
            or record.get("cut", cut) != cut
        ):
            raise ValueError(f"{self.id}: stale crop binding")
        if record.get("role") == self.role.value:
            return None
        if record.get("role") is not None:
            raise ValueError(f"{self.id}: conflicting role")
        return {**record, "role": self.role.value}


def read_record(packs: Path, place: list, verified: dict[str, str], expected: str | None) -> dict:
    if not isinstance(place, list) or len(place) != 3:
        raise ValueError(f"invalid record location {place}")
    name, offset, size = place
    if (
        not isinstance(name, str)
        or not (addressed(name) or re.fullmatch(r"(?:corpus|pack)-[0-9]{4,}\.bin", name))
        or type(offset) is not int
        or type(size) is not int
        or offset < 0
        or size <= 0
    ):
        raise ValueError(f"invalid record location {place}")
    path = packs / Path(name).name
    if addressed(name):
        if expected is not None and expected != path.stem:
            raise ValueError(f"conflicting digest for {name}")
        expected = path.stem
    if expected is None:
        raise ValueError(f"{name}: numbered pack requires pack_sha256")
    with path.open("rb") as source:
        if name not in verified:
            verified[name] = hashlib.file_digest(source, "sha256").hexdigest()
        if verified[name] != expected:
            raise ValueError(f"wrong digest for {name}")
        if offset + size > path.stat().st_size:
            raise ValueError(f"record outside {name}")
        source.seek(offset)
        record = json.loads(source.read(size))
        if not isinstance(record, dict) or not isinstance(record.get("source"), dict):
            raise TypeError(f"invalid record in {name}")
        return record


def prepare(out: Path, manifest: Path, packs: Path, output: Path) -> tuple[int, int]:
    from pack_corpus_images import AddressedPacks

    def database(name):
        return closing(sqlite3.connect((out / name).resolve().as_uri() + "?mode=ro", uri=True))

    @lru_cache(maxsize=8)
    def entries(pid, rev, key):
        with gzip.open(out / "pages" / f"{pid}-{rev}.json.gz") as f:
            bundle = json.load(f)
        slots = {item["slot"]: item for item in bundle["crops"]}
        if bundle["key"] != key or bundle["rev"] != rev or len(slots) != len(bundle["crops"]):
            raise ValueError(f"inconsistent page {pid}")
        return slots

    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    seen, verified, local = set(), {}, []
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        records = AddressedPacks(stage)
        with database("mirror.sqlite") as ids, database("atlas.sqlite") as atlas, manifest.open() as rows:
            for line in rows:
                binding = Binding.model_validate_json(line)
                uid = binding.id
                if uid in seen:
                    raise ValueError(f"{uid}: duplicate crop")
                seen.add(uid)
                found = ids.execute("SELECT id FROM ids WHERE text=?", (uid,)).fetchone()
                if not found:
                    raise ValueError(f"{uid}: unknown crop")
                cid = found[0]
                pid, slot = divmod(cid, PAGE)
                row = atlas.execute(
                    "SELECT c.kind,c.cut,p.key,p.rev FROM crops c JOIN pages p ON p.id=? WHERE c.id=?",
                    (pid, cid),
                ).fetchone()
                if not row or row[0] not in (0, 1):
                    raise ValueError(f"{uid}: missing or retired crop")
                kind, cut, key, rev = row
                entry = entries(pid, rev, key).get(slot, {})
                place = entry.get("record_place")
                if entry.get("id") != uid or entry.get("retired") or bool(place) != bool(kind):
                    raise ValueError(f"{uid}: inconsistent page entry")
                if kind == 0:
                    if binding.pack_sha256 is not None:
                        raise ValueError(f"{uid}: collected crop has no record pack")
                    if binding.update(entry, key, cut):
                        local.append((uid, binding.model_dump_json(exclude_none=True)))
                else:
                    record = read_record(packs, place, verified, binding.pack_sha256)
                    # Corpus pages group slots by storage order. The physical page lives in the record.
                    if entry.get("cut", cut) != cut or any(
                        entry[k] != record.get(k) for k in ("box", "image", "role") if k in entry
                    ):
                        raise ValueError(f"{uid}: inconsistent corpus entry")
                    if updated := binding.update(record, record["source"].get("page_id"), cut):
                        records.add((uid, place, cut), json.dumps(updated, ensure_ascii=False).encode())
        records.flush()
        if local:
            with closing(sqlite3.connect(stage / "roles.sqlite")) as db, db:
                db.execute("CREATE TABLE crop_roles(id TEXT PRIMARY KEY, binding TEXT NOT NULL)")
                db.executemany("INSERT INTO crop_roles VALUES(?,?)", local)
        if records.rows:
            with closing(sqlite3.connect(stage / "records.sqlite")) as db, db:
                db.execute(
                    "CREATE TABLE record_places(id TEXT PRIMARY KEY, object TEXT, offset INTEGER, size INTEGER,"
                    "old_object TEXT, old_offset INTEGER, old_size INTEGER, expected_cut INTEGER NOT NULL)"
                )
                db.executemany(
                    "INSERT INTO record_places VALUES(?,?,?,?,?,?,?,?)",
                    (
                        (uid, name, offset, size, *place, cut)
                        for (uid, place, cut), name, offset, size in records.rows
                    ),
                )
        stage.rename(output)
    return len(local), len(records.rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--packs", required=True, type=Path, help="directory containing published record packs"
    )
    args = parser.parse_args()
    try:
        local, corpus = prepare(OUT, args.manifest, args.packs, args.output)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(f"{local} collected, {corpus} corpus")


if __name__ == "__main__":
    main()
