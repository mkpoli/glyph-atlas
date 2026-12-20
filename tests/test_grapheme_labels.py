import hashlib
import importlib.util
import json
import unicodedata
import zipfile
from pathlib import Path

import pytest
import yaml

from glyph_atlas import refs, structures

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_grapheme_labels", ROOT / "scripts/build_grapheme_labels.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


@pytest.fixture(scope="module")
def built():
    return build.build_labels()


@pytest.fixture(scope="module")
def labels(built):
    return built[0]


@pytest.fixture(scope="module")
def simplified_endings(built):
    return built[1]


@pytest.fixture(scope="module")
def base_labels():
    return build.labels(counts={})


@pytest.fixture(scope="module")
def edges():
    return build.edges()


@pytest.fixture(scope="module")
def older(edges):
    return build.older_forms(edges[0])


def test_the_shipped_labels_are_the_tables(labels, simplified_endings):
    assert json.loads(build.LABELS.read_text(encoding="utf-8")) == labels
    assert json.loads(build.SIMPLIFIED_LABELS.read_text(encoding="utf-8")) == simplified_endings


def test_the_base_labels_are_the_older_form_the_head_and_the_simplified_form(base_labels):
    read = {head: base_labels.get(head, head) for head in "図竜国語馬線鉄説仮来参弯歩青後"}
    assert read == {
        "図": "圖図图", "竜": "龍竜龙", "国": "國国", "語": "語语", "馬": "馬马", "線": "線线", "鉄": "鐵鉄铁", "説": "説说",
        "仮": "假仮", "来": "來来", "参": "參参", "弯": "彎弯", "歩": "步歩", "青": "青", "後": "後",
    }  # fmt: skip


def test_supplemented_labels_fill_up_to_three_with_most_frequent_distinct_shapes(labels, simplified_endings):
    # Already 3-char labels stay unchanged.
    assert labels["図"] == "圖図图"
    assert labels["竜"] == "龍竜龙"
    # 2-char and 1-char labels are supplemented up to 3 with top attested shapes, keeping 简体字 last.
    assert labels["国"] == "國国圀"
    assert labels["殺"] == "殺𢁛杀"
    assert labels["は"] == "は𛂞𛂦"
    assert labels["ね"] == "ねネ𛄧"
    assert labels["春"] == "春旾萅"
    # Canonical IVS head is preserved while supplementing up to 3 display clusters.
    assert labels["器"].startswith("器\U000E0103")
    assert len(build.label_clusters(labels["器"])) == 3
    # Supplemented non-simplified shapes are never marked as trailing 简体字.
    assert "杀" in simplified_endings
    assert "圀" not in simplified_endings
    assert "萅" not in simplified_endings
    assert "𛂦" not in simplified_endings
    # Small Seal, registered drawn forms, and same-構形 forms supplement when distinct non-seal forms leave room.
    assert labels["切"] == "切\U0003dc8a"
    assert labels["事"] == "事\U000f0000\U000f0001"
    assert labels["屑"] == "屑㞕\U0003e85c"
    assert labels["語"] == "語\U0003d68c语"
    assert not build.is_eligible_supplement("\ue000")
    assert not build.is_eligible_supplement("\U000f9999")


def test_a_form_a_standard_joined_stands_in_the_base_label(base_labels):
    assert [base_labels[head] for head in "対実動備状黄温戻開閣"] == [
        "對対对", "實実实", "動动", "備备", "狀状", "黃黄", "溫温", "戾戻", "開开", "閣阁"]


def test_a_label_holds_its_head_and_characters_of_its_grapheme_once(labels):
    for head, label in labels.items():
        clusters = build.label_clusters(label)
        assert 1 <= len(clusters) <= build.TARGET_SIZE
        bases = [cluster[0] for cluster in clusters]
        assert head in bases and len(set(bases)) == len(bases)
        assert {build.grapheme(char) for char in bases} == {head}
        assert unicodedata.normalize("NFC", label) == label
        for char in bases:
            if char != head:
                assert build.is_eligible_supplement(char), (head, label, char)


def test_every_base_character_of_a_label_is_one_table_says_so(base_labels, edges, older):
    listed, simplified = build.tongyong(), set(edges[1])
    for head, label in base_labels.items():
        clusters = build.label_clusters(label)
        if len(clusters) == 1 and head in build.CANONICAL_LABELS:
            continue
        for char in set(label) - {head, older.get(head)}:
            members = {refs.to_char(point) for point in refs.graphemes()[refs.to_code_point(head)]}
            if label[-1] == char:
                assert char in listed and any((member, char) in simplified for member in members), label
            else:
                # The character its 简体字 simplifies, of another 構形 than the head.
                assert label[0] == char and label[-1] in listed and (char, label[-1]) in simplified, label
                assert head not in older and structures.for_character(char) != structures.for_character(head), label


def test_a_head_without_an_older_form_stands_after_what_its_simplified_form_simplifies(base_labels):
    read = [base_labels.get(head, head) for head in "壷楕聡頚涜溌蝿隣弯桧"]
    assert read == ["壺壷壶", "橢楕椭", "聰聡聪", "頸頚颈", "瀆涜渎", "潑溌泼", "蠅蝿蝇", "鄰隣邻", "彎弯", "檜桧"]
    # The same 構形 drawn otherwise, and a head that simplifies itself (線: 缐) beside 綫.
    assert [base_labels.get(head, head) for head in "説税嘘粤線語"] == ["説说", "税", "嘘", "粤", "線线", "語语"]


def test_the_older_forms_are_the_jouyou_tables(edges, older):
    # 361 entries of the 文化庁 index (`joyo-2010`) print one older form and 弁 prints three.
    pairs = edges[0]
    assert len(pairs) == 364
    assert [old for new, old in pairs if new == "弁"] == ["瓣", "辨", "辯"]
    # Each 新字体–旧字体 family is one, and so are those whose forms a 異体字 relation files together.
    families = yaml.safe_load((ROOT / "data" / "vocab" / "graphemes.yaml").read_text(encoding="utf-8"))["families"].values()
    listed = {family["members"][0]: family["members"][1] for family in families if family["relation"] == "shinjitai-kyujitai"}
    assert len(listed) == 271 and listed.items() <= older.items()
    assert older.keys() - listed.keys() == set("徴巣掲撃晩暦歩歴毎渉渇痩研縁録闘麺併即戻概涙状虚錬餅温黄")


def test_a_pair_of_two_graphemes_gives_no_older_form(edges, older):
    apart = {new for new, old in edges[0] if build.grapheme(new) != build.grapheme(old)}
    assert apart == {"弁"}
    assert not apart & older.keys()


def test_no_simplified_form_of_another_member_stands_for_the_grapheme(base_labels):
    # 豐 simplifies to 丰, of another grapheme, and 滷 to 卤; 确, 黹, 砷, 簧 and 晅 are listed as they are.
    assert base_labels["豊"] == "豐豊"
    assert not set("滷确黹砷簧晅") & base_labels.keys()
    # 发 and 历 are other graphemes' too, and 寇 and 冦 are forms no table calls a simplification.
    assert [base_labels[head] for head in "発歴"] == ["發発", "歷歴"]
    # 艺 is 藝's, but the table lists the head 芸 itself.
    assert base_labels["芸"] == "藝芸"
    assert not set("寇宼") & base_labels.keys()


def test_the_general_table_is_whole():
    listed = build.tongyong()
    assert len(listed) == build.TONGYONG_SIZE and sorted(listed.values()) == list(range(1, build.TONGYONG_SIZE + 1))
    assert [listed[char] for char in "一线缐铁"] == [1, 1336, 7459, 1932]
    digest = hashlib.sha256(build.TONGYONG.read_bytes()).hexdigest()
    assert digest == "f2878b332c6b360689268793507354c698f4d86298bcf54640562ade2febeedb"


def test_another_archive_than_the_recorded_one_is_refused(tmp_path):
    archive = tmp_path / "Unihan.zip"
    with zipfile.ZipFile(archive, "w") as files:
        files.writestr("Unihan_OtherMappings.txt", "U+4E00\tkTGH\t2013:1\n")
    with pytest.raises(SystemExit, match="Unihan 18.0.0"):
        build.tongyong_table(archive)
