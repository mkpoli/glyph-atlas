"""Tests for the 《改併五音類聚四聲篇海》 headword stream reader and corpus registration."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml

from glyph_atlas import date_claims, pianhai
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.registry import SOURCES


def _write_sheet(tmp_path: Path, rows: list[list[str]]) -> Path:
    path = tmp_path / "headwords.csv"
    header = [
        "编号", "字头", "直音/反切", "义项", "卷目", "部首", "笔画数",
        "笔画字序", "异文", "引书符号", "关联字", "备注", "图", "版本-页码-字序", "", "",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    return path


@pytest.mark.parametrize(("raw", "expected"), [
    ("金", ("金", True, None)),
    ("鈌{⿰金𡗒}", ("鈌", True, "⿰金𡗒")),
    ("⿰金⿱コ十", ("⿰金⿱コ十", False, None)),
    ("#(𠃊-◟)", ("#(𠃊-◟)", False, None)),
    ("\u2ffc弓一", ("\u2ffc弓一", False, None)),
    ("", ("", False, None)),
])
def test_parse_headword(raw, expected):
    assert pianhai.parse_headword(raw) == expected


def test_gloss_length_strips_edition_notes_and_counts_ids_trees():
    assert pianhai.gloss_length("") == pianhai.DEFAULT_GLOSS
    assert pianhai.gloss_length("音鍼義同") == 4
    # Parenthetical cross-edition variants are stripped; ⿰言兊 counts as 1 printed char.
    assert pianhai.gloss_length("餘力切⿰言兊文(餘力切說文[泰];餘力切[日])") == 5


def test_read_entries_handles_edition_variants_and_volume_carryover(tmp_path):
    table = _write_sheet(tmp_path, [
        ["", "金", "居音切", "居音切說文曰五色金也", "二", "金", "0", "1", "a", "", "", "", "", "成-37b-1", "至-19a-1", "日-36a-1"],
        ["", "釚", "渠牛切", "渠牛切弩牙", "二", "金", "2", "1", "a", "", "", "", "", "成-37b-8", "", "日-36a-8"],
        ["", "釻", "(渠牛切[泰])", "(渠牛切弩牙[泰])", "二", "金", "2", "1", "b", "", "", "", "", "", "至-19a-8", ""],
        ["", "⿰金⿱コ十", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
    ])
    default_entries = pianhai.read_entries(table)
    assert [e.char for e in default_entries] == ["金", "釚", "⿰金⿱コ十"]
    assert [e.volume for e in default_entries] == ["2", "2", "2"]
    assert [e.encoded for e in default_entries] == [True, True, False]
    assert default_entries[2].gloss == pianhai.DEFAULT_GLOSS

    zhiyuan_entries = pianhai.read_entries(table, edition="至")
    assert [e.char for e in zhiyuan_entries] == ["金", "釻", "⿰金⿱コ十"]

    taihe_entries = pianhai.read_entries(table, edition="泰")
    assert [e.char for e in taihe_entries] == ["金", "釻", "⿰金⿱コ十"]


def test_pianhai_source_and_corpora_are_registered():
    source = yaml.safe_load((SOURCES / "pianhai.yaml").read_text(encoding="utf-8"))
    assert source["id"] == "pianhai"
    assert source["corpus"] == "pianhai"
    assert source["prefix"] == "ph"
    known_names = {entry["name"] for entry in KNOWN}
    for copy in source["copies"]:
        corpus = f"{source['corpus']}-{copy['id']}"
        assert UNIT_ID_PREFIXES[f"{source['prefix']}-{copy['id']}:"] == corpus
        assert corpus in UNIT_CORPORA
        assert corpus in ID_FAMILIES
        assert corpus in known_names
        assert date_claims.CORPORA[corpus] == "pianhai"
        assert corpus in date_claims.OWN_DATING


def test_stream_keep_all_helpers():
    import importlib.util
    import sys

    from glyph_atlas.schema import Box

    spec = importlib.util.spec_from_file_location(
        "cut_stream_headwords",
        Path(__file__).resolve().parents[1] / "scripts" / "cut_stream_headwords.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["cut_stream_headwords"] = mod
    spec.loader.exec_module(mod)

    # Short gap [10, 11) across 3 half-leaves must not emit duplicate non-empty ranges or invalid spans.
    ranges = mod._split_gap_ranges(10, 11, [20, 20, 20])
    assert ranges == [(10, 11), (11, 11), (11, 11)]
    assert [(a, b) for a, b in ranges if a < b] == [(10, 11)]

    # Proportional split covers [0, 100) completely and monotonically.
    prop = mod._split_gap_ranges(0, 100, [1, 3])
    assert prop == [(0, 25), (25, 100)]

    # Geometry-derived unpaired IDs are stable and collision-safe.
    seen: set[str] = set()
    id1 = mod._unpaired_id(19, "left", Box(x=100, y=200, w=40, h=40), seen)
    id2 = mod._unpaired_id(19, "left", Box(x=102, y=201, w=40, h=40), seen)
    assert id1 == "u0019-l-0112-0208"
    assert id2 == "u0019-l-0112-0208-2"


def _load_ingest_allen():
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "ingest_pianhai_allen",
        Path(__file__).resolve().parents[1] / "scripts" / "ingest_pianhai_allen.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["ingest_pianhai_allen"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_pdf_with_jpeg(width: int, height: int) -> tuple[bytes, bytes, str, str]:
    import hashlib
    import io

    import pymupdf
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(240, 235, 220)).save(buf, format="JPEG")
    jpeg_bytes = buf.getvalue()

    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    page.insert_image(pymupdf.Rect(0, 0, width, height), stream=jpeg_bytes)
    pdf_bytes = doc.tobytes()
    doc.close()
    # Extract the embedded JPEG stream as PyMuPDF stores it so SHA matches exact extraction.
    check = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    extracted = check.extract_image(check[0].get_images()[0][0])["image"]
    check.close()
    return pdf_bytes, extracted, hashlib.sha256(pdf_bytes).hexdigest(), hashlib.sha256(extracted).hexdigest()


def test_ingest_neifu_keeps_every_cut_and_validates(tmp_path):
    import json
    import zipfile

    import pyarrow.parquet as pq

    from glyph_atlas import tables

    mod = _load_ingest_allen()
    pdf_bytes, _jpeg, pdf_sha, jpeg_sha = _make_pdf_with_jpeg(400, 300)

    zip_path = tmp_path / "neifu.zip"
    root = "篇海成化内府本原书与切框数据"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr(f"{root}/成化内府本/原书/neifu.pdf", pdf_bytes)
        z.writestr(
            f"{root}/成化内府本/书册.csv",
            "\ufeff册序,书名,版本,馆藏,馆藏号或原册名,起图,止图,图数,文件或目录,合册PDF_SHA256\n"
            f"1,改併五音類聚四聲篇海,明成化內府刊本,國立故宮博物院（臺北）,故善012362,1,1,1,原书/neifu.pdf,{pdf_sha}\n",
        )
        z.writestr(
            f"{root}/成化内府本/卷次.csv",
            "\ufeff卷,卷目,起册,止册,卷目起图,校对起图,起栏,校对止图,止栏,校对图数,首部,末部,部数,实切字头,实切字条\n"
            "2,卷第二牙音見溪二母,1,1,1,1,16,1,16,1,金部,金部,1,2,2\n",
        )
        z.writestr(
            f"{root}/成化内府本/原图.csv",
            "\ufeff图号,册序,册内图序,校对卷,原书路径,PDF页序,宽,高,原图JPEG_SHA256,起栏,止栏,右叶左界,左叶右界\n"
            f"20,1,1,2,原书/neifu.pdf,1,400,300,{jpeg_sha},16,16,,\n",
        )
        z.writestr(
            f"{root}/成化内府本/字头框.csv",
            "\ufeff全书字序,字头ID,卷,部ID,部名,余笔段,图号,栏,栏内字次,条ID,条内字次,同条头数,左,上,右,下,原印状况\n"
            "1,n0020-16-01,2,N02.01,金部,四画前,20,16,1,n02-00001,1,1,10,20,60,80,\n"
            "2,n0020-16-02,2,N02.01,金部,四画前,20,16,2,n02-00002,1,1,10,100,60,160,严重漫漶，位置估定\n",
        )
        z.writestr(
            f"{root}/两版字头对应.csv",
            "\ufeff关系,内府字头ID,内府全书字序,内府卷,内府部ID,内府部名,内府条ID,内府条内字次,内府图号,内府栏,内府栏内字次,"
            "丁亥字头ID,丁亥全书字序,丁亥卷,丁亥部ID,丁亥部名,丁亥条ID,丁亥条内字次,丁亥图号,丁亥栏,丁亥栏内字次,"
            "内府后锚ID,丁亥后锚ID,内府单侧参照状况,丁亥原印状况,人工确认记录,丁亥原包全书字序,丁亥原包栏内字次\n"
            "顺序对应,n0020-16-01,1,2,N02.01,金部,n02-00001,1,20,16,1,c0037-12-04,1,2,C02.01,金部,C02-00001,1,37,12,4,,,,,,,\n"
            "暂定丁亥删字,n0020-16-02,2,2,N02.01,金部,n02-00002,1,20,16,2,,,,,,,,,,,,,,,,,\n",
        )

    out_dir = tmp_path / "ds-neifu"
    cache_dir = tmp_path / "cache"
    report = mod.ingest_package(
        mod.NEIFU, zip_path, out_dir, make_plan=mod._neifu_plan, verify_pdf=True, stage_images=True, cache_dir=cache_dir
    )

    assert report["documents"] == 1
    assert report["pages"] == 1
    assert report["units"] == 2
    assert report["verified_jpegs"] == 1
    assert report["staged_images"] == 1
    assert report["validation_errors"] == 0
    assert tables.Dataset(out_dir).validate() == []

    units = pq.read_table(out_dir / "units.parquet").to_pylist()
    assert len(units) == 2
    assert all(u["classification"] == "unassessed" and u["text_source"] is None for u in units)
    by_id = {u["id"]: u for u in units}
    m1 = json.loads(by_id["ph-npm-neifu:allen-n0020-16-01:0"]["meta"])
    assert m1["allen"]["correspondence"]["chenghua_head"] == "c0037-12-04"
    m2 = json.loads(by_id["ph-npm-neifu:allen-n0020-16-02:0"]["meta"])
    assert m2["allen"]["condition"] == "严重漫漶，位置估定"
    assert m2["allen"]["correspondence"]["relation"] == "暂定丁亥删字"


def test_ingest_jin_follows_revisions_and_keeps_published_crops(tmp_path):
    import csv
    import json

    import pyarrow.parquet as pq

    from glyph_atlas import tables
    from glyph_atlas.schema import Box, Unit

    mod = _load_ingest_allen()
    pdf_bytes, _jpeg, pdf_sha, jpeg_sha = _make_pdf_with_jpeg(400, 300)

    def write(root: str, name: str, rows: list[dict[str, object]]) -> Path:
        path = tmp_path / root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            out = csv.DictWriter(f, fieldnames=list(rows[0]))
            out.writeheader()
            out.writerows(rows)
        return tmp_path / root

    def head(seq: int, hid: str, at: int, top: int, **extra: object) -> dict[str, object]:
        return {"全书字序": seq, "字头ID": hid, "卷": 2, "部ID": "J02.01", "部名": "金部", "余笔段": "四", "图号": 41,
                "栏": 5, "栏内字次": at, "条ID": f"j02-{seq:05d}", "条内字次": 1, "同条头数": 1,
                "左": 10, "上": top, "右": 50, "下": top + 40, "原印状况": "", **extra}

    write("jin", "金刊本/书册.csv", [{"册序": 2, "文件或目录": "原书/jin.pdf", "合册PDF_SHA256": pdf_sha}])
    write("jin", "金刊本/卷次.csv", [{"卷": 2, "卷目": "卷第二"}])
    write("jin", "金刊本/原图.csv", [{"图号": 41, "册序": 2, "册内图序": 1, "校对卷": 2, "原书路径": "原书/jin.pdf",
                                  "PDF页序": 1, "宽": 400, "高": 300, "原图JPEG_SHA256": jpeg_sha}])
    package = write("jin", "金刊本/字头框.csv", [head(1, "j0041-05-01", 1, 20), head(2, "j0041-05-02", 2, 150)])
    (package / "金刊本/原书").mkdir()
    (package / "金刊本/原书/jin.pdf").write_bytes(pdf_bytes)
    # The revision inserts a head above the second one, whose id moves from -02 to -03.
    revision = write("rev", "字头框修订.csv", [
        {"操作": "修改", **head(2, "j0041-05-03", 3, 150)}, {"操作": "新增", **head(3, "j0041-05-02", 2, 80)}])
    pair = {"关系": "字头对应", "核查状态": "程序筛查", "丁亥条ID": "C1", "金刊内府参照字头ID": ""}
    pairs = write("pairs", "金刊本与成化丁亥本逐字头对应.csv", [
        {**pair, "金刊字头ID": "j0041-05-01", "丁亥字头ID": "c0001-01-01", "金刊内府参照字头ID": "n0001-01-02"},
        {**pair, "金刊字头ID": "j0041-05-02", "关系": "金刊暂单见", "丁亥字头ID": "", "丁亥条ID": ""},
        {**pair, "金刊字头ID": "j0041-05-03", "丁亥字头ID": "c0001-01-02"},
        {**pair, "金刊字头ID": "", "关系": "丁亥暂单见", "丁亥字头ID": "c0001-01-03"}])
    renumbering = write("ids", "成化丁亥本字头ID替换表.csv", [{"旧字头ID": "c0001-01-04", "新字头ID": "c0001-01-01"}])
    write("ids", "成化内府本字头ID替换表.csv", [{"旧字头ID": "n0001-01-01a", "新字头ID": "n0001-01-02"}])
    later = write("later", "字头框与编号.csv", [{"操作": "补切", "新字头ID": "c0002-01-01", "原库编号": "c0002-01-y0382"}])
    write("later", "对应修订.csv", [{"操作": "新增对应", "对版": "金刊", "新丁亥字头ID": "c0002-01-01",
                                 "新对版字头ID": "j0041-05-02", "现对应": "字头对应", "丁亥条ID": "C2"}])

    def published(name: str, x: int, y: int, side: int = 40) -> Unit:
        return Unit(
            id=f"ph-npm-jin:{name}:0", document_id="pianhai-npm-jin:2", page_id="pianhai-npm-jin:41",
            box=Box(x=x, y=y, w=side, h=side), kind="char", role="headword", granularity="char", text_source="金",
            unicode="U+91D1", classification="identified", script="han", style="unassessed", method="detect-align",
            review="machine", active=True, meta={"label": "table headword"})

    def plan(src):
        plan = mod._jin_plan(src, *(mod.PackageSource(p) for p in (revision, pairs, renumbering, later)))
        plan.published = [published("r1", 12, 24), published("r2", 30, 95), published("r3", 20, 160, 20)]
        return plan

    out = tmp_path / "ds"
    report = mod.ingest_package(mod.JIN, package, out, make_plan=plan)
    assert report["units"] == 4
    assert report["published"] == {"redrawn": 2, "kept": 1}
    assert report["correspondence_counts"] == {"字头对应": 3, "金刊暂单见": 0, "丁亥暂单见": 1}
    assert tables.Dataset(out).validate() == []
    page = pq.read_table(out / "pages.parquet").to_pylist()[0]
    assert page["image"].endswith("#file=NPM-K3A004078.pdf&page=1")

    units = {u["id"].split(":")[1]: u for u in pq.read_table(out / "units.parquet").to_pylist()}
    meta = {name: json.loads(u["meta"]) for name, u in units.items()}
    assert set(units) == {"r1", "r2", "r3", "allen-j0041-05-02"}
    # The published crop on allen's first head keeps its id and label and takes the box.
    assert (units["r1"]["box"]["x"], units["r1"]["box"]["y"], units["r1"]["text_source"]) == (10, 20, "金")
    assert meta["r1"]["allen"]["correspondence"] == {
        "relation": "字头对应", "check": "程序筛查", "chenghua_head": "c0001-01-04", "chenghua_entry": "C1",
        "neifu_head": "n0001-01-01a"}
    assert (units["r2"]["box"]["y"], "allen" in meta["r2"]) == (95, False)
    # A cut too tight around the glyph lies inside its head and grows to it.
    assert (units["r3"]["box"]["y"], units["r3"]["box"]["h"], meta["r3"]["allen"]["head"]) == (150, 40, "j0041-05-03")
    assert units["allen-j0041-05-02"]["text_source"] is None
    assert meta["allen-j0041-05-02"]["allen"]["correspondence"]["chenghua_head"] == "c0002-01-y0382"


def test_apply_revision_patch_updates_adds_and_is_idempotent(tmp_path):
    import json
    import zipfile

    import pyarrow.parquet as pq

    from glyph_atlas import tables
    from glyph_atlas.schema import Box, Document, Line, Page, Rights, Unit

    mod = _load_ingest_allen()

    def make_dataset(ds_dir: Path, book: str, prefix: str, page_no: int, units: list[Unit]) -> None:
        ds_dir.mkdir(parents=True, exist_ok=True)
        doc = Document(
            id=f"{book}:14",
            title=f"{book} 卷十四",
            holder="test",
            production="printed/woodblock",
            origin="china",
            genre=["dictionary"],
            image_kind="flat-reproduction",
            image_rights=Rights(licence="PD", holder="test", attribution="test"),
            text_rights=Rights(licence="unknown", holder="玄晖allen", attribution="test"),
        )
        page = Page(
            id=f"{book}:{page_no}",
            document_id=f"{book}:14",
            seq=page_no - 1,
            image=f"https://example.org/{book}/{page_no}.jpg",
            width=2500,
            height=2000,
            sha256="0" * 64,
            image_kind="flat-reproduction",
        )
        tables.write(ds_dir / "documents.parquet", [doc], Document)
        tables.write(ds_dir / "pages.parquet", [page], Page)
        tables.write(ds_dir / "lines.parquet", [], Line)
        tables.write(ds_dir / "units.parquet", units, Unit)

    ch_in = tmp_path / "ch_in"
    zd_in = tmp_path / "zd_in"
    make_dataset(
        ch_in,
        "pianhai-npm-chenghua",
        "ph-npm-chenghua",
        529,
        [
            # Exact match to 原包 box -> should be revised.
            Unit(
                id="ph-npm-chenghua:allen-c0529-17-01:0",
                document_id="pianhai-npm-chenghua:14",
                page_id="pianhai-npm-chenghua:529",
                box=Box(x=100, y=100, w=80, h=70),
                kind="char",
                role="headword",
                granularity="char",
                classification="unassessed",
                script="han",
                method="detect-align",
                review="machine",
                active=True,
                meta={"boxes": "allen"},
            ),
            # Locally edited box -> must NOT be clobbered.
            Unit(
                id="ph-npm-chenghua:allen-c0529-17-02:0",
                document_id="pianhai-npm-chenghua:14",
                page_id="pianhai-npm-chenghua:529",
                box=Box(x=305, y=305, w=75, h=75),
                kind="char",
                role="headword",
                granularity="char",
                classification="unassessed",
                script="han",
                method="detect-align",
                review="machine",
                active=True,
                meta={"boxes": "allen"},
            ),
        ],
    )
    make_dataset(
        zd_in,
        "pianhai-zinbun-zhengde",
        "ph-zinbun-zhengde",
        555,
        [
            Unit(
                id="ph-zinbun-zhengde:allen-z0555-17-y0840:0",
                document_id="pianhai-zinbun-zhengde:14",
                page_id="pianhai-zinbun-zhengde:555",
                box=Box(x=508, y=838, w=89, h=71),
                kind="char",
                role="headword",
                granularity="char",
                classification="unassessed",
                script="han",
                method="detect-align",
                review="machine",
                active=True,
                meta={"boxes": "allen"},
            ),
        ],
    )

    patch_zip = tmp_path / "patch.zip"
    root = "篇海成化丁亥本与正德本切框及对应修订-2026-12-21"
    with zipfile.ZipFile(patch_zip, "w") as z:
        z.writestr(
            f"{root}/成化本/已有框修订对照.csv",
            "\ufeff对象,卷,图号,栏,字头ID,条ID,条内字次,段次,原包左,原包上,原包右,原包下,修订左,修订上,修订右,修订下\n"
            "字头,14,529,17,c0529-17-01,C14-48689,1,,100,100,180,170,100,100,180,185\n"
            "字头,14,529,17,c0529-17-02,C14-48690,1,,300,300,380,380,300,300,380,395\n",
        )
        z.writestr(
            f"{root}/成化本/补切字头.csv",
            "\ufeff字头ID,卷,部名,余笔段,图号,栏,左,上,右,下,本次条ID,条内字次,补切方式,前一字头参考ID,前头图号,前头栏,前头上坐标\n"
            "c0529-17-y0834,14,酉部,十六,529,17,773,834,849,901,C14-48689a0001,1,独立字条,c0529-17-01,529,17,537\n",
        )
        z.writestr(
            f"{root}/正德本/补切字头.csv",
            "\ufeff字头ID,卷,部名,余笔段,图号,栏,左,上,右,下,本次条ID,条内字次,补切方式,前一字头参考ID,前头图号,前头栏,前头上坐标\n"
            "z0555-17-y1054,14,酉部,十六,555,17,509,1054,600,1136,Z14-48787a0001,1,独立字条,z0555-17-y0840,555,17,838\n",
        )
        z.writestr(
            f"{root}/补切相关对应.csv",
            "\ufeff类型,成化字头ID,成化来源,成化图号,成化栏,成化左,成化上,成化右,成化下,"
            "正德字头ID,正德来源,正德图号,正德栏,正德左,正德上,正德右,正德下\n"
            "成化补切,c0529-17-y0834,补切,529,17,773,834,849,901,z0555-17-y0840,已有参照,555,17,508,838,597,909\n"
            "正德补切,c0529-17-02,已有参照,529,17,774,1036,853,1098,z0555-17-y1054,补切,555,17,509,1054,600,1136\n",
        )

    collation_file = tmp_path / "collation.json"
    collation_file.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "c0529-17-02|z0555-17-y0840",
                        "cls": "diff-char",
                        "ch": ["c0529-17-02"],
                        "zh": ["z0555-17-y0840"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    out1 = tmp_path / "patched1"
    rep1 = mod.apply_revision_patch(patch_zip, ch_in, zd_in, out1, collation_path=collation_file)
    assert len(rep1["chenghua"]["revised_applied"]) == 1
    assert rep1["chenghua"]["revised_skipped"][0]["reason"] == "local_box_differs"
    assert len(rep1["chenghua"]["added_applied"]) == 1
    assert len(rep1["zhengde"]["added_applied"]) == 1
    assert rep1["collation_conflicts"][0]["pair_id"] == "c0529-17-02|z0555-17-y0840"

    ch_units = {u["id"]: u for u in pq.read_table(out1 / "pianhai-npm-chenghua/units.parquet").to_pylist()}
    assert ch_units["ph-npm-chenghua:allen-c0529-17-01:0"]["box"] == {"x": 100, "y": 100, "w": 80, "h": 85}
    assert ch_units["ph-npm-chenghua:allen-c0529-17-02:0"]["box"] == {"x": 305, "y": 305, "w": 75, "h": 75}
    assert "ph-npm-chenghua:allen-c0529-17-y0834:0" in ch_units

    # Second pass on patched output must be idempotent.
    out2 = tmp_path / "patched2"
    rep2 = mod.apply_revision_patch(
        patch_zip,
        out1 / "pianhai-npm-chenghua",
        out1 / "pianhai-zinbun-zhengde",
        out2,
    )
    assert len(rep2["chenghua"]["revised_applied"]) == 0
    assert len(rep2["chenghua"]["added_applied"]) == 0
    assert len(rep2["zhengde"]["added_applied"]) == 0


def test_later_revisions_keep_unit_names_when_allen_renumbers(tmp_path):
    """The 2026-12-24 package gives a new head the id an existing head was delivered under."""
    import json

    import pyarrow.parquet as pq

    from glyph_atlas import tables
    from glyph_atlas.schema import Box, Document, Line, Page, Rights, Unit

    mod = _load_ingest_allen()

    def make_dataset(book: str, prefix: str, page_no: int, heads: dict[str, tuple[int, int, int, int]]) -> Path:
        out = tmp_path / "in" / book
        out.mkdir(parents=True)
        rights = Rights(licence="PD", holder="test", attribution="test")
        doc = Document(
            id=f"{book}:12", title=book, holder="test", production="printed/woodblock", origin="china",
            genre=["dictionary"], image_kind="flat-reproduction", image_rights=rights, text_rights=rights,
        )
        pages = [
            Page(
                id=f"{book}:{n}", document_id=doc.id, seq=n - 1, image=f"https://example.org/{book}/{n}.jpg",
                width=3000, height=2500, sha256="0" * 64, image_kind="flat-reproduction",
            )
            for n in (page_no, page_no + 1)
        ]
        units = [
            Unit(
                id=f"{prefix}:allen-{head}:0", document_id=doc.id, page_id=pages[0].id,
                box=Box(x=x, y=y, w=r - x, h=b - y), kind="char", role="headword", granularity="char",
                classification="unassessed", script="han", method="detect-align", review="machine", active=True,
                meta={"boxes": "allen", "allen": {"head": head, "at": at}},
            )
            for at, (head, (x, y, r, b)) in enumerate(heads.items(), 1)
        ]
        tables.write(out / "documents.parquet", [doc], Document)
        tables.write(out / "pages.parquet", pages, Page)
        tables.write(out / "lines.parquet", [], Line)
        tables.write(out / "units.parquet", units, Unit)
        return out

    def units_of(path: Path) -> dict[str, dict]:
        rows = pq.read_table(path / "units.parquet").to_pylist()
        return {u["id"].split("allen-")[1][:-2]: {**u, "allen": json.loads(u["meta"])["allen"]} for u in rows}

    def write(root: Path, name: str, rows: list[dict[str, object]]) -> None:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    neifu = make_dataset(
        "pianhai-npm-neifu", "ph-npm-neifu", 301,
        {"n0301-23-04": (474, 1918, 578, 2022), "n0301-24-01": (381, 466, 485, 577)},
    )
    chenghua = make_dataset("pianhai-npm-chenghua", "ph-npm-chenghua", 427, {"c0427-09-01": (1468, 581, 1543, 654)})
    zhengde = make_dataset("pianhai-zinbun-zhengde", "ph-zinbun-zhengde", 447, {"z0447-09-01": (1218, 536, 1304, 616)})

    place = {"条内字次": 1, "同条头数": 1}
    first = tmp_path / "rev22"
    write(first, "成化内府本/补切字头.csv", [
        {"字头ID": "n0301-23-04a", "卷": 12, "部ID": "N12.13", "部名": "水部", "余笔段": "九", "图号": 301, "栏": 23,
         "栏内字次": 5, "条ID": "n12-1a", **place, "左": 474, "上": 2100, "右": 578, "下": 2200, "原印状况": "缺印估位"}])
    write(first, "成化内府本/原有字头字次更新.csv", [
        {"字头ID": "n0301-24-01", "栏": 24, "栏内字次": 2, "条ID": "n12-03947", **place}])
    write(first, "成化内府本/字头框修订.csv", [
        {"字头ID": "n0301-24-01", "原左": 381, "原上": 466, "原右": 485, "原下": 577, "左": 390, "上": 466, "右": 485, "下": 577}])
    write(first, "两版字头对应.csv", [{"关系": "暂定丁亥删字", "内府字头ID": "n0301-23-04a", "丁亥字头ID": ""}])
    with pytest.raises(ValueError, match="pianhai-npm-neifu"):
        mod.apply_later_revision(first, {"pianhai-npm-chenghua": chenghua}, tmp_path / "none")
    rep = mod.apply_later_revision(first, {"pianhai-npm-neifu": neifu}, tmp_path / "out22")
    assert rep["books"]["pianhai-npm-neifu"]["changed_pages"] == ["pianhai-npm-neifu:301"]
    got = units_of(tmp_path / "out22/pianhai-npm-neifu")
    assert got["n0301-24-01"]["box"] == {"x": 390, "y": 466, "w": 95, "h": 111}
    assert got["n0301-24-01"]["allen"]["at"] == 2
    assert got["n0301-23-04a"]["allen"]["condition"] == "缺印估位"
    assert got["n0301-23-04a"]["unicode"] is None

    second = tmp_path / "rev24"
    write(second, "字头框与编号.csv", [
        {"版本": "丁亥", "操作": "补切", "原字头ID": "", "新字头ID": "c0427-09-01", "原库编号": "c0427-09-y0382", "卷": 12,
         "部ID": "C12.13", "部名": "水部", "余笔段": "九", "图号": 427, "栏": 9, "新栏内字次": 1, "条ID": "C12-38685a0001",
         **place, "左": 1468, "上": 382, "右": 1535, "下": 458},
        {"版本": "丁亥", "操作": "栏内顺延", "原字头ID": "c0427-09-01", "新字头ID": "c0427-09-02", "原库编号": "c0427-09-01",
         "卷": 12, "部ID": "C12.13", "部名": "水部", "余笔段": "九", "图号": 427, "栏": 9, "新栏内字次": 2, "条ID": "C12-38686",
         **place, "左": 1468, "上": 581, "右": 1543, "下": 654},
        {"版本": "正德", "操作": "补切", "原字头ID": "", "新字头ID": "z0447-09-y0300", "原库编号": "z0447-09-y0300", "卷": 12,
         "部ID": "Z12.13", "部名": "水部", "余笔段": "九", "图号": 447, "栏": 9, "新栏内字次": 1, "条ID": "Z12-38754a0001",
         **place, "左": 1226, "上": 300, "右": 1300, "下": 386}])
    write(second, "对应修订.csv", [
        {"操作": "新增对应", "对版": "内府", "新丁亥字头ID": "c0427-09-01", "丁亥条ID": "C12-38685a0001",
         "原对版字头ID": "n0301-23-04", "现对应": "顺序对应"},
        {"操作": "更新引用", "对版": "内府", "新丁亥字头ID": "c0427-09-02", "丁亥条ID": "C12-38686",
         "原对版字头ID": "n0301-24-01", "现对应": "顺序对应"}])
    inputs = {"pianhai-npm-neifu": tmp_path / "out22/pianhai-npm-neifu",
              "pianhai-npm-chenghua": chenghua, "pianhai-zinbun-zhengde": zhengde}
    mod.apply_later_revision(second, inputs, tmp_path / "out24")
    got = units_of(tmp_path / "out24/pianhai-npm-chenghua")
    assert got["c0427-09-01"]["box"] == {"x": 1468, "y": 581, "w": 75, "h": 73}  # the old head, not the new one
    assert got["c0427-09-01"]["allen"]["at"] == 2
    assert got["c0427-09-y0382"]["box"]["y"] == 382
    pairs = units_of(tmp_path / "out24/pianhai-npm-neifu")
    assert pairs["n0301-23-04"]["allen"]["correspondence"]["chenghua_head"] == "c0427-09-y0382"
    assert "correspondence" not in pairs["n0301-24-01"]["allen"]
    changed = tmp_path / "out24/pianhai-npm-chenghua-changed"
    assert pq.read_table(changed / "pages.parquet").column("id").to_pylist() == ["pianhai-npm-chenghua:427"]
    assert tables.Dataset(changed).validate() == []
    assert not (tmp_path / "out24/pianhai-npm-neifu-changed").exists()

    again = {book: tmp_path / "out24" / book for book in inputs}
    rep = mod.apply_later_revision(second, again, tmp_path / "again")
    assert all(not r["added_applied"] and not r["meta_applied"] for r in rep["books"].values())


def _front_inputs(tmp_path, mod):
    """A front-matter package of one head per printing, the printings' scans and their current datasets.

    The 內府本 scan already holds a 日部 crop, at (200, 20, 260, 80).
    """
    import hashlib

    from PIL import Image

    from glyph_atlas import tables
    from glyph_atlas.schema import Box, Document, Line, Page, Unit

    def write_csv(path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    package, scans, datasets = tmp_path / "front", tmp_path / "scans", {}
    head = {"丁亥": ("c0028-12-01", "28", "1", "背篇列部"), "正德": ("z0019-12-01", "19", "1", "背篇列部"),
            "内府": ("n0409-15-01", "409", "卷末夹叶", "背篇列部"), "金刊": ("j0002-16-01", "2", "卷前", "背篇列部")}
    for edition in mod.FRONT_EDITIONS:
        hid, number, volume, part = head[edition.short]
        folder = scans / edition.scan_folder
        if edition.short == "正德":
            path = "原书/第一册/A0400019.jpg"
            (folder / path).parent.mkdir(parents=True)
            Image.new("RGB", (400, 300), "white").save(folder / path)
            digest = hashlib.sha256((folder / path).read_bytes()).hexdigest()
        else:
            path = f"原书/{edition.copy}.pdf"
            pdf, _, _, digest = _make_pdf_with_jpeg(400, 300)
            (folder / path).parent.mkdir(parents=True)
            (folder / path).write_bytes(pdf)
        write_csv(folder / "原图.csv", [{"图号": number, "册序": "1", "册内图序": number, "原书路径": path, "PDF页序": "1",
                                         "宽": "400", "高": "300", "原图JPEG_SHA256": digest}])
        write_csv(package / edition.folder / "原图索引.csv",
                  [{"图号": number, "宽": "400", "高": "300", "原图JPEG_SHA256": digest}])
        write_csv(package / edition.folder / "字头.csv",
                  [{"字头ID": hid, "册序": "1", "卷": volume, "图号": number, "栏": hid[6:8], "栏内字次": "1", "部分": part,
                    "分组": "見母", "条ID": "X-1", "条内字次": "1", "左": "10", "上": "20", "右": "60", "下": "80"}])

        base = datasets[edition.book] = tmp_path / "current" / edition.book
        base.mkdir(parents=True)
        document = mod._build_document(mod.NEIFU, "15", volume_title="日部").model_copy(update={"id": f"{edition.book}:15"})
        shared = edition.short == "内府"
        page = Page(id=f"{edition.book}:{number if shared else 500}", document_id=document.id, seq=0, image="https://example.org/a",
                    width=400, height=300, sha256=digest, style="unassessed", image_kind="flat-reproduction")
        unit = Unit(id=f"{edition.prefix}:allen-{hid[0]}0409-01-01:0", document_id=document.id, page_id=page.id,
                    box=Box(x=200, y=20, w=60, h=60), kind="char", role="headword", granularity="char", text_source="日",
                    unicode="U+65E5", classification="identified", script="han", style="unassessed", method="detect-align",
                    review="machine", active=True, meta={"boxes": "allen"})
        for name, model, rows in (("documents", Document, [document]), ("pages", Page, [page]), ("lines", Line, []), ("units", Unit, [unit])):
            tables.write(base / f"{name}.parquet", rows, model)

    for table, (a, b) in mod.FRONT_PAIRS.items():
        paired = (a, b) != ("金刊", "丁亥")
        rows = [{"字序": "顺序对应", "备注": "", f"{a}字头ID": head[a][0], f"{b}字头ID": head[b][0] if paired else ""}]
        if not paired:
            rows.append({"字序": "", "备注": "丁亥增", f"{a}字头ID": "", f"{b}字头ID": head[b][0]})
        if "正德" not in (a, b):
            rows = [{**row, "关系": "对应" if paired else "单见"} for row in rows]
        write_csv(package / table, rows)
    return package, scans, datasets


def test_ingest_front_adds_pages_and_keeps_the_crops_of_a_shared_one(tmp_path):
    from glyph_atlas import tables

    mod = _load_ingest_allen()
    package, scans, datasets = _front_inputs(tmp_path, mod)
    out = tmp_path / "out"
    report = mod.ingest_front(package, [scans], datasets, out, stage_images=True, cache_dir=tmp_path / "cache")

    assert {b: (r["pages"], r["added"], r["kept"]) for b, r in report["books"].items()} == {
        "pianhai-npm-chenghua": (1, 1, 0), "pianhai-zinbun-zhengde": (1, 1, 0),
        "pianhai-npm-neifu": (1, 1, 1), "pianhai-npm-jin": (1, 1, 0)}
    assert report["staged_images"] == 3  # the shared 內府本 scan is published already

    neifu = {u.id: u for u in tables.Dataset(out / "pianhai-npm-neifu").read("units")}
    old = neifu["ph-npm-neifu:allen-n0409-01-01:0"]
    assert (old.text_source, old.box.x) == ("日", 200)
    # The shared page keeps its volume, and its new crop goes with it.
    assert neifu["ph-npm-neifu:allen-n0409-15-01:0"].document_id == "pianhai-npm-neifu:15"

    jin = tables.Dataset(out / "pianhai-npm-jin")
    (document,), (page,), (unit,) = jin.read("documents"), jin.read("pages"), jin.read("units")
    assert (document.id, document.meta["volume"]) == ("pianhai-npm-jin:0", "卷前")
    assert document.title.startswith("改併五音類聚四聲篇海卷前（") and "volume_title" not in document.meta
    assert page.image == "https://rarebooks-maps.npm.edu.tw/#file=NPM-K3A004077.pdf&page=2"
    assert unit.meta["allen"]["pairs"] == [
        {"with": "npm-chenghua", "head": None, "relation": "单见", "order": "顺序对应"},
        {"with": "npm-neifu", "head": "n0409-15-01", "relation": "对应", "order": "顺序对应"}]


def test_ingest_front_refuses_a_box_over_a_published_crop(tmp_path):
    mod = _load_ingest_allen()
    package, scans, datasets = _front_inputs(tmp_path, mod)
    table = package / "成化内府本" / "字头.csv"
    table.write_text(table.read_text(encoding="utf-8").replace(",10,20,60,80", ",205,20,262,80"), encoding="utf-8")
    with pytest.raises(ValueError, match="covers a crop already on pianhai-npm-neifu:409"):
        mod.ingest_front(package, [scans], datasets, tmp_path / "out")


def test_ingest_front_refuses_an_id_the_printing_already_uses(tmp_path):
    mod = _load_ingest_allen()
    package, scans, datasets = _front_inputs(tmp_path, mod)
    # The 丁亥本 dataset has this id on another scan.
    table = package / "成化丁亥本" / "字头.csv"
    table.write_text(table.read_text(encoding="utf-8").replace("c0028-12-01", "c0409-01-01"), encoding="utf-8")
    with pytest.raises(ValueError, match="allen-c0409-01-01:0 is already in the dataset"):
        mod.ingest_front(package, [scans], datasets, tmp_path / "out")


def test_ingest_front_adds_a_page_to_a_volume_the_printing_already_has(tmp_path):
    from glyph_atlas import tables
    from glyph_atlas.schema import Document, Unit

    mod = _load_ingest_allen()
    package, scans, datasets = _front_inputs(tmp_path, mod)
    base = datasets["pianhai-npm-chenghua"]
    (old,) = tables.read(base / "documents.parquet", Document)
    first = old.model_copy(update={"id": "pianhai-npm-chenghua:1", "title": old.title.replace("卷十五", "卷一"),
                                   "meta": {**old.meta, "volume": "卷一"}})
    tables.write(base / "documents.parquet", [first, old], Document)
    mod.ingest_front(package, [scans], datasets, tmp_path / "out")
    (document,) = tables.read(tmp_path / "out/pianhai-npm-chenghua/documents.parquet", Document)
    assert document == first
    assert len(tables.read(tmp_path / "out/pianhai-npm-chenghua/units.parquet", Unit)) == 1
