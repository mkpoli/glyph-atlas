"""A character's UCV forms, as ids-input's UCV list and engine resolves them.

The forms are read from `data/vocab/han-component-ucv-ids.json.gz`: ids-input's unifiable UCV
choices, with the IRG's GlyphWiki shapes, applied to the character's BabelStone descriptions. A form keeps the named part
that distinguishes it (`&GW-…;`), so the form list shows the shape the entry names rather than a
character's default glyph that may draw the same shape.

The helpers below are shared with `ucv_grid`, which reads the site's regional-shape and structure
data for its rows and columns.
"""

from __future__ import annotations

import gzip
import json
import re
import unicodedata
from functools import cache
from pathlib import Path as FilePath

from . import han_components
from .han_component_variants import FLATTENING, Tree, parse, text
from .han_component_variants import SKIPPED as UNCOMPOSED

#: How many components, one within another, are opened to reach a change: 黑 in 儻 takes one, 黨.
#: A change within the character's own description is reached at any depth of it.
DEPTH = 3
#: How far inside a frame's open place the part may stand: 里 is one step inside ⿰里犬 in 黙.
SPREAD = 2
#: BabelStone's tag for a form no source uses.
UNUSED = re.compile(r"\((?:[^)]*\bZ\b[^)]*|Z)\)$")
REGION = re.compile(r"\([^)]*\)$")
Path = tuple[int, ...]


def _sequences(char: str) -> list[str]:
    """`char`'s BabelStone descriptions without their region tags, each once, leaving out those it
    gives for a form no source uses."""
    found: list[str] = []
    for sequence in han_components._sequences().get(char, ()):
        # A description in strokes (㇒), or one that marks itself approximate (〾, ㇯, ？), is no
        # composition of components a shape could stand in.
        if UNUSED.search(sequence) or any(token in UNCOMPOSED or "\u31c0" <= token <= "\u31ef"
                                          for token in han_components.TOKEN.findall(sequence)):
            continue
        plain = REGION.sub("", sequence)
        if plain != char and plain not in found:
            found.append(plain)
    return found


def _tree(sequence: str) -> Tree | None:
    try:
        return parse(sequence)
    except (ValueError, IndexError):
        return None


def _ideograph(char: str) -> bool:
    """An encoded ideograph or radical form (⺈ of UCV 149), never a private-use glyph."""
    if 0x2E80 <= ord(char) <= 0x2FDF:
        return True
    return unicodedata.category(char) == "Lo" and not 0xE000 <= ord(char) <= 0xF8FF and not ord(char) >= 0xF0000


@cache
def entries() -> dict[str, tuple[int, tuple[str, ...], frozenset[str], frozenset[str]]]:
    """Each unifiable entry with two shapes or more that are single characters: its level, those
    shapes, the characters it lists as unified, and those it lists as encoded apart (召 and 𠮥 under
    UCV 149)."""
    listed = {row[0]: frozenset(row[1]) for row in han_components.read_rows("han-component-ucv-unified.tsv")}
    found = {}
    for entry, kind, level, components, disunified, *_ in han_components.read_rows("han-component-ucv.tsv"):
        shapes = tuple(dict.fromkeys(shape for shape in components.split(" ") if len(shape) == 1 and _ideograph(shape)))
        if kind == "unifiable" and len(shapes) > 1 and level.isdigit():
            apart = frozenset("".join(disunified.split(" "))) - set(shapes)
            found[entry] = (int(level), shapes, listed.get(entry, frozenset()), apart)
    return found


@cache
def _whole() -> dict[str, tuple[tuple[str, str], ...]]:
    """Each shape and the (entry, shape) pairs it may be written as."""
    found: dict[str, list[tuple[str, str]]] = {}
    for entry, (_, shapes, _, _) in entries().items():
        for shape in shapes:
            found.setdefault(shape, []).extend((entry, other) for other in shapes if other != shape)
    return {shape: tuple(pairs) for shape, pairs in found.items()}


def _difference(a: Tree, b: Tree, path: Path = ()) -> tuple[Path, Tree, Tree] | None:
    """The one part in which two trees differ, with both sides; the whole where they differ in shape
    or in more than one part; None where they are equal."""
    if text(a) == text(b):
        return None
    if isinstance(a, str) or isinstance(b, str) or a[0] != b[0] or len(a[1]) != len(b[1]):
        return path, a, b
    found = [one for i, (x, y) in enumerate(zip(a[1], b[1])) if (one := _difference(x, y, (*path, i)))]
    return found[0] if len(found) == 1 else (path, a, b)


def _hollow(tree: Tree, path: Path) -> Tree | None:
    if not path:
        return None
    assert not isinstance(tree, str)
    return tree[0], tuple(_hollow(part, path[1:]) if i == path[0] else part for i, part in enumerate(tree[1]))


@cache
def part_rows() -> tuple[tuple[str, str, str, Tree, Path], ...]:
    """(entry, a, b, frame, open place) for each part in which the descriptions of two shapes of an
    entry differ: UCV 184 gives ({68}, 里) in ⿱⬚灬."""
    rows: dict[tuple[str, str, str, str], tuple[str, str, str, Tree, Path]] = {}
    for entry, (_, shapes, _, _) in entries().items():
        for i, first in enumerate(shapes):
            for second in shapes[i + 1:]:
                for left in _sequences(first):
                    for right in _sequences(second):
                        a, b = _tree(left), _tree(right)
                        if a is None or b is None or isinstance(a, str) or isinstance(b, str):
                            continue
                        found = _difference(a, b)
                        if not found or not found[0]:
                            continue
                        path, x, y = found
                        frame = _hollow(a, path)
                        key = (entry, *sorted((text(x), text(y))), repr(frame))
                        rows[key] = (entry, text(x), text(y), frame, path)
    return tuple(rows.values())


def _alike(a: str, b: str) -> bool:
    """Two components are alike where one writes the other (灬 is 火 at the bottom)."""
    return a == b or bool(set(han_components._names(a)) & set(han_components._names(b)))


def _fits(frame: Tree | None, part: Tree) -> bool:
    if frame is None:
        return True
    if isinstance(frame, str):
        return isinstance(part, str) and _alike(frame, part)
    if isinstance(part, str) or part[0] != frame[0] or len(part[1]) != len(frame[1]):
        return False
    return all(_fits(x, y) for x, y in zip(frame[1], part[1]))


def _at(tree: Tree, path: Path) -> Tree:
    for step in path:
        assert not isinstance(tree, str)
        tree = tree[1][step]
    return tree


def _put(tree: Tree, path: Path, part: Tree) -> Tree:
    if not path:
        return part
    assert not isinstance(tree, str)
    return tree[0], tuple(_put(child, path[1:], part) if i == path[0] else child for i, child in enumerate(tree[1]))


def _paths(tree: Tree, path: Path = ()) -> list[Path]:
    return [path] + ([] if isinstance(tree, str) else [p for i, part in enumerate(tree[1]) for p in _paths(part, (*path, i))])


def _holds(entry: str, *chars: str) -> bool:
    """Whether an entry holds in a character, or in the component it stands in: everywhere at level 1,
    in the characters it lists at level 2, and never in one it lists as encoded apart (召, whose 𠂊
    form is 𠮥)."""
    level, _, listed, apart = entries()[entry]
    if any(char in apart for char in chars):
        return False
    return level == 1 or any(char in listed for char in chars)


def _plain(sequence: str) -> str:
    """`sequence` as one key for the shape it writes: each radical form written as the ideograph
    Unicode unifies it with (⺯ is 糹), ⿱X⿱YZ and ⿱⿱XYZ both as ⿳XYZ (and ⿰ as ⿲), and a part that
    is a character's description as that character (`_named`). Any other
    form is a shape of its own: 𭴬 ⿱里火 is encoded beside 黒 ⿱里灬, and UCV 405 unifies 攵 with 攴."""
    flat = _bare(sequence)
    tree = _tree(flat)
    return flat if tree is None or isinstance(tree, str) else text((tree[0], tuple(_named(part) for part in tree[1])))


def _bare(sequence: str) -> str:
    unified = han_components.unified()
    plain = "".join(unified.get(token, token) for token in han_components.TOKEN.findall(sequence))
    tree = _tree(plain)
    return plain if tree is None else text(_flat(tree))


def _named(tree: Tree) -> Tree:
    """`tree` with each part that is the one description of a character written as that character
    (⿻彡丨 is 丯), so a component spelt out and the same one named read alike."""
    if isinstance(tree, str):
        return tree
    tree = tree[0], tuple(_named(part) for part in tree[1])
    chars = _bare_described().get(text(tree), ())
    return next(iter(chars)) if len(chars) == 1 else tree


def _spelt(tree: Tree) -> Tree:
    """`tree` as written, with each part that is the one description of a character written as it."""
    if isinstance(tree, str):
        return tree
    chars = _bare_described().get(_bare(text(tree)), ())
    return next(iter(chars)) if len(chars) == 1 else (tree[0], tuple(_spelt(part) for part in tree[1]))


@cache
def _bare_described() -> dict[str, frozenset[str]]:
    """Each description of a character that has only one, and that character: 墨, described ⿱黑土 and
    ⿱黒土, names neither, since each is a shape of its own."""
    found: dict[str, set[str]] = {}
    for char in han_components._sequences():
        described = {_bare(sequence) for sequence in _sequences(char)}
        if len(described) == 1:
            found.setdefault(described.pop(), set()).add(char)
    return {key: frozenset(chars) for key, chars in found.items()}


def _flat(tree: Tree) -> Tree:
    if isinstance(tree, str):
        return tree
    operator, parts = tree[0], tuple(_flat(part) for part in tree[1])
    if operator in FLATTENING and len(parts) == 2:
        merged = [inner for part in parts for inner in (part[1] if not isinstance(part, str) and part[0] == operator and len(part[1]) == 2 else (part,))]
        if len(merged) == 3:
            return FLATTENING[operator], tuple(merged)
    return operator, parts


@cache
def _described() -> dict[str, str]:
    """Each description some character has, read through `_plain`, and every character that has it
    (召 ⿱刀口 and 𠮥 ⿱⺈口 share one)."""
    found: dict[str, set[str]] = {}
    for char in han_components._sequences():
        for sequence in _sequences(char):
            found.setdefault(_plain(sequence), set()).add(char)
    return found


def _changes(tree: Tree, char: str, within: dict[Path, str]) -> list[tuple[Tree, str, Path, str, str]]:
    """Every tree one change makes of `tree`, with the entry behind it and where it stands. `within`
    names, for each component opened so far, the character it was. An entry is not applied inside a
    component that is one of its own shapes: UCV 239 unifies 大 and 犬, so the 大 in 犬 ⿺大丶 stays."""
    found: list[tuple[Tree, str, Path, str, str]] = []
    for path in _paths(tree):
        part = _at(tree, path)
        around = [within[path[:k]] for k in range(len(path), -1, -1) if path[:k] in within]
        inside = {within[path[:k]] for k in range(len(path)) if path[:k] in within}

        def holds(entry: str, around: list[str] = around, inside: set[str] = inside) -> bool:
            return _holds(entry, char, *around[:1]) and not inside & set(entries()[entry][1])

        if isinstance(part, str):
            for entry, other in _whole().get(part, ()):
                if holds(entry):
                    found.append((_put(tree, path, other), entry, path, part, other))
        if not path:
            continue
        name = text(part)
        for entry, a, b, frame, hole in part_rows():
            if name not in (a, b) or not holds(entry):
                continue
            to = b if name == a else a
            for k in range(len(path) - 1, -1, -1):
                place = path[:k] + hole
                if path[:len(place)] != place or len(path) - len(place) > SPREAD:
                    continue
                if _fits(frame, _at(tree, path[:k])):
                    swapped = _tree(to)
                    if swapped is not None:
                        found.append((_put(tree, path, swapped), entry, path, name, to))
                    break
    return found


def _folded(tree: Tree, path: Path, within: dict[Path, str]) -> Tree:
    """`tree` with each opened component around the change written back as the character its
    changed description is (⿱𫩠⿱里灬 is ⿱𫩠黒), unless that is the component itself."""
    for k in range(len(path), 0, -1):
        opened = path[:k]
        if opened not in within:
            continue
        chars = _described().get(_plain(text(_at(tree, opened))), set())
        # Another shape of the component itself (墨 is ⿱黒土 in J), or a shape several characters
        # share, stays spelt out: 嚜 is offered ⿰口⿱黒土.
        if len(chars) != 1 or within[opened] in chars:
            break
        tree = _put(tree, opened, next(iter(chars)))
    return tree


@cache
def _ids_input_forms() -> dict[str, list[list[str]]]:
    """The UCV forms of every described character, from ids-input's UCV list and engine."""
    path = FilePath(__file__).resolve().parents[2] / "data" / "vocab" / "han-component-ucv-ids.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as source:
        return json.load(source).get("forms", {})


@cache
def ucv_forms(char: str) -> tuple[dict[str, str], ...]:
    """`char`'s UCV forms as `{"text", "ucv", "was", "became"}`: the described form, the entry, and
    the shape changed and what it became; the forms are ids-input's UCV choices in its order."""
    seen: set[str] = set()
    forms = []
    for entry, written in _ids_input_forms().get(char, ()):
        if written in seen:
            continue
        seen.add(written)
        forms.append({"text": written, "ucv": entry, "was": "", "became": ""})
    return tuple(forms)
