from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

from glyph_atlas.dict_graphemes import (
    AmbiguousEntry,
    DictEntry,
    LLMDecision,
    classify_ambiguous,
    extract_links,
    grapheme_key,
)

ROOT = Path(__file__).resolve().parents[1]


def _load_loader_module():
    spec = importlib.util.spec_from_file_location("load_dict_graphemes", ROOT / "scripts/atlas3/load_dict_graphemes.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_backward_chain_and_section_reset():
    # Two consecutive ancient variants point back to the preceding main anchor, and a section change resets it.
    entries = [
        DictEntry("daguangyi-yupian", "e1", "天", "他前切。顛也。", section="一"),
        DictEntry("daguangyi-yupian", "e2", "𠀡", "並古文。", section="一"),
        DictEntry("daguangyi-yupian", "e3", "𠀘", "並古文。", section="一"),
        DictEntry("daguangyi-yupian", "e4", "𠀀", "上同。", section="二"),  # new section: no anchor
    ]
    links, _amb, stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert "e4" not in by_id
    # e2/e3 either link to 天's grapheme or are counted as already_same_grapheme if refs already groups them.
    expected_g = grapheme_key("天")
    for eid, ch in (("e2", "𠀡"), ("e3", "𠀘")):
        if grapheme_key(ch) == expected_g:
            assert eid not in by_id
            assert stats["already_same_grapheme"] >= 1
        else:
            assert by_id[eid].target_grapheme == expected_g
            assert by_id[eid].relation == "ancient"
            assert by_id[eid].tier == "attested"


def test_explicit_target_and_directionality_guard():
    entries = [
        # 正作X on a variant links forward to X
        DictEntry("guangyun-zecuntang", "g1", "𠍀", "正作東。", section="1"),
        # 俗作Y on a canonical lemma must NOT invert canonical -> Y
        DictEntry("guangyun-zecuntang", "g2", "東", "春方也。俗作𠍀。", section="1"),
    # Stopword guard: 同音 / 正作某 / 作訛 / 同志 must not link
        DictEntry("guangyun-zecuntang", "g3", "菄", "同音。", section="1"),
        DictEntry("guangyun-zecuntang", "g4", "鶇", "正作某。", section="1"),
        DictEntry("wujing-wenzi", "g5", "傷", "作訛", section="1"),
        DictEntry("qieyun-wangsan", "g6", "友", "同志。", section="1"),
        # 同上切 means same pronunciation (fanqie), NOT same character
        DictEntry("hongwu-zhengyun", "g7", "剿", "同上切絶也。", section="1"),
    ]
    links, amb, _stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert by_id["g1"].target_char == "東"
    assert by_id["g1"].target_grapheme == grapheme_key("東")
    for skipped in ("g2", "g3", "g4", "g5", "g6", "g7"):
        assert skipped not in by_id
    assert any(a.entry_id == "g2" for a in amb)


def test_multi_run_guards_against_book_titles_and_headers():
    entries = [
        # 風俗通 (book title) and 鍾同用 (rhyme sharing) must NOT trigger variant linking
        DictEntry("wuyin-jiyun", "w1", "明", "武瀌切田苗風俗通楚大夫伯棼之後", run_index=0, run_chars=("明", "苗")),
        DictEntry("wuyin-jiyun", "w2", "苗", "武瀌切田苗風俗通楚大夫伯棼之後", run_index=1, run_chars=("明", "苗")),
        DictEntry("wuyin-jiyun", "w3", "嶝", "候同用", run_index=0, run_chars=("嶝", "第")),
        DictEntry("wuyin-jiyun", "w4", "第", "候同用", run_index=1, run_chars=("嶝", "第")),
        # Header noise (欽定...) must NOT trigger variant linking
        DictEntry("leipian", "l1", "欽", "於悉切古文从弋", run_index=0, run_chars=("欽", "定")),
        DictEntry("leipian", "l2", "定", "於悉切古文从弋", run_index=1, run_chars=("欽", "定")),
    ]
    links, _amb, _stats = extract_links(entries)
    assert links == []


def test_ganlu_pairs_triples_and_meaning_split_guard():
    entries = [
        # Explicit 上俗下正 pair: 𠂻 -> 衷 (use distinct graphemes to verify emission)
        DictEntry("ganlu-zishu", "v01-00001", "𠂻", "上俗下正", run_index=0, run_chars=("𠂻", "衷")),
        DictEntry("ganlu-zishu", "v01-00002", "衷", "上俗下正", run_index=1, run_chars=("𠂻", "衷")),
        # Meaning distinction: 童 vs 僮 must NOT be linked!
        DictEntry("ganlu-zishu", "v01-00003", "童", "上童幼下僮僕", run_index=0, run_chars=("童", "僮")),
        DictEntry("ganlu-zishu", "v01-00004", "僮", "上童幼下僮僕", run_index=1, run_chars=("童", "僮")),
    ]
    links, _amb, stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert "v01-00003" not in by_id
    assert "v01-00004" not in by_id
    if grapheme_key("𠂻") != grapheme_key("衷"):
        assert by_id["v01-00001"].target_char == "衷"
        assert by_id["v01-00001"].relation == "vulgar"
    else:
        assert stats["already_same_grapheme"] >= 1


def test_ganlu_placeholder_box_preserves_pair_alignment(tmp_path: Path):
    from glyph_atlas.dict_graphemes import read_kanripo

    kr = tmp_path / "KR1j0023_000.txt"
    # `□庸` has a missing placeholder for the first char; the following pair `㓛功` must stay aligned!
    kr.write_text("○□庸㓛功(並上俗下正)\n", encoding="utf-8")
    entries = read_kanripo("ganlu-zishu", tmp_path)
    assert [(e.entry_id, e.char, e.run_index) for e in entries] == [
        ("v01-00001", "庸", 1),
        ("v01-00002", "㓛", 2),
        ("v01-00003", "功", 3),
    ]
    links, _amb, _stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert "v01-00001" not in by_id  # `庸` must NOT link to `㓛`
    assert by_id["v01-00002"].target_char == "功"


def test_loader_discovers_new_copy_prefixes_from_mirror(tmp_path: Path):
    loader = _load_loader_module()
    mirror_path = tmp_path / "mirror.sqlite"
    m = sqlite3.connect(mirror_path)
    m.executescript(
        "CREATE TABLE ids(text TEXT PRIMARY KEY, id INTEGER NOT NULL UNIQUE) WITHOUT ROWID;"
        "INSERT INTO ids VALUES ('lp-naj:v01-00001:0', 1), ('yp-jin:10-0:0', 2);"
    )
    m.commit()
    m.close()

    prefs = loader.source_prefixes(ROOT / "data/sources", mirror_path)
    assert "lp-naj" in prefs["leipian"]
    assert "yp-jin" not in prefs.get("daguangyi-yupian", [])


def test_longkan_forward_closing_run():
    entries = [
        DictEntry("longkan-shoujing", "1-0", "𨬒", "俗。", section="1:金:平"),
        DictEntry("longkan-shoujing", "2-0", "錙", "正。側持反。三。", section="1:金:平"),
        # Unrelated entry breaks open buffer
        DictEntry("longkan-shoujing", "3-0", "𨬒", "俗。", section="1:金:平"),
        DictEntry("longkan-shoujing", "4-0", "鎔", "音容。鑄也。", section="1:金:平"),
        # `三俗` forward opening, `古文。同上。` backward, and mid-gloss `正作扉。`
        DictEntry("longkan-shoujing", "5-0", "鎸", "三俗", section="1:金:平"),
        DictEntry("longkan-shoujing", "6-0", "鐫", "正。子全反。三。", section="1:金:平"),
        DictEntry("longkan-shoujing", "7-0", "鋑", "古文。同上。又七九反。", section="1:金:平"),
        DictEntry("longkan-shoujing", "8-0", "䤵", "俗音非。正作扉。戸〻也。", section="1:金:平"),
    ]
    links, _amb, stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert by_id["1-0"].target_char == "錙"
    assert by_id["1-0"].reason == "longkan-forward-run"
    assert "3-0" not in by_id
    if grapheme_key("鎸") != grapheme_key("鐫"):
        assert by_id["5-0"].target_char == "鐫"
    else:
        assert stats["already_same_grapheme"] >= 1
    assert by_id["7-0"].target_char == "鐫"
    assert by_id["7-0"].reason == "longkan-backward-gloss"
    assert by_id["8-0"].target_char == "扉"
    assert by_id["8-0"].reason == "explicit-gloss"


def test_kangxi_gloss_extraction():
    entries = [
        DictEntry("kangxi-zidian", "kx-0075-05", "丄", "集韻上古作丄註詳二畫"),
        DictEntry("kangxi-zidian", "kx-0075-06", "丅", "字彚補古文下字註詳二畫"),
        DictEntry("kangxi-zidian", "kx-0075-10", "𠀀", "玉篇集韻𡘋呵本字說文反丂也"),
        # Unrelated gloss naming another char in `X古作Y` where Y != headword must not match
        DictEntry("kangxi-zidian", "kx-0075-99", "丁", "集韻上古作丄"),
    ]
    links, _amb, stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    assert "kx-0075-99" not in by_id
    for eid, ch, tgt in (("kx-0075-05", "丄", "上"), ("kx-0075-06", "丅", "下"), ("kx-0075-10", "𠀀", "呵")):
        if grapheme_key(ch) != grapheme_key(tgt):
            assert by_id[eid].target_char == tgt
            assert by_id[eid].reason == "kangxi-gloss"
        else:
            assert stats["already_same_grapheme"] >= 1


def test_classify_llm_json_parser():
    spec = importlib.util.spec_from_file_location("classify_dict_graphemes_llm", ROOT / "scripts/classify_dict_graphemes_llm.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    raw = 'Here is the result:\n[{"source":"jiyun","entry_id":"v01-00001","target_char":"東","relation":"vulgar","confidence":0.9,"reason":"ok"},{"source":"jiyun","entry_id":"v01-00002","target_char":"invalid","relation":"none","confidence":0.9,"reason":"bad"}]'
    parsed = mod.parse_llm_json(raw)
    assert len(parsed) == 2
    assert parsed[0]["target_char"] == "東"
    assert parsed[1]["target_char"] is None


def test_jiyun_multi_headword_run_and_ambiguous_fallback():
    entries = [
        DictEntry("jiyun", "v01-00001", "恫", "説文痛也一曰呻吟或作痌", run_index=0, run_chars=("恫", "痌")),
        DictEntry("jiyun", "v01-00002", "痌", "説文痛也一曰呻吟或作痌", run_index=1, run_chars=("恫", "痌")),
        # Multi-headword run with no variant cue -> queued for LLM
        DictEntry("jiyun", "v01-00003", "甲", "草木初生", run_index=0, run_chars=("甲", "乙")),
        DictEntry("jiyun", "v01-00004", "乙", "草木初生", run_index=1, run_chars=("甲", "乙")),
    ]
    links, amb, _stats = extract_links(entries)
    by_id = {lnk.entry_id: lnk for lnk in links}
    if grapheme_key("痌") != grapheme_key("恫"):
        assert by_id["v01-00002"].target_char == "恫"
        assert by_id["v01-00002"].reason == "multi-headword-run"
    assert any(a.entry_id == "v01-00004" and a.reason == "multi-headword-no-cue" for a in amb)


def test_llm_hook_filters_confidence_and_validates_target():
    amb = [
        AmbiguousEntry("guangyun-zecuntang", "w108a0102", "菄", "東", "", (), "東風菜義見上注俗加艹", "ambiguous-cue"),
        AmbiguousEntry("guangyun-zecuntang", "w108a0103", "鶇", "東", "", (), "鳥名", "ambiguous-cue"),
    ]

    def fake_runner(items):
        return [
            LLMDecision("guangyun-zecuntang", "w108a0102", "東", relation="vulgar", confidence=0.92, reason="vulgar form with 艹"),
            LLMDecision("guangyun-zecuntang", "w108a0103", "東", relation="variant", confidence=0.4, reason="low confidence"),
        ]

    links = classify_ambiguous(amb, fake_runner, min_confidence=0.7)
    assert len(links) == 1
    assert links[0].entry_id == "w108a0102"
    assert links[0].target_grapheme == grapheme_key("東")
    assert links[0].tier == "derived"
    assert links[0].method == "dict-gloss-llm"


def test_atlas3_loader_resolves_claims_and_preserves_existing_human_claims(tmp_path: Path):
    loader = _load_loader_module()
    mirror_path = tmp_path / "mirror.sqlite"
    atlas_path = tmp_path / "atlas.sqlite"

    m = sqlite3.connect(mirror_path)
    m.executescript(
        "CREATE TABLE ids(text TEXT PRIMARY KEY, id INTEGER NOT NULL UNIQUE) WITHOUT ROWID;"
        "INSERT INTO ids VALUES ('gy-song:w108a0102:0', 101), ('gy-song:w108a0103:0', 102);"
    )
    m.commit()
    m.close()

    a = sqlite3.connect(atlas_path)
    for mig in sorted((ROOT / "apps/cloudflare/migrations-atlas").glob("*.sql")):
        a.executescript(mig.read_text(encoding="utf-8"))
    a.executescript(
        "INSERT INTO crops(id, kind, book, state, quiz, shuffle, cut) VALUES (101, 0, 1, 0, 0, 1, 2), (102, 0, 1, 0, 0, 2, 0);"
        # Existing human claim on crop 102 must NOT be touched.
        "INSERT INTO assertions(id,subject,crop,cut,predicate,object,tier,asserted_by,asserted_at) "
        "VALUES ('human:102','gy-song:w108a0103:0',102,0,'has_grapheme','U+4E00','observed','reviewer1','2026-12-01T00:00:00Z');"
    )
    a.commit()
    a.close()

    links = [
        {
            "source": "guangyun-zecuntang",
            "entry_id": "w108a0102",
            "char": "倲",
            "char_grapheme": "U+5032",
            "target_char": "𠍀",
            "target_grapheme": "U+20340",
            "relation": "same_as",
            "tier": "attested",
            "confidence": "0.95",
            "method": "dict-gloss",
            "reason": "backward-gloss",
            "gloss": "上同",
        },
        {
            "source": "guangyun-zecuntang",
            "entry_id": "w108a0103",
            "char": "菄",
            "char_grapheme": "U+83C4",
            "target_char": "東",
            "target_grapheme": "U+6771",
            "relation": "vulgar",
            "tier": "attested",
            "confidence": "0.95",
            "method": "dict-gloss",
            "reason": "backward-gloss",
            "gloss": "俗",
        },
    ]
    records, stats = loader.resolve_crops(links, {"guangyun-zecuntang": ["gy-song"]}, mirror_path, atlas_path)
    assert stats["matched_in_mirror"] == 2
    assert stats["skipped_existing_claim"] == 1
    assert len(records) == 1
    assert records[0]["crop"] == 101

    parts = loader.build_sql_parts(records, run_id="test-run", now="2026-12-04T00:00:00.000Z")
    assert len(parts) == 1

    a = sqlite3.connect(atlas_path)
    a.executescript("\n".join(parts[0]))
    row = a.execute(
        "SELECT subject, predicate, status, object, crop, cut FROM current_claims WHERE crop=101"
    ).fetchone()
    assert row == ("gy-song:w108a0102:0", "has_grapheme", "asserted", "U+20340", 101, 2)
    ev = a.execute("SELECT kind, ref, crop, cut FROM assertion_evidence WHERE assertion='dg:101:U+20340' ORDER BY kind").fetchall()
    assert ev == [("crop", "gy-song:w108a0102:0@cut:2", 101, 2), ("source", "guangyun-zecuntang:w108a0102", None, None)]
    a.close()
