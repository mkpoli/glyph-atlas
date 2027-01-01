"""Grapheme families from shape-variant relations: one character written in another shape.

`scripts/build_character_table.py` calls `families` to group the kanji that `data/vocab/graphemes.yaml`
does not. A grapheme is one character however it is drawn, so only relations whose source defines
them as the same character in another shape join two code points:

- `compatibility`: a CJK compatibility ideograph and the unified ideograph it decomposes to
  (UnicodeData.txt). The two are canonically equivalent, and NFC already makes them one.
- `z`: one abstract character encoded twice (Unihan kZVariant, cjkvi 重複漢字).
- `itaiji`: two characters JIS X 0213 unifies at one 面区点 (包摂), from the MJ文字情報一覧表's X0213
  column (`data/vocab/kanji-equivalents.tsv`).
- `reduction`: the MJ縮退マップ's 戸籍統一文字情報 親字・正字 at ホップ数 1, which names the 正字 a
  character is registered under in the 戸籍統一文字.

Simplified, semantic, specialized-semantic and the other relations of `kanji-variants.tsv` join
nothing in this pass, and the relations `refs` keeps apart block a merge (`BLOCKING`): no merge here
puts together two characters that a source calls a variant in some senses only, a loan (通假), a
substitute, a non-cognate homograph, a look-alike, or a simplification attested by Unihan
(`kSimplifiedVariant`), OpenCC's `STANDALONE` mergers, or a printed `繁体字` pair of the
通用规范汉字表 (broad `simplified` tags on 異體字 such as `峯→峰` from `cjkvi/simplified`,
`xinhua12`, `chd`, or `tongyong-guifan`'s `［异体字］` column do not block a 戸籍統一文字 reduction).
The check is made on the whole of both groups before they are joined, so a chain cannot carry a
family across a pair it could not join directly.

The MJ縮退マップ is a table for 戸籍 administration and joins more than shapes, so a reduction
counts only when:

1. it is stated for the code point's own figure, the one MJ implements as its default glyph
   (実装したUCS in `mj-kanji.tsv`). 師's default figure reduces to nothing; three of its non-default
   figures reduce to 帥, and they say what those drawings are, not what 師 is.
2. that figure has one 正字 at ホップ数 1. 𠆤 names both 丁 and 介, and joins neither.
3. where it would put two JIS X 0208 characters (Unihan kIRG_JSource J0) into one family, a second
   source calls each such pair variants: a `variant`, `equivalent`, `shinjitai` or `z` row other than
   the MJ縮退マップ's own and cjkvi's copy of the 戸籍統一文字 table (`koseki/…`). JIS X 0208 holds
   each of its characters as one in its own right, so 傅 and 伝, 誥 and 詰, 逑 and 述 stay apart, and
   苿, which Unihan unifies with 茉, does not bring 茉 to 味; 嶋 and 島, 渕 and 淵 join.
4. it does not join two groups that each hold a 正字 of their own (a reduction target that is not
   itself reduced), which would make one character a variant of two.

A second pass takes in the 異寫字: a character, or a family built above, that the sources tie to
one family only and call that family's character written another way. The simplified 时 of 時,
the 新字体 竜 of 龍 and a 略字 one table lists are each 異寫字, since each writes one character and
nothing else. A character tied to two families is a variant of both and joins neither: 寸 is a
variant of 時 and of 算, 弁 the 新字体 of 辨, 辯 and 瓣, and both stay apart. The pass joins a
group to the one family it is tied to when

1. every relation of `refs.WRITTEN_FOR` it has with a character outside itself leads into that
   family, so it is a variant of nothing else. A `simplified` edge from an unsimplified character to
   a `STANDALONE` form (欝→郁, 乹→干) does not tie the unsimplified side to that merger, and a
   `RELATED_ONLY` edge (欝→𬅜, 栁→桺) does not block a join that two or more independent sources state
   whole;
2. at least one of those is a statement of the whole character (`WHOLE`): a variant, a full
   equivalent, a semantic, `z` or compatibility variant, a simplified, 新字体, regional or 隸定 form.
   cjkvi's 関連字 and 原規格分離 tables (`RELATED_ONLY`) say two characters are related, not that
   one is written for the other, and a variant in some senses, a fallback reduction or a 韻典網
   group joins nothing;
3. no source calls the two a variant in some senses only (`specialized-semantic`) or relates them
   as different characters (`DIFFERENT`);
4. a simplified form OpenCC's STCharacters also lists as its own traditional (`STANDALONE`: 云 for
   雲 and 云, 后 for 後 and 后) is the merger of two characters, and the pair stays apart whatever
   else relates it: 衚 is also a plain variant of 胡 in one table, and stays apart;
5. a group joins the simplified, 新字体, regional or 隸定 form of its own character only when that
   form is tied to nothing else: 閑 is tied to 闲 alone, and 闲 is also the simplified 閒;
6. where it would put two characters one national standard holds as two (JIS X 0208, GB 2312,
   CNS 11643 plane 1) into one family, that standard's own tradition states them one character:
   for JIS X 0208 a 新字体 or a 異体字 row of the Japanese tables cjkvi carries (`JAPANESE_TABLES`:
   戸籍統一文字, 常用漢字表, 人名用漢字, 表外漢字字体表). The simplification and 異体字 tables of the
   Chinese standards keep their pairs as two, so a GB 2312 or CNS pair joins only as one character
   encoded twice (`z`, compatibility). 躰 and 體, 邉 and 邊 join on the 戸籍統一文字; 咲 and 笑, 果
   and 菓, 辟 and 避 stay apart, as do 余 and 馀;
7. two curated families are never joined, nor brought together through a family both join;
8. both dictionaries of the third pass, the 說文解字 and the 廣韻, read both groups and neither gives them a
   reading in common, nor do they hold so a character of each, of what the two have taken in so far
   (`Headwords.two_groups`; the 說文解字 reads a 重文 as its entry). One 異体字 table's row is not enough for two
   such characters: 螮 (rainbow, 都計切) and 蚳 (ant eggs, 直尼切) stay apart, though 漢語大字典 lists 蚳 under 螮,
   and 忦 and 𢗊 never meet in 恝, which neither dictionary holds and each is a variant of. A ruling of
   `data/vocab/grapheme-rulings.tsv` that the pair is `one` joins them all the same.

A third pass (`_join_standard_forms`) takes in the form a national standard prescribes for one character:
a 简体字 of the 通用规范汉字表 (2013) and a 新字体 of the 常用漢字表 (2010). The second pass counts every
relation of a form, and a form in wide use has relations to more than the character it is written for:
动 is the simplified 動, and 異体字 tables also relate it to 働; 对 and 备 are related to others in some
senses, 枪 is the standard form of the 異體 鎗 too. A standard's own table says which character a form
is for, so here only what the standards, Unihan and OpenCC give as its full forms counts. The form
joins the family of its full form when it writes that one character, and stays apart (`Decision.reasons`)
when

1. the table gives it for itself too (后 for 后 and 後, 干, 里, 谷), or OpenCC's STCharacters does
   (`STANDALONE`: 价, 广, 愿): it is a character in use beside the one it simplifies;
2. its full forms are of several families (发 for 發 and 髮, 弁 for 辨, 瓣 and 辯), or Unihan, OpenCC or
   the 新字体 tables give it a further one of another family: one the table prints as its 异体字 (枪 槍［鎗］), one
   no source calls a variant of the first (录 for 錄 and 彔, 钥 for 鑰 and 鈅), or one both dictionaries of 4 or a
   source in the sense of 5 hold apart from it (闲 for 閑 and 閒). A further form that is the same character as a full form the table
   prints is joined to it first, and the form joins both (骂 with 駡 and 罵, 鉴 with 鑒 and 鑑): two sources call
   the two variants (a reduction shown for want of a glyph is no such word), a dictionary reads both alike or the
   說文解字 gives one under the other, no source calls them different in the sense of 5, neither has another standard form or is a variant of another full form (鈡 of 鍾 and 鐘), they are not each an
   entry of the 常用漢字表 (個 and 箇), and the members they bring together are different in neither sense. So 叹 stays apart (嘆 and 歎: an entry each in the 說文解字, 歎 rewritten as 嘆 in the
   Japanese list of substitutes), as do 夹 (夾 and 袷: one source alone) and 赞 (贊 and 讚: one source alone);
3. the table lists its full form too, so the simplification is partial (着 and 著, 了 and 瞭, 乾 and 干);
4. it is a headword of the 說文解字 or the 廣韻 with no reading its full form has there (听 宜引切 and 聽, 胜 and
   勝, 从 疾容切 and 從 慈用切 in the 說文解字, 岭 and 嶺 in the 廣韻), nor, where the dictionary does not read the
   full form, the rest of its family. A dictionary that reads none of them says nothing: its headword is often
   the form in another code point (兹 of 茲, 遥 of 遙), so 吨, 样 and 赶, which the 廣韻 holds as other words, join
   噸, 樣 and 趕. Or it is a 重文 there of another character that the 廣韻
   reads alike (箓 of 簏, not 籙). A form the 說文解字 gives as a 重文 of the full
   form is that character (达 and 達, 网 and 網, 无 and 無), whatever the 廣韻 says. Rules 1, 3, 4 and 6 are of the
   通用规范汉字表 alone: a pair of the 常用漢字表 is one character by that table, as the curated families are
   (戻 and 戾, though 戻 他計切 is also a 說文解字 headword). A pair both tables give is decided by the Chinese one;
5. a source calls the pair a loan or a substitute (离 and 離), or a non-cognate homograph. cjkvi's
   lists of these also hold shapes ISO/IEC 10646 encodes apart for the source separation rule and simplified
   forms, and their tag counts for nothing where the same database calls the pair a 異体字, a simplification or
   separated at the source (状 and 狀, 涩 and 澀, 檩 and 檁), unless the 說文解字 heads an entry of its own with a form of each
   (离 and 離; 盪, and 𣿴 for 蕩) and the 常用漢字表 does not give the pair;
6. the family of its full form is headed by another character of the table that no curated family
   states one with the full form (铀: 鈾 stands under 宙, its 古文);
7. what it would bring along is different from the family in one of the senses of 5, the two are curated, or it
   would part what `graphemes.yaml` states one, or a pair this pass has joined. Each join is made with the families
   as the joins before it left them.
   A member it would bring that both dictionaries read, and neither with a reading in common, stays behind with
   what hangs on it alone (𦬕, 陟宮切 in the 說文解字, when 茧 joins 繭 古典切), and counts for nothing above. What
   stays is as many families as its ties hold together.

A form an earlier pass joined to its full form is held to the same rules, and parted from it, with what hangs on it
alone, where one of them says so; a curated pair stays.

A ruling of `data/vocab/grapheme-rulings.tsv` settles a pair before these rules do: `one` joins the form to the
full form named, the only one it then has, and `two` keeps the form out of every family that character is in
(in the 異寫字 pass as well as the standard-form pass); of two full forms it says whether rule 2 joins them.
What 7 says of the rest of the form's family still holds.

A form the second pass put elsewhere leaves that family with what hangs on it alone (备 under 留, 壳 under
売), and a form that heads its own takes the whole of it along (黄). The joined family keeps the head of
its full form's, unless the form's is better known to a Japanese reader (`familiarity`: 没 over 沒), or known as
well and the 新字体 of the two (遥 over 遙).

A form with no character of its own, no reading or definition, that neither pass puts in a family
stands for each family the sources state it a whole variant of (role `stands-for`): 𠮮 stands for 后
and for 𠯑, and has no grapheme of its own.

A reduced form left out because it writes several characters is still recorded as a writer of each
family it writes (`Family.writers`, rows of role `writes`): a simplified, 新字体, regional or 隸定
form that the sources reduce two characters or more to, in two families or more, counting its own
when OpenCC's STCharacters lists it as its own traditional too. 闲 writes 閑 and 閒, 弁 writes 辨,
辯 and 瓣, 后 writes 後 as well as 后. A crop of such a form belongs to one of them by its text. A
plain variant row says which character a form is a variant of, not which of the two is reduced, so
寸 writes nothing here.

The pass looks at the groups as the first pass left them and joins them all at once, so a chain
cannot carry a family on: 閑 is tied to 閒 alone, but once joined the pair would be tied to 間 alone,
and 閑 and 間 are not one character. Several groups may join one family; each is checked again, as
it joins, against everything the family has taken in so far, so two of them a source keeps apart
(卥 and 𠧧, non-cognate) or two of one standard (踩 and 踹, GB 2312, both tied to 跴) never meet
there.

The word 異寫字 for a variant that differs in writing only, set against the broader 異體字, follows
字統网 (zi.tools, https://zi.tools/, read 2026-10-17), whose variant graph also links a variant to
a whole character (`時-*`) or to one of its senses; the pages read state no definition of the term.
A one-to-many simplification or 新字体 as the test of ambiguity follows the join of the 常用漢字表
with the 通用规范汉字表 in Ryusei Yamaguchi (mandel59), 「文字情報ハックのすすめ」, undated slides
(https://biangbiangcon.ryusei.dev/, read 2026-10-17), where 弁 meets 瓣, 辨 and 辩 and 乾 meets 乾
and 干; a talk's slides, not a reviewed publication.

Edges are applied in a fixed order (compatibility and `z` first, then 包摂, then reductions; within a
kind by code point), so the build gives the same families on every run.

The head of a family is its curated representative when `graphemes.yaml` names the family; otherwise
the member a Japanese reader knows best (`familiarity`: a 常用漢字, then a 人名用漢字, then JIS X
0208 level 1, then level 2), the 正字 the family's directed edges point at (the member that is a
reduction or decomposition target and is reduced to nothing else) first among several.

With no such member, a simplified form that CNS 11643 does not hold never heads (璉 heads 琏; 凳,
which cjkvi gives as the simplified 櫈, is CNS 11643's own and heads), and the head is, in order:

1. a 正字 a reduction names in the main CJK block that CNS 11643 plane 1 or GB 2312 holds (坻 over 泜);
2. a member of CNS 11643 plane 1, then of plane 2 and GB 2312 both;
3. any 正字 a reduction names in the main block;
4. a member of GB 2312, then of CNS 11643 plane 2 alone (吕 heads 郘);
5. the full form a simplified member simplifies (戇 heads 戆 and 戅);
6. any 正字, a compatibility ideograph's decomposition included.

Among equals the full form of a simplification wins (靚 over 靘, both of plane 2 alone); then a
unified ideograph over a compatibility one, one of the main block over the extensions, then the
lowest code point. So 群 heads the family 羣 joins, 村 the family of 邨, 厲 the family of 厉, 墊 the
family of 垫, 妤 the family of 伃, 氯 the family of 㲶, and 篙 the family of 㰏, the 正字 the 戸籍統一文字
registers it under. The 正字 is the character a source names as the one the others are written for;
the code point is only there to make the choice total.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from . import refs

#: The source records of the standards and dictionaries the third pass reads.
TONGYONG, JOYO = "tongyong-guifan", "joyo"
SHUOWEN, GUANGYUN = "shuowen", "guangyun"
#: Relations of the 異体字 graph that keep a pair in separate families.
#: `register`: filed together by the 戸籍統一文字 only, two characters as far as the dictionaries show.
DIFFERENT = frozenset({"borrowed", "substitute", "non-cognate", "spoofing", "register"})
#: Of those, the relations of two characters that only look or sound alike, which no form writes both of.
UNLIKE = frozenset({"non-cognate", "spoofing"})
BLOCKING = refs.KEPT_APART | refs.NOT_WIDENED | DIFFERENT
#: Relations that state one character written whole in another shape: a 異寫字 joins its family by
#: one of these.
WHOLE = frozenset({"variant", "equivalent", "semantic", "z", "simplified", "shinjitai", "regional",
                   "shuowen", "compatibility"})
#: Relations by which a source calls two full forms one character (rule 2 of the third pass).
VARIANT = (WHOLE - {"simplified"}) | {"reduction"}
#: Relations that tie a pair as a variant in some senses only, and keep it apart.
SPLIT = frozenset({"specialized-semantic"})
#: Directed relations whose `b` is the form written for `a`'s character: a reduced form that may
#: write more than one.
REDUCED_FORM = frozenset({"simplified", "shinjitai", "regional", "shuowen"})
#: cjkvi tag prefixes of the Japanese 異体字 tables.
JAPANESE_TABLES = ("koseki/", "joyo/", "jinmei1/", "jinmei2/", "hyogai/")
#: Relations that state one character encoded twice, which every standard accepts.
ENCODED_TWICE = frozenset({"z", "compatibility"})
#: The claim of an OpenCC row whose simplified form STCharacters lists among its own traditional forms.
STANDALONE = "STCharacters (also itself)"
#: The role of an edge to a form outside a family that writes it among other characters.
WRITES = "writes"
#: The role of an edge by which a form with no character of its own stands for a family (`_add_stand_ins`).
STANDS_FOR = "stands-for"
#: The role of an edge by which a small seal character (`b`) is a member by the Han character Unicode
#: gives as its modern equivalent (`a`); `scripts/build_character_table.py` adds them.
SEAL = "seal"
#: cjkvi tables whose rows only say two characters are related (関連字, 原規格分離).
RELATED_ONLY = frozenset({"cjkvi/variant", "jisx0212/variant", "jisx0213/variant", "ucs-scs/variant"})

#: Variant sources whose rows carry flattened cross-regional or historical 亦作/或作 cross-references
#: rather than whole-character orthographic identity; kept in the variant graph without joining or
#: blocking pass-2 families.
NON_GROUPING_SOURCES = frozenset({"mcpdict", "chd", "hdic", "classical-dicts"})
#: Relations another source uses for the same character in another shape; they corroborate a
#: reduction between two JIS X 0208 characters and join nothing themselves.
CORROBORATING = frozenset({"variant", "equivalent", "shinjitai", "z"})
#: The claim of a reduction row that names a 戸籍統一文字 親字・正字 one hop away.
OYAJI = re.compile(r"^(?P<figure>MJ\d+): 法務省戸籍法関連通達・通知, 種別 戸籍統一文字情報 親字・正字, ホップ数 1$")
#: The order edges are applied in: the kinds whose sources define an identity first.
RANK = {"compatibility": 0, "z": 0, "itaiji": 1, "reduction": 2}
#: Kinds whose edge points from a variant to the character it is written for.
DIRECTED = frozenset({"compatibility", "reduction"})


@dataclass(frozen=True)
class Edge:
    """One statement a family rests on. `role` is `merge` for the edge that joins, `corroborates`
    for the second source a reduction between two JIS X 0208 characters needs."""

    a: str
    b: str
    relation: str
    source: str
    detail: str
    role: str = "merge"


@dataclass
class Family:
    head: str
    members: set[str]
    edges: list[Edge] = field(default_factory=list)
    curated: bool = False
    #: The members `graphemes.yaml` states.
    stated: frozenset[str] = frozenset()
    #: The head a joined standard form leaves the family, one of the two it had; None before any joined.
    kept_head: str | None = None
    #: The characters of other families that also write this one, each with the edges that say so
    #: (role `writes`): 后 writes 後 as well as 后, and 闲 writes 閑 and 閒. A form with no character
    #: of its own stands for each family it is a variant of (role `stands-for`): 𠮮 for 后 and 𠯑.
    writers: dict[str, list[Edge]] = field(default_factory=dict)


class Headwords:
    """The headwords of the 說文解字 and the 廣韻 with their readings (`data/vocab/headword-readings.tsv`)."""

    def __init__(self, rows: Iterable[Mapping[str, str]] = (), spelled: Mapping[str, str] | None = None) -> None:
        # A 反切 is spelled with a character or with another form of it (康禮 and 康礼): `spelled` folds them.
        folded = str.maketrans(dict(spelled or {}))
        self._entries: dict[str, dict[str, set[str]]] = {}
        self._own: dict[str, dict[str, set[str]]] = {}
        self._read: dict[str, dict[str, set[str]]] = {}
        #: The 親字 of each 說文解字 entry, and the entries each 重文 is of.
        self._heads: dict[str, set[str]] = {}
        self._forms: dict[str, set[str]] = {}
        for row in rows:
            name, char = row["dictionary"], row["char"]
            reading = row["reading"].translate(folded) if name == SHUOWEN else row["reading"]
            self._entries.setdefault(name, {}).setdefault(char, set()).add(row["entry"])
            if name == SHUOWEN:
                if row["role"] == "head":
                    self._heads.setdefault(row["entry"], set()).add(char)
                else:
                    self._forms.setdefault(char, set()).add(row["entry"])
            if reading:
                self._read.setdefault(name, {}).setdefault(char, set()).add(reading)
                if row["role"] == "head":
                    self._own.setdefault(name, {}).setdefault(char, set()).add(reading)

    @staticmethod
    def _all(found: Mapping[str, set[str]], chars: Iterable[str]) -> set[str]:
        return set().union(*(found.get(char, set()) for char in chars))

    def one_entry(self, chars: Iterable[str], others: Iterable[str]) -> bool:
        """Whether the 說文解字 gives one of `others` in one entry with one of `chars`, as its 重文."""
        entries = self._entries.get(SHUOWEN, {})
        return bool(self._all(entries, chars) & self._all(entries, others))

    def writes(self, char: str) -> str:
        """The 親字 the 說文解字 gives `char` as a 重文 of and the 廣韻 reads alike; empty for none."""
        own = self._own.get(GUANGYUN, {})
        return "".join(sorted(head for entry in self._forms.get(char, ()) for head in self._heads.get(entry, ())
                              if own.get(char, set()) & own.get(head, set())))

    def compared(self, chars: Iterable[str], others: Iterable[str]) -> dict[str, bool]:
        """The dictionaries that read both, each with whether it gives them a reading in common."""
        found = {}
        for name in (SHUOWEN, GUANGYUN):
            one, other = (self._all(self._read.get(name, {}), side) for side in (chars, others))
            if one and other:
                found[name] = bool(one & other)
        return found

    def two(self, a: str, b: str) -> bool:
        """Whether both dictionaries read both characters, neither gives them a reading in common, and the 說文解字
        does not give one under the other."""
        shared = self.compared({a}, {b})
        return len(shared) == 2 and not any(shared.values()) and not self.one_entry({a}, {b})

    def two_groups(self, chars: Iterable[str], others: Iterable[str]) -> bool:
        """Whether two groups, or a character of each, are two (`two`)."""
        chars, others = list(chars), list(others)
        shared = self.compared(chars, others)
        return (len(shared) == 2 and not any(shared.values()) and not self.one_entry(chars, others)
                or any(self.two(a, b) for a in chars for b in others))

    def entries_apart(self, chars: Iterable[str], others: Iterable[str]) -> bool:
        """Whether the 說文解字 heads an entry with a character of each, and another entry with one of the other. A form it
        gives under an entry heads none."""
        one, other = ({entry for entry, heads in self._heads.items() if not heads.isdisjoint(side)} for side in (set(chars), set(others)))
        return bool(one - other) and bool(other - one)

    def parted(self, form: str, full: Iterable[str], members: Iterable[str]) -> list[str]:
        """The dictionaries that read a headword and its full forms apart (rule 4 of the third pass). The full forms'
        own readings count, or, where a dictionary reads none of them, those of the rest of their family."""
        found = []
        for name in (SHUOWEN, GUANGYUN):
            own, readings = self._own.get(name, {}).get(form, set()), self._read.get(name, {})
            theirs = self._all(readings, full) or self._all(readings, members)
            if own and theirs and not own & theirs:
                found.append(name)
        return found


@dataclass(frozen=True)
class StandardForm:
    """One character of the 通用规范汉字表 with what the table prints beside it: its full forms (繁体字), whether
    it stands for itself among them (～), and the 异体字."""

    char: str
    position: int
    full: frozenset[str] = frozenset()
    itself: bool = False
    others: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Ruling:
    """Whether a standard form and a full form are `one` character, by whom and when."""

    one: bool
    by: str
    date: str


def rulings(rows: Iterable[Mapping[str, str]]) -> dict[tuple[str, str], Ruling]:
    """The rulings of `data/vocab/grapheme-rulings.tsv`, by form and full form."""
    found: dict[tuple[str, str], Ruling] = {}
    for row in rows:
        pair = row["form"], row["full"]
        if row["ruling"] not in ("one", "two") or not row["by"] or not row["date"] or pair in found:
            raise ValueError(f"a ruling is `one` or `two`, once a pair, with who and when: {row}")
        found[pair] = Ruling(row["ruling"] == "one", row["by"], row["date"])
    return found


@dataclass
class Decision:
    """What the third pass found of one standard form: its full forms of other families, the edges that state them and, where it
    stays apart, why."""

    form: str
    full: frozenset[str]
    edges: list[Edge]
    reasons: list[str] = field(default_factory=list)
    #: The characters ruled two with the form: it joins no family one of them is in.
    barred: frozenset[str] = frozenset()


def standard_forms(rows: Iterable[Mapping[str, str]], listed: Mapping[str, int]) -> dict[str, StandardForm]:
    """The 通用规范汉字表 by character, from its table of forms (`data/vocab/tongyong-guifan-forms.tsv`) and its
    characters with their numbers."""
    full: dict[str, set[str]] = {}
    others: dict[str, set[str]] = {}
    for row in rows:
        full.setdefault(row["char"], set()).add(row["full"])
        others.setdefault(row["char"], set()).add(row["variant"])
    return {char: StandardForm(char, position, frozenset(full.get(char, set()) - {char}), char in full.get(char, set()),
                               frozenset(others.get(char, set()) - full.get(char, set()) - {char}))
            for char, position in listed.items()}


def _canonical(char: str) -> str:
    return unicodedata.normalize("NFC", char)


def _oyaji_claims(row: Mapping[str, str], default_figure: Mapping[str, str]) -> list[str]:
    """The claims of a reduction row that name the 親字・正字 of the code point's own figure."""
    return [claim for claim in row["detail"].split(" | ")
            if (match := OYAJI.match(claim)) and default_figure.get(match["figure"]) == row["a"]]


def _loose_shinjitai(relation: str, source: str) -> bool:
    """Whether a 新字体 row stands under a source that groups nothing. `han-variants` does not say which of a pair's
    sources gave which relation, so most rows under `chd` repeat the register map (誥→詰, 逑→述) they would second."""
    return relation == "shinjitai" and source in NON_GROUPING_SOURCES


#: The claim of a row whose source relates the two characters without the graph knowing how.
KIND_NOT_STATED = "kind not stated"


def _corroborating(row: Mapping[str, str]) -> Mapping[str, str] | None:
    """The row with its independent claims only, or `None` when it has none."""
    if row["relation"] not in CORROBORATING or row["source"] == "mj-shrink-map" or _loose_shinjitai(row["relation"], row["source"]):
        return None
    if KIND_NOT_STATED in row["detail"].split(" | "):
        return None
    if row["source"] != "cjkvi-variants":
        return row
    claims = [claim for claim in row["detail"].split(" | ") if "koseki/" not in claim]
    return {**row, "detail": " | ".join(claims)} if claims else None


def candidate_edges(
    variants: Iterable[Mapping[str, str]],
    equivalents: Iterable[Mapping[str, str]],
    ideographs: set[str],
    default_figure: Mapping[str, str],
    jis0208: set[str],
    standard: Mapping[str, StandardForm] | None = None,
) -> tuple[list[Edge], dict[frozenset[str], list[Edge]], dict[str, set[str]]]:
    """The shape edges in the order they are applied, the corroboration of each JIS X 0208 pair,
    and every character's blocking partners."""
    variants = list(variants)
    standalone = {row["b"] for row in variants if row["relation"] == "simplified" and row["source"] == "opencc"
                  and STANDALONE in row["detail"].split(" | ")}
    standard_full = {frozenset((full, char)) for char, table in (standard or {}).items() for full in table.full}
    blocked: dict[str, set[str]] = {}
    corroboration: dict[frozenset[str], list[Edge]] = {}
    targets: dict[str, dict[str, list[str]]] = {}
    edges: list[Edge] = []
    for row in variants:
        a, b, relation = row["a"], row["b"], row["relation"]
        if a == b:
            continue
        if relation in BLOCKING and _canonical(a) != _canonical(b):
            if relation != "simplified" or (
                row["source"] == "unihan"
                or a in standalone
                or b in standalone
                or frozenset((a, b)) in standard_full
            ):
                blocked.setdefault(a, set()).add(b)
                blocked.setdefault(b, set()).add(a)
        if a not in ideographs or b not in ideographs:
            continue
        if (independent := _corroborating(row)) is not None:
            corroboration.setdefault(frozenset((a, b)), []).append(
                Edge(a, b, relation, row["source"], independent["detail"], "corroborates"))
        if ((relation == "compatibility" and row["source"] == "unicode-ucd")
                or (relation == "z" and row["source"] in ("unihan", "cjkvi-variants"))):
            edges.append(Edge(a, b, relation, row["source"], row["detail"]))
        elif relation == "reduction" and row["source"] == "mj-shrink-map":
            claims = _oyaji_claims(row, default_figure)
            if claims:
                # A repeated a→b row adds its claims rather than replacing them, so no statement
                # a figure makes about its 親字 is lost to a later row's copy of another.
                targets.setdefault(a, {}).setdefault(b, []).extend(claims)
    for a, found in targets.items():
        if len(found) != 1:
            continue  # a figure registered under two 正字 is a variant of neither
        ((b, claims),) = found.items()
        edges.append(Edge(a, b, "reduction", "mj-shrink-map", " | ".join(dict.fromkeys(claims))))
    for row in equivalents:
        if row["kind"] == "itaiji" and row["a"] in ideographs and row["b"] in ideographs:
            edges.append(Edge(row["a"], row["b"], "itaiji", "mj-kanji", "X0213 包摂"))
    edges.sort(key=lambda edge: (RANK[edge.relation], ord(edge.a), ord(edge.b), edge.source))
    for found in corroboration.values():
        found.sort(key=lambda edge: (edge.source, edge.relation, edge.a, edge.b, edge.detail))
    return edges, corroboration, blocked


def families(
    variants: Iterable[Mapping[str, str]],
    equivalents: Iterable[Mapping[str, str]],
    ideographs: set[str],
    default_figure: Mapping[str, str],
    jis0208: set[str],
    curated: Mapping[str, list[str]] | None = None,
    refused: list[tuple[str, Edge]] | None = None,
    gb2312: set[str] | None = None,
    cns1: set[str] | None = None,
    familiarity: Mapping[str, int] | None = None,
    readings: set[str] | None = None,
    standard: Mapping[str, StandardForm] | None = None,
    headwords: Headwords | None = None,
    decisions: list[Decision] | None = None,
    rulings: Mapping[tuple[str, str], Ruling] | None = None,
    apart: Iterable[tuple[str, str]] = (),
) -> list[Family]:
    """Every family of more than one character or with a writer, curated ones included, in head code
    point order.

    `curated` maps a head character to the members `graphemes.yaml` states for it, head first. A
    curated family keeps its head and may take in further members by a shape edge; two curated
    families are never joined. `refused`, when given, collects the merges a rule turned down — as
    (reason, edge) pairs in edge order — for the build's summary. `gb2312` and `cns1` are the GB 2312
    and CNS 11643 plane 1 repertoires (rule 6 of the 異寫字 pass), `familiarity` ranks the characters
    a reader knows, lowest first, for the head. `readings` holds the ideographs that are characters of
    their own, with a reading or a definition; any other one a family takes in no shape stands for
    the families it is a variant of (`_add_stand_ins`). Without it, none does. `standard` is the
    通用规范汉字表 and `headwords` the two dictionaries of the third pass, whose findings `decisions`,
    when given, collects; without `standard` the pass does not run. `rulings` settles pairs of that pass by hand.
    `apart` lists the pairs that no pass puts in one family (`data/vocab/register-disputed.tsv`).
    """
    variants = [*variants, *({"a": a, "b": b, "relation": "register", "source": "register-disputed", "detail": ""} for a, b in apart)]
    edges, corroboration, blocked = candidate_edges(
        variants, equivalents, ideographs, default_figure, jis0208, standard)
    reduced = {edge.a for edge in edges if edge.relation == "reduction"}
    seiji = {edge.b for edge in edges if edge.relation == "reduction"} - reduced
    group: dict[str, Family] = {}
    for head, members in (curated or {}).items():
        family = Family(head, set(members), curated=True, stated=frozenset(members))
        for member in members:
            group[member] = family

    def of(char: str) -> Family:
        return group.get(char) or Family(char, {char})

    def refuse(reason: str, edge: Edge) -> None:
        if refused is not None and (reason, edge) not in refused:
            refused.append((reason, edge))

    for edge in edges:
        left, right = of(edge.a), of(edge.b)
        if left is right:
            left.edges.append(edge)
            continue
        if left.curated and right.curated:
            refuse("two curated families", edge)
            continue
        small, large = sorted((left, right), key=lambda family: len(family.members))
        if any(blocked.get(char, set()) & large.members for char in small.members):
            refuse("a pair the relations keep apart", edge)
            continue
        seconds: list[Edge] = []
        if edge.relation == "reduction":
            ends = [{_canonical(char) for char in family.members & seiji} for family in (left, right)]
            if ends[0] and ends[1] and ends[0] != ends[1]:
                refuse("a 正字 of a family each", edge)
                continue
            pairs = [frozenset((x, y)) for x in sorted(left.members & jis0208)
                     for y in sorted(right.members & jis0208)]
            if any(pair not in corroboration for pair in pairs):
                refuse("no second source for a JIS X 0208 pair", edge)
                continue
            seconds = [second for pair in pairs for second in corroboration[pair]]
        keep, gone = (left, right) if left.curated or (not right.curated and left is large) else (right, left)
        keep.members |= gone.members
        keep.edges += gone.edges + [edge] + seconds
        for char in keep.members:
            group[char] = keep
    headwords = headwords or Headwords()
    settled: set[tuple[str, str]] = set()
    reduced_forms, unlike, standalone, stated = _join_yixiezi(
        variants, ideographs, {"jis": jis0208, "gb": gb2312 or set(), "cns": cns1 or set()}, group, refuse, headwords,
        rulings or {}, settled)
    if standard is not None:
        found = _join_standard_forms(variants, ideographs, group, refuse, standard, headwords, standalone, familiarity or {}, rulings or {}, settled)
        if decisions is not None:
            decisions.extend(found)
    if idle := sorted(set(rulings or {}) - settled):
        raise ValueError("rulings on pairs no rule decides: " + ", ".join(f"{a}{b}" for a, b in idle))
    _add_writers(reduced_forms, unlike, standalone, group)
    if readings is not None:
        _add_stand_ins(stated, unlike, readings, group)
    found = {id(family): family for family in group.values() if len(family.members) > 1 or family.writers}
    for family in found.values():
        if not family.curated:
            family.head = _head(family, familiarity or {})
    return sorted(found.values(), key=lambda family: ord(family.head))


def _related_only(row: Mapping[str, str]) -> bool:
    """Whether every counting claim of a cjkvi-variants row comes from a 関連字 or 原規格分離 table."""
    if row["source"] != "cjkvi-variants":
        return False
    claims = [claim for claim in row["detail"].split(" | ") if refs._counts(row["relation"], claim)]
    return bool(claims) and all(claim.split()[1:2] and claim.split()[1] in RELATED_ONLY for claim in claims)


def _whole(row: Mapping[str, str], standalone: set[str]) -> bool:
    """Whether a row states one character written whole for the other (rules 2 and 4)."""
    if row["source"] in NON_GROUPING_SOURCES:
        return False
    if row["relation"] not in WHOLE or (row["relation"] == "simplified" and row["b"] in standalone):
        return False
    claims = [claim for claim in row["detail"].split(" | ") if refs._counts(row["relation"], claim)]
    if row["source"] == "cjkvi-variants":
        claims = [claim for claim in claims if claim.split()[1:2] and claim.split()[1] not in RELATED_ONLY]
    return bool(claims)


def _weak_edge(edge: Edge) -> bool:
    """Whether an edge carries only weak dictionary cross-reference evidence (hydzd/… or RELATED_ONLY)."""
    if edge.source in NON_GROUPING_SOURCES:
        return True
    if edge.source != "cjkvi-variants":
        return False
    claims = [claim for claim in edge.detail.split(" | ") if refs._counts(edge.relation, claim)]
    return bool(claims) and all(
        claim.split()[1:2] and (claim.split()[1].startswith("hydzd/") or claim.split()[1] in RELATED_ONLY)
        for claim in claims
    )


def _stated_by(standard: str, edge: Edge) -> bool:
    """Whether a standard's own tradition states a pair one character (rule 6)."""
    if edge.relation in ENCODED_TWICE:
        return True
    if standard != "jis":
        return False
    return (edge.relation == "shinjitai" and not _loose_shinjitai(edge.relation, edge.source)) or (edge.source == "cjkvi-variants" and any(
        claim.split()[1].startswith(JAPANESE_TABLES) for claim in edge.detail.split(" | ") if len(claim.split()) > 1))


def _join_yixiezi(
    variants: list[Mapping[str, str]], ideographs: set[str], standards: Mapping[str, set[str]],
    group: dict[str, Family], refuse, headwords: Headwords, rulings: Mapping[tuple[str, str], Ruling], settled: set[tuple[str, str]],
) -> tuple[dict[str, list[Edge]], dict[str, set[str]], set[str], dict[str, list[Edge]]]:
    """The 異寫字 pass (see the module docstring): join each group tied to one family only. Answers with what the
    recording of writers reads: each reduced form's statements, the look-alikes, the forms that also write
    themselves, and each character's statements of the whole of another."""

    def ruled_one(edges: list[Edge]) -> bool:
        pairs = {pair for edge in edges for pair in ((edge.a, edge.b), (edge.b, edge.a)) if pair in rulings and rulings[pair].one}
        settled.update(pairs)
        return bool(pairs)

    standalone = {row["b"] for row in variants if row["relation"] == "simplified" and row["source"] == "opencc"
                  and STANDALONE in row["detail"].split(" | ")}
    units: dict[str, Family] = {}

    def unit(char: str) -> Family:
        if char not in group:
            group[char] = Family(char, {char})
        return group[char]

    ties: dict[int, set[int]] = {}
    related_ties: dict[int, set[int]] = {}
    whole: dict[frozenset[int], list[Edge]] = {}
    # Each reduced form's statements of the characters it is written for, a merger's too (后 for 後).
    reduced: dict[str, list[Edge]] = {}
    apart: set[frozenset[int]] = set()
    merged: set[frozenset[int]] = set()
    different: dict[str, set[str]] = {}
    unlike: dict[str, set[str]] = {}
    # Each character's statements of the whole of another (`_whole`), for the forms that stand for one.
    stated: dict[str, list[Edge]] = {}
    for row in variants:
        a, b, relation = row["a"], row["b"], row["relation"]
        if a not in ideographs or b not in ideographs or _canonical(a) == _canonical(b):
            continue
        left, right = unit(a), unit(b)
        # Before the skip below: a reduction inside one family still counts toward what its form writes.
        if relation in REDUCED_FORM and _whole(row, set()):
            reduced.setdefault(b, []).append(Edge(a, b, relation, row["source"], row["detail"], WRITES))
        if left is right:
            continue
        units[id(left)], units[id(right)] = left, right
        pair = frozenset((id(left), id(right)))
        if relation in SPLIT or relation in DIFFERENT:
            apart.add(pair)
            different.setdefault(a, set()).add(b)
            different.setdefault(b, set()).add(a)
        if relation in UNLIKE:
            unlike.setdefault(a, set()).add(b)
            unlike.setdefault(b, set()).add(a)
        if relation == "simplified" and b in standalone:
            merged.add(pair)
        if row["source"] in NON_GROUPING_SOURCES or relation not in refs.WRITTEN_FOR or not any(
                refs._counts(relation, claim) for claim in row["detail"].split(" | ")):
            continue
        if _related_only(row):
            related_ties.setdefault(id(left), set()).add(id(right))
            related_ties.setdefault(id(right), set()).add(id(left))
            continue
        if not (relation == "simplified" and b in standalone):
            ties.setdefault(id(left), set()).add(id(right))
        ties.setdefault(id(right), set()).add(id(left))
        if _whole(row, standalone):
            whole.setdefault(pair, []).append(Edge(a, b, relation, row["source"], row["detail"]))
            for char in (a, b):
                stated.setdefault(char, []).append(Edge(a, b, relation, row["source"], row["detail"], STANDS_FOR))
    joins = []
    for key in sorted(ties, key=lambda key: ord(min(units[key].members, key=ord))):
        if len(ties[key]) != 1:
            continue
        (other,) = ties[key]
        pair = frozenset((key, other))
        if pair not in whole:
            continue
        edges = sorted(whole[pair], key=lambda edge: (ord(edge.a), ord(edge.b), edge.source, edge.relation))
        if related_ties.get(key, set()) - {other} and len({edge.source for edge in edges}) < 2:
            continue
        full = all(edge.relation in REDUCED_FORM and edge.a in units[key].members for edge in edges)
        if pair in apart:
            refuse("a variant in some senses only, or a different character", edges[0])
        elif pair in merged:
            refuse("a simplified form that also writes itself", edges[0])
        elif full and (ties[other] != {key} or (related_ties.get(other, set()) - {key} and len({edge.source for edge in edges}) < 2)):
            refuse("the full form of a reduced form that writes another character too", edges[0])
        elif any(units[key].members & standard and units[other].members & standard
                 and not any(_stated_by(name, edge) for edge in edges) for name, standard in standards.items()):
            refuse("two characters of one standard its tradition does not join", edges[0])
        elif units[key].curated and units[other].curated:
            refuse("two curated families", edges[0])
        else:
            joins.append((frozenset(units[key].members), frozenset(units[other].members), edges))
    for leaf, target, edges in joins:
        gone, keep = group[min(leaf, key=ord)], group[min(target, key=ord)]
        if gone is keep:
            continue  # two groups tied to each other only, joined from the other side already
        barred = {
            (a, b) for (a, b), ruling in rulings.items()
            if not ruling.one and (
                (a in gone.members and b in keep.members) or (b in gone.members and a in keep.members)
            )
        }
        if barred:
            settled.update(barred)
            refuse("ruled two characters", edges[0])
            continue
        if any(different.get(char, set()) & keep.members for char in gone.members):
            refuse("a pair the relations keep apart, through the family", edges[0])
            continue
        if gone.curated and keep.curated:
            refuse("two curated families, through the family", edges[0])
            continue
        # Every pair the join makes, of what either has taken in so far too: 忦 and 𢗊 are each a variant of 恝.
        if headwords.two_groups(gone.members, keep.members) and not ruled_one(edges):
            refuse("two headwords of both dictionaries with no reading in common", edges[0])
            continue
        if (all(_weak_edge(edge) for edge in edges)
                and any(headwords.entries_apart((edge.a,), (edge.b,)) and not headwords.one_entry((edge.a,), (edge.b,))
                        for edge in edges)
                and not ruled_one(edges)):
            refuse("two Shuowen headwords on weak variant evidence alone", edges[0])
            continue
        if (all(_weak_edge(edge) for edge in edges)
                and any(headwords.compared((edge.a,), (edge.b,)).get(GUANGYUN) is False
                        and not headwords.one_entry((edge.a,), (edge.b,))
                        for edge in edges)
                and not ruled_one(edges)):
            refuse("two Guangyun headwords with no reading in common on weak variant evidence alone", edges[0])
            continue
        # The pairs this join makes; its edges speak only for the leaf and its target as they were.
        if any(not (x in leaf and y in target)
               for standard in standards.values()
               for x in gone.members & standard for y in keep.members & standard):
            refuse("two characters of one standard, through the family", edges[0])
            continue
        if gone.curated:
            gone, keep = keep, gone
        keep.members |= gone.members
        keep.edges += gone.edges + edges
        for char in keep.members:
            group[char] = keep
    return reduced, unlike, standalone, stated


#: cjkvi tags by which its database calls a pair one character, whatever its non-cognate list says: a 異体字 table,
#: a simplification, or separated at the source (原規格分離).
SAME_TAGS = ("hydzd/", "twedu/", "koseki/", "joyo/", "jinmei1/", "jinmei2/", "hyogai/", "dypytz/", "ucs-scs/",
             "cjkvi/duplicate", "cjkvi/simplified", "cjkvi/traditional", "cjkvi/variant")


def _is_different(chars: Iterable[str], others: Iterable[str], rows: Iterable[Mapping[str, str]], headwords: Headwords) -> str | None:
    """Why the rows between two characters make them different ones, or None (rule 5 of the third pass). `chars` and
    `others` are the characters of their families: the 說文解字 may head its entry with another form (𣿴 of 蕩)."""
    rows = list(rows)
    tags = [claim.split()[1] for row in rows if row["source"] == "cjkvi-variants" and row["relation"] not in DIFFERENT
            for claim in row["detail"].split(" | ") if len(claim.split()) > 1]
    contradicted = any(tag.startswith(SAME_TAGS) for tag in tags) and (
        "joyo/variant" in tags or not headwords.entries_apart(chars, others))
    said = {row["relation"] for row in rows if not (contradicted and row["source"] == "cjkvi-variants")}
    if said & {"borrowed", "substitute"}:
        return "a loan or a substitute"
    if "register" in said:
        return "kept apart by the tables of the family register"
    return "a non-cognate homograph" if "non-cognate" in said else None


def _join_standard_forms(
    variants: list[Mapping[str, str]], ideographs: set[str], group: dict[str, Family], refuse,
    standard: Mapping[str, StandardForm], headwords: Headwords, standalone: set[str], familiarity: Mapping[str, int],
    rulings: Mapping[tuple[str, str], Ruling], settled: set[tuple[str, str]],
) -> list[Decision]:
    """The third pass (see the module docstring): join each form a national standard prescribes for one character."""
    between: dict[frozenset[str], list[Mapping[str, str]]] = {}
    #: The full forms the sources reduce to each form: by Unihan, by OpenCC's STCharacters, as a 新字体, and the
    #: 旧字体 the 常用漢字表 prints beside it.
    unihan: dict[str, set[str]] = {}
    opencc: dict[str, set[str]] = {}
    shinjitai: dict[str, set[str]] = {}
    joyo: dict[str, set[str]] = {}
    for row in variants:
        a, b, relation, source = row["a"], row["b"], row["relation"], row["source"]
        if a not in ideographs or b not in ideographs or _canonical(a) == _canonical(b):
            continue
        between.setdefault(frozenset((a, b)), []).append(row)
        claims = row["detail"].split(" | ")
        if relation == "simplified" and source == "unihan":
            unihan.setdefault(b, set()).add(a)
        elif relation == "simplified" and source == "opencc" and any(claim.startswith("STCharacters") for claim in claims):
            opencc.setdefault(b, set()).add(a)
        elif relation == "shinjitai" and source != "opencc" and not _loose_shinjitai(relation, source):
            shinjitai.setdefault(b, set()).add(a)
        for claim in claims:
            if claim.split()[1:2] == ["joyo/variant"]:
                new, _, old = claim.split()[0].partition("→")
                joyo.setdefault(new, set()).add(old)

    #: What this pass has joined: no later move parts it.
    accepted: list[frozenset[str]] = []
    #: What parted with a form ruled one with a full form, to go with it there whole.
    carried: dict[tuple[str, frozenset[str]], set[str]] = {}

    def unit(char: str) -> Family:
        return group.setdefault(char, Family(char, {char}))

    def one_character(a: str, b: str) -> bool:
        """Whether two full forms are one character: two sources call them variants, a dictionary reads both alike or the
        說文解字 gives one under the other, and no source calls them different (rule 2)."""
        rows, shared = between.get(frozenset((a, b)), ()), headwords.compared({a}, {b})
        return (len({row["source"] for row in rows if _states_variant(row)}) > 1
                and (any(shared.values()) or headwords.one_entry({a}, {b}))
                and _is_different(unit(a).members, unit(b).members, rows, headwords) is None)

    def related(a: str, b: str) -> bool:
        rows = between.get(frozenset((a, b)), ())
        return (not headwords.two(a, b) and any(map(_states_variant, rows))
                and _is_different(unit(a).members, unit(b).members, rows, headwords) is None)

    def join_full(a: str, b: str) -> None:
        one, other = unit(a), unit(b)
        ruling = rulings.get((a, b)) or rulings.get((b, a))
        settled.update(pair for pair in ((a, b), (b, a)) if pair in rulings)
        if one is other or not (ruling.one if ruling else one_character(a, b)) or one.curated and other.curated:
            return
        # Each its own entry of the 常用漢字表: two characters, whatever one form is written for both (個 and 箇).
        if not ruling and all(any(familiarity.get(char) == JOYO_RANK for char in side.members) for side in (one, other)):
            return
        if any(_kept_apart(x, y, one.members, other.members, between, headwords) for x in one.members for y in other.members if {x, y} != {a, b}):
            return
        keep, gone = (other, one) if other.curated else (one, other)
        keep.members |= gone.members
        keep.edges += gone.edges + [Edge(row["a"], row["b"], row["relation"], row["source"], row["detail"])
                                    for row in between.get(frozenset((a, b)), ()) if row["relation"] in VARIANT]
        for char in keep.members:
            group[char] = keep
        accepted.append(frozenset({a, b}))

    def against(form: str, full: set[str], further: set[str], table: StandardForm | None, own: set[str]) -> list[str]:
        """What keeps a form apart from its full forms; `own` is what goes with the form."""
        found: list[str] = []
        # The families of the full forms as they would stand without what goes with the form.
        family = unit(form)
        ties = _ties(family, family.members - own)
        families = {frozenset(_reached(char, ties)) if unit(char) is family else id(unit(char)) for char in full}
        if table is not None and table.full and table.itself:
            found.append("the table gives it for itself too")
        if form in standalone and table is not None:
            found.append("OpenCC gives it for itself too")
        if len(families) > 1:
            found.append("several characters: " + "".join(sorted(full)))
        # A character ruled another is no further one of it.
        outside = sorted(char for char in further - full - {form} if char in ideographs and unit(char) is not unit(form)
                         and not ((form, char) in rulings and not rulings[form, char].one)
                         and id(unit(char)) not in families
                         and (table is not None and char in table.others or not any(related(char, one) for one in full)))
        if outside:
            found.append("a further character: " + "".join(outside))
        listed = sorted(char for char in full if char in standard and table is not None)
        if listed:
            found.append("the table lists the full form too: " + "".join(listed))
        members = set().union(*(unit(char).members for char in full)) - own - {form}
        if table is not None and not headwords.one_entry({form}, members):
            found += [f"a headword of the {name} with another reading" for name in headwords.parted(form, full, members)]
            if other := headwords.writes(form):
                found.append(f"a 重文 of another character: {other}")
        for char in sorted(full):
            if why := _is_different(own, unit(char).members - own | {char}, between.get(frozenset((form, char)), ()), headwords):
                found.append(why)
        if len(families) == 1 and table is not None:
            target = unit(min(full))
            # Out of a family both are in, the rest has a head of its own.
            rest = Family(target.head, target.members - own, [edge for edge in target.edges if not {edge.a, edge.b} & own])
            head = _head(target, familiarity) if target.curated or not target.members & own else head_of(rest, familiarity)
            if head in standard and head != form and head not in full and not any(char in target.stated for char in full):
                found.append(f"its full form is of the grapheme of {head}, another character of the table")
        return found

    def part_with(form: str, full: set[str]) -> set[str]:
        """What goes with a form out of the family it shares with `full`: what is tied to one of those without it stays."""
        family = unit(form)
        ties = _ties(family, family.members - {form})
        return family.members.difference(*(_reached(char, ties) for char in full))

    def separate(form: str, full: set[str], further: set[str], table: StandardForm | None) -> bool:
        """Part a form from its full forms, or from the one it was joined to, where an earlier pass joined them and the
        table would not (rules 1 to 6), and from a character ruled another, with what hangs on the form alone. Whether it
        parted anything."""
        family = unit(form)
        ruled = {char: rulings[form, char] for char in full | further if (form, char) in rulings}
        one = {char for char, ruling in ruled.items() if ruling.one}
        two = {char for char in ruled if char not in one and char in family.members}
        # A form ruled one character with a full form goes there with what hangs on it (`decide`), and leaves its
        # other full forms; the rules weigh the full forms of a form with no such ruling. Each is parted on its own.
        other = (full - one) & family.members - two if one else set()
        here = set() if one else full & family.members
        # A character tied without the form to what must stay (the curated family the form is in, and for its other
        # full forms the one it is ruled with) stays with that.
        ties = _ties(family, family.members - {form})
        stated = family.stated if form in family.stated else frozenset()
        for targets, keep, weighed in ((two, stated, False), (other, stated | one, False), (here, stated, True)):
            targets = {char for char in targets if not _reached(char, ties) & keep}
            if not targets or {form, *targets} <= family.stated:
                continue
            own = part_with(form, targets)
            if own & family.stated and family.stated - own:
                continue
            # No parting undoes a join made before it.
            pieces = [part for side in (own, family.members - own) for part in _parts(side, _ties(family, side))]
            if any(pair <= family.members and not any(pair <= piece for piece in pieces) for pair in accepted):
                continue
            if not weighed or against(form, full, further, table, own):
                _leave(family, own, group)
                if one and targets & (full - one) and not one <= own:
                    carried[form, frozenset(one)] = own
                return True
        return False

    def decide(form: str, full: set[str], further: set[str], edges: list[Edge], table: StandardForm | None) -> Decision | None:
        ruled = {char: rulings[form, char] for char in full | further if (form, char) in rulings}
        full = {char for char, ruling in ruled.items() if ruling.one} or full
        families = {id(unit(char)) for char in full}
        # A ruling it keeps is settled; one held in its family is not.
        settled.update((form, char) for char, ruling in ruled.items() if ruling.one or unit(char) is not unit(form))
        if families == {id(unit(form))}:
            # Joined as it is: no later move parts it.
            accepted.append(frozenset({form, *full}))
            return None
        edges += [Edge(row["a"], row["b"], row["relation"], row["source"], row["detail"])
                  for char in sorted(full) for row in between.get(frozenset((form, char)), ())
                  if row["b"] == form and row["relation"] in REDUCED_FORM or "joyo/variant" in row["detail"]]
        found = Decision(form, frozenset(full), edges)
        if not (any(ruling.one for ruling in ruled.values()) and len(families) == 1):
            found.reasons += against(form, full, further, table, _part_of(form, unit(form), familiarity))
        # A ruling keeps the form from every family the ruled character is in.
        found.reasons += [f"ruled two characters: {char}, {ruling.by} {ruling.date}" for char, ruling in sorted(ruled.items())
                          if not ruling.one and (char in full or any(unit(char) is unit(one) for one in full))]
        found.full = frozenset(full - unit(form).members)
        found.barred = frozenset(char for char, ruling in ruled.items() if not ruling.one)
        return found

    # What each form is given for: its full forms, those the sources add, and the edges that state them.
    given: list[tuple[str, set[str], set[str], list[Edge], StandardForm | None]] = []
    for char, table in sorted(standard.items(), key=lambda item: item[1].position):
        full = {one for one in table.full if one in ideographs}
        told = {one for one in unihan.get(char, set()) if one != char}
        others = {one for one in table.others if one in ideographs}
        if not full and not told:
            continue
        # With no 繁体字 printed, the full form is the one Unihan gives; where the table prints one 异体字 and
        # Unihan another character, it is the table's (净［淨］, Unihan 凈).
        target = full or (others if told.isdisjoint(others) and len(others) == 1 else told)
        further = told | opencc.get(char, set()) | shinjitai.get(char, set())
        edges = [Edge(one, char, "simplified", TONGYONG, f"{table.position:04d} {char}（{one}）") for one in sorted(full)]
        edges += [Edge(one, char, "variant", TONGYONG, f"{table.position:04d} {char}［{one}］") for one in sorted(target & others)]
        given.append((char, target, further, edges, table))
    given += [(char, full, shinjitai.get(char, set()), [], None) for char in sorted(joyo, key=ord)
              if (full := {one for one in joyo[char] if one in ideographs and _canonical(one) == one})]
    # The forms each character is given for, the one it is in the Chinese table included: one with several joins none.
    forms: dict[str, set[str]] = {}
    for form, full, further, _, table in given:
        for char in (full | further) if table is not None else ():
            forms.setdefault(char, set()).add(form)
    for form, table in standard.items():
        for char in (form, *table.full):
            forms.setdefault(char, set()).add(form)
    # Until no form is parted any more: a parting can leave another form with part of its full forms.
    while [separate(form, full, further, table) for form, full, further, _, table in given].count(True):
        pass
    for form, full, further, _, table in given:
        for one in sorted(full) if table is not None else ():
            for other in sorted(further - full - {form}):
                printed = one in table.full or {one, other} <= table.others
                tied = any(row["relation"] in VARIANT | SPLIT for rest in full - {one} if unit(rest) is not unit(one)
                           for row in between.get(frozenset((other, rest)), ()))
                if printed and not tied and other in ideographs and forms[other] == {form}:
                    join_full(one, other)
    # A join of full forms can bring back a character a form is ruled apart from.
    while [separate(form, full, further, table) for form, full, further, _, table in given].count(True):
        pass
    # The piece each form ruled one with a full form parted with, as it stands: a form joining it later goes too.
    whole = {key: unit(key[0]) for key, own in carried.items() if unit(key[0]).members <= own}
    decided: list[Decision] = []
    for form, full, further, edges, table in given:
        # A pair of the 常用漢字表 the Chinese table gives too is decided by that one.
        if table is None and any(found.form == form and full <= found.full for found in decided):
            continue
        if (found := decide(form, full, further, edges, table)) is not None:
            decided.append(found)
    for found in decided:
        edge = found.edges[0]
        # The families are those the joins before it have left.
        if not found.reasons and len({id(unit(char)) for char in found.full}) > 1:
            found.reasons.append("several characters: " + "".join(sorted(found.full)))
        if not found.reasons and (barred := sorted(char for char in found.barred if unit(char) is unit(min(found.full)))):
            found.reasons += [f"ruled two characters: {char}, {rulings[found.form, char].by} {rulings[found.form, char].date}" for char in barred]
        if found.reasons:
            refuse("a standard form: " + found.reasons[0].partition(":")[0], edge)
            continue
        source = unit(found.form)
        if why := _take_in(found, group, between, headwords, familiarity, accepted, source is whole.get((found.form, found.full))):
            found.reasons.append(why)
            refuse("a standard form: " + why, edge)
            continue
        # A form leaving a carried piece leaves the rest of it carried.
        for key, piece in whole.items():
            if piece is source and unit(key[0]) is not unit(found.form):
                whole[key] = unit(key[0])
        accepted.append(frozenset({found.form, *found.full}))
    if parted := [pair for pair in accepted if len({id(unit(char)) for char in pair}) > 1]:
        raise ValueError("joined and parted again: " + ", ".join("".join(sorted(pair)) for pair in parted))
    return decided


def _head(family: Family, familiarity: Mapping[str, int]) -> str:
    return family.head if family.curated else family.kept_head or head_of(family, familiarity)


def _part_of(form: str, family: Family, familiarity: Mapping[str, int]) -> set[str]:
    """What moves with `form` out of its family: the whole when it heads it, or else what hangs on it alone."""
    head = _head(family, familiarity)
    if len(family.members) == 1 or head == form:
        return set(family.members)
    return set(family.members) - _reached(head, _ties(family, family.members - {form}))


def _ties(family: Family, among: set[str]) -> list[tuple[str, str]]:
    """The pairs that hold a family together, of the characters `among`: its edges, and the curated family it states,
    which no edge of it need say."""
    stated = sorted(family.stated & among)
    return [(edge.a, edge.b) for edge in family.edges if edge.a in among and edge.b in among] + list(itertools.pairwise(stated))


def _leave(family: Family, gone: set[str], group: dict[str, Family]) -> None:
    """Part `gone` from a family: each side is as many families as its ties hold together, a curated one the family it was."""
    edges, kept_head = family.edges, family.kept_head
    for part in [part for side in (gone, family.members - gone) for part in _parts(side, _ties(family, side))]:
        kept = family if part & family.stated else Family(min(part), part)
        kept.members, kept.edges = part, [edge for edge in edges if edge.a in part and edge.b in part]
        kept.kept_head = kept_head if kept_head in part else None
        for char in part:
            group[char] = kept


def _parts(members: set[str], pairs: Iterable[tuple[str, str]]) -> list[set[str]]:
    """The groups `pairs` hold `members` together in, in the order of their first characters."""
    pairs, parts, rest = list(pairs), [], set(members)
    while rest:
        parts.append(_reached(min(rest), pairs))
        rest -= parts[-1]
    return parts


def _reached(start: str, pairs: Iterable[tuple[str, str]]) -> set[str]:
    """`start` and what `pairs` lead to from it."""
    beside: dict[str, set[str]] = {}
    for a, b in pairs:
        beside.setdefault(a, set()).add(b)
        beside.setdefault(b, set()).add(a)
    found, queue = {start}, [start]
    while queue:
        queue += (more := beside.get(queue.pop(), set()) - found)
        found |= more
    return found


def _states_variant(row: Mapping[str, str]) -> bool:
    """Whether a row calls two characters variants: a reduction shown for want of a glyph (a fallback) does not."""
    return row["relation"] in VARIANT and any(refs._counts(row["relation"], claim) for claim in row["detail"].split(" | "))


def _kept_apart(
    a: str, b: str, chars: Iterable[str], others: Iterable[str],
    between: Mapping[frozenset[str], list[Mapping[str, str]]], headwords: Headwords,
) -> str | None:
    """Why two characters of two families (`chars`, `others`) that a join would bring into one are different ones, or None."""
    return _is_different(chars, others, between.get(frozenset((a, b)), ()), headwords) or (
        "two headwords with no reading in common" if headwords.two(a, b) else None)


def _take_in(
    found: Decision, group: dict[str, Family], between: Mapping[frozenset[str], list[Mapping[str, str]]],
    headwords: Headwords, familiarity: Mapping[str, int], accepted: Iterable[frozenset[str]] = (), whole: bool = False,
) -> str | None:
    """Join one standard form to the family of its full form, or say why what it brings along cannot. `accepted` are the
    joins a move does not part; `whole` moves all of the form's family, which parted with it to go there."""
    form = found.form
    source = group.get(form) or Family(form, {form})
    target = group.get(min(found.full)) or Family(min(found.full), {min(found.full)})
    if source is target:
        return None
    moved = set(source.members) if whole and not source.curated else _part_of(form, source, familiarity)
    # A member the dictionaries hold apart from the family stays behind, with what hangs on it alone.
    left = {char for char in moved - {form} if any(headwords.two(char, member) for member in target.members)}
    if left:
        moved = _reached(form, _ties(source, moved - left))
    for char in sorted(moved):
        for member in sorted(target.members):
            if not (char == form and member in found.full) and (why := _is_different(
                    moved, target.members, between.get(frozenset((char, member)), ()), headwords)):
                return f"{char}, which it brings, and {member}: {why}" if char != form else f"{member}, which its full form brings: {why}"
    # What `graphemes.yaml` states one family goes or stays whole.
    curated = bool(moved & source.stated)
    if curated and (target.curated or not source.stated <= moved):
        return "two curated families" if target.curated else "it would leave part of a curated family behind"
    stays, stated_edges = source.members - moved, source.edges
    parts = _parts(stays, _ties(source, stays))
    for pair in accepted:
        if pair <= source.members and not any(pair <= part for part in (moved, *parts)):
            first = pair & moved or next(part & pair for part in parts if part & pair)
            return f"it would part {''.join(sorted(first))} from {''.join(sorted(pair - first))}, joined before it"
    heads = [_head(source, familiarity) if moved == source.members else form, _head(target, familiarity)]
    taken = [edge for edge in stated_edges if edge.a in moved and edge.b in moved]
    # What stays is as many families as its ties hold together; a curated one is the family it was.
    for part in parts:
        kept = source if part & source.stated else Family(min(part), part)
        kept.members, kept.edges = part, [edge for edge in stated_edges if edge.a in part and edge.b in part]
        kept.kept_head = source.kept_head if source.kept_head in part else None
        for char in part:
            group[char] = kept
    keep = source if curated else target
    keep.members = moved | target.members
    # The sources of a decision may state other full forms of it too, of other families.
    stated = [edge for edge in found.edges if edge.a in keep.members and edge.b in keep.members]
    keep.edges = [*taken, *target.edges, *stated] if curated else [*target.edges, *taken, *stated]
    if not keep.curated:
        # The full form's family keeps its head, unless the form's is one a Japanese reader knows better, or as
        # well and the 新字体 of the pair (遥 for 遙; 憐 stays over 怜).
        known = [familiarity.get(head, 9) if familiarity.get(head) in JAPANESE_RANKS else 9 for head in heads]
        newer = heads[0] == form and any(edge.relation == "shinjitai" or "joyo/variant" in edge.detail for edge in found.edges)
        keep.kept_head = heads[0] if known[0] < known[1] or (known[0] == known[1] < 9 and newer) else heads[1]
    for char in keep.members:
        group[char] = keep
    return None


def _add_writers(
    reduced: dict[str, list[Edge]], unlike: dict[str, set[str]], standalone: set[str],
    group: dict[str, Family],
) -> None:
    """Record each reduced form that writes several characters as a writer of each family it writes.

    A simplified, 新字体, regional or 隸定 form is written for the characters the sources reduce to
    it. When those lie in two families or more, counting its own when it also writes itself
    (`STANDALONE`), it writes each, and each family it lies outside of lists it as a writer: 闲 writes
    閑 and 閒, 弁 writes 辨, 辯 and 瓣, 后 writes 後 as well as 后. A form that writes one family only
    is in it, or is a variant of it that the 異寫字 pass keeps apart for another reason. A loan or a
    substitute still writes the character (后 is also 後's loan); a non-cognate homograph or a
    look-alike (`UNLIKE`) writes nothing.
    """
    for writer, edges in sorted(reduced.items(), key=lambda item: ord(item[0])):
        own = group[writer]
        by_family: dict[int, tuple[Family, list[Edge]]] = {}
        for edge in edges:
            target = group[edge.a]
            if not unlike.get(writer, set()) & target.members:
                by_family.setdefault(id(target), (target, []))[1].append(edge)
        if len(by_family | ({id(own): None} if writer in standalone else {})) < 2:
            continue
        for target, found in by_family.values():
            if target is not own:
                target.writers[writer] = sorted(found, key=lambda edge: (ord(edge.a), edge.source, edge.relation))


def _add_stand_ins(
    stated: dict[str, list[Edge]], unlike: dict[str, set[str]], readings: set[str], group: dict[str, Family],
) -> None:
    """Record each form with no character of its own as standing for the families it is a variant of.

    An ideograph with no reading or definition (not in `readings`) is a way of writing other
    characters. When neither pass has put it in a family, each family the sources state it a whole
    variant of (`_whole`) lists it, by the edges that say so: 𠮮 stands for 后 and for 𠯑, and so has
    no grapheme of its own. It stands only for a family that holds a character of its own, never for
    another such form. A reduced form already writing families keeps that role, and a non-cognate
    homograph or a look-alike (`UNLIKE`) stands for nothing.
    """
    writing = {writer for family in group.values() for writer in family.writers}
    for form, edges in sorted(stated.items(), key=lambda item: ord(item[0])):
        own = group.get(form)
        if form in readings or form in writing or (own is not None and len(own.members) > 1):
            continue
        by_family: dict[int, tuple[Family, list[Edge]]] = {}
        for edge in edges:
            other = edge.b if edge.a == form else edge.a
            target = group.get(other)
            if target is not None and target is not own and target.members & readings \
                    and not unlike.get(form, set()) & target.members:
                by_family.setdefault(id(target), (target, []))[1].append(edge)
        for target, found in by_family.values():
            target.writers[form] = sorted(found, key=lambda edge: (ord(edge.a), ord(edge.b), edge.source, edge.relation))


#: The rank of a 常用漢字 in `familiarity`.
JOYO_RANK = 0
#: The ranks of `familiarity` a Japanese reader knows (常用, 人名用, JIS X 0208 levels 1 and 2), the
#: traditional standard's (CNS 11643 planes 1 and 2) and the simplified standard's (GB 2312).
JAPANESE_RANKS, TRADITIONAL_RANKS, SIMPLIFIED_RANKS = range(4), frozenset({4, 5, 7}), frozenset({6})
#: CNS 11643 plane 1, and plane 2 where GB 2312 holds the character too; plane 2 alone comes after
#: GB 2312, so a live GB form is not headed by an obscure one (吕, not 郘).
TAIWAN_RANKS, TRADITIONAL_ONLY_RANKS = frozenset({4, 5}), frozenset({7})

#: The two standards' common sets, CNS 11643 plane 1 and GB 2312: a 正字 in one of them heads first.
COMMON_CHINESE_RANKS = frozenset({4, 5, 6})


def head_of(family: Family, familiarity: Mapping[str, int]) -> str:
    """The representative of a derived family (see the module docstring)."""
    directed = [edge for edge in family.edges if edge.relation in DIRECTED and edge.role == "merge"]
    sources = {edge.a for edge in directed}
    sinks = {edge.b for edge in directed} - sources
    # A 正字 a reduction names: a compatibility ideograph's decomposition is the same character in
    # another code point, not a form the others are written for.
    seiji = {edge.b for edge in directed if edge.relation == "reduction"} - sources
    # Past the Japanese ranks, a member that is another member's simplified form and no character of
    # the traditional standard never heads; 凳, which cjkvi gives as the simplified 櫈, is CNS 11643's own.
    reduced = [edge for edge in family.edges if edge.relation == "simplified" and edge.a in family.members
               and familiarity.get(edge.b) not in TRADITIONAL_RANKS]
    simplified = {edge.b for edge in reduced}
    candidates = (family.members - simplified) or family.members
    # The forms those simplify, which head before any other member left unranked: 戇 for 戆, not 戅.
    full = {edge.a for edge in reduced} & candidates

    def best(ranks: Iterable[int], among: set[str]) -> set[str]:
        known = {char for char in among if familiarity.get(char) in ranks}
        top = min((familiarity[char] for char in known), default=None)
        return {char for char in known if familiarity[char] == top}

    japanese = best(JAPANESE_RANKS, family.members)
    if japanese:
        pool = (japanese & sinks) or japanese
    else:
        main = {char for char in seiji & candidates if 0x4E00 <= ord(char) <= 0x9FFF}
        ranked = {char for char in main if familiarity.get(char) in COMMON_CHINESE_RANKS}
        pool = (ranked or best(TAIWAN_RANKS, candidates) or main or best(SIMPLIFIED_RANKS, candidates)
                or best(TRADITIONAL_ONLY_RANKS, candidates) or full or (sinks & candidates) or candidates)
        pool = (pool & full) or pool  # among equals, the form a simplification simplifies: 靚 over 靘
    return min(pool, key=lambda char: (_canonical(char) != char, not 0x4E00 <= ord(char) <= 0x9FFF, ord(char)))
