"""Build data/vocab/kanji-variants.tsv, the 異体字 graph: one row per variant edge per source.

The table keeps every source's own claim side by side and merges nothing. A consumer picks the
relations and sources it trusts and builds its groups from those; chaining every row together would
join characters no source relates (yitizi's 閒~閑 and 閒~間 do not make 閑 a variant of 間).

Relations. Symmetric ones are stored with `a` before `b` in code point order; for a directed one the
row reads "b is the <relation> of a".

`equivalent`            interchangeable in most texts (yitizi 全等異體)
`overlap`               interchangeable in some senses only (yitizi 語義交疊, one row per pair of a group)
`semantic`              Unihan kSemanticVariant
`specialized-semantic`  directed: b is a variant of a in some senses (Unihan kSpecializedSemanticVariant,
                        Wikidata P5475 with 特徴 Q126726325)
`variant`               a variant with no finer kind (Wikidata P5475, HNG 異体字 column, the 異体字 tables of
                        cjkvi-variants: 漢語大字典, 民國教育部, 戸籍統一文字, 第一批异体字整理表, 常用漢字表,
                        人名用漢字, 表外漢字字体表, JIS X 0212/0213, 原規格分離, 古壮字字典)
`z`                     one abstract character encoded twice (Unihan kZVariant, cjkvi 重複漢字)
`simplified`            directed: b is a simplified form of a (Unihan kSimplifiedVariant, and
                        kTraditionalVariant read backwards; OpenCC TSCharacters and STCharacters; yitizi 簡體;
                        cjkvi-simplified and 漢語大字典 𥳑體字)
`shinjitai`             directed: b is the Japanese 新字体 of a (Unihan kJapaneseNewVariant, and
                        kJapaneseOldVariant read backwards; OpenCC JPShinjitaiCharacters; cjkvi
                        jp-old-style with its variation selectors removed)
`regional`              directed: b is the form a regional standard writes for a (OpenCC TW/HKVariants)
`shuowen`               directed: b is the 說文解字 隸定字 of a (OpenCC SealVariants)
`small-seal`            another script's form of one grapheme; directed: b is the small seal character (小篆)
                        whose modern CJK equivalent Unicode gives as a (SealSources.txt kSEAL_MCJK), and the
                        character table puts b under a's grapheme. No gallery widens by it. The
                        equivalent can follow the structure of the seal form, so a may be the 隸定字 and
                        not the character now written: 𽀅 has 叓, which `shuowen` gives for 吏
`reduction`             directed: an MJ figure of a reduces to b (MJ縮退マップ; detail names the table). Its
                        親字・正字 is the character a form is registered under in the 戸籍統一文字, of which
                        a may be the 旧字体 (國 国), another writing (嶋 島) or another 異体字 (躰 体)
`register`              not a variant; directed: a is filed under b in the 戸籍統一文字 and nothing else makes them
                        one character (誥 詰; data/vocab/register-only.tsv)
`compatibility`         directed: a is a compatibility character whose decomposition is b (UnicodeData)
`borrowed`              not a variant: characters of like sound written for one another (cjkvi 漢語大字典
                        通假字)
`substitute`            not a variant; directed: b is the 同音の書き換え字 written in place of a (cjkvi
                        jp-borrowed)
`non-cognate`           not a variant: one shape, two unrelated characters (cjkvi 同型異字)
`spoofing`              visually confusable, not the same character (Unihan kSpoofingVariant)

Unihan and cjkvi-variants rows keep the upstream line's own direction in the detail
(`倣→仿 kSemanticVariant<kMatthews`, `仿→倣 hydzd/variant`), since a symmetric row may be stored either
way and a tag can describe one endpoint.

    uv sync --extra data
    .venv/bin/python scripts/build_kanji_variants.py

Network access happens here and nowhere else; downloads are cached under `cache/variants/`, the
Unicode files under a folder named for their version. The Wikidata query result is not versioned upstream, so the
day it was fetched is kept beside it (`wikidata-p5475.date`) and goes into the table header with its
digest; `--refresh` fetches everything again.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import tarfile
import zipfile
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

import yaml

from glyph_atlas import refs
from glyph_atlas.net import download
from glyph_atlas.shape_families import KIND_NOT_STATED

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data" / "vocab" / "kanji-variants.tsv"
SOURCES = ROOT / "data" / "sources"
MJ_KANJI = ROOT / "data" / "vocab" / "mj-kanji.tsv"

UNICODE_VERSION = "18.0.0"
UNIHAN_URL = f"https://www.unicode.org/Public/{UNICODE_VERSION}/ucd/Unihan.zip"
UNICODEDATA_URL = f"https://www.unicode.org/Public/{UNICODE_VERSION}/ucd/UnicodeData.txt"
SEAL_SOURCES_URL = f"https://www.unicode.org/Public/{UNICODE_VERSION}/ucd/SealSources.txt"
OPENCC_REVISION = "2939943bd6f4d459b46d7fdcf07a885ab3f01761"
OPENCC_URL = "https://raw.githubusercontent.com/BYVoid/OpenCC/{revision}/data/dictionary/{name}"
YITIZI_REVISION = "60e232c40d6076af07679151c008349363e699ae"
YITIZI_URL = "https://raw.githubusercontent.com/nk2028/yitizi/{revision}/data/{name}"
SHRINK_MAP_URL = "https://moji.or.jp/wp-content/mojikiban/oscdl/MJShrinkMap.1.2.0.json"
HNG_REVISION = "e2174a30844b8100c34af1c0dbe1e301f186883e"
HNG_URL = "https://raw.githubusercontent.com/chise/hng-basic-data/{revision}/{name}"
HNG_INDEX = "all_table_v.5.0_2019-01-15.csv"
HAN_VARIANTS_REVISION = "a39f8cfda7a44a7bbb3688cbf866831a7da06a6b"
HAN_VARIANTS_TARBALL_URL = f"https://github.com/mkpoli/han-variants/archive/{HAN_VARIANTS_REVISION}.tar.gz"
CJKVI_REVISION = "e4f1da248c9737a243f9930b5dc497cef5d5ae16"
CJKVI_URL = "https://raw.githubusercontent.com/cjkvi/cjkvi-variants/{revision}/{name}"
#: every file of the repository except non-cjk.txt and radical-variants.txt, which relate
#: radicals and non-ideographs to ideographs; jp-old-style.txt has a format of its own.
CJKVI_FILES = [
    "cjkvi-simplified.txt",
    "cjkvi-variants.txt",
    "duplicate-chars.txt",
    "dypytz-variants.txt",
    "hydzd-borrowed.txt",
    "hydzd-variants.txt",
    "hyogai-variants.txt",
    "jinmei-variants.txt",
    "jisx0212-variants.txt",
    "jisx0213-variants.txt",
    "joyo-variants.txt",
    "jp-borrowed.txt",
    "koseki-variants.txt",
    "non-cognates.txt",
    "numeric-variants.txt",
    "sawndip-variants.txt",
    "twedu-variants.txt",
    "ucs-scs.txt",
    "x0212-x0213-variants.txt",
]
CJKVI_OLD_STYLE = "jp-old-style.txt"
#: cjkvi tags that are not a plain `…/variant`: relation, and whether the line reads backwards.
CJKVI_TAGS = {
    "cjkvi/simplified": ("simplified", False),
    "cjkvi/variant-simplified": ("simplified", False),
    "cjkvi/pseudo-simplified": ("simplified", False),
    "cjkvi/traditional": ("simplified", True),
    "hydzd/simplified": ("simplified", False),
    "hydcd/borrowed": ("borrowed", False),
    "jp/borrowed": ("substitute", False),
    "cjkvi/duplicate": ("z", False),
    "cjkvi/non-cognate": ("non-cognate", False),
    "cjkvi/numeric": ("variant", False),
}
WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"
#: P5475 CJKV variant character, with the character of each item (P487), the works the statement
#: cites (P248 under its references), 特徴 (P1552) and writing system (P282).
WIKIDATA_QUERY = """\
SELECT ?s ?ac ?bc
  (GROUP_CONCAT(DISTINCT STRAFTER(STR(?ref), "entity/"); separator=" ") AS ?stated)
  (GROUP_CONCAT(DISTINCT STRAFTER(STR(?kind), "entity/"); separator=" ") AS ?kinds)
  (GROUP_CONCAT(DISTINCT STRAFTER(STR(?ws), "entity/"); separator=" ") AS ?systems)
WHERE {
  ?a p:P5475 ?s . ?s ps:P5475 ?b .
  ?a wdt:P487 ?ac . ?b wdt:P487 ?bc .
  OPTIONAL { ?s prov:wasDerivedFrom/pr:P248 ?ref }
  OPTIONAL { ?s pq:P1552 ?kind }
  OPTIONAL { ?s pq:P282 ?ws }
}
GROUP BY ?s ?ac ?bc
"""
SPECIALIZED_SEMANTIC = "Q126726325"

#: relation, region, and whether the file maps the other way round (JPShinjitaiCharacters is the
#: jp2t table: 新字体 key, 旧字体 values; STCharacters the s2t table: simplified key, traditional
#: values).
OPENCC_FILES = {
    "TSCharacters.txt": ("simplified", None, False),
    "STCharacters.txt": ("simplified", None, True),
    "JPShinjitaiCharacters.txt": ("shinjitai", None, True),
    "TWVariants.txt": ("regional", "TW", False),
    "HKVariants.txt": ("regional", "HK", False),
    "SealVariants.txt": ("shuowen", None, False),
}
YITIZI_FILES = ["ytenx/JihThex.csv", "ytenx/ThaJihThex.csv", "yitizi.txt"]
#: yitizi's corrections to the 韻典網 tables, copied from build/build_lib/loaders.py at
#: YITIZI_REVISION (CC0): characters whose ytenx relations it drops, and 全等 pairs it drops.
YITIZI_EXCLUDED_CHARS = set("苎蒙懞矇朦芸弁皝徠倈艫舻舮")
YITIZI_EXCLUDED_PAIRS = {("瀋", "沉"), ("干", "乾"), ("榦", "乾"), ("搋", "弌"), ("坯", "壊"), ("坯", "壞")}

UNIHAN_FIELDS = {
    "kSemanticVariant": ("semantic", False),
    "kSpecializedSemanticVariant": ("specialized-semantic", False),
    "kZVariant": ("z", False),
    "kSimplifiedVariant": ("simplified", False),
    "kTraditionalVariant": ("simplified", True),
    "kJapaneseNewVariant": ("shinjitai", False),
    "kJapaneseOldVariant": ("shinjitai", True),
    "kSpoofingVariant": ("spoofing", False),
}
SYMMETRIC = {"equivalent", "overlap", "semantic", "variant", "z", "borrowed", "non-cognate", "spoofing"}
RELATIONS = [
    "equivalent",
    "overlap",
    "semantic",
    "specialized-semantic",
    "variant",
    "z",
    "simplified",
    "shinjitai",
    "regional",
    "shuowen",
    "reduction",
    "compatibility",
    "small-seal",
    "borrowed",
    "substitute",
    "register",
    "non-cognate",
    "spoofing",
]
HAN_VARIANTS_SOURCES = (
    "moedict-variants",
    "cbeta",
    "tongyong-guifan",
    "iwds",
    "glyphwiki",
    "joyokanjihyo",
    "rcc",
    "doon",
    "mj-kanji",
    "chd",
    "xinhua12",
    "mcpdict",
    "hdic",
    "kip-sutian",
    "classical-dicts",
)
SOURCE_IDS = [
    "unihan",
    "unicode-ucd",
    "wikidata",
    "cjkvi-variants",
    "yitizi",
    "opencc",
    "mj-shrink-map",
    "hng-basic-data",
    *HAN_VARIANTS_SOURCES,
]
COLUMNS = ["a", "b", "relation", "source", "detail"]
HEX = re.compile(r"U\+([0-9A-F]{4,6})")


def scalar(code_point: str) -> str:
    """`"U+4EFF"` -> `"仿"`."""
    return chr(int(code_point.removeprefix("U+"), 16))


@dataclass(frozen=True)
class Edge:
    a: str
    b: str
    relation: str
    source: str
    detail: str = ""


def edge(a: str, b: str, relation: str, source: str, detail: str = "") -> Edge | None:
    """One row, or None for a self-loop or a value that is not a single character."""
    if len(a) != 1 or len(b) != 1 or a == b:
        return None
    if relation in SYMMETRIC and b < a:
        a, b = b, a
    return Edge(a, b, relation, source, detail)


def unihan_edges(text: str) -> list[Edge]:
    """Unihan_Variants.txt lines `U+XXXX<TAB>field<TAB>U+YYYY<source,... U+ZZZZ`.

    The detail keeps the line's own direction (`圩→墟 kSemanticVariant<kPhonetic:F`), since a tag
    such as `:Z` or `kPhonetic:F` describes one endpoint and a symmetric row may be stored either way.
    """
    rows = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        code_point, field, values = line.split("\t")
        if field not in UNIHAN_FIELDS:
            continue
        relation, backwards = UNIHAN_FIELDS[field]
        subject = scalar(code_point)
        for value in values.split():
            target, _, tags = value.partition("<")
            other = scalar(target)
            detail = f"{subject}→{other} {field}" + (f"<{tags}" if tags else "")
            rows.append(
                edge(other, subject, relation, "unihan", detail)
                if backwards
                else edge(subject, other, relation, "unihan", detail)
            )
    return [row for row in rows if row]


def compatibility_edges(text: str) -> list[Edge]:
    """A compatibility character and the one CJK unified ideograph its decomposition names."""
    rows = []
    for line in text.splitlines():
        fields = line.split(";")
        if len(fields) < 6 or not fields[5]:
            continue
        parts = fields[5].split()
        if fields[1].startswith("CJK COMPATIBILITY IDEOGRAPH-") and len(parts) == 1:
            target = parts[0]
        elif parts[0] == "<compat>" and len(parts) == 2:
            target = parts[1]
        else:
            continue
        if not re.fullmatch(r"[0-9A-F]{4,6}", target) or not is_unified_ideograph(int(target, 16)):
            continue
        rows.append(
            edge(chr(int(fields[0], 16)), chr(int(target, 16)), "compatibility", "unicode-ucd", fields[5])
        )
    return [row for row in rows if row]


def seal_edges(text: str) -> list[Edge]:
    """SealSources.txt lines `U+3D005<TAB>kSEAL_MCJK<TAB>53D3`: the seal character of a Han character.

    The detail keeps the line's own direction, from the seal character to its equivalent.
    """
    rows = []
    for line in text.splitlines():
        if not line.startswith("U+"):
            continue
        code_point, field, value = line.split("\t")
        if field != "kSEAL_MCJK":
            continue
        seal = scalar(code_point)
        for target in value.split():
            han = chr(int(target, 16))
            rows.append(edge(han, seal, "small-seal", "unicode-ucd", f"{seal}→{han} kSEAL_MCJK"))
    return [row for row in rows if row]


def is_unified_ideograph(code_point: int) -> bool:
    return (
        0x3400 <= code_point <= 0x4DBF or 0x4E00 <= code_point <= 0x9FFF or 0x20000 <= code_point <= 0x3347F
    )


def opencc_edges(name: str, text: str) -> list[Edge]:
    """`key<TAB>value value…`, each key a single character; comment lines start with `#`.

    A key whose first candidate is itself keeps its other candidates; in JPShinjitaiCharacters such
    a line is a historical entry outside 常用漢字表, 人名用漢字表 and 表外漢字字体表 (the file's
    header), and its rows say so. In STCharacters a key listed among its own traditional forms is a
    simplified form that also writes a character of its own (后 for 後 and 后, 云 for 雲 and 云), and
    its rows say that instead.
    """
    relation, region, backwards = OPENCC_FILES[name]
    base = name.removesuffix(".txt") + (f" {region}" if region else "")
    rows = []
    for line in text.splitlines():
        if not line or line.startswith("#") or "\t" not in line:
            continue
        key, values = line.split("\t", 1)
        candidates = values.split()
        if name == "STCharacters.txt":
            detail = base + (" (also itself)" if key in candidates else "")
        else:
            detail = base + (" (self first)" if candidates and candidates[0] == key else "")
        for value in candidates:
            rows.append(
                edge(value, key, relation, "opencc", detail)
                if backwards
                else edge(key, value, relation, "opencc", detail)
            )
    return [row for row in rows if row]


def cjkvi_edges(name: str, text: str) -> list[Edge]:
    """`A,tag,B[,extra]` lines; `<name>`, `<rev>` and `<reverse>` lines declare tags, `#` comments.

    A `…/variant` tag (with or without a year of abolition, as in dypytz/variant/1986) becomes a
    `variant` row. Where the file declares a `/proper` or `/regular` converse (漢語大字典, 民國教育部,
    戸籍統一文字, 常用漢字表, 人名用漢字, 表外漢字字体表, 第一批异体字整理表, 古壮字字典) the line reads
    "B is a 異体字 of the 正字 A"; cjkvi/variant, jisx0212/variant, jisx0213/variant and
    ucs-scs/variant are their own converse and only say A and B are related (関連字, 原規格分離). The
    arrow in the detail keeps the line's order either way. The other tags are mapped by CJKVI_TAGS; a
    tag outside both is refused so a new upstream tag cannot slip in unread. Fields are stripped, since
    a few lines end in a tab. Lines whose ends are IDS or bracketed notes are not single characters
    and yield no row.
    """
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split(",")
        if len(fields) < 3 or fields[1].startswith("<"):
            continue
        a, tag, b, *extra = (field.strip() for field in fields)
        if tag in CJKVI_TAGS:
            relation, backwards = CJKVI_TAGS[tag]
        elif re.fullmatch(r"[\w-]+/variants?(/\d{4})?", tag):
            relation, backwards = "variant", False
        else:
            raise SystemExit(f"cjkvi {name} line {number}: unknown tag {tag!r}")
        detail = f"{a}→{b} {tag}" + (f" {' '.join(extra)}" if extra else "")
        rows.append(
            edge(b, a, relation, "cjkvi-variants", detail)
            if backwards
            else edge(a, b, relation, "cjkvi-variants", detail)
        )
    return [row for row in rows if row]


VARIATION_SELECTOR = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]")


def cjkvi_old_style_edges(text: str) -> list[Edge]:
    """jp-old-style.txt: `新字体<TAB>旧字体[<TAB>compatibility character[<TAB>comment]]`.

    Either column may carry an IVS naming the glyph. A row relates the two base characters once the
    selectors are removed; a line whose two columns share a base character pairs two glyphs of one
    character and yields no row. The detail keeps the columns as written.
    """
    rows = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        new, old = (field.strip() for field in line.split("\t")[:2])
        rows.append(
            edge(
                VARIATION_SELECTOR.sub("", old),
                VARIATION_SELECTOR.sub("", new),
                "shinjitai",
                "cjkvi-variants",
                f"{new}→{old} jp-old-style",
            )
        )
    return [row for row in rows if row]


def yitizi_edges(name: str, text: str) -> list[Edge]:
    """The three basic connections of yitizi, read as its build/build_lib/loaders.py reads them.

    ytenx CSV rows give 全等 (with the entry), 語義交疊 and 其他異體 (one group with the entry),
    簡體 and 繁體. yitizi.txt lines are `=AB…` (全等 group), `AB…` (交疊 group) or `A>BC…` (簡體).
    """
    rows: list[Edge | None] = []

    def group(characters: str, relation: str) -> None:
        members = sorted(set(characters))
        rows.extend(
            edge(x, y, relation, "yitizi", f"{name} {''.join(members)}")
            for i, x in enumerate(members)
            for y in members[i + 1 :]
        )

    if name.endswith(".csv"):
        for row in csv.DictReader(io.StringIO(text)):
            entry = row["#字"]
            if entry not in YITIZI_EXCLUDED_CHARS:
                for other in row.get("全等") or "":
                    if (
                        other not in YITIZI_EXCLUDED_CHARS
                        and (entry, other) not in YITIZI_EXCLUDED_PAIRS
                        and (other, entry) not in YITIZI_EXCLUDED_PAIRS
                    ):
                        rows.append(edge(entry, other, "equivalent", "yitizi", name))
            overlap = (row.get("語義交疊") or "") + (row.get("其他異體") or "")
            if overlap:
                group("".join(c for c in entry + overlap if c not in YITIZI_EXCLUDED_CHARS), "overlap")
            rows += [edge(entry, other, "simplified", "yitizi", name) for other in row.get("簡體") or ""]
            rows += [edge(other, entry, "simplified", "yitizi", name) for other in row.get("繁體") or ""]
        return [row for row in rows if row]
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("="):
            group(line[1:], "equivalent")
        elif len(line) >= 3 and line[1] == ">":
            rows += [edge(line[0], other, "simplified", "yitizi", name) for other in line[2:]]
        elif all(not c.isascii() for c in line):
            group(line, "overlap")
        else:
            raise SystemExit(f"yitizi {name} line {number}: unknown format {raw!r}")
    return [row for row in rows if row]


def shrink_map_edges(shrink: dict, figures: dict[str, str]) -> list[Edge]:
    """Each MJ figure's 対応するUCS to every UCS its reductions name, the table in the detail."""
    rows = []
    for entry in shrink["content"]:
        source = figures.get(entry["MJ文字図形名"])
        if not source:
            continue
        for table, targets in entry.items():
            if not isinstance(targets, list):
                continue
            for target in targets:
                if not HEX.fullmatch(target.get("UCS", "")):
                    continue
                parts = [table] + [
                    f"{key} {target[key]}" for key in ("種別", "表", "順位", "ホップ数") if key in target
                ]
                rows.append(
                    edge(
                        source,
                        scalar(target["UCS"]),
                        "reduction",
                        "mj-shrink-map",
                        f"{entry['MJ文字図形名']}: " + ", ".join(str(part) for part in parts),
                    )
                )
    return [row for row in rows if row]


def hng_edges(text: str) -> list[Edge]:
    """HNG 文字 and each character of its 異体字 column, with the 統合ID."""
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 3 or row[0] == "文字":
            continue
        rows += [
            edge(row[0], other, "variant", "hng-basic-data", row[2]) for other in row[1] if other.strip()
        ]
    return [row for row in rows if row]


def wikidata_edges(result: dict) -> list[Edge]:
    """The SPARQL JSON result: statement, both characters, then space-separated Q-id lists.

    The detail opens with the item that holds the statement, which is where to look it up.
    """
    rows = []
    for binding in result["results"]["bindings"]:

        def value(name: str, binding: dict = binding) -> str:
            return binding.get(name, {}).get("value", "")

        kinds = value("kinds").split()
        relation = "specialized-semantic" if SPECIALIZED_SEMANTIC in kinds else "variant"
        other_kinds = [kind for kind in kinds if kind != SPECIALIZED_SEMANTIC]
        parts = [value("s").rsplit("/", 1)[-1].split("-", 1)[0]]
        parts += [f"P248 {value('stated')}"] if value("stated") else []
        parts += [f"P1552 {' '.join(other_kinds)}"] if other_kinds else []
        parts += [f"P282 {value('systems')}"] if value("systems") else []
        rows.append(edge(value("ac"), value("bc"), relation, "wikidata", "; ".join(parts)))
    return [row for row in rows if row]


def merged(rows: list[Edge]) -> list[Edge]:
    """One row per (a, b, relation, source); the details of duplicates are joined with ` | `."""
    details: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    for row in rows:
        key = (row.a, row.b, row.relation, row.source)
        if row.detail not in details[key]:
            details[key].append(row.detail)
    order = {source: index for index, source in enumerate(SOURCE_IDS)}
    ranked = {relation: index for index, relation in enumerate(RELATIONS)}
    return sorted(
        (
            Edge(*key, " | ".join(sorted(detail for detail in values if detail)))
            for key, values in details.items()
        ),
        key=lambda row: (row.a, row.b, ranked[row.relation], order[row.source]),
    )


def _is_pua(ch: str) -> bool:
    cp = ord(ch)
    return 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0x10FFFF


def _source_detail(source: str, note: str) -> str:
    if not note:
        return ""
    parts = [p.strip() for p in note.split(";") if p.strip()]
    if source == "moedict-variants":
        return " | ".join(p for p in parts if p.startswith("moe:") or re.fullmatch(r"[ABC]\d{5}-\d{3}", p))
    if source == "cbeta":
        return " | ".join(p for p in parts if re.fullmatch(r"CB\d+", p))
    if source == "rcc":
        return " | ".join(p for p in parts if re.fullmatch(r"R\+[0-9A-Fa-f]+", p))
    if source == "hdic":
        return " | ".join(p for p in parts if p.startswith(("宋本玉篇:", "新撰字鏡:", "新修玉篇:", "類聚名義抄:")))
    if source == "classical-dicts":
        return " | ".join(
            p for p in parts
            if p.startswith(("康熙字典:", "洪武正韻:", "五音集韻:", "集韻:", "廣韻:", "說文解字:", "類篇:", "王仁昫切韻:"))
        )
    if source == "chd":
        return " | ".join(
            p for p in parts
            if not p.startswith((
                "moe:", "table4_", "宋本玉篇:", "新撰字鏡:", "新修玉篇:", "類聚名義抄:", "台語異用字",
                "康熙字典:", "洪武正韻:", "五音集韻:", "集韻:", "廣韻:", "說文解字:", "類篇:", "王仁昫切韻:",
            ))
            and not re.fullmatch(r"[ABC]\d{5}-\d{3}|CB\d+|R\+[0-9A-Fa-f]+", p)
        )
    return ""


def han_variants_edges(blocks_dir: Path) -> list[Edge]:
    """Import encoded-character edges for the additional sources aggregated in `han-variants`."""
    wanted = set(HAN_VARIANTS_SOURCES)
    rows: list[Edge] = []
    for path in sorted(blocks_dir.glob("*.tsv")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith(("#", "char\t")):
                continue
            fields = line.split("\t")
            if len(fields) < 5:
                continue
            a, b, _flags, rels_raw, srcs_raw = fields[:5]
            note = fields[5] if len(fields) > 5 else ""
            if len(a) != 1 or len(b) != 1 or a == b or _is_pua(a) or _is_pua(b):
                continue
            rel_set = {r for r in rels_raw.split(",") if r}
            for src in srcs_raw.split(","):
                if src not in wanted:
                    continue
                detail = _source_detail(src, note)
                if src in ("doon", "kip-sutian"):
                    if ">:substitute" in rel_set and "<:substitute" not in rel_set:
                        if item := edge(a, b, "substitute", src, detail):
                            rows.append(item)
                elif src == "joyokanjihyo":
                    if ">:shinjitai" in rel_set and "<:shinjitai" not in rel_set:
                        if item := edge(a, b, "shinjitai", src, detail):
                            rows.append(item)
                    elif "<:shinjitai" not in rel_set and ">:shinjitai" not in rel_set and a < b:
                        if item := edge(a, b, "variant", src, detail):
                            rows.append(item)
                elif src in ("tongyong-guifan", "rcc", "xinhua12"):
                    if ">:simplified" in rel_set and "<:simplified" not in rel_set:
                        if item := edge(a, b, "simplified", src, detail):
                            rows.append(item)
                    elif src != "xinhua12" and "<:simplified" not in rel_set and ">:simplified" not in rel_set and a < b:
                        if item := edge(a, b, "variant", src, detail):
                            rows.append(item)
                elif src == "chd":
                    if ">:simplified" in rel_set and "<:simplified" not in rel_set:
                        if item := edge(a, b, "simplified", src, detail):
                            rows.append(item)
                    elif ">:shinjitai" in rel_set and "<:shinjitai" not in rel_set:
                        if item := edge(a, b, "shinjitai", src, detail):
                            rows.append(item)
                    elif "<:simplified" not in rel_set and ">:simplified" not in rel_set and "<:shinjitai" not in rel_set and ">:shinjitai" not in rel_set and a < b:
                        if item := edge(a, b, "variant", src, detail):
                            rows.append(item)
                elif a < b:
                    if item := edge(a, b, "variant", src, detail):
                        rows.append(item)
    return rows


def with_stated_kinds(rows: Iterable[Edge]) -> list[Edge]:
    """`rows` with each 新字体 row of `chd` that no other source calls 新字体 turned into a plain variant.

    A block of `han-variants` lists a pair's relations and its sources apart, and the 戸籍統一文字
    親字・正字 is among the relations it calls 新字体 (嶋→島, 誥→詰). 親字 is the character a form is
    registered under, so what `chd` itself says of such a pair is not known (`KIND_NOT_STATED`)."""
    rows = list(rows)
    stated = {frozenset((row.a, row.b)) for row in rows
              if row.relation == "shinjitai" and row.source != "chd" and "self first" not in row.detail}
    found = []
    for row in rows:
        if row.source == "chd" and row.relation == "shinjitai" and frozenset((row.a, row.b)) not in stated:
            detail = " | ".join(part for part in (row.detail, KIND_NOT_STATED) if part)
            row = edge(row.a, row.b, "variant", "chd", detail) or row
        found.append(row)
    return found


def with_register_pairs(rows: Iterable[Edge]) -> list[Edge]:
    """`rows` with the `reduction` of each pair of data/vocab/register-only.tsv turned into `register`."""
    pairs = refs.register_only()
    return [replace(row, relation="register") if row.relation == "reduction" and frozenset((row.a, row.b)) in pairs
            else row for row in rows]


def extract_han_variants_blocks(tarball: Path, dest_dir: Path) -> Path:
    """Safely extract only regular `data/blocks/*.tsv` files from a `han-variants` tarball."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if len(parts) == 4 and parts[1] == "data" and parts[2] == "blocks" and parts[3].endswith(".tsv"):
                name = parts[3]
                if "/" in name or "\\" in name or name in (".", ".."):
                    continue
                src_stream = tf.extractfile(member)
                if src_stream is not None:
                    (dest_dir / name).write_bytes(src_stream.read())
    return dest_dir


def figures_by_name(text: str) -> dict[str, str]:
    """MJ文字図形名 -> the character of its 対応するUCS, from data/vocab/mj-kanji.tsv."""
    figures = {}
    for line in text.splitlines():
        if line.startswith(("#", "mj\t")):
            continue
        name, code_point, *_ = line.split("\t")
        if HEX.fullmatch(code_point):
            figures[name] = scalar(code_point)
    return figures


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def provenance(paths: dict[str, Path], counts: dict[str, int], fetched: str, hv_origin: str) -> list[str]:
    def source(identifier: str) -> dict:
        return yaml.safe_load((SOURCES / f"{identifier}.yaml").read_text(encoding="utf-8"))

    lines = ["# 異体字 graph: one row per variant edge per source; see scripts/build_kanji_variants.py."]
    for identifier in SOURCE_IDS:
        record = source(identifier)
        lines.append(
            f"# source {identifier}: {record['name']}; {record['licence']} ({record['licence_evidence']}); "
            f"{record['attribution']}"
        )
    lines += [
        f"#   unihan: {UNIHAN_URL} sha256:{digest(paths['unihan'])}",
        f"#   unicode-ucd: {UNICODEDATA_URL} sha256:{digest(paths['ucd'])}",
        f"#   unicode-ucd: {SEAL_SOURCES_URL} sha256:{digest(paths['seal'])}",
        f"#   wikidata: P5475 query at {WIKIDATA_ENDPOINT}, fetched {fetched}, sha256:{digest(paths['wikidata'])}",
        f"#   cjkvi-variants: {CJKVI_URL.format(revision=CJKVI_REVISION, name='…')} ({len(CJKVI_FILES) + 1} files)",
        f"#   yitizi: {YITIZI_URL.format(revision=YITIZI_REVISION, name='…')} ({', '.join(YITIZI_FILES)})",
        f"#   opencc: {OPENCC_URL.format(revision=OPENCC_REVISION, name='…')} ({', '.join(OPENCC_FILES)})",
        f"#   mj-shrink-map: {SHRINK_MAP_URL} sha256:{digest(paths['shrink'])}; figures from data/vocab/mj-kanji.tsv",
        f"#   hng-basic-data: {HNG_URL.format(revision=HNG_REVISION, name=HNG_INDEX)}, columns 文字, 異体字, 統合ID",
        f"#   han-variants: {hv_origin} ({', '.join(HAN_VARIANTS_SOURCES)})",
        (
            "# symmetric relations keep a before b in code point order; a directed row reads "
            '"b is the <relation> of a".'
        ),
        "# columns: " + ", ".join(COLUMNS),
        "# rows: " + ", ".join(f"{name} {counts[name]}" for name in SOURCE_IDS),
    ]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=ROOT / "cache")
    parser.add_argument("--out", type=Path, default=TARGET)
    parser.add_argument("--han-variants", type=Path, default=None, help="path to han-variants/data/blocks directory")
    parser.add_argument("--refresh", action="store_true", help="download again even when cached")
    args = parser.parse_args(argv)
    cache = args.cache / "variants"

    def fetch(url: str, dest: Path, expected: str | None = "text") -> Path:
        return download(url, dest, expected=expected, refresh=args.refresh, timeout=300)

    paths = {
        "unihan": fetch(UNIHAN_URL, cache / UNICODE_VERSION / "Unihan.zip", "zip"),
        "ucd": fetch(UNICODEDATA_URL, cache / UNICODE_VERSION / "UnicodeData.txt"),
        "seal": fetch(SEAL_SOURCES_URL, cache / UNICODE_VERSION / "SealSources.txt"),
        "shrink": fetch(SHRINK_MAP_URL, args.cache / "moji" / SHRINK_MAP_URL.rsplit("/", 1)[-1], "json"),
        "hng": fetch(HNG_URL.format(revision=HNG_REVISION, name=HNG_INDEX), cache / "hng" / HNG_INDEX),
    }
    wikidata = cache / "wikidata-p5475.json"
    stamp = wikidata.with_suffix(".date")
    cached = wikidata.exists() and not args.refresh
    fetch(f"{WIKIDATA_ENDPOINT}?{urlencode({'query': WIKIDATA_QUERY, 'format': 'json'})}", wikidata, "json")
    paths["wikidata"] = wikidata
    if not cached or not stamp.exists():
        stamp.write_text(datetime.now(tz=UTC).date().isoformat() + "\n", encoding="utf-8")
    fetched = stamp.read_text(encoding="utf-8").strip()

    with zipfile.ZipFile(paths["unihan"]) as archive:
        unihan_text = archive.read("Unihan_Variants.txt").decode("utf-8")
    rows = unihan_edges(unihan_text)
    rows += compatibility_edges(paths["ucd"].read_text(encoding="utf-8"))
    rows += seal_edges(paths["seal"].read_text(encoding="utf-8"))
    rows += wikidata_edges(json.loads(wikidata.read_text(encoding="utf-8")))
    for name in CJKVI_FILES:
        path = fetch(CJKVI_URL.format(revision=CJKVI_REVISION, name=name), cache / "cjkvi" / name)
        rows += cjkvi_edges(name, path.read_text(encoding="utf-8"))
    path = fetch(
        CJKVI_URL.format(revision=CJKVI_REVISION, name=CJKVI_OLD_STYLE), cache / "cjkvi" / CJKVI_OLD_STYLE
    )
    rows += cjkvi_old_style_edges(path.read_text(encoding="utf-8"))
    for name in YITIZI_FILES:
        path = fetch(YITIZI_URL.format(revision=YITIZI_REVISION, name=name), cache / "yitizi" / name)
        rows += yitizi_edges(name, path.read_text(encoding="utf-8"))
    for name in OPENCC_FILES:
        path = fetch(OPENCC_URL.format(revision=OPENCC_REVISION, name=name), cache / "opencc" / name)
        rows += opencc_edges(name, path.read_text(encoding="utf-8"))
    figures = figures_by_name(MJ_KANJI.read_text(encoding="utf-8"))
    rows += shrink_map_edges(json.loads(paths["shrink"].read_text(encoding="utf-8")), figures)
    rows += hng_edges(paths["hng"].read_text(encoding="utf-8-sig"))

    hv_blocks = args.han_variants
    if hv_blocks is not None:
        hv_origin = f"local:{hv_blocks.name}"
    else:
        sibling = ROOT.parent / "han-variants" / "data" / "blocks"
        if sibling.is_dir() and not args.refresh:
            hv_blocks = sibling
            hv_origin = f"sibling:{HAN_VARIANTS_REVISION}"
        else:
            tarball = fetch(HAN_VARIANTS_TARBALL_URL, cache / f"han-variants-{HAN_VARIANTS_REVISION}.tar.gz", None)
            blocks_cache = cache / f"han-variants-{HAN_VARIANTS_REVISION}" / "blocks"
            if not any(blocks_cache.glob("*.tsv")) or args.refresh:
                extract_han_variants_blocks(tarball, blocks_cache)
            hv_blocks = blocks_cache
            hv_origin = HAN_VARIANTS_TARBALL_URL
    rows += han_variants_edges(hv_blocks)
    rows = with_register_pairs(with_stated_kinds(rows))

    table = merged(rows)
    counts = {name: sum(1 for row in table if row.source == name) for name in SOURCE_IDS}
    for name, count in counts.items():
        if not count:
            raise SystemExit(f"no {name} rows; nothing is written rather than a table without that source")
    lines = provenance(paths, counts, fetched, hv_origin) + ["\t".join(COLUMNS)]
    lines += [f"{row.a}\t{row.b}\t{row.relation}\t{row.source}\t{row.detail}" for row in table]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(table)} rows {counts} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
