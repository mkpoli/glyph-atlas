import yaml

from glyph_atlas import registry
from glyph_atlas.corpus.sources import KNOWN
from glyph_atlas.schema import Licence


def test_zihuibu_copy_credits_peking_university():
    source = yaml.safe_load((registry.SOURCES / "zihuibu.yaml").read_text(encoding="utf-8"))
    copy = next(copy for copy in source["copies"] if copy["id"] == "hyl")
    note = next(corpus["note"] for corpus in KNOWN if corpus["name"] == "zihuibu-hyl")
    assert copy["repository"] == "https://archive.org/details/02076801.cn"
    assert copy["holder"] == "北京大學圖書館"
    for text in (source["printing"], copy["of"], copy["title"], copy["attribution"], note):
        assert "北京大學圖書館" in text
        assert "Harvard-Yenching" not in text


def test_every_source_declares_a_licence_and_attribution():
    sources = registry.load()
    assert {s.id for s in sources} >= {"codh-char-shape", "hi-lab-kuzushiji", "ndl-minhon-ocr", "honkoku-data"}
    assert next(s for s in sources if s.id == "yi-bai-ids").licence == Licence.MIT
    for source in sources:
        # The Kyoto research snapshots are collected locally with unstated annotation rights, the
        # BabelStone coin article states no licence or photographer credit for its coin images, and
        # the Pianhai Tencent Docs index states no licence and is used locally without republication.
        # The chd table names no compiler, origin or terms; its pairs are in the published variant table.
        if source.id in ("kyodokenkyu", "babelstone-tangut-coins", "pianhai", "chd"):
            assert source.licence == Licence.UNKNOWN
        else:
            assert source.licence not in (Licence.RESTRICTED, Licence.UNKNOWN)
        assert source.attribution


def test_page_hosting_is_opt_out_by_default():
    assert not registry.is_page_hosting_opted_out("codh-tensho:TE00039")
    assert not registry.is_page_hosting_opted_out("zhengzitong-naj:3")
    # The Tangut plates are reader-supplied scans intentionally opted out of whole-page hosting.
    assert "ecang-heishuicheng" in registry.unhosted_sources()
    assert registry.is_page_hosting_opted_out("ecang-heishuicheng:inv-207")
    assert registry.is_page_hosting_opted_out("ecang-heishuicheng:inv-208")


def test_yupian_yuan_frame_dimensions_have_facsimile_evidence():
    source = yaml.safe_load((registry.SOURCES / "daguangyi-yupian.yaml").read_text(encoding="utf-8"))
    copy = next(copy for copy in source["copies"] if copy["id"] == "yuan")
    assert copy["printing"] == "元延祐二年圓沙書院刻本"
    note = next(note for note in source["notes"] if "original-frame dimensions" in note)
    assert "copy yuan" in note
    assert "匡高×寬 21.2×13.4 cm" in note
    assert "PDF page 2" in note
    assert "https://commons.wikimedia.org/wiki/Special:Redirect/page/124509396?page=2" in note
    assert "原書版框高二十一・二釐米寬十三・四釐米" in note
