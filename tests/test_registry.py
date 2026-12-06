import yaml

from glyph_atlas import registry
from glyph_atlas.corpus.sources import KNOWN
from glyph_atlas.schema import Licence


def test_guangyun_chongxiu_names_the_siku_quanshu_edition():
    source = yaml.safe_load((registry.SOURCES / "guangyun-zecuntang.yaml").read_text(encoding="utf-8"))
    copy = next(copy for copy in source["copies"] if copy["id"] == "chongxiu")
    note = next(corpus["note"] for corpus in KNOWN if corpus["name"] == "guangyun-chongxiu")
    assert copy["printing"] == copy["title"] == "大宋重修廣韻（四庫全書本，五卷）"
    assert note.startswith("大宋重修廣韻（四庫全書本，五卷，Wikimedia Commons")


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
    for source in sources:
        # The Kyoto research snapshots are collected locally with unstated annotation rights, the
        # BabelStone coin article states no licence or photographer credit for its coin images, and
        # the Pianhai Tencent Docs index states no licence and is used locally without republication.
        if source.id in ("kyodokenkyu", "babelstone-tangut-coins", "pianhai"):
            assert source.licence == Licence.UNKNOWN
        else:
            assert source.licence not in (Licence.RESTRICTED, Licence.UNKNOWN)
        assert source.attribution


def test_only_the_documents_a_source_names_have_their_pages_hosted():
    hosted = registry.hosted_documents()
    assert "codh-tensho:TE00039" in hosted
    # The Tangut plates are scans of a printed edition whose hosting nobody has decided.
    assert not any(document.startswith("ecang-heishuicheng:") for document in hosted)
