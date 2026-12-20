"""Tests for the documents recorded for the copies of the 澤存堂本 廣韻 headwords are cut from."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import yaml

from glyph_atlas.schema import Licence

ROOT = Path(__file__).parents[1]


def test_every_copy_is_recorded_as_the_public_domain_reproduction_of_an_old_print():
    spec = importlib.util.spec_from_file_location("cut_guangyun_headwords", ROOT / "scripts" / "cut_guangyun_headwords.py")
    cut = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cut)
    source = yaml.safe_load((ROOT / "data" / "sources" / "guangyun-zecuntang.yaml").read_text(encoding="utf-8"))
    rights = {copy["id"]: cut.document_of(source, copy, copy["volumes"][0]).image_rights for copy in source["copies"]}
    assert (rights["photographs"].licence, rights["photographs"].holder_terms) == (Licence.PUBLIC_DOMAIN, Licence.UNKNOWN)
    assert (rights["ioc"].licence, rights["ioc"].holder_terms) == (Licence.PUBLIC_DOMAIN, None)
    assert (rights["song"].licence, rights["song"].holder_terms) == (Licence.PDM, None)
    assert (rights["jusong"].licence, rights["jusong"].holder_terms) == (Licence.PUBLIC_DOMAIN, None)
    assert (rights["naj"].licence, rights["naj"].holder_terms) == (Licence.PUBLIC_DOMAIN, None)
    assert (rights["chongxiu"].licence, rights["chongxiu"].holder_terms) == (Licence.PUBLIC_DOMAIN, None)
    assert (rights["siku"].licence, rights["siku"].holder_terms) == (Licence.PUBLIC_DOMAIN, None)
    # Only the flat scan's columns are read as one evenly spaced row.
    assert [copy["id"] for copy in source["copies"] if copy.get("comb")] == ["ioc"]


def test_every_volume_of_every_copy_has_a_title_of_its_own():
    spec = importlib.util.spec_from_file_location("cut_guangyun_headwords", ROOT / "scripts" / "cut_guangyun_headwords.py")
    cut = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cut)
    source = yaml.safe_load((ROOT / "data" / "sources" / "guangyun-zecuntang.yaml").read_text(encoding="utf-8"))
    titles = [cut.document_of(source, copy, volume).title for copy in source["copies"] for volume in copy["volumes"]]
    shaoxing = next(copy for copy in source["copies"] if copy["id"] == "shaoxing")
    assert [volume["volume"] for volume in shaoxing["volumes"]] == ["1", "2", "4"]
    assert len(set(titles)) == len(titles) == 38
    assert titles[0] == "廣韻卷一　上平聲（澤存堂本，韻典網照片）"
    assert "廣韻卷五　入聲（澤存堂本，東京大學藏）" in titles
    assert "廣韻卷一　上平聲（宋刊本，國立國會圖書館藏）" in titles
    assert "廣韻卷一　上平聲（宋乾道五年刻本，上海圖書館藏）" in titles
    assert "廣韻卷四　去聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）" in titles


def test_jusong_vol4_carries_yuan_replacement_printing_and_dating():
    spec = importlib.util.spec_from_file_location("cut_stream_headwords", ROOT / "scripts" / "cut_stream_headwords.py")
    cut = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cut
    spec.loader.exec_module(cut)
    source = yaml.safe_load((ROOT / "data" / "sources" / "guangyun-zecuntang.yaml").read_text(encoding="utf-8"))
    jusong = next(c for c in source["copies"] if c["id"] == "jusong")
    vol1 = cut.document_of(source, jusong, "1")
    vol4 = cut.document_of(source, jusong, "4")
    assert vol1.title == "廣韻卷一　上平聲（宋乾道五年刻本，上海圖書館藏）"
    assert [(d.start, d.end, d.kind) for d in vol1.dating] == [(1169, 1169, "publication"), (1008, 1008, "composition")]
    assert vol4.title == "廣韻卷四　去聲（元刻配補本，上海圖書館藏）"
    assert [(d.start, d.end, d.kind) for d in vol4.dating] == [(1271, 1368, "publication"), (1008, 1008, "composition")]
