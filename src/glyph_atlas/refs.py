"""Reference tables: the character layer, hentaigana candidates, readings and character equivalence.

Characters are literal strings and code points are `U+XXXX` strings. The tables under
`data/vocab/` are read once and cached; a table that is missing raises `MissingTable` naming the
script that writes it, so importing the module never fails over a table that has not been built.

    from glyph_atlas import refs

    refs.character("U+1B127")           # the Character row of the character layer
    refs.character("U+1B127").jibo      # ['子'], the 字母 the form derives from
    refs.grapheme("U+1B127")            # 'U+306D', the ね it is a form of
    refs.jibo("U+1B098")                # '子', the first 字母 of a character
    refs.readings("U+1B098")            # ['ね', 'こ']
    refs.candidates("ね")               # ['U+306D', 'U+1B092', ..., 'U+1B127'], likeliest first
    refs.forms("ね")                    # the same forms, the modern kana first
    refs.same("国", "國", "align-v1")   # True

`characters.tsv` is the character layer, one row per code point of the kana and the CJK unified
ideographs, built by `scripts/build_character_table.py` from Unicode's own files. It is what knows
what a character is: its name, script, 字母, readings, grapheme and confusables. A unit carries a
code point and reaches all of that through this module, so no unit repeats it.

A policy is a row of `data/vocab/equivalence-policies.yaml` naming the relations it composes;
`strict` keeps only Unicode compatibility mappings, `align-v1` adds the kana, 新旧字体 and 異体字
relations the alignment uses. A relation links characters pairwise and the links carry across a
policy, except that a kana form with several readings stands for each of them without making the
readings stand for one another. `to_code_points` and `from_code_points` convert between text and
`U+XXXX` strings.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from . import custom_parts, drawn_forms, han_component_variants, han_components
from .clusters import is_conjoining_jamo_syllable, is_one_character
from .schema import Character, Ligature, Script, VariantRef

ROOT = Path(__file__).resolve().parents[2]
VOCAB = ROOT / "data" / "vocab"
SOURCES = ROOT / "data" / "sources"
CHARACTERS_TSV = "characters.tsv"
HENTAIGANA_TSV = "hentaigana.tsv"
MJ_TSV = "mj-hentaigana.tsv"
MJ_KANJI_TSV = "mj-kanji.tsv"
#: The version in a generated MJ table's first header line, `# MJ文字情報一覧表 Ver.006.02`.
MJ_VERSION = re.compile(r"Ver\.(?P<version>[0-9.]+)")
EQUIVALENTS_TSV = "kanji-equivalents.tsv"
VARIANTS_TSV = "kanji-variants.tsv"
YIXIE_TSV = "kanji-yixie.tsv"
REGISTER_TSV = "register-only.tsv"
REGISTER_ITAI_TSV = "register-itai.tsv"
REGISTER_DISPUTED_TSV = "register-disputed.tsv"
FAMILIES_TSV = "grapheme-families.tsv"
VOICING_TSV = "kana-voicing.tsv"
COMPONENT_VARIANTS_TSV = "han-component-variants.tsv"
LAYOUT_VARIANTS_TSV = "han-layout-variants.tsv"
KANA_ORIGINS_TSV = "kana-origins.tsv"
SUSPECT_FORMS_TSV = "suspect-forms.tsv"
KOKATSUJI_FORMS_TSV = "kokatsuji-forms.tsv"
WORDS_TSV = "words.tsv"
WORD_SPELLINGS_TSV = "word-spellings.tsv"
RUBY_SPELLINGS_TSV = "ruby-spellings.tsv"
LEDGER_SPELLINGS_TSV = "ledger-spellings.tsv"
POLICIES_YAML = "equivalence-policies.yaml"
LIGATURES_YAML = "ligatures.yaml"
BUILT_BY = {
    CHARACTERS_TSV: "scripts/build_character_table.py",
    HENTAIGANA_TSV: "scripts/build_hentaigana_table.py",
    MJ_TSV: "scripts/build_mj_table.py",
    EQUIVALENTS_TSV: "scripts/build_kanji_equivalents.py",
    VARIANTS_TSV: "scripts/build_kanji_variants.py",
    YIXIE_TSV: "scripts/build_kanji_yixie.py",
    REGISTER_TSV: "nothing: it is kept by hand, one judgement per row",
    REGISTER_ITAI_TSV: "nothing: it is kept by hand, one judgement per row",
    REGISTER_DISPUTED_TSV: "nothing: it is kept by hand, one judgement per row",
    FAMILIES_TSV: "scripts/build_character_table.py",
    VOICING_TSV: "scripts/build_character_table.py",
    COMPONENT_VARIANTS_TSV: "scripts/build_han_component_variants.py",
    LAYOUT_VARIANTS_TSV: "scripts/build_han_layout_variants.py",
    KANA_ORIGINS_TSV: "scripts/build_kana_origins.py",
    SUSPECT_FORMS_TSV: "nothing: it is kept by hand from reviewers' decisions",
    KOKATSUJI_FORMS_TSV: "nothing: it is kept by hand from the blocks' shapes",
    WORDS_TSV: "nothing: it is kept by hand, citing a source per row",
    WORD_SPELLINGS_TSV: "nothing: it is kept by hand, citing a source per row",
    RUBY_SPELLINGS_TSV: "atlas ruby-spellings",
    LEDGER_SPELLINGS_TSV: "atlas review ledger-spellings",
}
#: hentaigana.tsv and mj-hentaigana.tsv joined, with the character layer for everything the two
#: kana tables do not state: the Unicode name and 字母, the MJ figure, the 音価 merged into
#: `readings`, the 戸籍統一文字番号, the 学術用変体仮名番号 and the 国語研 URL.
HENTAIGANA_FIELDS = [
    "code_point",
    "char",
    "name",
    "readings",
    "primary_reading",
    "jibo",
    "jibo_code_point",
    "unicode_readings",
    "unicode_name",
    "mj",
    "mj_name",
    "mj_readings",
    "koseki",
    "gakujutsu",
    "ninjal_url",
    "note",
]
#: the relations a policy may name, with what each one is.
RELATIONS = {
    "kana-reading": "kana forms that share one reading, katakana mapped through hiragana",
    "compatibility": "a Unicode compatibility decomposition to one CJK unified ideograph",
    "shinji-kyuji": "a 旧字 and the 常用漢字 新字 a source gives for it",
    "yixie": "a 常用漢字 and the same components in another arrangement or drawing, registered under it",
    "itai": "a 常用漢字 and any other 異体字 registered under it",
    "register": "a 常用漢字 and a character only the family register files under it; no 異体字",
    "itaiji": "characters JIS X 0213 places at one 面区点",
    "voicing": "a kana and its voiced or semi-voiced form",
    "small-kana": "a small kana and its full-size kana",
}
#: hiragana and the katakana code point 0x60 above it; U+30F6 ヶ maps to U+3096 ゖ.
KATAKANA_OFFSET = 0x60
HIRAGANA_FIRST = 0x3041
HIRAGANA_LAST = 0x3096
ARCHAIC = {"𛀁": "U+1B001", "𛄟": "U+1B11F"}
VOICING = [
    ("か", "が"), ("き", "ぎ"), ("く", "ぐ"), ("け", "げ"), ("こ", "ご"),
    ("さ", "ざ"), ("し", "じ"), ("す", "ず"), ("せ", "ぜ"), ("そ", "ぞ"),
    ("た", "だ"), ("ち", "ぢ"), ("つ", "づ"), ("て", "で"), ("と", "ど"),
    ("は", "ば", "ぱ"), ("ひ", "び", "ぴ"), ("ふ", "ぶ", "ぷ"),
    ("へ", "べ", "ぺ"), ("ほ", "ぼ", "ぽ"), ("う", "ゔ"),
]
SMALL_KANA = [
    ("ぁ", "あ"), ("ぃ", "い"), ("ぅ", "う"), ("ぇ", "え"), ("ぉ", "お"), ("っ", "つ"),
    ("ゃ", "や"), ("ゅ", "ゆ"), ("ょ", "よ"), ("ゎ", "わ"), ("ゕ", "か"), ("ゖ", "け"),
]


class MissingTable(RuntimeError):
    """A generated vocabulary table is not on disk. Run the build script that writes it."""


def to_code_point(char: str) -> str:
    """`"か"` -> `"U+304B"`; a sequence is its code points joined by a space, as the layer keys it:
    `"𛂞゙"` -> `"U+1B09E U+3099"`."""
    return " ".join(f"U+{ord(one):04X}" for one in char)


def to_char(code_point: str) -> str:
    """`"U+304B"` -> `"か"`, and a key of several code points the sequence it spells."""
    return "".join(chr(int(point.removeprefix("U+"), 16)) for point in code_point.split())


def to_code_points(text: str) -> list[str]:
    """Every code point of `text`, in order."""
    return [to_code_point(char) for char in text]


def from_code_points(code_points: Iterable[str]) -> str:
    """The text spelled by `U+XXXX` strings."""
    return "".join(to_char(code_point) for code_point in code_points)


#: The halves of the vertical くの字点 (〳〵, voiced 〴〵), each written as the whole mark.
KUNOJI_HALVES = {"〳": "〱", "〴": "〲", "〵": "〱"}
#: The group of each iteration mark (踊り字), the halves of a くの字点 with them: the kana marks are kana,
#: the ideographic marks kanji, the Tangut mark Tangut, and the Nüshu mark has no group of its own. The
#: set is the one the Worker's `odoriji.ts` lists.
ITERATION_MARK_CATEGORIES = {
    "ゝ": "kana", "ゞ": "kana", "ヽ": "kana", "ヾ": "kana", "〱": "kana", "〲": "kana",
    "〳": "kana", "〴": "kana", "〵": "kana", "々": "kanji", "〻": "kanji", "〃": "kanji",
    "\U00016FE3": "kanji", "\U00016FE0": "tangut", "\U00016FE1": "other",
}
ITERATION_MARKS = frozenset(ITERATION_MARK_CATEGORIES)


def fold_kunoji(text: str) -> str:
    """The くの字点 as one mark: 〳〵 and a lone 〳 or 〵 are 〱, 〴〵 and 〴 are 〲."""
    text = text.replace("〳〵", "〱").replace("〴〵", "〲")
    return "".join(KUNOJI_HALVES.get(char, char) for char in text)


def to_hiragana(text: str) -> str:
    """Katakana mapped through hiragana; other characters are unchanged."""
    return "".join(
        chr(ord(char) - KATAKANA_OFFSET) if 0x30A1 <= ord(char) <= 0x30F6 else char for char in text
    )


def _read_tsv(name: str) -> list[dict[str, str]]:
    path = VOCAB / name
    if not path.exists():
        raise MissingTable(f"{path} is missing; run {BUILT_BY[name]} to write it")
    with path.open(encoding="utf-8") as handle:
        rows = [line for line in handle if not line.startswith("#")]
    return [dict(row) for row in csv.DictReader(rows, delimiter="\t")]


@cache
def _unicode_rows() -> tuple[dict[str, str], ...]:
    return tuple(_read_tsv(HENTAIGANA_TSV))


@cache
def _mj_rows() -> tuple[dict[str, str], ...]:
    return tuple(_read_tsv(MJ_TSV))


@cache
def _character_rows() -> tuple[dict[str, str], ...]:
    return tuple(_read_tsv(CHARACTERS_TSV))


@cache
def _equivalence_rows() -> tuple[dict[str, str], ...]:
    return tuple(_read_tsv(EQUIVALENTS_TSV))


#: Relations of data/vocab/kanji-variants.tsv under which one character may be written for another:
#: every relation except `borrowed`, `substitute`, `non-cognate`, `spoofing` and `register`, which
#: relate different characters. A `reduction` row counts only where the MJ縮退マップ names a 正字 or a JIS
#: 包摂 (REDUCTION_KINDS); its fallback reductions and 類推 relate characters for display only.
WRITTEN_FOR = frozenset({
    "equivalent", "overlap", "semantic", "specialized-semantic", "variant", "z", "simplified",
    "shinjitai", "regional", "shuowen", "compatibility", "reduction",
})
REDUCTION_KINDS = ("親字・正字", "誤字俗字・正字", "正字・俗字等", "JIS包摂規準・UCS統合規則")
#: 古壮字 (Sawndip), a script none of the corpora is written in: a claim of cjkvi's 古壮字字典 table,
#: or a Wikidata statement one of whose writing systems (P282) is Sawndip.
SAWNDIP_TAG, SAWNDIP_ITEM = "sawndip/variant", "Q923677"


def _counts(relation: str, claim: str) -> bool:
    """Whether one claim of a row's detail (claims are joined with ` | `) relates written forms."""
    if relation == "reduction" and not any(kind in claim for kind in REDUCTION_KINDS):
        return False
    if SAWNDIP_TAG in claim:
        return False
    systems = next((part.split()[1:] for part in claim.split("; ") if part.startswith("P282 ")), [])
    return SAWNDIP_ITEM not in systems


def _ideograph(char: str) -> bool:
    """A CJK unified or compatibility ideograph, by the character layer's own names."""
    row = character(to_code_point(char)) if len(char) == 1 else None
    return row is not None and row.name.startswith(("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH"))


def _written(row: dict[str, str]) -> bool:
    """Whether one edge of the graph says one ideograph may be written for the other.

    Radicals, numerals and other non-ideographs do not. A row counts when at least one of its claims
    does (`_counts`), so a pair stated by 漢語大字典 and by the 古壮字字典 is kept for the first.
    """
    relation = row["relation"]
    return (relation in WRITTEN_FOR and any(_counts(relation, claim) for claim in row["detail"].split(" | "))
            and _ideograph(row["a"]) and _ideograph(row["b"]))


#: Written relations a character's gallery does not widen to. A simplified form and a variant in some
#: senses only are often a different character in a pre-modern text (干 for 乾 and 幹, 台 for 臺 and
#: 颱, 斗 for 鬥), so a reader sees them beside the character without their crops joining its own.
NOT_WIDENED = frozenset({"simplified", "specialized-semantic"})
#: A pair any source calls simplified is kept apart even where another table lists it as a plain variant:
#: cjkvi's 異体字 tables pair 干 with 乾 and 幹, which four sources give as simplifications. So is a pair judged to be filed together only by the
#: 戸籍統一文字 (`register`), whose other rows mostly repeat that register: 誥 and 詰 under chd.
KEPT_APART = frozenset({"simplified", "register"})


def widens(edges: Iterable[dict[str, Any]]) -> bool:
    """Whether a gallery widens across a pair, given all its edges: one widens, none keeps it apart
    and no dictionary is quoted against it (`register_disputed_edges`)."""
    edges = list(edges)
    return any(e["widens"] for e in edges) and not any(
        e["relation"] in KEPT_APART or e["source"] == REGISTER_DISPUTED for e in edges)


@cache
def variant_edges() -> tuple[dict[str, Any], ...]:
    """Every edge of data/vocab/kanji-variants.tsv as its source states it. `written` marks the ones
    under which one character may be written for the other (WRITTEN_FOR), `widens` those of them a
    gallery widens to (all but NOT_WIDENED). No edge is left out: the others (borrowed, substitute, a
    fallback reduction, …) relate different characters and are shown as such.
    """
    edges = []
    for row in _read_tsv(VARIANTS_TSV):
        written = _written(row)
        edges.append({**row, "written": written, "widens": written and row["relation"] not in NOT_WIDENED})
    return tuple(edges)


#: OpenCC's Japanese table lists a character it does not convert with itself first (`self first`).
UNCONVERTED = "self first"


def old_form(edges: Iterable[dict[str, Any]], sources: Iterable[str] | None = None) -> bool:
    """Whether a source (one of `sources`, or any) gives one of a pair as the 旧字体 of the other, given its edges."""
    return any(edge["relation"] == "shinjitai" and (sources is None or edge["source"] in sources)
               and UNCONVERTED not in edge["detail"] for edge in edges)


@cache
def register_only() -> frozenset[frozenset[str]]:
    """The pairs only the 戸籍統一文字 files together (data/vocab/register-only.tsv: 誥 and 詰)."""
    return frozenset(frozenset((row["a"], row["b"])) for row in _read_tsv(REGISTER_TSV))


#: The source id of the edges `seal_chain_edges` infers, and its citation.
SEAL_CHAIN = "seal-chain"
SEAL_CHAIN_CITATION = (
    "Inferred, stated by no source: a small seal character joined to the character whose 說文解字 隸定字 "
    "(OpenCC SealVariants) is the seal character's modern CJK equivalent (Unicode SealSources.txt "
    "kSEAL_MCJK); Glyph Atlas, CC BY-SA 4.0 (LICENSE-DATA)"
)


@cache
def seal_chain_edges() -> tuple[dict[str, Any], ...]:
    """A small seal character joined to the character written today, through its 隸定字.

    Unicode gives 𽀅 the equivalent 叓 (`small-seal`), and OpenCC gives 叓 as the 說文 隸定字 of 吏
    (`shuowen`): the two rows together make 𽀅 the seal character of 吏, which neither source says.
    Each such pair is an edge of the `small-seal` relation under the source `SEAL_CHAIN`, its detail
    the two rows it rests on. No edge is made where a source already states the pair.
    """
    rows = variant_edges()
    seals: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["relation"] == "small-seal":
            seals.setdefault(row["a"], []).append(row)
    stated = {(row["a"], row["b"]) for row in rows if row["relation"] == "small-seal"}
    found = []
    for row in rows:
        if row["relation"] != "shuowen":
            continue
        for seal in seals.get(row["b"], ()):
            if (row["a"], seal["b"]) not in stated:
                found.append({
                    "a": row["a"], "b": seal["b"], "relation": "small-seal", "source": SEAL_CHAIN,
                    "detail": f"{row['a']}→{row['b']} {row['detail']} ({row['source']}) + {seal['detail']} ({seal['source']})",
                    "written": False, "widens": False,
                })
    return tuple(sorted(found, key=lambda edge: (edge["a"], edge["b"])))


#: The source id of the edges `yixie_edges` infers, and its citation.
SAME_PARTS = "same-parts"
SAME_PARTS_CITATION = (
    "Inferred, stated by no source: 異寫字, two characters a source of this graph gives as variants and whose "
    "components, read from BabelStone's IDS, are the same in another arrangement or drawing; Glyph Atlas, "
    "CC BY-SA 4.0 (LICENSE-DATA)"
)


@cache
def yixie_edges() -> tuple[dict[str, Any], ...]:
    """The 異寫字 of data/vocab/kanji-yixie.tsv as edges of the `yixie` relation: 嶋 and 島 are one
    character with its components in two arrangements. Each names the kind of a pair other sources
    already relate, so none widens a gallery or joins a group by itself."""
    return tuple({
        "a": row["a"], "b": row["b"], "relation": "yixie", "source": SAME_PARTS, "detail": row["differs"],
        "written": False, "widens": False,
    } for row in _read_tsv(YIXIE_TSV))


#: The source id of the edges `register_itai_edges` gives, and its citation.
REGISTER_READING = "register-reading"
REGISTER_READING_CITATION = (
    "Judged: a pair the 戸籍統一文字情報 親字・正字 files together, read as two writings of one character, either in "
    "machine-assisted readings that cite no dictionary entry or from the book named with it "
    "(data/vocab/register-itai.tsv); "
    "Glyph Atlas, CC BY-SA 4.0 (LICENSE-DATA)"
)


@cache
def register_itai_edges() -> tuple[dict[str, Any], ...]:
    """The pairs of data/vocab/register-itai.tsv as `variant` edges. Each names the kind of a pair the
    register already relates, so none widens a gallery or joins a group by itself."""
    return tuple({
        "a": row["a"], "b": row["b"], "relation": "variant", "source": REGISTER_READING, "detail": row["basis"],
        "written": False, "widens": False,
    } for row in _read_tsv(REGISTER_ITAI_TSV))


#: The source id of the edges `register_disputed_edges` gives, and its citation.
REGISTER_DISPUTED = "register-disputed"
REGISTER_DISPUTED_CITATION = (
    "A dictionary that tells the two characters apart, gives one a meaning of its own or files it elsewhere, quoted with the row "
    "(data/vocab/register-disputed.tsv); 漢籍リポジトリ Kanseki Repository (Christian Wittern), CC BY-SA 4.0; "
    "『正字通』, 哈佛燕京圖書館藏, public domain"
)


@cache
def register_disputed_edges() -> tuple[dict[str, Any], ...]:
    """What a dictionary says against the pairs of data/vocab/register-disputed.tsv, as `non-cognate`
    edges beside the relations their sources state (昜 and 易: 與易不同). A row stands only for a pair in
    no common grapheme, that is no 新字体 and its 旧字体, and that the dictionary does not relate through a
    third character; the table's head gives the examples."""
    return tuple({
        "a": row["a"], "b": row["b"], "relation": "non-cognate", "source": REGISTER_DISPUTED, "detail": row["against"],
        "written": False, "widens": False,
    } for row in _read_tsv(REGISTER_DISPUTED_TSV) if row["against"])


#: The source id of the edges `register_quoted_edges` gives, and its citation.
REGISTER_QUOTED = "register-quoted"
REGISTER_QUOTED_CITATION = (
    "A dictionary that relates the two characters, quoted with the row (data/vocab/register-disputed.tsv); "
    "漢籍リポジトリ Kanseki Repository (Christian Wittern), CC BY-SA 4.0; HDIC Project (池田証寿), CC BY-SA 4.0; "
    "『正字通』, 哈佛燕京圖書館藏, public domain"
)


@cache
def register_quoted_edges() -> tuple[dict[str, Any], ...]:
    """What a dictionary says for the pairs of data/vocab/register-disputed.tsv, as `variant` edges (槑: 古文某)."""
    return tuple({
        "a": row["a"], "b": row["b"], "relation": "variant", "source": REGISTER_QUOTED, "detail": row["for"],
        "written": True, "widens": True,
    } for row in _read_tsv(REGISTER_DISPUTED_TSV) if row["for"])


@cache
def inferred_edges() -> tuple[dict[str, Any], ...]:
    """Every edge beside the table of the graph: the seal characters, the 異寫字, the judged register
    pairs and what a dictionary says for or against a disputed one."""
    return seal_chain_edges() + yixie_edges() + register_itai_edges() + register_disputed_edges() + register_quoted_edges()


@cache
def _table_edges_by_char() -> dict[str, tuple[dict[str, Any], ...]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for edge in variant_edges():
        found.setdefault(edge["a"], []).append(edge)
        if edge["b"] != edge["a"]:
            found.setdefault(edge["b"], []).append(edge)
    return {char: tuple(edges) for char, edges in found.items()}


@cache
def _edges_by_char() -> dict[str, tuple[dict[str, Any], ...]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for edge in (*variant_edges(), *inferred_edges()):
        found.setdefault(edge["a"], []).append(edge)
        if edge["b"] != edge["a"]:
            found.setdefault(edge["b"], []).append(edge)
    return {char: tuple(edges) for char, edges in found.items()}


def variant_edges_of(char: str, *, inferred: bool = True) -> tuple[dict[str, Any], ...]:
    """The edges of the 異体字 graph with `char` at either end, the inferred edges after them."""
    return (_edges_by_char() if inferred else _table_edges_by_char()).get(char, ())


@cache
def _source_citations(name: str) -> dict[str, str]:
    """The `# source <id>: <citation>` lines of one vocab table, by id, up to its first row."""
    path = VOCAB / name
    if not path.exists():
        raise MissingTable(f"{path} is missing; run {BUILT_BY[name]} to write it")
    found = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.startswith("#"):
                break
            if line.startswith("# source ") and ": " in line:
                key, citation = line[len("# source "):].rstrip("\n").split(": ", 1)
                found[key] = citation
    return found


@cache
def variant_sources() -> dict[str, str]:
    """The citation of each source of the 異体字 graph, as the table's header states it, and of the
    inferred edges."""
    return {**_source_citations(VARIANTS_TSV), SEAL_CHAIN: SEAL_CHAIN_CITATION, SAME_PARTS: SAME_PARTS_CITATION,
            REGISTER_READING: REGISTER_READING_CITATION, REGISTER_DISPUTED: REGISTER_DISPUTED_CITATION,
            REGISTER_QUOTED: REGISTER_QUOTED_CITATION}


@cache
def component_variant_sources() -> dict[str, str]:
    """The citation of each source of han-component-variants.tsv, and of the `derived-ids` tier."""
    return {**_source_citations(COMPONENT_VARIANTS_TSV), DERIVED_IDS: DERIVED_IDS_CITATION}


@cache
def layout_variant_sources() -> dict[str, str]:
    """The citation of each source of han-layout-variants.tsv."""
    path = VOCAB / LAYOUT_VARIANTS_TSV
    return _source_citations(LAYOUT_VARIANTS_TSV) if path.exists() else {}


@cache
def _variant_neighbours() -> dict[str, dict[str, set[str]]]:
    """Each ideograph's one-step variants under WRITTEN_FOR, with the sources that state each."""
    neighbours: dict[str, dict[str, set[str]]] = {}
    for row in variant_edges():
        if row["written"]:
            a, b = row["a"], row["b"]
            neighbours.setdefault(a, {}).setdefault(b, set()).add(row["source"])
            neighbours.setdefault(b, {}).setdefault(a, set()).add(row["source"])
    return neighbours


def variants(char: str) -> list[tuple[str, tuple[str, ...]]]:
    """The characters one step from `char` in the 異体字 graph, each with the sources that state it.

    Most-attested first: by the number of sources, then by code point. The graph is not closed
    under chaining: 閒 has 閑 and 間, and neither is returned for the other.
    """
    found = _variant_neighbours().get(char, {})
    return [(other, tuple(sorted(found[other]))) for other in sorted(found, key=lambda o: (-len(found[o]), o))]


#: The tier of predictions, as its own source id: substitutions from han-component-variants.tsv made
#: inside a character's decomposition. Nothing widens or merges to these — no gallery, no grapheme —
#: and a reader meets them as derived, each with the pairs that back its substitutions. This is not
#: `derived`, which is the kana a 字母 is written as.
DERIVED_IDS = "derived-ids"
DERIVED_IDS_CITATION = (
    "Predicted component variants (derived, not attested): up to two substitutions of "
    "data/vocab/han-component-variants.tsv made in a character's BabelStone IDS; "
    "Glyph Atlas, CC BY-SA 4.0 (LICENSE-DATA)"
)
#: How many derived forms a character card and the form picker list, and how many of them may be forms
#: no character has (the export stores the same ones: the fewest substitutions first, then the closest
#: sequences). Two substitutions make many sequences: 疑 has 118, and ⿰⿱匕失⿱コ疋 is the 44th.
DERIVED_SHOWN = 64
DERIVED_IDS_SHOWN = 48
#: How many routes a form keeps as its evidence, the shortest and strongest first.
DERIVED_ROUTES = 3
#: How deep a substitution may sit in a form no character has: a part of the character's own
#: sequence (1) or a part of that part's own sequence (2), as 矢 sits in 𠤕 in 疑.
DERIVED_IDS_DEPTH = 2


@cache
def component_variants() -> dict[tuple[str, str], dict[str, Any]]:
    """The kept substitutions of han-component-variants.tsv, each with the pairs that attest it.

    Keys are substitutions in the table's own order (the shorter or smaller side first); a row is
    `{"count": …, "pairs": [{"a": …, "b": …, "sources": […]}, …]}`, most of the sources the 異体字
    graph cites, because that is what attested them.
    """
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for row in _read_tsv(COMPONENT_VARIANTS_TSV):
        pairs = []
        for token in row["pairs"].split(" "):
            shape, _, stated = token.partition("=")
            left, _, right = shape.partition(":")
            pairs.append({"a": left, "b": right, "sources": stated.split("+")})
        table[_substitution(row["a"], row["b"])] = {"count": int(row["count"]), "pairs": pairs}
    return table


@cache
def layout_variants() -> dict[tuple[str, str], dict[str, Any]]:
    """The kept layout alternations of han-layout-variants.tsv, keyed by canonical template pair `(a, b)`."""
    path = VOCAB / LAYOUT_VARIANTS_TSV
    if not path.exists():
        return {}
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for row in _read_tsv(LAYOUT_VARIANTS_TSV):
        pairs = []
        for token in row["pairs"].split(" "):
            shape, _, stated = token.partition("=")
            left, _, right = shape.partition(":")
            pairs.append({"a": left, "b": right, "sources": stated.split("+")})
        table[_substitution(row["a"], row["b"])] = {
            "rule": row["rule"],
            "anchor": row["anchor"],
            "count": int(row["count"]),
            "pairs": pairs,
        }
    return table


def _substitution(left: str, right: str) -> tuple[str, str]:
    """A substitution's own spelling: the shorter (then smaller) side first, as the table stores it."""
    return (left, right) if (len(left), left) <= (len(right), right) else (right, left)


#: How many substitutes a component lists in the IDS editor, most contexts first.
SUBSTITUTES_SHOWN = 24


def ids_sequences(char: str) -> list[str]:
    """The descriptions of `char` an editor can start from: its BabelStone sequences without their
    region tags, each once, with BabelStone `{n}` custom parts normalized to `&X-NNNNN;`, keeping
    those a written form may hold."""
    from .representation import described

    found: list[str] = []
    for sequence in han_components._all_sequences().get(char, ()):
        text = custom_parts.normalise_tokens(re.sub(r"\([^)]*\)$", "", sequence))
        if text != char and text not in found and described(text):
            found.append(text)
    return found


#: BabelStone's source letters for a glyph some region or body uses, in the file's order. `X` (another
#: analysis of a glyph already described), `Z` (a plausible form no source uses) and `UCS2003` (an old
#: code-chart glyph) name none.
SOURCE_REGIONS = "GHMTJKPVUSB"


@cache
def _by_region(char: str) -> tuple[tuple[str, frozenset[str]], ...]:
    """`char`'s descriptions as BabelStone's sources use them, each with the source letters it names."""
    found: dict[str, set[str]] = {}
    for sequence in han_components._sequences().get(char, ()):
        named = han_component_variants.regions(sequence) & set(SOURCE_REGIONS)
        if named:
            found.setdefault(han_component_variants.REGION.sub("", sequence), set()).update(named)
    return tuple((text, frozenset(named)) for text, named in found.items())


@cache
def _in_region(char: str, region: str, depth: int = 0) -> str:
    """`char` as `region` draws it: itself, or its description there where its sources draw it in
    several ways (勺 is ⿹勹一 in K and ⿹勹丶 in J), with such parts of it spelt out alike. A character
    with one description, with none there or with several there stands as itself."""
    described = _by_region(char)
    drawn = [text for text, named in described if region in named]
    if len(described) < 2 or len(drawn) != 1 or drawn[0] == char or depth > 8:
        return char
    return _spelt(drawn[0], region, depth + 1)


def _spelt(text: str, region: str, depth: int = 0) -> str:
    return "".join(_in_region(part, region, depth) for part in han_components.TOKEN.findall(text))


def regional_shapes(char: str) -> list[dict[str, str]]:
    """The shapes BabelStone gives `char` by source, as `{"text", "regions"}` (所 as ⿰戶斤 in GHTKPV
    and ⿰戸斤 in J), when its descriptions name more than one; empty otherwise. Only source letters
    count (`SOURCE_REGIONS`), read as `han_component_variants.regions` reads a tag: 主's ⿱亠土 (X)
    analyses the ⿱丶王 every source writes, and 亼's ⿱人一 (Z) is no source's glyph.

    A part is written as the region itself draws it, so one shape can be spelt twice: 酌 is ⿰酉勺 in
    GHTJPV and ⿰酉⿹勹丶 in K, whose own 勺 is ⿹勹一. Shapes that come to one description in every
    region they name are one, under the spelling that holds in all of them. A shape whose regions draw
    a part of it in different ways (灼's ⿰火勺, in G and in K) is compared with none. A part the source
    describes once is one part, whatever its own parts are."""
    usable = ids_sequences(char)
    named = [(text, regions) for text, regions in _by_region(char) if text in usable]
    if len(named) < 2:
        return []
    shapes: list[tuple[str, frozenset[str]]] = []
    drawn: dict[str, list[tuple[str, frozenset[str]]]] = {}
    for text, regions in named:
        spelt = {_spelt(text, region) for region in regions}
        if len(spelt) == 1:
            drawn.setdefault(spelt.pop(), []).append((text, regions))
        else:
            shapes.append((text, regions))
    for spelling, alike in drawn.items():
        everywhere = frozenset().union(*(regions for _, regions in alike))
        # The spelling that holds in every region the shapes name; without one they stay apart.
        holds = [text for text, _ in alike if all(_spelt(text, region) == spelling for region in everywhere)]
        shapes += [(min(holds, key=lambda text: len(han_components.TOKEN.findall(text))), everywhere)] if holds else alike
    order = [text for text, _ in named]
    return [{"text": text, "regions": "".join(r for r in SOURCE_REGIONS if r in regions)}
            for text, regions in sorted(shapes, key=lambda shape: order.index(shape[0]))] if len(shapes) > 1 else []


def substitutes(component: str) -> list[dict[str, Any]]:
    """What may stand in `component`'s place: each substitution of han-component-variants.tsv naming
    it, as `{"char", "count"}`, most contexts first, at most `SUBSTITUTES_SHOWN`, with any custom
    part normalized to `&X-NNNNN;`."""
    keys = {component}
    if (cid := custom_parts.identifier(component)) is not None:
        keys.update(custom_parts.parts()[cid].names)
        keys.add(f"&{cid};")
    self_norm = custom_parts.normalise_tokens(component)
    by_char: dict[str, int] = {}
    for (left, right), row in component_variants().items():
        if left in keys:
            other = custom_parts.normalise_tokens(right)
        elif right in keys:
            other = custom_parts.normalise_tokens(left)
        else:
            continue
        if other != self_norm:
            by_char[other] = max(by_char.get(other, 0), row["count"])
    found = [{"char": char, "count": count} for char, count in by_char.items()]
    found.sort(key=lambda row: (-row["count"], row["char"]))
    return found[:SUBSTITUTES_SHOWN]


def _grid(grid: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A UCV grid as `/layers/ids` answers it: each cell `{row, col, forms}`, a form `{text, kind, mj}`."""
    if grid is None:
        return None
    return {"ucv": grid["ucv"], "rows": grid["rows"], "cols": grid["cols"],
            "cells": [{"row": row, "col": col, "forms": [{"text": custom_parts.normalise_tokens(value), "kind": kind, "mj": mj}
                                                         for value, kind, mj in forms]} for row, col, forms in grid["cells"]]}


def ids_of(char: str) -> dict[str, Any]:
    """What the IDS editor starts from for `char`: its descriptions, its regional shapes, its 構形, its
    UCV forms and grid, and the substitutes of every component they name, as the Worker's `/layers/ids` answers."""
    from . import structures, ucv_forms, ucv_grid

    sequences = ids_sequences(char)
    structure = structures.for_character(char)
    parts = sorted({part for text in sequences for part in han_components.TOKEN.findall(text)
                    if part not in han_components.BINARY | han_components.TERNARY | han_components.UNARY})
    return {"char": char, "sequences": [custom_parts.normalise_tokens(s) for s in sequences],
            "shapes": [{**shape, "text": custom_parts.normalise_tokens(shape["text"])}
                       for shape in structures.encoded_shapes(char, regional_shapes(char))],
            "structure": {"id": structure.id, "label": custom_parts.normalise_tokens(structure.label)} if structure else None,
            "ucv": list(ucv_forms.ucv_forms(char)),
            "grid": _grid(ucv_grid.grid(char)),
            "substitutes": {part: found for part in parts if (found := substitutes(part))}}


@cache
def _descriptions() -> han_component_variants.Descriptions:
    """Every character's usable sequences, read so that equal shapes are equal trees (6 seconds)."""
    return han_component_variants.Descriptions(dict(han_components._sequences()), han_components.unified())


def descriptions() -> han_component_variants.Descriptions:
    """The IDS trees of the character layer, read as this project reads them, built once.

    `whole` reads a named part as the character it spells and flattens an associative chain; the
    structure layer (`glyph_atlas.structures`) starts from the same trees.
    """
    return _descriptions()


#: At most this many characters and descriptions are grouped in one answer (the Worker's STRUCTURE_CHARS).
STRUCTURE_CHARS = 48


def _standing(named: Sequence[Mapping[str, Any]], folds: Callable[[list[str]], Mapping[str, Mapping[str, Any]]] | None,
              ) -> Callable[[Mapping[str, Any]], dict[str, Any] | None]:
    """Where each named structure stands, as `{head, by}` or None for one that stands on its own: at the
    end of the readers' folds (`folds`) and of the layouts (`structures.head`), a reader's fold first. A
    layout whose head a reader folded into it stands on its own. The Worker's `standingOf` answers the
    same."""
    from . import structures

    heads: dict[str, dict[str, str]] = {}
    folded: dict[str, Mapping[str, Any]] = {}
    asked: set[str] = set()
    reading: list[Mapping[str, Any]] = list(named)
    while reading:
        for structure in reading:
            if found := structures.head(structure["label"]):
                heads[structure["id"]] = {"id": found[0], "label": found[1]}
        wanted = list(dict.fromkeys(id_ for structure in reading for id_ in (structure["id"], heads.get(structure["id"], structure)["id"])
                                    if id_ not in asked))
        asked.update(wanted)
        more = folds(wanted) if folds and wanted else {}
        folded.update(more)
        reading = [fold["head"] for fold in more.values() if fold["head"]["id"] not in asked]

    def standing(structure: Mapping[str, Any]) -> dict[str, Any] | None:
        path: list[Mapping[str, Any]] = [structure]
        while True:
            at = path[-1]["id"]
            following: Mapping[str, Any] | None = folded[at]["head"] if at in folded else heads.get(at)
            if following and at not in folded and at in folded.get(following["id"], {}).get("path", ()):
                following = None
            if following is None:
                break
            seen = [one["id"] for one in path]
            if following["id"] in seen:
                path.append(min(path[seen.index(following["id"]):], key=lambda one: one["id"]))
                break
            path.append(following)
        if path[-1]["id"] == structure["id"]:
            return None
        return {"head": path[-1], "by": folded[structure["id"]]["by"] if structure["id"] in folded else []}

    return standing


def structure_groups(chars: str, claimed: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
                     folds: Callable[[list[str]], Mapping[str, Mapping[str, Any]]] | None = None,
                     of: str = "", standing: bool = True) -> dict[str, Any]:
    """The 構形 of each character or description named, as groups of those that share one, in the
    order named, as the Worker's `/layers/structures` answers. A name stands under the structure
    readers filed its form under (`claimed`, by name: `{id, label, by}` each, the one that holds first),
    and the group names who says so; with no claim it stands under the one its description gives, and a
    regional shape of one of the characters `of` under that character's. A
    structure a reader folded into another (`folds`, by id: `{head, by}`) stands under that one, and
    the group lists it in `folded` with the names built as it. So does a structure that is another
    layout of one (`structures.head`: ⿰辵禺 under ⿺辶禺), with nobody in `by`, unless a reader folded
    that one under it. A name with no structure is in no group. `filed` lists the other structures a
    name was filed under. With `standing=False`, claims, folds and layouts are left out."""
    from . import structures
    from .representation import written

    built: dict[str, dict[str, Any]] = {}
    filed: dict[str, list[dict[str, Any]]] = {}
    shapes: dict[str, str | None] = {}
    for char in dict.fromkeys(written(of)):
        for shape in regional_shapes(char) if len(char) == 1 else ():
            # A shape two of them share is neither's.
            shapes[shape["text"]] = None if shape["text"] in shapes else char
    for name in list(dict.fromkeys(written(chars)))[:STRUCTURE_CHARS]:
        claims = list((claimed or {}).get(name, ()))
        if claims:
            built[name] = {"id": claims[0]["id"], "label": claims[0]["label"], "by": list(claims[0]["by"])}
            if claims[1:]:
                filed[name] = [dict(other) for other in claims[1:]]
            continue
        try:
            structure = structures.for_name(shapes.get(name) or name)
        except ValueError:
            continue
        if structure:
            built[name] = {"id": structure.id, "label": structure.label}
    standing = (_standing([*built.values(), *(other for rest in filed.values() for other in rest)], folds)
                if standing else (lambda _structure: None))
    for rest in filed.values():
        for other in rest:
            other["label"] = custom_parts.normalise_tokens(other["label"])
            if fold := standing(other):
                other["head"] = fold["head"]["id"]
    groups: dict[str, dict[str, Any]] = {}
    for name, structure in built.items():
        fold = standing(structure)
        head = fold["head"] if fold else structure
        group = groups.setdefault(head["id"], {"id": head["id"], "label": custom_parts.normalise_tokens(head["label"]), "chars": []})
        group["chars"].append(name)
        if "by" in structure:
            group.setdefault("claimed", {})[name] = structure["by"]
        if fold:
            parts = group.setdefault("folded", [])
            part = next((one for one in parts if one["id"] == structure["id"]), None)
            if part is None:
                part = {"id": structure["id"], "label": custom_parts.normalise_tokens(structure["label"]), "by": list(fold["by"]), "chars": []}
                parts.append(part)
            part["chars"].append(name)
    return {"items": list(groups.values()), **({"filed": filed} if filed else {})}


@cache
def _substitution_table() -> dict[str, set[str]]:
    """Each component mapped to the ones the kept substitutions put in its place, both ways."""
    table: dict[str, set[str]] = {}
    for left, right in component_variants():
        table.setdefault(left, set()).add(right)
        table.setdefault(right, set()).add(left)
    return table


@cache
def _maker() -> han_component_variants.Maker:
    """One derivation kept across characters, so 睘 is worked once for 還, 環 and 寰. Each kept
    substitution carries the places its attesting pairs show it in (`han_component_variants.places`)."""
    desc = _descriptions()
    places = han_component_variants.places(desc, {
        sub: [(pair["a"], pair["b"]) for pair in row["pairs"]] for sub, row in component_variants().items()})
    layouts = ((row["rule"], row["anchor"]) for row in layout_variants().values())
    return han_component_variants.Maker(desc, _substitution_table(), places, han_component_variants.STEPS, layouts=layouts)


@cache
def _stated_pairs() -> frozenset[tuple[str, str]]:
    """Every pair the 異体字 graph holds under any relation: a source already states its own tier."""
    return frozenset(
        tuple(sorted((edge["a"], edge["b"]), key=ord))
        for edge in variant_edges() if edge["a"] != edge["b"]
    )


def _evidence(was: str, became: str) -> dict[str, Any]:
    """One substitution as a derived form shows it: as it was made (`was` in the character, `became`
    in the form), with its table row's count and the pairs behind it."""
    key = _substitution(was, became)
    row = component_variants().get(key) or layout_variants()[key]
    return {"was": was, "became": became, "count": row["count"], "pairs": row["pairs"]}


def _strength(route: list[dict[str, Any]]) -> int:
    """A route is as strong as its weakest substitution's contexts."""
    return min(sub["count"] for sub in route)


def _derive(char: str) -> list[dict[str, Any]]:
    """Every form up to `STEPS` substitutions make of `char`: the characters it may be, then the
    sequences no character has, the fewest substitutions and the closest shape first.

    A pair some source states (under any relation) is left to the graph's own tiers, and so is the
    bare substitution of two components against each other: the attesting pairs show the components
    inside characters, and a page of the two components themselves is a claim no pair makes. Two
    characters of the CJK Unified Ideographs block are never derived from each other. A sequence is
    written only when each substitution sits at most `DERIVED_IDS_DEPTH` deep: ⿱宀𦊷 for 寰 (⿱宀睘),
    ⿰⿱匕失⿱コ疋 for 疑 (𠤕 is ⿱匕矢), never a sequence rebuilt three levels down.
    """
    found: dict[str, dict[str, Any]] = {}
    for form in han_component_variants.derive(_maker(), [char]):
        if form.encoded:
            if tuple(sorted((char, form.other), key=ord)) in _stated_pairs():
                continue
            if len(form.route) == 1 and {form.route[0][0], form.route[0][1]} == {char, form.other}:
                continue
            # Two characters of the CJK Unified Ideographs block every source covers, none of which
            # relates them, are two characters: 也↔它 (蛇 and 虵) would make 馳 a form of 駝.
            if han_components.tier(char) == han_components.tier(form.other) == 0:
                continue
        elif any(not 1 <= depth <= DERIVED_IDS_DEPTH for _, _, depth in form.route):
            # A swap of the whole character spelled as a sequence is a row of the table, not a form.
            continue
        other = form.other if form.encoded else custom_parts.normalise_tokens(form.other)
        sequence = custom_parts.normalise_tokens(form.sequence)
        route = [_evidence(was, became) for was, became, _ in form.route]
        entry = found.setdefault(other, {
            "char": other,
            "code_point": to_code_point(other) if form.encoded else None,
            "encoded": form.encoded,
            "ids": sequence,
            "routes": [],
        })
        spelled = sorted((sub["was"], sub["became"]) for sub in route)
        if any(spelled == sorted((sub["was"], sub["became"]) for sub in known) for known, _ in entry["routes"]):
            continue
        entry["routes"].append((route, max(depth for _, _, depth in form.route)))
    for entry in found.values():
        entry["routes"].sort(key=lambda made: (len(made[0]), made[1], -_strength(made[0])))
        entry["depth"] = entry["routes"][0][1]
        entry["routes"] = [route for route, _ in entry["routes"][:DERIVED_ROUTES]]
        entry["sources"] = sorted({source for route in entry["routes"] for sub in route
                                   for pair in sub["pairs"] for source in pair["sources"]})
    best = lambda entry: entry["routes"][0]
    encoded = sorted((entry for entry in found.values() if entry["encoded"]),
                     key=lambda entry: (len(best(entry)), -_strength(best(entry)), entry["char"]))
    # A sequence as close to the character as its own shape comes first: fewer substitutions, made
    # higher in its tree (寰 is ⿱宀睘, so ⿱宀𦊷 before a form rebuilt inside 睘's tree), shorter.
    unencoded = sorted((entry for entry in found.values() if not entry["encoded"]),
                       key=lambda entry: (len(best(entry)), entry["depth"], len(custom_parts.TOKEN.sub("？", entry["char"])),
                                          -_strength(best(entry)), entry["char"]))
    for entry in found.values():
        del entry["depth"]
    return [*encoded, *unencoded]


_derived_cache: dict[str, tuple[dict[str, Any], ...]] = {}


def derived_variants(char: str, *, limit: int | None = DERIVED_SHOWN) -> list[dict[str, Any]]:
    """The `derived-ids` tier of `char`: forms up to two substitutions may write it as.

    The encoded characters first, fewest substitutions and strongest first, then the
    `DERIVED_IDS_SHOWN` closest forms no character has, at most `limit` rows in total. The export
    stores the same rows, so a page reads them off D1 exactly as this returns them; `None` takes every
    form (a measurement).
    """
    if char not in _derived_cache:
        _derived_cache[char] = tuple(_derive(char))
    found = _derived_cache[char]
    if limit is None:
        return list(found)
    ids = [entry for entry in found if not entry["encoded"]][:DERIVED_IDS_SHOWN]
    encoded = [entry for entry in found if entry["encoded"]][: max(limit - len(ids), 0)]
    return [*encoded, *ids]


@dataclass(frozen=True)
class DerivedForm:
    """One derived form of a character, as a renderer takes it: `form` is the encoded character or,
    when none has the shape, the sequence itself; `ids` the description it was derived as;
    `substitutions` the (was, became) pairs its first route makes, in the order of the parts."""

    form: str
    ids: str
    encoded: bool
    substitutions: tuple[tuple[str, str], ...]


def derived_forms(char: str, *, limit: int | None = DERIVED_SHOWN) -> list[DerivedForm]:
    """The derived forms of `char`, in the order of `derived_variants(char, limit=limit)`: the ones
    the site lists by default, every one with `limit=None`."""
    return [DerivedForm(entry["char"], entry["ids"], entry["encoded"],
                        tuple((sub["was"], sub["became"]) for sub in entry["routes"][0]))
            for entry in derived_variants(char, limit=limit)]


def derived_rows() -> Iterable[tuple[str, str]]:
    """Every row of the tier as the export stores it: one per character that has derived forms,
    (character, forms), in code point order. A derivation is not symmetric, so each character keeps
    its own row."""
    for char in sorted(_descriptions().trees):
        row = derived_row(char)
        if row:
            yield row


def derived_row(char: str) -> tuple[str, str] | None:
    """The export's row for one character: `derived_variants(char)` in its order, as the JSON list
    `[[form, routes], …]`, each route a list of `[was, became]` as made, or None when there is none.
    Each substitution's count and pairs are its `component_variants` row. One row per character keeps
    a full export at one row write per character, however many forms each has."""
    listed = derived_variants(char)
    if not listed:
        return None
    return char, json.dumps([[entry["char"], [[[sub["was"], sub["became"]] for sub in route] for route in entry["routes"]]]
                             for entry in listed], ensure_ascii=False, separators=(",", ":"))


@cache
def _policies() -> dict[str, dict]:
    path = VOCAB / POLICIES_YAML
    if not path.exists():
        raise MissingTable(f"{path} is missing; it is a hand-written table")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@cache
def _ligature_rows() -> dict[str, Ligature]:
    """`data/vocab/ligatures.yaml`, the characters that are two kana set as one.

    The file is hand-written because the relation is not a Unicode property: the name of U+2A708 is
    `CJK UNIFIED IDEOGRAPH-2A708`. A tree without the file has no ligature relations and still has
    the character layer, so a missing overlay answers no ligatures rather than an error.
    """
    path = VOCAB / LIGATURES_YAML
    if not path.exists():
        # The ligature overlay is not the base table: a tree without it still has the character
        # layer, and a call that needs the base table must name the script that writes *that* table
        # rather than stopping here. An absent overlay is an absent relation, answered as none.
        return {}
    rows = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("ligatures") or {}
    ligatures: dict[str, Ligature] = {}
    for code_point, row in rows.items():
        components = [to_code_point(char) for char in row["components"]]
        ligatures[_normalise(code_point)] = Ligature(
            components=components,
            reading=row.get("reading"),
            kind=row.get("kind") or "katakana-ligature",
            evidence=row.get("evidence"),
        )
    return ligatures


@cache
def _mj_variants() -> dict[str, list[VariantRef]]:
    """The MJ figures of `mj-kanji.tsv` and `mj-hentaigana.tsv`, by the code point they correspond to.

    Each figure carries the version its table was built from, read from the table's first header
    line. The overlay is optional like the ligature one: a table that is missing adds nothing. The
    kanji table's `code_point` is 対応するUCS, so a code point several MJ figures share gets every
    one of them, in MJ figure order.
    """
    variants: dict[str, list[VariantRef]] = {}
    for name in (MJ_KANJI_TSV, MJ_TSV):
        path = VOCAB / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as handle:
            match = MJ_VERSION.search(handle.readline())
        version = match["version"] if match else None
        for row in _read_tsv(name):
            if row["code_point"]:
                variants.setdefault(row["code_point"], []).append(
                    VariantRef(scheme="mj", id=row["mj"], version=version)
                )
    for refs_ in variants.values():
        refs_.sort(key=lambda ref: ref.id)
    return variants


def ligatures() -> dict[str, Ligature]:
    """Every ligature of the layer by code point, in code point order.

    A ligature is one encoded identity that is two kana set as one: 𪜈 is ト + モ, ゟ is よ + り.
    The components are characters of their own and the ligature is a form of neither of them, so a
    search for ヨ does not answer 𛄦 unless the caller asks for ligatures, which is what this is for.
    """
    return {code_point: _ligature_rows()[code_point] for code_point in sorted(_ligature_rows())}


def ligature(code_point: str) -> Ligature | None:
    """The components and the reading of a ligature, or `None` when the character is not one."""
    return _ligature_rows().get(_normalise(code_point))


def derived(char: str) -> list[str]:
    """The code points that state `char` as a 字母: the kana written as that kanji.

    The layer records the relation from a kana to the kanji it derives from, so this is the other
    direction. A reviewer looking at 子 is asking which kana are written as 子, and the answer is
    `refs.derived("子")`; the kana are characters of their own and 子 is not a form of them.
    """
    return list(_by_jibo().get(char, ()))


def clear_cache() -> None:
    """Drop every cached table, so the next call reads the files again."""
    _derived_cache.clear()
    for cached in (
        _unicode_rows,
        _mj_rows,
        _character_rows,
        _equivalence_rows,
        _source_citations,
        variant_sources,
        component_variant_sources,
        layout_variant_sources,
        component_variants,
        layout_variants,
        _descriptions,
        _substitution_table,
        _maker,
        _stated_pairs,
        _policies,
        _ligature_rows,
        _mj_variants,
        _definition,
        _hentaigana_rows,
        _characters,
        _synthesised_character,
        _ordered_characters,
        graphemes,
        _source_record,
        _grapheme_families,
        _voicing,
        _grapheme_info,
        _by_code_point,
        _by_reading,
        _by_jibo,
        _ordinary_kana,
        _reading_forms,
        _primary_forms,
        _kana_by_reading,
        _written_forms,
        _relation,
        _ambiguous,
        _components,
        _by_ligature,
        words,
        word_spellings,
        word_sources,
        word_spelling_sources,
    ):
        cached.cache_clear()


@cache
def _hentaigana_rows() -> tuple[dict, ...]:
    """hentaigana.tsv joined with mj-hentaigana.tsv on the code point and with the character layer.

    `readings` merges the readings of the Unicode name and the MJ 音価, the Unicode name first, and
    `primary_reading` is the first of them that is not the character itself, so that a form named
    after its own reading (𛀁) still points at the kana it is a form of. `name`, `jibo` and
    `jibo_code_point` come from the character layer, which is where 字母 lives; `jibo` is its first
    and `jibo_code_point` the code point of that kanji. Fields without a value are `None`. Rows
    whose code point is in the MJ table only are appended.
    """
    unicode_rows = _unicode_rows()
    by_code_point = {row["code_point"]: row for row in _mj_rows() if row["code_point"]}
    rows = []
    joined = set()
    for unicode_row in unicode_rows:
        code_point = unicode_row["code_point"]
        mj_row = by_code_point.get(code_point)
        joined.add(code_point)
        unicode_readings = [reading for reading in unicode_row["readings"].split("/") if reading]
        mj_readings = [reading for reading in mj_row["readings"].split("/") if reading] if mj_row else []
        readings = list(dict.fromkeys(unicode_readings + mj_readings))
        character = _characters().get(code_point)
        jibo = character.jibo[0] if character and character.jibo else None
        rows.append(
            {
                "code_point": code_point,
                "char": unicode_row["char"],
                "name": unicode_row["name"] or None,
                "readings": readings,
                "primary_reading": _primary(readings, unicode_row["char"]),
                "jibo": jibo,
                "jibo_code_point": to_code_point(jibo) if jibo else None,
                "unicode_readings": unicode_readings,
                "unicode_name": unicode_row["name"] or None,
                "mj": mj_row["mj"] if mj_row else None,
                "mj_name": (mj_row["name"] or None) if mj_row else None,
                "mj_readings": mj_readings,
                "koseki": (mj_row["koseki"] or None) if mj_row else None,
                "gakujutsu": (mj_row["gakujutsu"] or None) if mj_row else None,
                "ninjal_url": (mj_row["ninjal_url"] or None) if mj_row else None,
                "note": (mj_row["note"] or None) if mj_row else None,
            }
        )
    for code_point, mj_row in by_code_point.items():
        if code_point in joined:
            continue
        readings = [reading for reading in mj_row["readings"].split("/") if reading]
        character = _characters().get(code_point)
        jibo = character.jibo[0] if character and character.jibo else (mj_row["jibo"] or None)
        rows.append(
            {
                "code_point": code_point,
                "char": to_char(code_point),
                "name": None,
                "readings": readings,
                "primary_reading": _primary(readings, to_char(code_point)),
                "jibo": jibo,
                "jibo_code_point": to_code_point(jibo) if jibo else None,
                "unicode_readings": [],
                "unicode_name": None,
                "mj": mj_row["mj"],
                "mj_name": mj_row["name"] or None,
                "mj_readings": readings,
                "koseki": mj_row["koseki"] or None,
                "gakujutsu": mj_row["gakujutsu"] or None,
                "ninjal_url": mj_row["ninjal_url"] or None,
                "note": mj_row["note"] or None,
            }
        )
    return tuple(rows)


def hentaigana() -> list[dict]:
    """The joined rows: the Unicode name and 字母, the MJ figure, the merged readings and 音価,
    the 戸籍統一文字番号, the 学術用変体仮名番号 and the 国語研 URL.

    The rows are shared between calls; do not change them.
    """
    return list(_hentaigana_rows())


def _primary(readings: list[str], char: str) -> str | None:
    for reading in readings:
        if reading != char:
            return reading
    return readings[0] if readings else None


@cache
def _characters() -> dict[str, Character]:
    """The character layer, by code point.

    The table states several values in one cell, joined by a space, because a form may derive from
    more than one 字母, read as more than one kana and be confusable with more than one character.
    A row is turned into a `schema.Character` once, so a caller shares the object rather than a
    fresh copy of it; do not change one.
    """
    characters: dict[str, Character] = {}
    # The generated base table is read first: it is the table whose builder a missing-file error has
    # to name, and the hand-written ligature overlay is read only once the base is there.
    rows = _character_rows()
    ligatures = _ligature_rows()
    mj_variants = _mj_variants()
    for row in rows:
        values = {
            name: (row[name] or None)
            for name in ("name", "alias", "category", "age", "block", "grapheme")
        }
        characters[row["code_point"]] = Character(
            code_point=row["code_point"],
            char=row["char"],
            script=row["script"] or "unknown",
            jibo=_split(row["jibo"]),
            readings=_split(row["readings"]),
            confusables=_split(row["confusables"]),
            ligature=ligatures.get(row["code_point"]),
            variants=mj_variants.get(row["code_point"], []),
            **values,
        )
    # The site's drawn forms (docs/decisions/0014-drawn-forms.md): each a character of its grapheme
    # with no row in the generated table, since no source but the site's own table names it.
    # A table that lacks a form's grapheme, as a cut-down one does, has none of its drawn forms.
    for form in drawn_forms.table().forms.values():
        head = characters.get(to_code_point(form.written_for))
        if head is None:
            continue
        if (head.grapheme or head.code_point) != head.code_point:
            raise ValueError(f"{form.code_point} is written for {form.written_for}, which is filed under {head.grapheme}")
        characters[form.code_point] = Character(
            code_point=form.code_point, char=form.char, script=form.script, jibo=[], readings=[], confusables=[],
            ligature=None, variants=[], name=None, alias=None, category="Co", age=None, block=None,
            grapheme=to_code_point(form.written_for))
    return characters


def _split(cell: str) -> list[str]:
    """One cell of a table as its values: `"子 こ"` -> `["子", "こ"]`."""
    return [value for value in cell.replace("\u3000", " ").split(" ") if value]


@cache
def _ordered_characters() -> tuple[Character, ...]:
    """The rows in code point order, a sequence right after its letter (𛂞, then 𛂞 + U+3099)."""
    return tuple(sorted(_characters().values(), key=lambda row: _point_order(row.code_point)))


def _point_order(code_point: str) -> list[int]:
    return [int(point.removeprefix("U+"), 16) for point in code_point.split()]


def characters() -> list[Character]:
    """Every character of the character layer, in code point order.

    The rows are shared between calls; do not change them.
    """
    return list(_ordered_characters())


def character(code_point: str) -> Character | None:
    """The character layer's row for a code point, or `None` when the table has no row.

    `refs.character("U+1B127")` is 𛄧: `KATAKANA LETTER ALTERNATE NE`, script katakana, 字母 子,
    reading ね, a form of the grapheme U+306D, confusable with U+5B50.
    """
    key = _normalise(code_point)
    return _characters().get(key) or _synthesised_character(key)


@cache
def _synthesised_character(code_point: str) -> Character | None:
    """A generated row for old-Hangul syllables the static table cannot enumerate."""
    try:
        char = to_char(code_point)
    except (ValueError, OverflowError):
        return None
    if not is_conjoining_jamo_syllable(char):
        return None
    return Character(
        code_point=code_point,
        char=char,
        script=Script.HANGUL,
        category="Lo",
        block="Hangul Jamo",
        grapheme=code_point,
    )


def grapheme(code_point: str) -> str | None:
    """The representative of a character's grapheme family.

    仮 and 假 share U+4EEE, and 𮟃 and 還 share U+9084, while each keeps its own encoded identity.
    Kana keep their curated families. Characters without a stated relation represent themselves.
    """
    row = character(code_point)
    return row.grapheme or row.code_point if row else None


@cache
def graphemes() -> dict[str, list[str]]:
    """Every grapheme mapped to its written characters. Do not mutate the shared index."""
    forms: dict[str, list[str]] = {}
    for row in characters():
        forms.setdefault(row.grapheme or row.code_point, []).append(row.code_point)
    return forms


#: The relation of a kanji family joined by shape-variant edges (`glyph_atlas.shape_families`).
SHAPE_VARIANT = "shape-variant"
#: The role of a family's edge to a reduced form outside it that writes several characters, this one
#: among them (`shape_families.WRITES`).
WRITES = "writes"
#: The role of a row by which a form with no character of its own stands for a family
#: (`shape_families.STANDS_FOR`): such a form has no grapheme of its own.
STANDS_FOR = "stands-for"


#: The role of a row by which a small seal character (`b`) is a member (`shape_families.SEAL`).
SEAL = "seal"
#: The relation of a family that only its small seal characters make more than one character.
SMALL_SEAL = "small-seal"
#: The code points of Unicode's Seal block.
SEAL_BLOCK = range(0x3D000, 0x3FC40)


def is_small_seal(char: str) -> bool:
    """Whether a character is a small seal character (小篆)."""
    return len(char) == 1 and ord(char) in SEAL_BLOCK


def transcribed(members: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The members of a family a transcription may write under one code point: every one but the small
    seal characters. A corpus that writes 仮 and 假 under 仮 never writes 𾛷 so, and the classifier
    trained on it has no seal form in its class, so a seal character among the members never makes a
    glyph's character uncertain (docs/decisions/0015-small-seal-forms.md)."""
    return [member for member in members if not is_small_seal(member["char"])]


@cache
def _source_record(identifier: str) -> dict:
    return yaml.safe_load((SOURCES / f"{identifier}.yaml").read_text(encoding="utf-8"))


@cache
def _grapheme_families() -> dict[str, dict]:
    """The kanji families: the curated ones of graphemes.yaml and the shape-variant ones of
    grapheme-families.tsv, each with its members and the evidence it rests on.

    A curated family may hold more members than graphemes.yaml names, each joined by an edge of
    the tsv; every member of a family must be one of the two, or the table is stale. The members
    the tsv joins follow the stated ones, most attested first (the sources whose edges reach them),
    then by code point: 时 before 㫭 and 峕 in the family of 時. The family's drawn forms follow, and its
    small seal characters come last.
    """
    path = VOCAB / "graphemes.yaml"
    document = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}
    edges: dict[str, list[dict[str, str]]] = {}
    for row in _read_tsv(FAMILIES_TSV):
        edges.setdefault(row["head"], []).append(row)
    families = {}
    for head in [*document.get("families", {}), *(head for head in edges if head not in document.get("families", {}))]:
        family = document.get("families", {}).get(head)
        stated = [to_code_point(char) for char in family["members"]] if family else [head]
        attested: dict[str, set[str]] = {}
        for row in edges.get(head, ()):
            if row["role"] not in (WRITES, STANDS_FOR, SEAL):
                for end in ("a", "b"):
                    attested.setdefault(to_code_point(row[end]), set()).add(row["source"])
        members = stated + sorted(set(attested) - set(stated),
                                  key=lambda point: (-len(attested[point]), _point_order(point)))
        if not attested and not family:
            members = [head]
        # A drawn form is a member of the family it is written for, after its characters.
        members += [form.code_point for form in drawn_forms.written_for(to_char(head))]
        members += sorted((to_code_point(row["b"]) for row in edges.get(head, ()) if row["role"] == SEAL), key=_point_order)
        writing: dict[str, set[str]] = {}
        for row in edges.get(head, ()):
            if row["role"] in (WRITES, STANDS_FOR):
                for end in ("a", "b"):
                    if to_code_point(row[end]) not in members:
                        writing.setdefault(to_code_point(row[end]), set()).add(row["source"])
        writers = sorted(writing, key=lambda point: (-len(writing[point]), _point_order(point)))
        if set(members) != set(graphemes().get(head, [])):
            raise ValueError(f"family {head} disagrees with characters.tsv; rebuild the character table")
        evidence = [{"id": key, **document["sources"][key]} for key in family["sources"]] if family else []
        by_source: dict[str, list[dict[str, str]]] = {}
        for row in edges.get(head, ()):
            by_source.setdefault(row["source"], []).append(
                {key: row[key] for key in ("a", "b", "relation", "role", "detail")})
        for source, rows in sorted(by_source.items()):
            record = _source_record(source)
            evidence.append({"id": source, "title": record["name"], "url": record["url"], "edges": rows})
        families[head] = {
            "members": members,
            "stated": stated if family else [],
            "writers": writers,
            "relation": family["relation"] if family else SHAPE_VARIANT if attested or writing else SMALL_SEAL,
            "evidence": evidence,
        }
    return families


@cache
def _voicing() -> dict[str, dict]:
    """The voiced kana graphemes of kana-voicing.tsv: each head's members in the table's order (the
    precomposed kana, then its letter's forms with the mark), with the evidence each rests on."""
    found: dict[str, dict] = {}
    for row in _read_tsv(VOICING_TSV):
        family = found.setdefault(row["head"], {"members": [], "sources": {}})
        if row["member"] not in family["members"]:
            family["members"].append(row["member"])
        family["sources"].setdefault(row["source"], []).append({
            "a": row["char"], "b": to_char(row["head"]), "relation": row["relation"], "role": "member",
            "tier": row["tier"], "detail": row["detail"]})
    families = {}
    for head, family in found.items():
        if set(family["members"]) != set(graphemes().get(head, [])):
            raise ValueError(f"voiced grapheme {head} disagrees with characters.tsv; rebuild the character table")
        evidence = []
        for source, edges in sorted(family["sources"].items()):
            record = _source_record(source)
            evidence.append({"id": source, "title": record["name"], "url": record["url"], "edges": edges})
        families[head] = {"members": family["members"], "relation": "kana-family", "evidence": evidence}
    return families


@cache
def _grapheme_info(head: str) -> dict:
    row = character(head)
    stated = _grapheme_families().get(head) or _voicing().get(head)
    points = (stated["members"] if stated else
              [head] + [point for point in graphemes().get(head, []) if point != head])
    members = [{"code_point": point, "char": to_char(point)} for point in points]
    return {
        "code_point": head, "char": row.char, "name": row.name, "script": str(row.script),
        "label": " = ".join(member["char"] for member in members),
        "members": members, "character_count": len(members),
        "writers": [{"code_point": point, "char": to_char(point)} for point in (stated or {}).get("writers", [])],
        "relation": stated["relation"] if stated else "kana-family" if len(members) > 1 else "self",
        "evidence": stated["evidence"] if stated else [],
        "url": f"/layers/graphemes/{head}",
    }


@cache
def _written_by() -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    for head, family in _grapheme_families().items():
        for point in family["writers"]:
            found.setdefault(point, []).append(head)
    return {point: tuple(sorted(heads, key=_point_order)) for point, heads in found.items()}


@cache
def _stand_ins() -> frozenset[str]:
    return frozenset(to_code_point(row["b"] if to_code_point(row["a"]) in _members_of(row["head"]) else row["a"])
                     for row in _read_tsv(FAMILIES_TSV) if row["role"] == STANDS_FOR)


def _members_of(head: str) -> list[str]:
    return _grapheme_families()[head]["members"]


def own_grapheme(code_point: str) -> bool:
    """Whether a character is a grapheme of its own: false for a form with no reading or definition
    that stands for other characters' graphemes (𠮮 for 后 and 𠯑)."""
    return code_point not in _stand_ins()


def also_writes(code_point: str) -> tuple[str, ...]:
    """The graphemes besides its own that a form writing several characters writes, by head: 后
    writes 後 too, 闲 writes 閑 and 閒. A form that writes one character writes none."""
    return _written_by().get(code_point, ())


def curated_members(code_point: str) -> tuple[str, ...]:
    """The characters graphemes.yaml states for the family of `code_point`, head first; none when
    the family is not a curated one."""
    head = grapheme(code_point)
    family = _grapheme_families().get(head) if head else None
    return tuple(to_char(point) for point in family["stated"]) if family else ()


def grapheme_info(code_point: str) -> dict | None:
    """Family identity, written members and cited relation; shared read-only metadata.

    Either 仮 or 假 resolves to the same family. Counts are supplied by the caller's
    occurrence index; a relation never changes a character's reading or code point.
    """
    head = grapheme(code_point)
    return _grapheme_info(head) if head else None


def script_of(char: str) -> Script:
    """The script of one character, from the character layer.

    This is what the table is for: a code point's script is a property of the character, so the
    importers ask here rather than each carrying a range list that drifts from Unicode. Katakana
    and hiragana are kept apart, a hentaigana answers `hentaigana`, a kanji answers `han`, and the
    marks and symbols of the kana blocks - ー, ・, the iteration marks, the combining voicing marks
    - answer `symbol`, which is how this project labels the characters that belong to no one
    script. A character the table does not hold answers `unknown`.
    """
    row = character(to_code_point(char)) if is_one_character(char) else None
    return row.script if row else Script.UNKNOWN


@cache
def _by_code_point() -> dict[str, dict]:
    return {row["code_point"]: row for row in _hentaigana_rows()}


def jibo(code_point: str) -> str | None:
    """The first 字母 of a character, or `None` when the character table has none for it.

    字母 is metadata on a character, so this reads the character layer rather than any unit. A
    character with several 字母, as 𛂘 derives from 子 and from こ, answers with the first; the whole
    list is `refs.character(code_point).jibo`.
    """
    row = character(code_point)
    return row.jibo[0] if row and row.jibo else None


def readings(code_point: str) -> list[str]:
    """Every reading of a character, in table order; `[]` when it is not a kana.

    The readings merge the Unicode name's and the MJ 音価's, the Unicode name's first, so 𛂘 reads
    ね and then こ.
    """
    row = character(code_point)
    return list(row.readings) if row else []


@cache
def kana_origins() -> dict[str, frozenset[str]]:
    """The modern hiragana each kanji is the cursive form of, by kanji: 太 gives た.

    From kana-origins.tsv, its 平仮名字源 rows only: a katakana is written from part of a kanji, not
    as its cursive, so ユ does not make 弓 read as ゆ. A kanji is found under every member of its
    grapheme family, so 曽 finds the そ that the table gives under 曾.
    """
    found: dict[str, set[str]] = {}
    for row in (row for row in _read_tsv(KANA_ORIGINS_TSV) if row["field"] == "平仮名字源"):
        info = grapheme_info(row["origin_code_point"])
        members = {row["origin"], *(member["char"] for member in transcribed((info or {}).get("members") or []))}
        for member in members:
            found.setdefault(member, set()).add(row["kana"])
    return {kanji: frozenset(kana) for kanji, kana in found.items()}


@cache
def suspect_forms() -> frozenset[tuple[str, str]]:
    """(label, reading) pairs where reviewers found the crops to be the label the classifier doubts.

    From suspect-forms.tsv, which reviewers keep: every sampled crop of each pair was the label, though
    the classifier took it for the reading (可 for 一, a cursive form; 千 for 干, a print look-alike).
    """
    return frozenset((row["label"], row["reads_as"]) for row in _read_tsv(SUSPECT_FORMS_TSV))


@cache
def kokatsuji_forms() -> dict[str, dict[str, str]]:
    """The hentaigana of 古活字データセット blocks whose 字母 several code points share, by block ID.

    From kokatsuji-forms.tsv: each row repeats the kana and the 字母 the dataset states. The ids are
    those of the archive imported on 2026-09-11, which the published glyphs come from.
    """
    return {row["id"]: row for row in _read_tsv(KOKATSUJI_FORMS_TSV)}


@cache
def words() -> dict[str, dict[str, str]]:
    """The words of words.tsv by id: `ja/ばかり/副助詞` is the particle ばかり."""
    return {row["id"]: row for row in _read_tsv(WORDS_TSV)}


@cache
def word_spellings() -> tuple[dict[str, Any], ...]:
    """Source statements from word-spellings.tsv and observed rows from ledger-spellings.tsv.

    A `honkoku-ruby` row joins its reading and spelling to ruby-spellings.tsv for document and
    occurrence counts. An `atlas-ledger` row carries those counts from current crop claims and
    names a word of words.tsv. A missing ruby count or word raises KeyError. No row reaches the
    異体字 graph, a grapheme family or a gallery.
    """
    counts = {(row["reading"], row["spelling"]): row for row in _read_tsv(RUBY_SPELLINGS_TSV)}
    found = []
    for row in _read_tsv(WORD_SPELLINGS_TSV):
        row = dict(row)
        if row["source"] == "honkoku-ruby":
            _, reading, spelling = row["locator"].split(" ")
            ruby = counts[(reading, spelling)]
            row["documents"], row["occurrences"] = int(ruby["documents"]), int(ruby["occurrences"])
        found.append(row)
    for row in _read_tsv(LEDGER_SPELLINGS_TSV):
        word, spelling = row["word"], row["spelling"]
        reading = words()[word]["reading"]
        found.append({"word": word, "spelling": spelling, "source": "atlas-ledger", "tier": "observed",
                      "word_by": "source", "basis": "", "related": "", "statement": f"{spelling}（{reading}）",
                      "locator": f"{LEDGER_SPELLINGS_TSV} {word} {spelling}",
                      "documents": int(row["documents"]), "occurrences": int(row["occurrences"])})
    return tuple(found)


@cache
def word_sources() -> dict[str, str]:
    """The citation of each source of words.tsv, as the table's header states it."""
    return _source_citations(WORDS_TSV)


@cache
def word_spelling_sources() -> dict[str, str]:
    """The citations in the hand spelling table and the generated ledger table."""
    return {**_source_citations(WORD_SPELLINGS_TSV), **_source_citations(LEDGER_SPELLINGS_TSV)}


def spellings_of(word: str) -> dict[str, list[dict[str, Any]]]:
    """The spellings of a word, each with the rows that cite it, in the order the table lists them."""
    found: dict[str, list[dict[str, Any]]] = {}
    for row in word_spellings():
        if row["word"] == word:
            found.setdefault(row["spelling"], []).append(row)
    return found


def words_of(spelling: str) -> list[str]:
    """The words a spelling is cited as writing: 斗 gives `ja/ばかり/副助詞`."""
    return list(dict.fromkeys(row["word"] for row in word_spellings() if row["spelling"] == spelling))


def jibo_of(unicode: str | None) -> list[str]:
    """The 字母 of a code point sequence, each character's own, in order; `[]` when it has none.

    A unit's `unicode` is a sequence - a kana with a combining voicing mark is two code points - so
    this walks it and collects what the character layer says about each character. The 字母 is not a
    field of a unit: it is metadata on a character, and this is what reaches it.
    """
    letters: list[str] = []
    for point in (unicode or "").split():
        row = character(point)
        for letter in row.jibo if row else ():
            if letter not in letters:
                letters.append(letter)
    return letters


def jibo_of_unit(unicode: str | None) -> str | None:
    """The first 字母 of a code point sequence, or `None`; the whole list is `jibo_of`."""
    letters = jibo_of(unicode)
    return letters[0] if letters else None


@cache
def _kana_origin_rows() -> dict[str, list[dict[str, Any]]]:
    """kana -> its 字源 rows from kana-origins.tsv, each with its field, source text and revision."""
    found: dict[str, list[dict[str, Any]]] = {}
    for row in _read_tsv(KANA_ORIGINS_TSV):
        also = row["also_cited"].split()
        found.setdefault(row["kana"], []).append({
            "char": row["origin"], "code_point": row["origin_code_point"], "field": row["field"],
            "source_text": row["source_text"], "revision": int(row["revision"]),
            "also_cited": also, "uncertain": bool(also),
        })
    return found


def origin_of(unicode: str | None) -> list[dict[str, Any]]:
    """The 字源 of a modern kana sequence, from its Japanese Wikipedia articles; `[]` for any other.

    Kept apart from `jibo_of`: a hentaigana's 字母 is the kanji it is a form of, while a modern kana's
    字源 is where its shape came from, a whole kanji in cursive for a hiragana and usually a part of
    one for a katakana. A voiced kana has the 字源 of its base whichever way it is written, so が and
    か + U+3099 both give 加. An entry the article 片仮名 contests carries the other kanji it names in
    `also_cited` and is `uncertain`.
    """
    rows = _kana_origin_rows()
    found: list[dict[str, Any]] = []
    for point in (unicode or "").split():
        char = to_char(point)
        base = unicodedata.normalize("NFD", char)[0]
        for entry in rows.get(char) or rows.get(base) or []:
            if entry["char"] not in [e["char"] for e in found]:
                found.append(entry)
    return found


def _normalise(code_point: str) -> str:
    if len(code_point) == 1 and not code_point.isascii():
        return to_code_point(code_point)
    if not code_point.startswith(("U+", "u+")) and not re.fullmatch(r"[0-9A-Fa-f]{4,6}", code_point):
        return to_code_point(code_point)
    return "U+" + code_point.removeprefix("U+").removeprefix("u+").upper().zfill(4)


def normalise(code_point: str) -> str:
    """A code point in the table's spelling: `"u+2a708"` -> `"U+2A708"`.

    The tables are keyed by `U+XXXX`, so a caller that takes a code point from a URL, a query or a
    person typing needs one spelling before it looks anything up.
    """
    return _normalise(code_point)


@cache
def _ordinary_kana() -> dict[str, str]:
    """reading -> code point of the ordinary kana; every hiragana letter reads as itself."""
    ordinary = {chr(code_point): to_code_point(chr(code_point)) for code_point in range(HIRAGANA_FIRST, HIRAGANA_LAST + 1)}
    ordinary.update(ARCHAIC)
    return ordinary


@cache
def _reading_forms() -> dict[str, list[str]]:
    """reading -> sorted hentaigana code points whose readings include it."""
    forms: dict[str, set[str]] = {}
    for row in _hentaigana_rows():
        for reading in row["readings"]:
            forms.setdefault(reading, set()).add(row["code_point"])
    return {reading: sorted(code_points) for reading, code_points in forms.items()}


@cache
def _primary_forms() -> dict[str, list[str]]:
    """reading -> sorted hentaigana code points whose primary reading it is."""
    forms: dict[str, set[str]] = {}
    for row in _hentaigana_rows():
        if row["primary_reading"]:
            forms.setdefault(row["primary_reading"], set()).add(row["code_point"])
    return {reading: sorted(code_points) for reading, code_points in forms.items()}


def candidates(reading: str) -> list[str]:
    """The code points a transcriber may have written for `reading`, the likeliest first.

    The ordinary hiragana comes first, then every hentaigana with that 音価 in code point order,
    shared-reading letters such as KA-KE included, and then the kana forms of the reading that are
    neither: the alternate katakana of Unicode 18.0, which a Meiji-period source prints where a
    later one prints ネ. Katakana maps through hiragana; a reading that no table has returns `[]`.

    This is the list a classifier's scores are masked to, so it is ordered by how likely a form is
    to be the one written. `forms` is the same ordered list.
    """
    if not reading:
        return []
    hiragana = to_hiragana(reading)
    code_points = list(_reading_forms().get(hiragana, ()))
    ordinary = _ordinary_kana().get(hiragana)
    if ordinary:
        code_points = [ordinary] + [code_point for code_point in code_points if code_point != ordinary]
    return code_points + [point for point in _written_forms().get(hiragana, ()) if point not in code_points]


def forms(reading: str) -> list[str]:
    """Every character written for `reading`, the ordinary kana first.

    The list is the forms the character layer knows, in the order a reviewer wants them: the modern
    kana of the reading, then its hentaigana in code point order, then its katakana. A reviewer
    asking what ね can look like gets all ten, and the two a modern text would use come first.
    """
    if not reading:
        return []
    hiragana = to_hiragana(reading)
    ordered = candidates(reading)
    return ordered + [point for point in _kana_by_reading().get(hiragana, ()) if point not in ordered]


def search(term: str, *, like: str | None = None, limit: int | None = None) -> list[Character]:
    """The characters a query names, the most literal reading of the query first.

    A reviewer looking for a character has one of five things in hand, and this answers all of them
    without being told which: a code point (`U+1B127`), the character itself (𛄧 or ね), a reading
    (ね, ネ, ねこ), a 字母 (`子`), or a Unicode name (`KATAKANA LETTER ALTERNATE NE`).

    A reading is the common case, so it is answered the way the layer answers it everywhere else:
    with every form the reading can be written as, in `forms`' order, so asking for ね returns the
    modern kana first and the hentaigana of the same 音価 with it. A 字母 is answered with the
    characters that derive from it, because that is the relation the layer records; the 字母 itself
    comes first when it is a character of the table.

    `like` adds a case-insensitive substring match over the names, for a caller searching a word of a
    name rather than the whole of it. A term that is entirely ASCII letters and spaces is treated as
    a name as well, since no reading or character is written that way, so
    `search("KATAKANA LETTER ALTERNATE NE")` finds 𛄧 without the caller using `like`.

    A query the layer does not hold returns `[]`, as `character` answers `None` rather than raising.
    `limit` cuts the answer after it is ordered, so the likeliest forms survive the cut.
    """
    term = term.strip()
    if not term and not like:
        return []
    found: list[str] = []

    def keep(code_point: str | None) -> None:
        if code_point and code_point not in found:
            found.append(code_point)

    if term:
        row = character(term)
        if row is None and len(term) == 1:
            # `character` reads a code point, and a reviewer types the character itself, so the
            # character is resolved here rather than answering nothing for the commonest query.
            row = character(to_code_point(term))
        keep(row.code_point if row else None)
        if len(term) == 1:
            for code_point in forms(term):
                keep(code_point)
        for code_point in jibo_of(term) or []:
            keep(code_point)
        for other in _by_jibo().get(term, ()):
            keep(other)
        for code_point in _by_reading().get(term, ()):
            keep(code_point)
        if len(term) > 1 and not _looks_like_a_name(term):
            # A word of kana reads as its characters: the layer records 音価 per character, so ねこ
            # is answered by ね and こ rather than by a row that spells the word. Each character of
            # the word leads with the form searched for and is followed by the other forms of it, so
            # the word a reviewer typed comes back before the variants of its first character.
            for character_here in term:
                keep(to_code_point(character_here))
                for code_point in forms(character_here):
                    keep(code_point)
            # A term that spells a ligature's two characters or its reading is asking for the
            # ligature: 𪜈 is what トモ is written as, and ゟ and 𛄦 are both より. The components
            # alone are not answered this way, so a search for ヨ stays a search for ヨ.
            for code_point in _by_ligature().get(term, ()):
                keep(code_point)

    needles = [value.strip().lower() for value in (like, term) if value and value.strip()]
    if _looks_like_a_name(term) or like:
        for needle in needles:
            if not needle:
                continue
            for other in sorted(_characters().values(), key=lambda item: item.code_point):
                if needle in (other.name or "").lower():
                    keep(other.code_point)

    ordered = [row for code_point in found if (row := character(code_point)) is not None]
    return ordered[:limit] if limit else ordered


def _looks_like_a_name(term: str) -> bool:
    """Whether a query can only be a Unicode name: ASCII letters and spaces, and more than one word."""
    stripped = term.strip()
    return " " in stripped and all(character.isascii() for character in stripped)


@cache
def _by_ligature() -> dict[str, list[str]]:
    """The two characters of a ligature written together, or its reading -> the ligature.

    A reader asks for トモ and means 𪜈, and the layer states the pair in `ligatures.yaml` rather
    than in the Unicode name, so this is the way in. Each key is also indexed through hiragana,
    because katakana maps through hiragana everywhere else in this module, so ヨリ and より both
    reach ゟ and 𛄦.
    """
    index: dict[str, list[str]] = {}
    for code_point, row in sorted(_ligature_rows().items()):
        keys = {from_code_points(row.components)}
        if row.reading:
            keys.add(row.reading)
        for key in sorted(keys | {to_hiragana(key) for key in keys}):
            index.setdefault(key, [])
            if code_point not in index[key]:
                index[key].append(code_point)
    return index


@cache
def _by_reading() -> dict[str, list[str]]:
    """reading -> the code points that read as it, in code point order."""
    index: dict[str, list[str]] = {}
    for row in sorted(_characters().values(), key=lambda item: item.code_point):
        for reading in row.readings:
            index.setdefault(reading, []).append(row.code_point)
    return index


@cache
def _by_jibo() -> dict[str, list[str]]:
    """字母 -> the code points derived from it, in code point order.

    The layer records the relation one way, from a kana to the kanji it derives from, and a reviewer
    searching 子 is asking the other way: which kana are written as 子.
    """
    index: dict[str, list[str]] = {}
    for row in sorted(_characters().values(), key=lambda item: item.code_point):
        for letter in row.jibo:
            index.setdefault(letter, []).append(row.code_point)
    return index


@cache
def _kana_by_reading() -> dict[str, list[str]]:
    """reading -> the code points the character layer says read as it, in code point order."""
    by_reading: dict[str, list[str]] = {}
    for row in _character_rows():
        for reading in _split(row["readings"]):
            by_reading.setdefault(to_hiragana(reading), []).append(row["code_point"])
    return {reading: sorted(points) for reading, points in by_reading.items()}


@cache
def _written_forms() -> dict[str, list[str]]:
    """reading -> the kana forms of it that `_reading_forms` does not reach, in code point order.

    What is left after the hentaigana are the kana Unicode assigns and the hentaigana tables do not
    figure: the six letters of Unicode 18.0, which are katakana, and the plain katakana letters,
    which no table lists because a reader does not need them listed. The historical forms come
    first, so that the last candidates are the ones a transcriber is least likely to have written.
    """
    tabled = {row["code_point"] for row in _hentaigana_rows()}
    forms: dict[str, list[str]] = {}
    for reading, points in _kana_by_reading().items():
        extra = [point for point in points if point not in tabled and not point.startswith("U+30")]
        plain = [point for point in points if point.startswith("U+30")]
        if extra or plain:
            forms[reading] = extra + plain
    return forms


def policy(name: str) -> dict:
    """One row of data/vocab/equivalence-policies.yaml: version, relations, description."""
    return _definition(name)


@cache
def _definition(name: str) -> dict:
    if name not in _policies():
        raise KeyError(f"unknown policy {name!r}; {VOCAB / POLICIES_YAML} has {sorted(_policies())}")
    return _policies()[name]


@cache
def _relation(name: str) -> tuple[tuple[str, str], ...]:
    """The pairs that carry one relation on to other characters."""
    if name == "kana-reading":
        ordinary = _ordinary_kana()
        pairs = [
            (chr(code_point), chr(code_point + KATAKANA_OFFSET))
            for code_point in range(HIRAGANA_FIRST, HIRAGANA_LAST + 1)
        ]
        for reading, code_points in _primary_forms().items():
            forms = [to_char(code_point) for code_point in code_points]
            base = ordinary.get(reading, code_points[0])
            if base not in code_points:
                forms.append(to_char(base))
            katakana = ord(to_char(base)) + KATAKANA_OFFSET
            if 0x30A1 <= katakana <= 0x30F6:
                forms.append(chr(katakana))
            pairs += [(first, second) for index, first in enumerate(forms) for second in forms[index + 1 :]]
        return tuple(pairs)
    if name == "voicing":
        return tuple(_pairs(VOICING))
    if name == "small-kana":
        return tuple(_pairs(SMALL_KANA))
    if name in ("compatibility", "shinji-kyuji", "yixie", "itai", "register", "itaiji"):
        return tuple((row["a"], row["b"]) for row in _equivalence_rows() if row["kind"] == name)
    raise KeyError(f"unknown relation {name!r}; refs.RELATIONS has {sorted(RELATIONS)}")


def _pairs(groups: list[tuple[str, ...]]) -> list[tuple[str, str]]:
    """Every unordered pair of the hiragana groups, and of their katakana counterparts."""
    pairs = []
    for group in groups:
        for script in (group, tuple(chr(ord(char) + KATAKANA_OFFSET) for char in group)):
            pairs += [(first, second) for index, first in enumerate(script) for second in script[index + 1 :]]
    return pairs


@cache
def _ambiguous(name: str) -> dict[str, frozenset[str]]:
    """The links a relation makes without carrying its class across.

    A hentaigana with several readings stands for the kana of each of them, but the readings are
    not thereby equivalent: 𛀅 reads あ and を, while あ and を do not stand for one another.
    """
    if name != "kana-reading":
        return {}
    adjacency: dict[str, set[str]] = {}
    for row in _hentaigana_rows():
        for reading in row["readings"]:
            base = _ordinary_kana().get(reading)
            if reading == row["primary_reading"] or base is None or base == row["code_point"]:
                continue
            adjacency.setdefault(row["char"], set()).add(to_char(base))
            adjacency.setdefault(to_char(base), set()).add(row["char"])
    return {char: frozenset(neighbours) for char, neighbours in adjacency.items()}


@cache
def _components(name: str) -> dict[str, frozenset[str]]:
    """Every character of a policy mapped to the class the policy's relations put it in."""
    adjacency: dict[str, set[str]] = {}
    for relation in _definition(name)["relations"]:
        if relation not in RELATIONS:
            raise KeyError(f"policy {name!r} names unknown relation {relation!r}")
        for left, right in _relation(relation):
            adjacency.setdefault(left, set()).add(right)
            adjacency.setdefault(right, set()).add(left)
    components: dict[str, frozenset[str]] = {}
    for start in adjacency:
        if start in components:
            continue
        members: set[str] = set()
        pending = [start]
        while pending:
            char = pending.pop()
            if char in members:
                continue
            members.add(char)
            pending.extend(adjacency.get(char, ()))
        group = frozenset(members)
        for char in members:
            components[char] = group
    return components


def equivalents(char: str, policy: str) -> set[str]:
    """The characters `char` may stand for under `policy`, itself included.

    A character that no table has stands only for itself. A string of several characters stands
    for itself alone.
    """
    if len(char) != 1:
        return {char} if char else set()
    result = set(_components(policy).get(char, ())) | {char}
    for relation in _definition(policy)["relations"]:
        result |= _ambiguous(relation).get(char, frozenset())
    return result


def same(a: str, b: str, policy: str) -> bool:
    """Whether `policy` reads `a` and `b` for one another. Strings of several characters only
    match themselves."""
    if a == b:
        return True
    if len(a) != 1 or len(b) != 1:
        return False
    return b in equivalents(a, policy)
