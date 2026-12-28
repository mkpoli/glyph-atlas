import gzip
import importlib
import json
import sqlite3
import sys

import pytest
import yaml
from test_atlas3_publish import PACK, crops, ids, layout, media_url, run  # noqa: F401 -- the fixture

KEY = "codh:b"


def record(**fields):
    return {"id": "codh:g1", "label": "が", "proxyable": True, "image": media_url("codh:g1"),
            "source": {"document_id": KEY, "title": "書（哈佛藏本）", "holder": "Library", "page": 3},
            "attribution": "Library (CC0 1.0)", "production": "printed/woodblock", "production_label": "Woodblock",
            "production_evidence": [{"source": "source_metadata", "document_id": KEY}],
            "source_revision": "r1", "source_signature": "s1", "provenance_stamp": "p1", "box": {"x": 1}, **fields}


def source(folder, **work):
    folder.mkdir(exist_ok=True)
    (folder / "codh.yaml").write_text(yaml.safe_dump({
        "holder": "Library", "attribution": "Library (CC0 1.0)", "production": "printed/woodblock",
        "works": {"b": {"short_id": "b", "title": "書（哈佛藏本）", **work}, "c": {"short_id": "c", "title": "他"}}},
        allow_unicode=True), encoding="utf-8")


@pytest.fixture
def published(layout, monkeypatch, tmp_path):  # noqa: F811
    """The layout with one corpus glyph published with its record, and the tool reading sources of its own."""
    root, publish, remote = layout
    raw = json.dumps(record(), ensure_ascii=False).encode()
    for folder in (tmp_path / "fetched", tmp_path / "packs"):
        folder.mkdir(exist_ok=True)
        (folder / PACK[1].removeprefix("packs/")).write_bytes(b"x" * 40 + raw)
    db = sqlite3.connect(tmp_path / "c.sqlite")
    db.execute("CREATE TABLE corpus_units(id,character,family,visual_group,shuffle,object,offset,size,production,named,style,document,label)")
    db.execute(f"INSERT INTO corpus_units VALUES('codh:g1','が',NULL,NULL,7,'{PACK[1]}',40,{len(raw)},"
               f"'printed/woodblock',0,'unassessed','{KEY}',NULL)")
    db.commit()
    run(publish, monkeypatch, tmp_path / "c.sqlite")
    for name in ("record_credits", "document_facts"):
        sys.modules.pop(name, None)
    facts = importlib.import_module("document_facts")
    # `stated` has the folder as its default, so the tests hand it theirs.
    stated = facts.stated
    monkeypatch.setattr(facts, "stated", lambda document: stated(document, tmp_path / "sources"))
    return root, publish, remote, facts


def catalogue(facts, tmp_path, name, *documents):
    facts.main([str(tmp_path / name), "--documents", *(documents or (KEY,)), "--packs", str(tmp_path / "fetched")])
    return tmp_path / name / "records.sqlite"


def production_of(remote, cid):
    return remote.query("glyph-atlas-v3", f"SELECT p.key FROM crops c JOIN productions p ON p.id=c.production WHERE c.id={cid}")[0]["key"]


def title_of(remote):
    return remote.query("glyph-atlas-v3", f"SELECT title FROM books WHERE key='{KEY}'")[0]["title"]


CORRECTED = {"title": "書（AncientDoc資料集）", "holder": "ByteDance AncientDoc", "attribution": "ByteDance/AncientDoc (CC0 1.0)",
             "production": "handwritten"}


def test_a_work_states_its_facts_before_its_source(published, tmp_path):
    facts = published[3]
    source(tmp_path / "sources", production="handwritten")
    assert facts.stated(KEY) == {"title": "書（哈佛藏本）", "holder": "Library", "attribution": "Library (CC0 1.0)",
                                 "production": "handwritten"}
    with pytest.raises(SystemExit, match="0 works"):
        facts.stated("codh:none")
    with pytest.raises(SystemExit, match="no source entry other.yaml"):
        facts.stated("other:b")


def test_one_publish_corrects_the_records_the_title_and_the_production(published, monkeypatch, tmp_path, capsys):
    root, publish, remote, facts = published
    source(tmp_path / "sources", **CORRECTED)
    glyph = ids(root)["codh:g1"]
    before = crops(remote)
    tally = remote.query("glyph-atlas-v3", "SELECT * FROM tally")
    path = catalogue(facts, tmp_path, "out")
    (pack, offset, size), = sqlite3.connect(path).execute("SELECT object, offset, size FROM record_places")
    new = json.loads((path.parent / pack).read_bytes()[offset:offset + size])
    assert new == record(source={"document_id": KEY, "title": CORRECTED["title"], "holder": CORRECTED["holder"], "page": 3},
                         attribution=CORRECTED["attribution"], production="handwritten", production_label=new["production_label"])
    assert new["production_label"] != "Woodblock"

    run(publish, monkeypatch, path, "--dry-run")
    assert "productions: 1 crop rows change production" in capsys.readouterr().out
    figures = json.loads((max((root / "out" / "publish").glob("*-records")) / "productions.json").read_text())
    assert figures["crops"] == 1 and {"crop_deal", "crop_char_book"} <= set(figures["index_entries"])
    assert "crop_char" not in figures["index_entries"], "an index without the column is not written"
    with pytest.raises(SystemExit, match="--approve-productions 1"):
        run(publish, monkeypatch, path)
    with pytest.raises(SystemExit, match="--approve-productions 1"):
        run(publish, monkeypatch, path, "--approve-productions", "2")
    assert crops(remote) == before and title_of(remote) != CORRECTED["title"]

    answered = remote.answered
    run(publish, monkeypatch, path, "--approve-productions", "1")
    assert title_of(remote) == CORRECTED["title"] and production_of(remote, glyph) == "handwritten"
    after = crops(remote)
    assert {**after[glyph], "production": before[glyph]["production"]} == before[glyph], "no other column moves"
    assert {k: v for k, v in after.items() if k != glyph} == {k: v for k, v in before.items() if k != glyph}
    # The counts follow from the answers that end the publish.
    assert remote.query("glyph-atlas-v3", "SELECT * FROM tally") == tally and remote.answered == answered + 1
    pid = glyph // publish.PAGE
    rev = remote.query("glyph-atlas-v3", f"SELECT rev FROM pages WHERE id={pid}")[0]["rev"]
    entry, = json.loads(gzip.decompress((root / "out" / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))["crops"]
    assert entry["record_place"] == [pack, offset, size]
    local = sqlite3.connect(root / "out" / "atlas.sqlite")
    assert local.execute("SELECT production FROM crops WHERE id=?", (glyph,)).fetchone()[0] == after[glyph]["production"]
    assert local.execute("SELECT title FROM books WHERE key=?", (KEY,)).fetchone()[0] == CORRECTED["title"]
    # Sent again it changes nothing, and asks for the answers a stopped publish would owe.
    capsys.readouterr()
    run(publish, monkeypatch, path)
    assert "nothing changed" in capsys.readouterr().out
    assert remote.answered == answered + 2


def test_a_publish_stopped_before_its_answers_is_finished_by_the_same_catalogue(published, monkeypatch, tmp_path):
    root, publish, remote, facts = published
    source(tmp_path / "sources", **CORRECTED)
    path = catalogue(facts, tmp_path, "out")
    counted, asked = publish.answer, []

    def stopped():
        raise KeyboardInterrupt
    monkeypatch.setattr(publish, "answer", stopped)
    with pytest.raises(KeyboardInterrupt):
        run(publish, monkeypatch, path, "--approve-productions", "1")
    assert production_of(remote, ids(root)["codh:g1"]) == "handwritten"
    monkeypatch.setattr(publish, "answer", lambda: (asked.append(1), counted()))
    run(publish, monkeypatch, path)
    assert asked == [1]


def test_a_catalogue_older_than_a_glyph_or_record_of_its_book_is_refused(published, monkeypatch, tmp_path):
    _, publish, remote, facts = published
    source(tmp_path / "sources", **CORRECTED)
    path = catalogue(facts, tmp_path, "out")
    before = crops(remote)
    for change in ("DELETE FROM document_glyphs", "UPDATE document_glyphs SET offset=offset+1"):
        with sqlite3.connect(path) as db:
            kept = db.execute("SELECT * FROM document_glyphs").fetchall()
            db.execute(change)
        with pytest.raises(SystemExit, match="write it again"):
            run(publish, monkeypatch, path, "--approve-productions", "1")
        with sqlite3.connect(path) as db:
            db.execute("DELETE FROM document_glyphs")
            db.executemany("INSERT INTO document_glyphs VALUES(?,?,?,?,?)", kept)
    assert crops(remote) == before and title_of(remote) != CORRECTED["title"]


def test_a_crop_reviewed_meanwhile_takes_the_production_and_keeps_its_review(published, monkeypatch, tmp_path):
    root, publish, remote, facts = published
    source(tmp_path / "sources", **CORRECTED)
    glyph = ids(root)["codh:g1"]
    path = catalogue(facts, tmp_path, "out")
    site = remote.dbs["glyph-atlas-v3"]
    site.execute("UPDATE crops SET revision=revision+1 WHERE id=?", (glyph,))
    site.commit()
    revision = crops(remote)[glyph]["revision"]
    run(publish, monkeypatch, path, "--approve-productions", "1")
    assert production_of(remote, glyph) == "handwritten" and crops(remote)[glyph]["revision"] == revision


def test_a_credit_alone_changes_no_crop_row(published, monkeypatch, tmp_path):
    _, publish, remote, facts = published
    source(tmp_path / "sources", **{**CORRECTED, "production": "printed/woodblock"})
    before = crops(remote)
    run(publish, monkeypatch, catalogue(facts, tmp_path, "out"))
    assert crops(remote) == before and title_of(remote) == CORRECTED["title"]


def test_a_corrected_book_has_no_record_to_write_again(published, tmp_path, capsys):
    facts = published[3]
    source(tmp_path / "sources")
    catalogue(facts, tmp_path, "out")
    assert "1 documents, 0 of 1 records in 0 packs" in capsys.readouterr().out
    facts.main([str(tmp_path / "none"), "--documents", KEY, "--list"])
    assert capsys.readouterr().out.split() == [PACK[1].removeprefix("packs/")]
    assert not (tmp_path / "none").exists()


def test_new_evidence_for_the_same_production_is_written(published, tmp_path):
    facts = published[3]
    source(tmp_path / "sources")
    stated = facts.stated(KEY)
    assert facts.corrected(record(), KEY, stated) is None
    old = record(production_evidence=[{"source": "guess"}], production_label="Print")
    assert facts.corrected(old, KEY, stated) == record()


def test_a_key_that_only_starts_another_is_no_book(published, tmp_path):
    facts = published[3]
    source(tmp_path / "sources", short_id="")
    (tmp_path / "sources" / "codh.yaml").write_text("works: {x: {short_id: '', title: t}}")
    with pytest.raises(SystemExit, match="codh: has no published corpus glyph"):
        catalogue(facts, tmp_path, "out", "codh:")


def test_a_book_with_collected_crops_and_a_catalogue_without_records_are_refused(published, monkeypatch, tmp_path):
    _, publish, remote, facts = published
    source(tmp_path / "sources", **CORRECTED)
    path = catalogue(facts, tmp_path, "out")
    before = crops(remote)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE document_facts SET document='book:a'")
    with pytest.raises(SystemExit, match="book:a has collected crops"):
        run(publish, monkeypatch, path, "--approve-productions", "1")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE document_facts SET document='codh:none'")
    with pytest.raises(SystemExit, match="codh:none is no book"):
        run(publish, monkeypatch, path, "--approve-productions", "1")
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE record_places")
    with pytest.raises(SystemExit, match="holds the record_places and document_glyphs"):
        run(publish, monkeypatch, path, "--approve-productions", "1")
    assert crops(remote) == before
