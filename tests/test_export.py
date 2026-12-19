"""Tests of the release build: filters, closure, derived columns and the release documents."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from glyph_atlas import export, tables
from glyph_atlas.schema import (
    PAGE_SCOPE,
    Box,
    Classification,
    Document,
    Group,
    Licence,
    Line,
    LineRole,
    Page,
    PageText,
    Register,
    ReviewState,
    Rights,
    Ruby,
    Script,
    Unit,
    UnitKind,
)

# The fixture's arithmetic, in one place.
#   codh:A  images CC BY 4.0, text bespoke-free   3 units (2 machine, 1 transcriber), 2 pages
#   codh:B  images CC BY-NC 4.0 on a work of 1950, text CC BY 4.0   1 unit  (transcriber), 1 page
#   codh:C  no rights at all                      1 unit, and never in a release, because a
#                                                  document that states no terms is not admitted
TRANSCRIBER = {"units": 2, "lines": 2, "pages": 2, "documents": 2}
TRANSCRIBER_AND_MACHINE = {"units": 4, "lines": 4, "pages": 3, "documents": 2}

FREE = Rights(
    licence=Licence.CC_BY_4,
    holder="東京大学史料編纂所",
    attribution="東京大学史料編纂所「くずし字データセット」",
    evidence="https://lab.hi.u-tokyo.ac.jp/datasets/kuzushiji",
)
BESPOKE = Rights(
    licence=Licence.BESPOKE_FREE,
    holder="国立公文書館",
    attribution="国立公文書館デジタルアーカイブ",
    evidence="https://www.digital.archives.go.jp/secondary-use",
)
NC = Rights(
    licence=Licence.CC_BY_NC_4,
    holder="example",
    attribution="example holder",
    evidence="https://creativecommons.org/licenses/by-nc/4.0/",
)


def page(page_id: str, document_id: str, seq: int) -> Page:
    return Page(
        id=page_id,
        document_id=document_id,
        seq=seq,
        image=f"https://example.test/iiif/{page_id}.tif",
        width=1000,
        height=1400,
    )


def line(line_id: str, page_id: str, seq: int, text: str) -> Line:
    return Line(
        id=line_id,
        page_id=page_id,
        seq=seq,
        box=Box(x=10, y=10 + seq * 100, w=80, h=80),
        text_raw=text,
        text=text,
        meta={"split": "train"},
    )


def unit(
    unit_id: str,
    page_id: str,
    line_id: str,
    seq: int,
    *,
    text: str,
    code_point: str,
    script: Script,
    review: ReviewState,
    method: str,
    document_id: str,
) -> Unit:
    return Unit(
        id=unit_id,
        document_id=document_id,
        page_id=page_id,
        line_id=line_id,
        seq=seq,
        box=Box(x=10, y=10 + seq * 100, w=40, h=40),
        text_source=text,
        unicode=code_point,
        classification=Classification.IDENTIFIED,
        script=script,
        method="import" if method == "import" else "detect-align",
        review=review,
        upstream={"source": "codh-char-shape", "ref": unit_id},
        meta={"split": "train"},
    )


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    """Three documents that exercise the three rights cases and both sides of the review filter.

    `codh:A` may be redistributed in text and in image; its units are machine proposals except one a
    transcriber labelled. `codh:B` may go out in text but not in image, which makes it the document
    that keeps its records and gets no crop. `codh:C` states no terms at all, so it is absent.
    """
    directory = tmp_path / "work" / "fixture"
    directory.mkdir(parents=True)
    documents = [
        Document(
            id="codh:A",
            title="machine book",
            holder="国文学研究資料館",
            production="printed/woodblock",
            genre=["monogatari"],
            text_register=Register.WABUN,
            dating=[{"literal": "文政3", "start": 1820, "end": 1820, "kind": "publication"}],
            image_rights=FREE,
            text_rights=BESPOKE,
        ),
        Document(
            id="codh:B",
            title="reviewed book",
            holder="例",
            production="handwritten",
            dating=[{"literal": "1950", "start": 1950, "end": 1950, "kind": "publication"}],
            image_rights=NC,
            text_rights=FREE,
        ),
        Document(id="codh:C", title="no terms", image_rights=None, text_rights=None),
    ]
    pages = [
        page("codh:A:p1", "codh:A", 1),
        page("codh:A:p2", "codh:A", 2),
        page("codh:B:p1", "codh:B", 1),
        page("codh:C:p1", "codh:C", 1),
    ]
    lines = [
        line("codh:A:p1:L1", "codh:A:p1", 1, "か"),
        line("codh:A:p1:L2", "codh:A:p1", 2, "國"),
        line("codh:A:p2:L1", "codh:A:p2", 1, "あ"),
        line("codh:B:p1:L1", "codh:B:p1", 1, "い"),
        line("codh:C:p1:L1", "codh:C:p1", 1, "う"),
    ]
    units = [
        unit("codh:A:u1", "codh:A:p1", "codh:A:p1:L1", 1, text="か",
             code_point="U+1B019", script=Script.HENTAIGANA, review=ReviewState.MACHINE,
             method="detect-align", document_id="codh:A"),
        unit("codh:A:u2", "codh:A:p1", "codh:A:p1:L2", 1, text="國",
             code_point="U+570B", script=Script.HAN, review=ReviewState.MACHINE,
             method="detect-align", document_id="codh:A"),
        unit("codh:A:u3", "codh:A:p2", "codh:A:p2:L1", 1, text="あ",
             code_point="U+3042", script=Script.HIRAGANA, review=ReviewState.TRANSCRIBER,
             method="manual", document_id="codh:A"),
        unit("codh:B:u1", "codh:B:p1", "codh:B:p1:L1", 1, text="い",
             code_point="U+3044", script=Script.HIRAGANA, review=ReviewState.TRANSCRIBER,
             method="manual", document_id="codh:B"),
        unit("codh:C:u1", "codh:C:p1", "codh:C:p1:L1", 1, text="う",
             code_point="U+3046", script=Script.HIRAGANA, review=ReviewState.TRANSCRIBER,
             method="manual", document_id="codh:C"),
    ]
    # A transcriber-labelled unit that stands in a 連綿 group of its own.
    units[2].group_id = "codh:A:g1"
    groups = [Group(id="codh:A:g1", page_id="codh:A:p2", box=Box(x=10, y=10, w=40, h=40),
                    unit_ids=["codh:A:u3"])]
    page_texts = [PageText(page_id="codh:B:p1", source="honkoku-data", revision="abc", text_raw="い")]
    tables.write(directory / "documents.parquet", documents, Document)
    tables.write(directory / "pages.parquet", pages, Page)
    tables.write(directory / "lines.parquet", lines, Line)
    tables.write(directory / "units.parquet", units, Unit)
    tables.write(directory / "groups.parquet", groups, Group)
    tables.write(directory / "page_texts.parquet", page_texts, PageText)
    tables.Dataset(directory).merge([], directory, command="atlas import codh --all")
    return directory


def flat(text: str) -> str:
    """The text with its line breaks collapsed, so a figure can be looked for across a wrap."""
    return " ".join(text.split())


def units_of(directory: Path) -> list[dict]:
    path = directory / "units.parquet"
    if not path.exists():
        path = next((directory / "units").glob("*.parquet"))
    return pq.read_table(path).to_pylist()


def test_a_release_writes_the_merged_tables_filtered_by_review(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.1"
    counts = export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    # Two of the four units are transcriber-labelled, one on each page of codh:A; codh:B is a
    # document whose text may go out, so it is in the release even though its images may not be.
    for name, value in TRANSCRIBER.items():
        assert counts[name] == value, name
    assert tables.Dataset(out).validate() == []
    rows = units_of(out)
    assert {row["id"] for row in rows} == {"codh:A:u3", "codh:B:u1"}
    assert {document.id for document in tables.read(out / "documents.parquet", Document)} == {
        "codh:A", "codh:B"
    }


def test_the_closure_only_keeps_lines_and_pages_a_kept_unit_needs(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.1"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    lines = tables.read(out / "lines.parquet", Line)
    pages = tables.read(out / "pages.parquet", Page)
    assert {line.id for line in lines} == {"codh:A:p2:L1", "codh:B:p1:L1"}
    assert {page.id for page in pages} == {"codh:A:p2", "codh:B:p1"}
    # codh:A:p1 holds only machine units, so neither the page nor its lines are in this release.
    assert "codh:A:p1" not in {page.id for page in pages}


def test_the_review_filter_keeps_machine_units_when_asked(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.1-machine"
    counts = export.release(
        [dataset],
        out,
        review=[ReviewState.TRANSCRIBER.value],
        include_machine=True,
    )
    for name, value in TRANSCRIBER_AND_MACHINE.items():
        assert counts[name] == value, name
    reviews = {str(row["review"]) for row in units_of(out)}
    assert reviews == {"machine", "transcriber"}


def test_a_release_with_nothing_admitted_fails_loudly(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "empty"
    with pytest.raises(export.ExportError, match="no unit"):
        export.release([dataset], out, review=[ReviewState.ADJUDICATED.value])


@pytest.mark.parametrize("target", [Licence.GLYPHWIKI, Licence.UNKNOWN, Licence.RESTRICTED, Licence.RS_NOC_CR])
def test_ineligible_release_target_preserves_existing_output(dataset: Path, tmp_path: Path, target: Licence):
    out = tmp_path / "out"
    out.mkdir()
    prior = out / "existing.txt"
    prior.write_text("previous release")
    with pytest.raises(export.ExportError, match="cannot be used as a release licence"):
        export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], licence=target.value)
    assert prior.read_text() == "previous release"


def test_derived_columns_follow_the_named_policy(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.1-policy"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True)
    rows = {row["id"]: row for row in units_of(out)}
    assert rows["codh:A:u1"]["modern_kana"] == "か"
    assert rows["codh:A:u1"]["unicode"] == "U+1B019"
    assert rows["codh:A:u1"]["shinji"] is None
    assert rows["codh:A:u2"]["shinji"] == "国"
    assert rows["codh:A:u2"]["unicode"] == "U+570B"
    assert rows["codh:A:u2"]["modern_kana"] is None
    # An ordinary hiragana already is the modern kana, so the policy adds nothing for it.
    assert rows["codh:A:u3"]["modern_kana"] is None
    assert rows["codh:A:u3"]["shinji"] is None
    assert set(rows) == {"codh:A:u1", "codh:A:u2", "codh:A:u3", "codh:B:u1"}


def test_the_policy_name_and_version_are_written_into_the_manifest(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.1-manifest"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    manifest = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["normalisation"]["policy"] == "export-v1"
    assert manifest["normalisation"]["version"] == 1
    assert manifest["normalisation"]["columns"] == ["modern_kana", "shinji"]
    assert manifest["release"]["filters"]["review"] == ["transcriber"]
    assert manifest["inputs"][0]["tables"]["units"] == 5


def test_every_release_document_is_written(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.2"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True,
                   command="atlas export work/fixture --out out/0.2")
    for name in ("COUNTS.md", "ATTRIBUTION.md", "datasheet.md", "CHECKSUMS.txt", "MANIFEST.json",
                 "README.md", "zenodo.json"):
        assert (out / name).is_file(), name
    datasheet = (out / "datasheet.md").read_text(encoding="utf-8")
    assert "{{" not in datasheet
    assert "4 units in 4 lines, 3 pages and 2 documents" in flat(datasheet)
    checksums = (out / "CHECKSUMS.txt").read_text(encoding="utf-8")
    assert "documents.parquet" in checksums and "datasheet.md" in checksums
    assert "MANIFEST.json" not in checksums


def test_the_datasheet_numbers_equal_counts_md(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.3"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True)
    counts = (out / "COUNTS.md").read_text(encoding="utf-8")
    datasheet = (out / "datasheet.md").read_text(encoding="utf-8")
    # `COUNTS.md` counts the tables it holds; the datasheet is the prose that quotes them, and the
    # same numbers have to appear in both.
    for figure in ("| units | 4 |", "| lines | 4 |", "| pages | 3 |", "| documents | 2 |",
                   "| detect-align | 4 |", "| codh-char-shape | 4 |"):
        assert figure in flat(counts), figure
    for figure in ("4 units in 4 lines, 3 pages and 2 documents", "detect-align 4",
                   "codh-char-shape 4"):
        assert figure in flat(datasheet), figure


def test_an_unfilled_placeholder_fails_the_export(dataset: Path, tmp_path: Path):
    template = tmp_path / "template.md"
    template.write_text("# Datasheet\n\nunits {{counts.units}} and {{counts.nothing_here}}\n",
                        encoding="utf-8")
    out = tmp_path / "out" / "0.4"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True)
    from glyph_atlas import reconcile

    figures = export.figures_of(
        out,
        policy=export.policy("export-v1"),
        filters={"licence": "CC-BY-SA-4.0", "review": ["reviewed"], "crops": False, "limit": None},
        command="atlas export",
        version="0.4",
        inputs=export.input_manifests([dataset]),
    )
    with pytest.raises(export.ExportError, match="counts.nothing_here"):
        export.datasheet(figures, template=template)
    # The shipped template fills completely.
    assert "{{" not in export.datasheet(figures)
    assert reconcile is not None


def test_a_document_with_ineligible_images_keeps_its_records_without_crops(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.5"
    counts = export.release(
        [dataset],
        out,
        review=[ReviewState.TRANSCRIBER.value],
        include_machine=True,
        crops=True,
    )
    assert counts["units"] == 4
    assert counts["crops"] == 0
    # codh:B is in the release with its coordinates and no crop, because its text may go out and its
    # images may not; no page image is cached, so nothing is materialised either way.
    documents = {document.id for document in tables.read(out / "documents.parquet", Document)}
    assert documents == {"codh:A", "codh:B"}
    rows = units_of(out)
    assert all(row["box"] is not None for row in rows)
    assert export.images_ok(next(d for d in tables.read(out / "documents.parquet", Document)
                                 if d.id == "codh:B"), Licence.CC_BY_SA_4) is False


def test_a_document_whose_text_is_ineligible_is_absent_altogether(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.6"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    kept = {document.id for document in tables.read(out / "documents.parquet", Document)}
    assert kept == {"codh:A", "codh:B"}
    assert "codh:C" not in kept
    # No record of the excluded document survives: not a unit, not a page, not a line.
    assert all(not row["id"].startswith("codh:C") for row in units_of(out))
    assert all(page.document_id != "codh:C" for page in tables.read(out / "pages.parquet", Page))


def test_limit_caps_the_units_for_a_scratch_build(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.8"
    counts = export.release(
        [dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True, limit=2
    )
    assert counts["units"] == 2
    assert tables.Dataset(out).validate() == []


def test_groups_survive_only_when_every_unit_of_them_does(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.9"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    groups = tables.read(out / "groups.parquet", Group)
    # The group holds one transcriber unit, which the default filter keeps, so it survives.
    assert [group.id for group in groups] == ["codh:A:g1"]
    out2 = tmp_path / "out" / "0.10"
    export.release([dataset], out2, review=[ReviewState.TRANSCRIBER.value], include_machine=True)
    groups = tables.read(out2 / "groups.parquet", Group)
    assert [group.id for group in groups] == ["codh:A:g1"]
    assert groups[0].unit_ids == ["codh:A:u3"]


def test_a_ruby_follows_its_line_and_names_only_released_units(dataset: Path, tmp_path: Path):
    rubies = [Ruby(id=f"{line_id}:ruby0:right", page_id=page_id, line_id=line_id, base=base, base_start=0,
                   base_end=1, base_unit_ids=[unit_id, "codh:A:gone"], side="right", text=text, reading=text,
                   span="mono", source="legacy")
              for line_id, page_id, base, unit_id, text in (("codh:A:p1:L2", "codh:A:p1", "國", "codh:A:u2", "くに"),
                                                            ("codh:C:p1:L1", "codh:C:p1", "う", "codh:C:u1", "う"))]
    tables.write(dataset / "rubies.parquet", rubies, Ruby)
    out = tmp_path / "out" / "0.11r"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], include_machine=True)
    released = tables.read(out / "rubies.parquet", Ruby)
    assert [(ruby.line_id, ruby.base_unit_ids) for ruby in released] == [("codh:A:p1:L2", ["codh:A:u2"])]
    assert tables.Dataset(out).validate() == []
    # A line the review filter leaves out takes its rubies with it.
    out2 = tmp_path / "out" / "0.11s"
    export.release([dataset], out2, review=[ReviewState.TRANSCRIBER.value])
    assert not (out2 / "rubies.parquet").exists()


def test_a_page_text_follows_its_page(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.11"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value])
    texts = tables.read(out / "page_texts.parquet", PageText)
    assert [row.page_id for row in texts] == ["codh:B:p1"]


def test_the_policy_none_adds_no_columns(dataset: Path, tmp_path: Path):
    out = tmp_path / "out" / "0.12"
    export.release([dataset], out, review=[ReviewState.TRANSCRIBER.value], normalisation="none")
    row = units_of(out)[0]
    assert "modern_kana" not in row and "shinji" not in row


def test_an_unknown_policy_fails(dataset: Path, tmp_path: Path):
    with pytest.raises(export.ExportError, match="unknown normalisation policy"):
        export.release([dataset], tmp_path / "out" / "0.13", normalisation="export-v9")


def test_a_release_needs_an_input(dataset: Path, tmp_path: Path):
    with pytest.raises(export.ExportError, match="at least one input"):
        export.release([], tmp_path / "out" / "0.14")
    with pytest.raises(export.ExportError, match="holds no dataset tables"):
        export.release([tmp_path / "missing"], tmp_path / "out" / "0.15")


def test_a_standalone_crop_unit_keeps_its_crop_column(dataset: Path, tmp_path: Path):
    # A HI Lab style unit has no page and no box: it belongs to its document and travels with its
    # archive path, so the closure must not ask for a page it never had.
    directory = tmp_path / "work" / "crops-only"
    tables.write(
        directory / "documents.parquet",
        [Document(id="hi:kuzushiji-2023", title="HI Lab", image_rights=FREE, text_rights=FREE)],
        Document,
    )
    tables.write(
        directory / "units.parquet",
        [
            Unit(
                id="hi:34000001",
                document_id="hi:kuzushiji-2023",
                crop="all.zip!all/characters/U+4E00/34000001.jpg",
                unicode="U+4E00",
                text_source="一",
                script=Script.HAN,
                review=ReviewState.TRANSCRIBER,
                kind=UnitKind.CHAR,
                upstream={"source": "hi-lab-kuzushiji", "ref": "34000001"},
            )
        ],
        Unit,
    )
    out = tmp_path / "out" / "0.16"
    counts = export.release([directory], out, review=[ReviewState.TRANSCRIBER.value])
    assert counts["units"] == 1
    assert tables.Dataset(out).validate() == []
    row = units_of(out)[0]
    assert row["page_id"] is None and row["crop"].endswith("34000001.jpg")


def test_a_dataset_without_units_releases_its_lines(tmp_path):
    """A platform transcription has lines and text but no units until an alignment runs.

    Such a release carries every line of a kept document; there are no units to say which line is
    used, and refusing the build would mean the atlas could not publish the transcription at all.
    """
    from glyph_atlas import export as export_module
    from glyph_atlas import koji, tables
    from glyph_atlas.schema import Document, Line, Page, PageText, ReviewState, Rights

    document = Document(
        id="hk:d1", title="t",
        image_rights=Rights(licence="CC-BY-SA-4.0", attribution="a"),
        text_rights=Rights(licence="CC-BY-SA-4.0", attribution="a"),
    )
    page = Page(id="hk:d1:0", document_id="hk:d1", seq=0, image="file:p.jpg", width=100, height=100)
    line = Line(id="hk:d1:0:L0", page_id="hk:d1:0", seq=0, box=None,
                text_raw="あ", text=koji.plain("あ"), match_method="ainu-records-2026-09")
    source = tmp_path / "ainu"
    tables.write(source / "documents.parquet", [document], Document)
    tables.write(source / "pages.parquet", [page], Page)
    tables.write(source / "lines.parquet", [line], Line)
    tables.write(source / "page_texts.parquet",
                 [PageText(page_id="hk:d1:0", source="ainu-records", text_raw="あ")], PageText)

    out = tmp_path / "release"
    counts = export_module.release([source], out, review=[ReviewState.TRANSCRIBER.value])
    assert counts["lines"] == 1 and counts["pages"] == 1 and counts["documents"] == 1
    assert not (out / "units.parquet").exists(), "a dataset without units releases none"
    kept = tables.read(out / "lines.parquet", Line)
    assert [row.id for row in kept] == ["hk:d1:0:L0"]


def test_a_mixed_dataset_keeps_its_unresolved_pages(tmp_path):
    """One dataset, one aligned page and one the alignment never reached.

    The Ainu records are this shape: 53 of 658 pages have derived line boxes and machine units, the
    rest are transcription and nothing else. The filter used to ask whether the dataset held a units
    table at all, so the 605 unresolved pages were dropped from the release along with their text —
    measured as 361 lines and 52 pages out of 8,212 and 658 before the fix.
    """
    from glyph_atlas import export as export_module
    from glyph_atlas import koji, tables
    from glyph_atlas.schema import (
        Box,
        Classification,
        Document,
        Line,
        Page,
        PageText,
        ReviewState,
        Rights,
        Script,
        Unit,
        UnitKind,
    )

    rights = Rights(licence="CC-BY-SA-4.0", attribution="a")
    document = Document(id="hk:d1", title="t", image_rights=rights, text_rights=rights)
    pages = [
        Page(id="hk:d1:0", document_id="hk:d1", seq=0, image="file:p0.jpg", width=100, height=100),
        Page(id="hk:d1:1", document_id="hk:d1", seq=1, image="file:p1.jpg", width=100, height=100),
    ]
    aligned = Line(id="hk:d1:0:L0", page_id="hk:d1:0", seq=0, box=Box(x=1, y=1, w=10, h=10),
                   text_raw="あ", text=koji.plain("あ"), match_method="ainu-ink-columns-v1",
                   meta={"derivation": {"source": "ainu-derive", "method": "ainu-ink-columns-v1"}})
    unresolved = Line(id="hk:d1:1:L0", page_id="hk:d1:1", seq=0, box=None,
                      text_raw="い", text=koji.plain("い"))
    unit = Unit(id="hk:d1:0:L0:f:1", page_id="hk:d1:0", document_id="hk:d1", line_id=aligned.id,
                seq=1, box=Box(x=1, y=1, w=10, h=10), text_source="あ", unicode="U+3042",
                kind=UnitKind.CHAR, classification=Classification.IDENTIFIED, script=Script.HIRAGANA,
                method="detect-align", review=ReviewState.MACHINE)
    retired = Unit(id="hk:d1:0:L0:f:2", page_id="hk:d1:0", document_id="hk:d1", line_id=aligned.id,
                   seq=2, box=Box(x=20, y=1, w=10, h=10), text_source="い", kind=UnitKind.CHAR,
                   method="detect-align", review=ReviewState.MACHINE, active=False)
    source = tmp_path / "mixed"
    tables.write(source / "documents.parquet", [document], Document)
    tables.write(source / "pages.parquet", pages, Page)
    tables.write(source / "lines.parquet", [aligned, unresolved], Line)
    tables.write(source / "units.parquet", [unit, retired], Unit)
    tables.write(source / "page_texts.parquet",
                 [PageText(page_id=page.id, source="ainu-records", text_raw="あ") for page in pages],
                 PageText)

    out = tmp_path / "release"
    counts = export_module.release([source], out, review=[ReviewState.MACHINE.value],
                                   include_machine=True)

    assert counts["pages"] == 2, "the unresolved page is a page of the release"
    assert counts["lines"] == 2, "its transcription line travels with it"
    assert counts["units"] == 1, "the retired unit is not a record of the page any more"
    assert counts["page_texts"] == 2
    kept_units = [row["id"] for row in units_of(out)]
    assert kept_units == [unit.id]
    kept_lines = {row.id for row in tables.read(out / "lines.parquet", Line)}
    assert kept_lines == {aligned.id, unresolved.id}


def test_a_page_whose_only_record_is_its_text_is_released(tmp_path):
    """A page can carry a transcription and no line at all, and that text is still a record.

    The Ainu records have 658 pages, 520 with lines and 138 without; every one of those 138 carries an
    empty `PageText`, so nothing is lost there. The contract decides the general case: `page_texts`
    row is a record of its page on its own, exactly as a unit-less line is, so a nonempty one must
    travel into the release even when the page has no line and no unit. `used_pages` is built from
    units and lines, so this is the case that would silently drop it.
    """
    from glyph_atlas import export as export_module
    from glyph_atlas import koji, tables
    from glyph_atlas.schema import Document, Line, Page, PageText, ReviewState, Rights

    rights = Rights(licence="CC-BY-SA-4.0", attribution="a")
    document = Document(id="hk:d1", title="t", image_rights=rights, text_rights=rights)
    pages = [
        Page(id="hk:d1:0", document_id="hk:d1", seq=0, image="file:p0.jpg", width=100, height=100),
        Page(id="hk:d1:1", document_id="hk:d1", seq=1, image="file:p1.jpg", width=100, height=100),
    ]
    line = Line(id="hk:d1:0:L0", page_id="hk:d1:0", seq=0, box=None,
                text_raw="あ", text=koji.plain("あ"))
    texts = [
        PageText(page_id="hk:d1:0", source="ainu-records", text_raw="あ"),
        # The page with no line: its text is its only record.
        PageText(page_id="hk:d1:1", source="ainu-records", text_raw="ゐろは"),
    ]
    source = tmp_path / "textonly"
    tables.write(source / "documents.parquet", [document], Document)
    tables.write(source / "pages.parquet", pages, Page)
    tables.write(source / "lines.parquet", [line], Line)
    tables.write(source / "page_texts.parquet", texts, PageText)

    out = tmp_path / "release"
    counts = export_module.release([source], out, review=[ReviewState.TRANSCRIBER.value])
    assert counts["pages"] == 2, "the page whose only record is its text travels too"
    assert counts["page_texts"] == 2
    released = {row.page_id: row for row in tables.read(out / "page_texts.parquet", PageText)}
    assert released["hk:d1:1"].text_raw == "ゐろは"


@pytest.mark.parametrize(("unicode", "expected"), [
    ("U+30CD", None),  # ネ is already a modern kana
    ("U+1B127", "ね"),  # 𛄧, the alternate katakana, is a form of ね
    ("U+1B098", "ね"),  # a hentaigana of ね
])
def test_modern_kana_rewrites_old_forms_and_leaves_modern_katakana(unicode, expected):
    unit = Unit(id="u", unicode=unicode, classification=Classification.IDENTIFIED)
    assert export.Normaliser.load().value("modern_kana", unit) == expected


def scan_only_dataset(tmp_path: Path, *, text: str = "", text_rights: Rights | None = None,
                      image_rights: Rights | None = FREE, ruby: bool = False) -> Path:
    """One document with page images and proposed boxes; `text` puts words on its page-scope line."""
    directory = tmp_path / "work" / "scan-only"
    directory.mkdir(parents=True)
    documents = [Document(id="scan:A", title="scan only", image_rights=image_rights,
                          text_rights=text_rights, meta={"extraction_status": "pending"})]
    pages = [page("scan:A:p1", "scan:A", 1)]
    lines = [Line(id="scan:A:p1:L1", page_id="scan:A:p1", seq=1, box=Box(x=0, y=0, w=1000, h=1400),
                  role=LineRole.OTHER, text_raw=text, text=text, meta={"scope": PAGE_SCOPE})]
    units = [Unit(id="scan:A:p1:L1:0", document_id="scan:A", page_id="scan:A:p1",
                  line_id="scan:A:p1:L1", seq=0, box=Box(x=100, y=100, w=40, h=40),
                  script=Script.HAN, method="detect", review=ReviewState.MACHINE,
                  meta={"proposer": "characters-abc"})]
    tables.write(directory / "documents.parquet", documents, Document)
    tables.write(directory / "pages.parquet", pages, Page)
    tables.write(directory / "lines.parquet", lines, Line)
    tables.write(directory / "units.parquet", units, Unit)
    if ruby:
        rubies = [Ruby(id="scan:A:p1:L1:ruby0:right", page_id="scan:A:p1", line_id="scan:A:p1:L1",
                       base="字", side="right", text="じ", reading="じ", span="mono", source="振り仮名")]
        tables.write(directory / "rubies.parquet", rubies, Ruby)
    tables.Dataset(directory).merge([], directory, command="atlas import scan")
    return directory


def test_a_document_with_no_text_is_admitted_by_its_image_rights(tmp_path: Path):
    """A scan-only collection has no text right to state, so the image right carries its release."""
    source = scan_only_dataset(tmp_path)
    out = tmp_path / "release"
    counts = export.release([source], out, review=[ReviewState.MACHINE.value], include_machine=True)
    assert counts["documents"] == 1
    assert counts["units"] == 1
    assert tables.Dataset(out).validate() == []


def test_a_document_with_no_text_keeps_the_text_right_path(tmp_path: Path):
    """A document the text-only rule admitted stays in when its images state no rights."""
    source = scan_only_dataset(tmp_path, text_rights=FREE, image_rights=None)
    out = tmp_path / "release"
    counts = export.release([source], out, review=[ReviewState.MACHINE.value], include_machine=True)
    assert counts["documents"] == 1
    assert counts["units"] == 1
    assert counts["crops"] == 0


def test_a_document_that_carries_text_still_needs_its_text_rights(tmp_path: Path):
    """The image right does not stand in for a missing text right when the document has words."""
    source = scan_only_dataset(tmp_path, text="字")
    with pytest.raises(export.ExportError, match="no document"):
        export.release([source], tmp_path / "release", review=[ReviewState.MACHINE.value],
                       include_machine=True)


def test_a_ruby_is_text_and_needs_its_text_rights(tmp_path: Path):
    """A reading on an otherwise empty page line is still the transcriber's string."""
    source = scan_only_dataset(tmp_path, ruby=True)
    with pytest.raises(export.ExportError, match="no document"):
        export.release([source], tmp_path / "release", review=[ReviewState.MACHINE.value],
                       include_machine=True)
