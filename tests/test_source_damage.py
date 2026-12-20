import hashlib
import json

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from glyph_atlas import tables
from glyph_atlas.corpus.index import _character_unit_row
from glyph_atlas.damage import damage_fields
from glyph_atlas.schema import Box, Page, Unit
from glyph_atlas.unit_scope import unit_scope
from scripts.mark_source_damage import annotate

DAMAGE = {"cause": "insect", "unrecoverable": True, "attribution": "Editor"}
READING = {"reading": "鼓", "witness": "Copy B", "locator": "3-020"}
BOX = Box(x=2, y=4, w=20, h=31)
SHA = "a" * 64


def test_reading_requires_a_witness_and_locator():
    assert damage_fields(None) == damage_fields("{}") == {}
    assert damage_fields({"source_damage": DAMAGE}) == {"source_damage": DAMAGE}
    for missing in READING:
        with pytest.raises(ValidationError):
            damage_fields({"source_damage": {**DAMAGE, "reconstruction": {**READING, missing: " "}}})


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    page = Page(id="p", document_id="book", seq=1, image="p.jpg", width=128, height=128, sha256=SHA)
    tables.write(root / "pages.parquet", [page], Page)
    tables.write(root / "units.parquet", [
        Unit(id="u", page_id="p", box=BOX, meta={"prior": "note"}),
        Unit(id="v", page_id="p", box=BOX, unicode="U+6728", text_source="木"),
    ], Unit)
    (root / "provenance.json").write_text(json.dumps({"files": {"units.parquet": "old"}}))
    (root / tables.MANIFEST_NAME).write_text(json.dumps({"files": {"units.parquet": "old", "provenance.json": "old"}}))
    return root


def manifest(tmp_path, **changes):
    note = {**DAMAGE, "reconstruction": READING}
    entry = {"page_id": "p", "sha256": SHA, "box": BOX.model_dump(), "source_damage": note, **changes}
    path = tmp_path / "marks.json"
    path.write_text(json.dumps({"u": entry}))
    return path


def test_annotation_changes_only_the_target_metadata(source, tmp_path):
    out = tmp_path / "edition"
    before = pq.read_table(source / "units.parquet").to_pylist()
    assert annotate(source, manifest(tmp_path), out) == 1
    assert pq.read_table(source / "units.parquet").to_pylist() == before
    annotated, other = pq.read_table(out / "units.parquet").to_pylist()
    digest = hashlib.sha256((out / "units.parquet").read_bytes()).hexdigest()
    files = json.loads((out / tables.MANIFEST_NAME).read_text())["files"]
    assert files["units.parquet"] == digest
    assert files["provenance.json"] == hashlib.sha256((out / "provenance.json").read_bytes()).hexdigest()
    assert json.loads((out / "provenance.json").read_text())["files"]["units.parquet"] == digest
    assert other == before[1]
    assert _character_unit_row(annotated)
    assert not _character_unit_row({**annotated, "granularity": "block"})
    assert not _character_unit_row({**annotated, "text_source": "木木"})
    assert not _character_unit_row({**annotated, "active": False})
    assert unit_scope(annotated)["character_count"] == 0
    assert annotated == {**before[0], "meta": annotated["meta"]}
    assert json.loads(annotated["meta"]) == {"prior": "note", "source_damage": {**DAMAGE, "reconstruction": READING}}
    with pytest.raises(ValueError, match="Conflicting"):
        annotate(out, manifest(tmp_path, source_damage=DAMAGE), tmp_path / "conflict")


@pytest.mark.parametrize("changes", [{"sha256": "b" * 64}, {"page_id": "other"}, {"box": {**BOX.model_dump(), "y": 9}}])
def test_wrong_scan_or_recut_leaves_no_output(source, tmp_path, changes):
    out = tmp_path / "edition"
    with pytest.raises(ValueError, match="stale"):
        annotate(source, manifest(tmp_path, **changes), out)
    assert not out.exists()
