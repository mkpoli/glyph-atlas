"""Annotate a copy of a dataset with page- and crop-checked damage records.

    uv run python scripts/mark_source_damage.py INPUT data/editions/guangyun-damage.json OUTPUT

The manifest maps unit IDs to a page ID, scan checksum, box (x, y, w, h) and
source_damage. Omit reconstruction when no other copy supports a reading.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from glyph_atlas.damage import SourceDamage
from glyph_atlas.schema import Box
from glyph_atlas.tables import MANIFEST_NAME


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_id: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    box: Box
    source_damage: SourceDamage


def annotate(source: Path, manifest: Path, output: Path) -> int:
    marks = TypeAdapter(dict[str, Mark]).validate_json(manifest.read_bytes())
    if not marks or output.exists() or source.resolve() in output.resolve().parents:
        raise ValueError("Expected annotations and a new output directory outside the input")
    pages = pq.read_table(source / "pages.parquet", columns=["id", "sha256"],
                          filters=[("id", "in", list({m.page_id for m in marks.values()}))])
    scans = {p["id"]: p["sha256"] for p in pages.to_pylist()}
    units = pq.ParquetFile(source / "units.parquet")
    seen: set[str] = set()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        target = Path(temp) / "edition"
        shutil.copytree(source, target)
        with pq.ParquetWriter(target / "units.parquet", units.schema_arrow) as writer:
            for batch in units.iter_batches(batch_size=4096):
                updated = None
                for i, uid in enumerate(batch.column("id").to_pylist()):
                    mark = marks.get(uid)
                    if not mark:
                        continue
                    if (uid in seen or batch.column("page_id")[i].as_py() != mark.page_id
                            or scans.get(mark.page_id) != mark.sha256
                            or batch.column("box")[i].as_py() != mark.box.model_dump()):
                        raise ValueError(f"Duplicate or stale damage target: {uid}")
                    seen.add(uid)
                    if updated is None:
                        updated = batch.column("meta").to_pylist()
                    meta = json.loads(updated[i] or "{}")
                    damage = mark.source_damage.model_dump(exclude_none=True)
                    if "source_damage" in meta and meta["source_damage"] != damage:
                        raise ValueError(f"Conflicting damage annotation: {uid}")
                    meta["source_damage"] = damage
                    updated[i] = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
                if updated is not None:
                    batch = batch.set_column(batch.schema.get_field_index("meta"), batch.schema.field("meta"),
                                             pa.array(updated, type=batch.column("meta").type))
                writer.write_batch(batch)
        if missing := marks.keys() - seen:
            raise ValueError(f"Missing units: {sorted(missing)}")
        # The edition may keep a separate inventory of its editorial inputs.
        for inventory in (target / "provenance.json", target / MANIFEST_NAME):
            if not inventory.is_file():
                continue
            data = json.loads(inventory.read_text(encoding="utf-8"))
            files = data.get("files")
            if not isinstance(files, dict) or "units.parquet" not in files:
                continue
            for name in ("units.parquet", "provenance.json"):
                if name in files and inventory.name != name:
                    with (target / name).open("rb") as handle:
                        files[name] = hashlib.file_digest(handle, "sha256").hexdigest()
            inventory.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        target.rename(output)
    return len(seen)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "manifest", "output"):
        parser.add_argument(name, type=Path)
    print(f"Annotated {annotate(**vars(parser.parse_args()))} units")
