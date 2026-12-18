"""A character's UCV forms: its description with one component written as another shape the IRG
unifies with it (`data/vocab/han-component-ucv.tsv`), so that a crop can be filed under the shape
it shows.

- A component that is one shape of a unifiable entry is written as another shape of it, at any
  depth of the description: 儻 is ⿰亻黨, 黨 is ⿱𫩠黑, and UCV 184 unifies 黑 and 黒, so 儻 has the
  form ⿰亻⿱𫩠黒.
- Two shapes of an entry whose BabelStone descriptions differ in one part give that part in its
  frame (`part_rows`): 黑 ⿱{68}灬 and 黒 ⿱里灬 differ in {68} and 里 above 灬, so 黙 ⿱⿰里犬灬 has the
  form ⿱⿰{68}犬灬 and 𭴬 ⿱里火 the form ⿱{68}火 (火 is 灬 written in full).

An entry of level 1 holds wherever its shape stands. One of level 2 holds only in the characters
it lists as unified (`data/vocab/han-component-ucv-unified.tsv`: 東 and 柬 in 欄, 煉, 練), the
character itself or the component the shape stands in. A form that is another character's
description is that character and is left out: 棟 and 楝 are encoded apart. Each form makes one
change, at most `DEPTH` components down.
"""

from __future__ import annotations

import re
import unicodedata
from functools import cache

from . import custom_parts, han_components
from .han_component_variants import SKIPPED as UNCOMPOSED
from .han_component_variants import Tree, parse, text

#: How many components down a change may stand: 黑 in 黨 in 儻 is two.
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
    """An encoded ideograph or radical form, never a private-use glyph."""
    return unicodedata.category(char) == "Lo" and not 0xE000 <= ord(char) <= 0xF8FF and not ord(char) >= 0xF0000


@cache
def entries() -> dict[str, tuple[int, tuple[str, ...], frozenset[str]]]:
    """Each unifiable entry with two shapes or more that are single characters: its level, those
    shapes and the characters it lists as unified."""
    listed = {row[0]: frozenset(row[1]) for row in han_components.read_rows("han-component-ucv-unified.tsv")}
    found = {}
    for entry, kind, level, components, *_ in han_components.read_rows("han-component-ucv.tsv"):
        shapes = tuple(dict.fromkeys(shape for shape in components.split(" ") if len(shape) == 1 and _ideograph(shape)))
        if kind == "unifiable" and len(shapes) > 1 and level.isdigit():
            found[entry] = (int(level), shapes, listed.get(entry, frozenset()))
    return found


@cache
def _whole() -> dict[str, tuple[tuple[str, str], ...]]:
    """Each shape and the (entry, shape) pairs it may be written as."""
    found: dict[str, list[tuple[str, str]]] = {}
    for entry, (_, shapes, _) in entries().items():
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
    for entry, (_, shapes, _) in entries().items():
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
    level, _, listed = entries()[entry]
    return level == 1 or any(char in listed for char in chars)


def _plain(sequence: str) -> str:
    """`sequence` with each radical form written as the ideograph Unicode unifies it with (⺯ is 糹).
    Any other form is a shape of its own: 𭴬 ⿱里火 is encoded beside 黒 ⿱里灬, and UCV 405 unifies
    攵 with 攴."""
    unified = han_components.unified()
    return "".join(unified.get(token, token) for token in han_components.TOKEN.findall(sequence))


@cache
def _described() -> dict[str, str]:
    """Each description some character has, read through `_plain`, and that character."""
    found: dict[str, str] = {}
    for char in han_components._sequences():
        for sequence in _sequences(char):
            found.setdefault(_plain(sequence), char)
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
        char = _described().get(_plain(text(_at(tree, opened))))
        if char is None:
            break
        if char == within[opened]:
            # Another shape of the component itself (墨 is ⿱黒土 in J): 嚜 keeps it spelt out.
            break
        tree = _put(tree, opened, char)
    return tree


@cache
def ucv_forms(char: str) -> tuple[dict[str, str], ...]:
    """`char`'s UCV forms as `{"text", "ucv", "was", "became"}`: the description, the entry, and the
    shape changed and what it became, with numbered parts written `&X-NNNNN;`; the fewest components
    opened first."""
    own = {_plain(sequence) for sequence in _sequences(char)}
    seen: set[str] = set()
    forms: list[dict[str, str]] = []
    states: list[tuple[Tree, dict[Path, str]]] = [(tree, {(): char}) for s in _sequences(char) if (tree := _tree(s)) is not None]
    for _ in range(DEPTH):
        following: list[tuple[Tree, dict[Path, str]]] = []
        for tree, within in states:
            for made, entry, path, was, became in _changes(tree, char, within):
                # A component opened off the way to the change is another spelling of the same form.
                if any(opened and path[:len(opened)] != opened for opened in within):
                    continue
                made = _folded(made, path, within)
                written = text(made)
                plain = _plain(written)
                if plain in own or plain in seen or _described().get(plain, char) != char:
                    continue
                seen.add(plain)
                forms.append({"text": custom_parts.normalise_tokens(written), "ucv": entry,
                              "was": custom_parts.normalise_tokens(was), "became": custom_parts.normalise_tokens(became)})
            # Open each component once more, by its first description.
            for path in _paths(tree):
                part = _at(tree, path)
                if not path or not isinstance(part, str) or part in han_components.BINARY:
                    continue
                described = _sequences(part)
                opened = _tree(described[0]) if described else None
                if opened is None or isinstance(opened, str):
                    continue
                following.append((_put(tree, path, opened), {**within, path: part}))
        states = following
    return tuple(forms)
