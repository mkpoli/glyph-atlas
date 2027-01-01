"""A character's 構形: its components and their arrangement, with no stroke design.

Two characters share a structure when they are built from the same components in the same
arrangement, however each component is drawn: 說 and 説 (兌 and 兑 are one component), 內 and 内,
煮 and 煑 (灬 is 火 at the bottom). 峰 (⿰山夆) and 峯 (⿱山夆) do not: the arrangement differs. In
漢字構形學 both pairs are 異寫字, one character written in another way; 異構字 differ in which
components they have, in their number or in what they do (`same_parts` tells the two apart).

A structure is read from BabelStone's descriptions (`data/vocab/han-ids.tsv`):

- a part that spells a character is that character (⿰亻匕 is 化), and a ⿰/⿱ chain flattens
  (`refs.descriptions`);
- a radical form is the character it writes (`data/vocab/han-component-forms.tsv`): Unicode's
  equivalences anywhere (⺡ is 氵), CJKVI's radical variants in the position their row names (氵 at
  the left is 水). A CJKVI row with no position (甲 and 田, 才 and 手) indexes a radical and folds
  nothing;
- shapes the IRG lists as unifiable at level 1 are one component
  (`data/vocab/han-component-ucv.tsv`: 戶 户 戸), read as the first its entry names.

A character has one structure, that of its first description: Unicode unified its regional glyphs,
so the other descriptions (納 is ⿰糹内 in one region and ⿰糹內 in another) are spellings of the
same structure, and a written description that matches one names it (`for_ids`). A regional
difference Unicode unified cannot be told apart here. A character encoded twice joins the one whose
regional shape it is, where the 異体字 graph gives them as one character (𦤀 ⿱自大 has 臭's
⿱自犬). A character whose descriptions name no composition (七 is 〾⿻一乚, 𠇇 is ⿰亻？) is one component, itself; a written ⿰亻？ is 亻 beside a
part no character names, and stays apart from 𠇇.

The identity is the canonical text, the scheme and the policy, never the description as written. A
policy change makes new ids, so an id issued today keeps its meaning. The decision is
`docs/decisions/0012-structure-layer.md`.
"""

from __future__ import annotations

import hashlib
import itertools
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import cache
from typing import Any

from . import custom_parts, han_component_variants, han_components, refs, representation
from .representation import Representation, described, is_sequence

#: The IDS source the derivation reads, its file date, and the canonicalization policy.
SCHEME = "babelstone-ids"
VERSION = "2025-06-27"
POLICY = "structure-v1"
#: The scheme, version and policy a reader-created 構形 is written under.
CUSTOM_SCHEME = "custom-ids"
CUSTOM_VERSION = "1"
CUSTOM_POLICY = "custom-v1"
#: The tables the policy reads besides the descriptions, with the digest of each. A table that changes
#: can change a label, so a new digest here goes with a new POLICY.
TABLES = {"han-component-forms.tsv": "5e461192b81ff385", "han-component-ucv.tsv": "627702f7732fe5e6"}

Tree = han_component_variants.Tree
text = han_component_variants.text
#: The positions a component form stands in, from `han-component-forms.tsv`'s detail.
POSITIONS = frozenset({"left", "right", "top", "bottom", "middle", "partial"})
#: The operators whose parts have a position, and each part's position.
SLOTS = {"⿰": ("left", "right"), "⿱": ("top", "bottom"),
         "⿲": ("left", "middle", "right"), "⿳": ("top", "middle", "bottom")}
#: The relation of the 異体字 graph that makes two characters one: the same character encoded twice
#: (Unihan's kZVariant, CJKVI's duplicates). A stated equivalence is not enough: yitizi's joins
#: 新字体 to 旧字体 (㠀 and 島). CJKVI's non-cognate gives two characters that only look alike, and
#: keeps them apart whatever else is stated (杮 and 柿).
SAME = frozenset({"z"})
#: Unicode's Seal block, and the source of the 異体字 graph that states each seal character's
#: equivalent.
SEAL = range(0x3D000, 0x3FC40)
SEAL_SOURCE = "unicode-ucd"
#: The Han values whose seal form is known to be built otherwise: 書 is 聿 over 者 in seal (說文繫傳 卷六 聿部,
#: 從聿者聲), and the figures of Sealie 1.3.1 draw 邃 with 穴 over the whole and
#: 𨘈 with 虍 over the rest.
SEAL_UNLIKE = frozenset("書邃𨘈")
APART = "non-cognate"
#: The level of the IRG's unifiable list this layer reads. A level-2 entry lists characters its
#: variation tells apart (壬 and 王: 任 and 仼).
LEVEL = "1"
#: The IRG's marks for any component (⿱⬚月 is 月 at the bottom; Ｘ and Ｙ), and the private-use shapes
#: its list draws with a figure; a shape holding one is not read.
OPEN = re.compile("[⬚Ａ-Ｚ\ue000-\uf8ff]")
#: Radical-variant rows this layer does not read. CJKVI gives 䒑 as 艸 at the top; at the top of 前, 羊
#: and 益 it is 丷 over 一 (IRG entry 23), so the row would make 前 a grass character.
UNREAD = frozenset({"䒑"})
#: How many times `canonical` re-reads a tree before giving up; a reading settles within four.
PASSES = 8
#: How many ways of writing a part's components `_spelled` tries before leaving the part spelled out.
SPELLINGS = 64
#: The variation selectors a written description may carry after a component; a structure has no
#: stroke design, so they are dropped.
SELECTORS = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]")


@cache
def _babelstone_parts() -> dict[str, str]:
    """The BabelStone number of each custom part identifier that has one: `&X-00018;` is `{18}`."""
    found: dict[str, str] = {}
    for key, part in custom_parts.table().parts.items():
        for name in part.names:
            if name.startswith("{") and name.endswith("}") and name[1:-1].isdigit():
                found[f"&{key};"] = name
                break
    return found


def _babelstone_parts_in(sequence: str) -> str:
    """`sequence` with each custom-part identifier the BabelStone descriptions write as a number
    written that way (⿰&X-00018;卩 is ⿰{18}卩), so the canonical tables read it as one tree."""
    parts = _babelstone_parts()
    return re.sub(r"&X-[0-9]{5};", lambda found: parts.get(found.group(), found.group()), sequence)


@dataclass(frozen=True)
class Structure:
    """One canonical component tree: its id, its label, and the tree itself."""

    id: str
    label: str
    tree: Tree
    scheme: str = SCHEME
    version: str = VERSION
    policy: str = POLICY


@cache
def _folds() -> dict[tuple[str, str | None], str]:
    """The character a radical form writes, by (form, position); None is any position."""
    folds: dict[tuple[str, str | None], str] = {}
    for form, char, source, detail in han_components.read_rows("han-component-forms.tsv"):
        if source == "unicode-ucd":
            folds[(form, None)] = char
        elif form in UNREAD:
            continue
        elif source == "cjkvi-variants" and (position := detail.rsplit(" ", 1)[-1]) in POSITIONS:
            folds[(form, position)] = char
    return folds


def _radical(component: str, position: str | None) -> str:
    """The character a component writes at `position` (⺡ is 氵, and 氵 at the left is 水)."""
    seen: set[str] = set()
    while component not in seen:
        seen.add(component)
        written = _folds().get((component, position), _folds().get((component, None)))
        if written is None:
            break
        component = written
    return component


def _plain(tree: Tree) -> Tree:
    """`tree` as the sources write it: parts named and chains flattened, radical forms read."""
    def leaves(node: Tree, position: str | None = None) -> Tree:
        if isinstance(node, str):
            return _radical(node, position)
        operator, parts = node
        slots = SLOTS.get(operator, ())
        return operator, tuple(leaves(part, slots[index] if index < len(slots) else None)
                               for index, part in enumerate(parts))
    return leaves(refs.descriptions().whole(tree))


def _variants(a: str, b: str) -> bool:
    """Whether the 異体字 graph gives two characters as one step apart."""
    return any(other == b for other, _ in refs.variants(a))


@cache
def _variations() -> tuple[dict[str, Tree], frozenset[frozenset[str]]]:
    """What the IRG's list says at `LEVEL`: each unified shape, by its plain text, as the shape its
    class names first; and the pairs of characters it lists as encoded apart all the same.

    The list unifies shapes where they vary, and two of its shapes can be different characters
    elsewhere (主 and 龶 at the top of 青; 住 is not ⿰亻龶). Two characters of an entry are therefore
    one component only when the 異体字 graph also gives them as variants (戶 户 戸, 內 内); a
    description joins the entry's other shapes as listed. Entries that share a shape are one class,
    read as the first shape of the entry that first joined two of its shapes.
    """
    heads: dict[str, str] = {}
    trees: dict[str, Tree] = {}
    formed: dict[str, int] = {}
    apart: set[frozenset[str]] = set()

    def head(shape: str) -> str:
        while heads[shape] != shape:
            shape = heads[shape]
        return shape

    rows = han_components.read_rows("han-component-ucv.tsv")
    for number, (_, listed, level, components, *rest) in enumerate(rows):
        if listed != "unifiable" or level != LEVEL:
            continue
        for group in (rest[0].split(" ") if rest and rest[0] else ()):
            apart.update(frozenset({a, b}) for a in group for b in group if a != b)
        shapes: list[str] = []
        for component in components.split(" "):
            if OPEN.search(component) or han_component_variants.SKIPPED & set(component):
                continue
            tree = _plain(han_component_variants.parse(component))
            trees.setdefault(text(tree), tree)
            heads.setdefault(text(tree), text(tree))
            shapes.append(text(tree))
        for index, shape in enumerate(shapes):
            for earlier in shapes[:index]:
                if isinstance(trees[shape], str) and isinstance(trees[earlier], str) \
                        and not _variants(shape, earlier):
                    continue
                first, second = head(earlier), head(shape)
                if first == second:
                    continue
                if formed.get(second, number) < formed.get(first, number):
                    first, second = second, first
                heads[second] = first
                formed.setdefault(first, number)
    return {shape: trees[head(shape)] for shape in heads if head(shape) != shape}, frozenset(apart)


def _unified() -> dict[str, Tree]:
    return _variations()[0]


def _components(tree: Tree) -> Tree:
    """`tree` with every part the IRG unifies read as its class's first shape, innermost first."""
    if not isinstance(tree, str):
        tree = tree[0], tuple(_components(part) for part in tree[1])
    return _unified().get(text(tree), tree)


@cache
def _writings() -> dict[tuple[str, str | None], tuple[str, ...]]:
    """The shapes read as a component at a position, the other way round from `_radical` and
    `_unified`: 人 at the left may have been written 亻, and 兌 anywhere 兑."""
    found: dict[tuple[str, str | None], list[str]] = {}
    for (form, position), char in _folds().items():
        if position is not None:
            found.setdefault((char, position), []).append(form)
    for shape, head in _unified().items():
        if len(shape) == 1 and isinstance(head, str):
            found.setdefault((head, None), []).append(shape)
    return {key: tuple(forms) for key, forms in found.items()}


def _spelled(tree: Tree, top: bool = True) -> Tree:
    """`tree` with every part that spells a character once its components are written as the
    sources write them named as that character: ⿰人木 inside a description is 休, which BabelStone
    spells ⿰亻木. The description itself is never renamed."""
    if isinstance(tree, str):
        return tree
    operator, parts = tree
    parts = tuple(_spelled(part, False) for part in parts)
    if top:
        return operator, parts
    slots = SLOTS.get(operator, ())
    choices = [(part, *_writings().get((part, slots[index] if index < len(slots) else None), ()),
                *_writings().get((part, None), ())) if isinstance(part, str) else (part,)
               for index, part in enumerate(parts)]
    named = refs.descriptions().named
    for written in itertools.islice(itertools.product(*choices), 1, SPELLINGS):
        if (char := named.get(refs.descriptions().folded_text((operator, written)))) is not None:
            return char
    return operator, parts


def canonical(tree: Tree) -> Tree:
    """The structure a parsed description writes.

    Reading a component can make a part spell another character, which the next pass names; the
    reading repeats until its text is stable.
    """
    current = tree
    for _ in range(PASSES):
        following = _components(_plain(_spelled(current)))
        if text(following) == text(current):
            return following
        current = following
    raise ValueError(f"the reading of {text(tree)} does not settle")


def _identity(label: str, *, scheme: str = SCHEME, policy: str = POLICY) -> str:
    """The id of a structure: the canonical text, the scheme and the policy, hashed.

    The source's file date is provenance on the row: a new file that leaves a tree unchanged keeps
    its id.
    """
    material = f"structure\n{label}\n{scheme}\n{policy}"
    return "st:" + hashlib.sha256(material.encode()).hexdigest()[:32]


def custom(sequence: str) -> Structure:
    """The structure a reader-written IDS sequence names: variation selectors are dropped,
    compatibility ideographs, custom parts and curated lossless component folds are normalized,
    approximate or subtracting operators are refused, and the description is read canonically when
    the structure tables know it. Only a description the tables cannot read keeps a custom-ids
    identity. Matches the Worker's `customStructureLabel` and `namedStructure`."""
    cleaned = SELECTORS.sub("", unicodedata.normalize("NFC", sequence.strip()))
    named = representation.typed(cleaned)
    if named.scheme != "ids":
        raise ValueError("Write an ideographic description sequence.")
    if set(named.value) & (han_component_variants.SKIPPED - {"？"}):
        raise ValueError("An approximate or subtracting description names no structure.")
    label = named.value
    try:
        return for_ids(label)
    except ValueError:
        pass
    return Structure(
        id=_identity(label, scheme=CUSTOM_SCHEME, policy=CUSTOM_POLICY),
        label=label,
        tree=label,
        scheme=CUSTOM_SCHEME,
        version=CUSTOM_VERSION,
        policy=CUSTOM_POLICY,
    )


def from_tree(tree: Tree) -> Structure:
    """The structure a parsed description writes, as written: no character's spelling is looked up."""
    canonical_tree = canonical(tree)
    label = text(canonical_tree)
    return Structure(id=_identity(label), label=label, tree=canonical_tree)


def _descriptions(char: str) -> list[Tree]:
    """The character's descriptions that name a composition, those without an unencoded part first.

    An approximate, subtracting or unrepresentable description names none.
    """
    usable = [sequence for sequence in han_components._sequences().get(char, ())
              if not han_component_variants.SKIPPED & set(sequence)]
    usable.sort(key=lambda sequence: bool(han_component_variants.UNENCODED.search(sequence)))
    return [han_component_variants.parse(sequence) for sequence in usable]


def _whole(char: str) -> str:
    """The character whose structure `char` has: the one the IRG unifies it with (内 has 內's),
    unless the list gives the two as encoded apart (丷 and 八), or itself."""
    head = _unified().get(char, char)
    return head if isinstance(head, str) and frozenset({char, head}) not in _variations()[1] else char


def _own(char: str) -> Structure | None:
    """The structure a character's own descriptions give: its first description's, or that of the
    character the IRG unifies it with. A compatibility ideograph has its unified ideograph's (說
    U+F96F has 說's). A character whose descriptions name no composition is one component, itself
    (七, 永, 乌); one the source does not describe has none."""
    char = unicodedata.normalize("NFC", char)
    candidates = tuple(dict.fromkeys((_whole(char), char)))
    for candidate in candidates:
        if found := _descriptions(candidate):
            return from_tree(found[0])
    return next((from_tree(candidate) for candidate in candidates if candidate in han_components._sequences()), None)


@cache
def seal_equivalents() -> dict[str, str]:
    """The Han character each small seal character takes its structure from: its kSEAL_MCJK in
    Unicode's SealSources.txt (the `small-seal` rows of the 異体字 graph from unicode-ucd), where no
    other seal character has the same one.

    The file calls the value the modern CJK equivalent and says nothing of structure. It can follow
    the seal form's composition (𽀅 has 叓, where 吏 is written today) and need not, so the structure
    is a proposal: the site marks it, and a reader's filing overrides it. SEAL_UNLIKE are the values
    known to differ. Where several seal characters share a value (折, 殺, 民), it cannot say which is
    built as it, so none takes it."""
    seals: dict[str, set[str]] = {}
    for row in refs.variant_edges():
        if row["relation"] == "small-seal" and row["source"] == SEAL_SOURCE:
            seal, han = (row["a"], row["b"]) if ord(row["a"][0]) in SEAL else (row["b"], row["a"])
            seals.setdefault(han, set()).add(seal)
    return {seal: han for han, found in seals.items() if len(found) == 1 and han not in SEAL_UNLIKE for seal in found}


def head(label: str) -> tuple[str, str] | None:
    """The id and label of the structure another layout of the same parts stands under: 辵 beside X
    (⿰辵禺, the seal 𽓻) or whole under it (⿺辵土, 𨑡) under ⿺辶X, 辶 being the form 辵 takes as 之繞.
    None for any other label. The Worker's `headOf` answers the same."""
    if label[:2] in {"⿰辵", "⿺辵"}:
        whole = "⿺辶" + label[2:]
    elif label[:2] == "⿲辵":
        whole = "⿺辶⿰" + label[2:]
    else:
        return None
    return _identity(whole), whole


def whole(structure: Structure) -> Structure | None:
    """The structure this one is another layout of (`head`), or None."""
    found = head(structure.label)
    return Structure(id=found[0], label=found[1], tree=han_component_variants.parse(found[1])) if found else None


def _seal(structure: Structure | None) -> Structure | None:
    """The structure a seal character is proposed from that of its Han equivalent: seal script has no
    之繞, and writes 辵 whole at the left of ⿺辶X."""
    if structure and structure.tree[0] == "⿺" and structure.tree[1][0] in {"辶", "辵"}:
        return from_tree(("⿰", ("辵", structure.tree[1][1])))
    return structure


@cache
def _seal_han_map() -> dict[str, str]:
    """The unique kSEAL_MCJK Han equivalent of each Small Seal character in SealSources.txt,
    including those whose Han equivalent is shared by multiple seal forms (unlike `seal_equivalents`)."""
    seals: dict[str, set[str]] = {}
    for row in refs.variant_edges():
        if row["relation"] == "small-seal" and row["source"] == SEAL_SOURCE:
            seal, han = (row["a"], row["b"]) if ord(row["a"][0]) in SEAL else (row["b"], row["a"])
            seals.setdefault(seal, set()).add(han)
    return {seal: next(iter(hans)) for seal, hans in seals.items() if len(hans) == 1}


def _from_seal_ids(char: str) -> Structure | None:
    """Derive a Small Seal character's structure from its `seal-ids.tsv` decomposition by translating
    each Small Seal leaf to its kSEAL_MCJK Han equivalent and canonicalizing the resulting IDS."""
    sequences = han_components._seal_sequences().get(char)
    if not sequences:
        return None
    seal_han = _seal_han_map()

    def translate(node: Tree) -> Tree | None:
        if isinstance(node, str):
            if ord(node) in SEAL:
                return seal_han.get(node)
            return node
        op, parts = node
        mapped = tuple(translate(part) for part in parts)
        if any(part is None for part in mapped):
            return None
        return op, mapped

    for sequence in sequences:
        if han_component_variants.SKIPPED & set(sequence):
            continue
        try:
            translated = translate(han_component_variants.parse(sequence))
        except ValueError:
            continue
        if translated is None:
            continue
        try:
            return for_ids(text(translated))
        except ValueError:
            continue
    return None


def for_character(char: str) -> Structure | None:
    """The structure of a character: its own (`_own`), or that of the character it joins as one
    character encoded twice (`_joined`: 𦤀 has 臭's ⿱自犬). A small seal character is proposed that of
    its Han equivalent (`seal_equivalents`), with 辵 beside its phonetic where that has 之繞; one whose
    Han equivalent is shared by several seal forms falls back to its `seal-ids.tsv` decomposition."""
    char = unicodedata.normalize("NFC", char)
    if han := seal_equivalents().get(char):
        return _seal(for_character(han))
    if char and ord(char[0]) in SEAL:
        return _from_seal_ids(char)
    head = _joined().get(char) or _joined().get(_whole(char))
    return _own(head) if head else _own(char)


@cache
def _labels() -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """The characters whose own structure each canonical description is, lowest code point first,
    and the character each other canonical description spells: a first description before another,
    then the lowest code point. A character whose reading does not settle names nothing here."""
    owners: dict[str, list[str]] = {}
    first: dict[str, str] = {}
    other: dict[str, str] = {}
    for char in sorted(han_components._sequences(), key=ord):
        try:
            texts = [text(canonical(tree)) for tree in _descriptions(char)]
        except ValueError:
            continue
        if texts and _whole(char) == char:
            owners.setdefault(texts[0], []).append(char)
        for index, spelled in enumerate(texts):
            (other if index else first).setdefault(spelled, char)
    return ({label: tuple(chars) for label, chars in owners.items()},
            {spelled: char for spelled, char in (other | first).items() if spelled not in owners})


def _same(a: str, b: str) -> bool:
    """Whether the 異体字 graph gives `a` and `b` as one character (SAME) and never as two that only
    look alike (APART)."""
    relations = {row["relation"] for row in refs.variant_edges_of(a, inferred=False) if {row["a"], row["b"]} == {a, b}}
    return bool(relations & SAME) and APART not in relations


#: Parts drawn short that no canonical table reads as their character: BabelStone's {47} is the 鳥 of
#: 島 with its feet cut off, and 忄 stands at the left only, for which CJKVI's row names no position.
#: 舛 is 升 as written in 桝 (枡), 𱀧 (陞) and 曻 (昇); 升 by itself is found as 㚈 and 𫝢.
SHORT = {"{47}": "鳥", "忄": "心", "舛": "升"}
#: How often a part is opened into its own parts before two characters count as differing.
OPENINGS = 5


def _leaves(tree: Tree) -> Counter[str]:
    if isinstance(tree, str):
        return Counter([SHORT.get(tree, tree)])
    return sum((_leaves(part) for part in tree[1]), Counter())


@cache
def _simplified_forms() -> frozenset[str]:
    """The component forms CJKVI gives as simplifications: 钅, 讠, 鸟."""
    return frozenset(form for form, _, _, detail in han_components.read_rows("han-component-forms.tsv")
                     if detail.startswith("radical-variant-simplified"))


@cache
def _parts(char: str, traditional: bool = False) -> tuple[Counter[str], ...]:
    """The components of `char`, counted, in each reading of its descriptions: as the sources write
    them, with ⿰/⿱ chains flattened, and as `canonical` reads them. A reading that comes down to a
    stroke is none (押 is 扌甲, not 扌日丨, which 抻 would be as well). With `traditional`, a character
    written with a simplified component has none either."""
    found: list[Counter[str]] = []
    for tree in _descriptions(char):
        if traditional and _simplified_forms() & set(_leaves(tree)):
            continue
        for reading in (canonical, refs.descriptions().whole, lambda tree: tree):
            parts = _leaves(reading(tree))
            if char not in parts and parts not in found and not any(han_component_variants.stroke(part) for part in parts):
                found.append(parts)
    return tuple(found)


def _balanced(left: Counter[str], right: Counter[str], traditional: bool, openings: int) -> bool:
    left, right = left - right, right - left
    if not left and not right:
        return True
    if not left or not right or not openings:
        return False
    for these, those in ((left, right), (right, left)):
        for part in these:
            for opened in _parts(part, traditional) if len(part) == 1 else ():
                # A part is opened where that leaves something in common, or where it is all that is left.
                if ((opened & those) or these.total() == 1) and _balanced(
                        these - Counter([part]) + opened, those, traditional, openings - 1):
                    return True
    return False


@cache
def same_parts(a: str, b: str, traditional: bool = False) -> bool:
    """Whether two characters are written with the same components, wherever each stands and however it
    is drawn: 嶋 and 島, 羣 and 群, 裡 and 裏 (衣 around 里). With `traditional` a simplified component is
    no drawing of the full one (钅 of 釒). It says nothing of meaning: 杲 and 杳 have the same parts."""
    return any(_balanced(x, y, traditional, OPENINGS)
               for x in _parts(a, traditional) for y in _parts(b, traditional))


@cache
def _joined() -> dict[str, str]:
    """Characters encoded apart for one character, each by the character it joins. B joins A when B's
    own structure is a regional shape of A and `_same` holds: 𦤀 (⿱自大) is the J shape of 臭 and
    joins it, as 𠾖 (⿳吅大吅) joins 器. 柿 (⿰木市) is the K shape of 杮 and stays apart: the graph
    gives them as two characters that look alike. A group has the structure of its lowest code
    point among the characters whose shape another joins. A reading that does not settle joins
    nothing."""
    owners = _labels()[0]
    parent: dict[str, str] = {}
    shaped: set[str] = set()

    def find(char: str) -> str:
        while parent.setdefault(char, char) != char:
            char = parent[char] = parent[parent[char]]
        return char

    for char, sequences in han_components._sequences().items():
        try:
            own = _own(char) if len(sequences) > 1 else None
        except ValueError:
            continue
        for shape in refs.regional_shapes(char) if own else ():
            if set(shape["text"]) & han_component_variants.SKIPPED:
                continue
            try:
                label = text(canonical(han_component_variants.parse(SELECTORS.sub("", shape["text"]))))
            except ValueError:
                continue
            if label == own.label:
                continue
            for other in owners.get(label, ()):
                if other != char and _same(char, other):
                    shaped.add(char)
                    parent[find(other)] = find(char)
    groups: dict[str, list[str]] = {}
    for char in parent:
        groups.setdefault(find(char), []).append(char)
    return {char: min([c for c in group if c in shaped] or group, key=ord)
            for group in groups.values() if len(group) > 1 for char in group}


def encoded_shapes(char: str, shapes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`shapes`, `char`'s regional shapes (`refs.regional_shapes`), each with `chars`, the characters
    that encode it again, where some do: those that join `char` (`_joined`) and whose own structure the
    shape writes. 臭's J shape ⿱自大 is 𦤀."""
    char = unicodedata.normalize("NFC", char)
    head = _joined().get(char)
    twins = [other for other, joined in _joined().items() if head and joined == head and other != char]
    if not twins:
        return shapes
    labels = {twin: own.label for twin in twins if (own := _own(twin))}
    found = []
    for shape in shapes:
        try:
            label = text(canonical(han_component_variants.parse(SELECTORS.sub("", shape["text"]))))
        except ValueError:
            label = None
        chars = [twin for twin, own in labels.items() if own == label]
        found.append({**shape, "chars": chars} if chars else shape)
    return found


def for_ids(sequence: str) -> Structure:
    """The structure a written description names, or ValueError when it names none.

    A description that is a character's own structure names it, or the structure that character
    joins (⿱自大 is 𦤀's, which has 臭's ⿱自犬); another description BabelStone
    gives for a character names that character's structure (the lowest code point's, where several
    characters hold it). A written description may keep `？` for a part no character names; an
    approximate or subtracting one names no composition.
    """
    if not described(sequence):
        raise ValueError("Not a well-formed ideographic description sequence.")
    if set(sequence) & (han_component_variants.SKIPPED - {"？"}):
        raise ValueError("An approximate or subtracting description names no structure.")
    written = from_tree(han_component_variants.parse(_babelstone_parts_in(SELECTORS.sub("", sequence))))
    owners, spellings = _labels()
    if (owner := next(iter(owners.get(written.label, ())), None)) and owner in _joined():
        return for_character(owner) or written
    spelled = spellings.get(written.label)
    return for_character(spelled) or written if spelled else written


def for_name(name: str) -> Structure | None:
    """The structure of what a text names: a description's, or a character's with any variation
    selector dropped. A description that names none has none."""
    if is_sequence(name):
        try:
            return for_ids(unicodedata.normalize("NFC", name))
        except ValueError:
            return None
    return for_character(name[:1]) if name else None


@cache
def _primary_descriptions() -> tuple[dict[str, str], frozenset[str]]:
    """Unambiguous primary BabelStone descriptions (`description -> char`) and the set of characters
    that have more than one regional description. Used to fold exact IDS spellings to their encoded
    character without collapsing distinct regional shapes (e.g. `⿰目⿱黑土` → `䁼`, while `⿰目⿱黒土`
    and `墨`'s regional shapes `⿱黑土` / `⿱黒土` stay described)."""
    raw = refs.descriptions().raw
    counts: dict[str, int] = {}
    first_of: dict[str, str] = {}
    multi: set[str] = set()
    for char, entries in raw.items():
        if len(entries) > 1:
            multi.add(char)
        if entries:
            primary = entries[0].split("(")[0]
            counts[primary] = counts.get(primary, 0) + 1
            first_of[primary] = char
    return {desc: char for desc, char in first_of.items() if counts[desc] == 1}, frozenset(multi)


#: The two- and three-part operators of one axis: ⿳ABC, ⿱⿱ABC and ⿱A⿱BC lay the same parts out alike.
_AXES = {"⿰": ("⿰", "⿲"), "⿲": ("⿰", "⿲"), "⿱": ("⿱", "⿳"), "⿳": ("⿱", "⿳")}
_ROW_PARTS, _ROW_OPENINGS, _ROW_SPELLINGS = 8, 32, 24


@cache
def _primary_spellings() -> dict[str, str]:
    """The primary description of each character `_primary_descriptions` names."""
    return {char: description for description, char in _primary_descriptions()[0].items()}


def _regrouped(tree: Tree, known: dict[Tree, list[str]] | None = None) -> list[str]:
    """The characters whose primary description has the parts of `tree`, grouped otherwise along one
    axis: 𥴹 for ⿳𥫗朿貝, described as ⿱策貝. A character written in `tree` stays that character,
    whatever else has its parts. Matches the Worker's `regrouped`."""
    if isinstance(tree, str):
        return []
    # Each part is worked out once, however many groupings ask for it.
    known = {} if known is None else known
    if tree not in known:
        known[tree] = _regrouped_anew(tree, known)
    return known[tree]


def _regrouped_anew(tree: tuple[str, tuple[Tree, ...]], known: dict[Tree, list[str]]) -> list[str]:
    primary = _primary_descriptions()[0]
    operator, operands = tree

    def spellings(part: Tree) -> list[str]:
        if isinstance(part, str):
            return [part]
        return list(dict.fromkeys([*_regrouped(part, known), text(part)]))[:_ROW_SPELLINGS]

    def named(texts: list[str]) -> list[str]:
        return list(dict.fromkeys(primary[spelled] for spelled in texts if spelled in primary))

    axis = _AXES.get(operator)
    if axis is None:
        heads = [operator]
        for part in operands:
            heads = [head + tail for head in heads for tail in spellings(part)][:_ROW_SPELLINGS]
        return named(heads)
    two, three = axis

    def row(part: Tree) -> list[Tree]:
        if isinstance(part, str) or part[0] not in axis:
            return [part]
        return [inner for child in part[1] for inner in row(child)]

    openings: list[list[tuple[list[Tree], str | None]]] = [[]]
    for part in row(tree):
        ways: list[tuple[list[Tree], str | None]] = [([part], None)]
        if isinstance(part, str) and (description := _primary_spellings().get(part)) is not None:
            opened = han_component_variants.parse(description)
            if not isinstance(opened, str) and opened[0] in axis:
                ways.append((row(opened), part))
        openings = [[*opening, way] for opening in openings for way in ways][:_ROW_OPENINGS]

    def chart(opening: list[tuple[list[Tree], str | None]]) -> list[str]:
        cells: dict[tuple[int, int], list[str]] = {}
        size = 0
        for parts, char in opening:
            for n, part in enumerate(parts):
                cells[size + n, size + n + 1] = spellings(part)
            if char is not None:
                cells[size, size + len(parts)] = [char]
            size += len(parts)
        for length in range(2, size + 1):
            for start in range(size - length + 1):
                end = start + length
                if (start, end) in cells:
                    continue
                texts: list[str] = []
                for cut in range(start + 1, end):
                    for a in cells[start, cut]:
                        texts += [two + a + b for b in cells[cut, end]]
                        texts += [three + a + b + c for after in range(cut + 1, end)
                                  for b in cells[cut, after] for c in cells[after, end]]
                if length == size:
                    return named(texts)
                cells[start, end] = list(dict.fromkeys([*named(texts), *texts]))[:_ROW_SPELLINGS]
        return []

    return list(dict.fromkeys(char for opening in openings if sum(len(parts) for parts, _ in opening) <= _ROW_PARTS
                              for char in chart(opening)))


def encoded_for_ids(sequence: str) -> str | None:
    """The encoded character `sequence` spells using only unambiguous primary component descriptions
    (no UCV or regional folding), its parts grouped as written or otherwise along one axis, or None
    when it names no single encoded character, carries a variation selector, or is itself one of a multi-shape character's regional shapes.

    `⿰目墨` and `⿰目⿱黑土` both return `䁼`; `⿰目⿱黒土` returns None. `⿳𥫗朿貝` returns `𥴹` (`⿱策貝`).
    """
    normalized = unicodedata.normalize("NFC", sequence)
    if not is_sequence(normalized) or SELECTORS.search(normalized):
        return None
    if not described(normalized) or set(normalized) & (han_component_variants.SKIPPED - {"？"}):
        return None
    primary, multi = _primary_descriptions()
    raw = _babelstone_parts_in(normalized)
    try:
        tree = han_component_variants.parse(raw)
    except ValueError:
        return None

    def fold(node: Tree) -> Tree:
        if isinstance(node, str):
            return node
        op, parts = node
        folded = tuple(fold(part) for part in parts)
        spelled = text((op, folded))
        return primary.get(spelled, (op, folded))

    result = fold(tree)
    if not isinstance(result, str):
        found = _regrouped(tree)
        return found[0] if len(found) == 1 and found[0] not in multi else None
    if len(result) != 1:
        return None
    if result in multi and primary.get(raw) == result:
        return None
    return result


def canon_data() -> dict[str, Any]:
    """The tables the Worker reads to derive a written description's structure as `for_ids` does.

    `mapped` holds the canonical descriptions whose structure is that of a character they name
    (`⿱自大`, which is 臭's `⿱自犬`), each with the structure it names, so that the Worker need not
    know the 異体字 graph."""
    owners, spellings = _labels()
    joined = _joined()
    mapped: dict[str, list[str]] = {}
    candidates = set(spellings) | {label for label, chars in owners.items() if chars and chars[0] in joined}
    for label in sorted(candidates):
        if label in owners and owners[label] and owners[label][0] in joined:
            found = for_character(owners[label][0])
        else:
            found = for_character(spellings[label])
        if found:
            mapped[label] = [found.id, found.label]
    named = dict(refs.descriptions().named)
    primary, multi = _primary_descriptions()
    non_primary = sorted(k for k, v in named.items() if primary.get(k) != v)
    primary_only = {k: v for k, v in primary.items() if named.get(k) != v}
    # Supplemental character -> canonical label table for characters absent from BabelStone IDS.TXT
    # (yi-bai/ids rows appended after U+323AF in han-ids.tsv, and Small Seal characters resolved via
    # seal-ids.tsv when not in seal_equivalents) so the Worker can derive them even before R2 shards
    # are rebuilt.
    supplemental: dict[str, str] = {}
    after_ext_i = False
    for char in han_components._sequences():
        if after_ext_i:
            if (found := for_character(char)) is not None:
                supplemental[char] = found.label
        elif char == "\U000323af":
            after_ext_i = True
    eq = seal_equivalents()
    for seal in sorted(han_components._seal_sequences(), key=ord):
        if seal not in eq and (found := _from_seal_ids(seal)) is not None:
            supplemental[seal] = found.label
    return {
        "scheme": SCHEME,
        "version": VERSION,
        "policy": POLICY,
        "folds": [[form, position, char] for (form, position), char in _folds().items()],
        "ucv": [[shape, text(head)] for shape, head in _unified().items()],
        "writings": [[char, position, list(forms)] for (char, position), forms in _writings().items()],
        "named": named,
        "mapped": mapped,
        "nonPrimary": non_primary,
        "primaryOnly": primary_only,
        "multiChars": "".join(sorted(multi)),
        "supplemental": supplemental,
    }


def for_shape(name: str, of: str) -> Structure | None:
    """The structure of `name` as a regional shape of `of`: `of`'s own, since Unicode unified its
    regional glyphs (臭's J shape ⿱自大 is 臭's ⿱自犬, though written alone it is 𦤀's). ValueError
    when `name` is no regional shape of `of`."""
    if name not in {shape["text"] for shape in refs.regional_shapes(of)}:
        raise ValueError(f"{name} is no shape of {of}.")
    return for_name(of)


def for_representation(named: Representation) -> Structure | None:
    """The structure a representation names: a description's, a character's, an IVS's base's.

    An approximate or subtracting description, an MJ id, a GlyphWiki name, a private-use code point
    and an empty value name none.
    """
    if named.scheme == "ids":
        try:
            return for_ids(named.value)
        except ValueError:
            return None
    if named.scheme == "unicode":
        return for_character(named.value)
    if named.scheme == "ivs" and named.value:
        return for_character(named.value[0])
    return None
