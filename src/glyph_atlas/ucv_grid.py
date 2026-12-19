"""The grid of shapes a character holding 曾 or 會 is offered in, so a crop can be filed under the one it
shows: rows by what stands over the component's box, columns by the box (`data/vocab/han-component-ucv-grid.tsv`).

UCV 187 unifies 曾 and 曽, whose boxes differ (marks inside, or 田), and the IVD registers 曾 with 丷,
八, and 八 under one bar or two over the same box; UCV 188 unifies 會 and 㑹, whose 一 under the roof
stands apart, on the box's middle stroke (丁) or across it (十), or is left out. A cell holds the
character's own registered figures drawn in it (`data/vocab/han-component-ucv-figures.tsv`), else the
character's description with the component written as the cell's part: an encoded character where
that names one (⿰土曽 is 増), a description with the part's figure otherwise (⿰亻曾󠄂).
"""

from __future__ import annotations

from functools import cache

from . import han_components, ucv_forms
from .han_component_variants import Tree, text

#: How many components, one within another, are opened to reach 曾 or 會: 贈 in 囎 takes one.
DEPTH = 3
SELECTOR = range(0xE0100, 0xE01F0)


@cache
def cells() -> dict[str, dict[str, object]]:
    """Each entry's rows, columns and the part written in each cell with its Moji_Joho figure (empty where
    nothing has that shape)."""
    found: dict[str, dict[str, object]] = {}
    for entry, row, col, part, mj in han_components.read_rows("han-component-ucv-grid.tsv"):
        grid = found.setdefault(entry, {"rows": [], "cols": [], "parts": {}})
        rows, cols, parts = grid["rows"], grid["cols"], grid["parts"]
        assert isinstance(rows, list) and isinstance(cols, list) and isinstance(parts, dict)
        if row not in rows:
            rows.append(row)
        if col not in cols:
            cols.append(col)
        parts[(row, col)] = (part, mj)
    return found


@cache
def figures() -> dict[str, tuple[tuple[str, str, str, str, str], ...]]:
    """Each character's registered figures with a Moji_Joho figure, as (sequence, entry, row, col, mj)."""
    found: dict[str, list[tuple[str, str, str, str, str]]] = {}
    for sequence, entry, row, col, mj, _others, _read in han_components.read_rows("han-component-ucv-figures.tsv"):
        if mj:
            found.setdefault(sequence[0], []).append((sequence, entry, row, col, mj))
    return {char: tuple(rows) for char, rows in found.items()}


@cache
def _shapes() -> dict[str, str]:
    """Each column's shape (曾, 曽, 會, 㑹) and its entry."""
    return {col: entry for entry, grid in cells().items() for col in grid["cols"]}  # type: ignore[attr-defined]


def _found(char: str) -> tuple[str, Tree, tuple[int, ...], dict[tuple[int, ...], str]] | None:
    """The entry whose shape `char` holds, the description it was reached in, where the shape stands in it
    and the components opened on the way, the fewest opened first; None where it holds none."""
    if char in _shapes():
        return _shapes()[char], char, (), {(): char}
    states = [(tree, {(): char}) for sequence in ucv_forms._sequences(char) if (tree := ucv_forms._tree(sequence)) is not None]
    for _ in range(DEPTH):
        following = []
        for tree, within in states:
            for path in ucv_forms._paths(tree):
                part = ucv_forms._at(tree, path)
                if path and isinstance(part, str) and part in _shapes():
                    return _shapes()[part], tree, path, within
            for path in ucv_forms._paths(tree):
                part = ucv_forms._at(tree, path)
                if not path or not isinstance(part, str) or part in han_components.BINARY:
                    continue
                described = ucv_forms._sequences(part)
                opened = ucv_forms._tree(described[0]) if described else None
                if opened is None or isinstance(opened, str):
                    continue
                following.append((ucv_forms._put(tree, path, opened), {**within, path: part}))
        states = following
    return None


def _written(char: str, tree: Tree, path: tuple[int, ...], within: dict[tuple[int, ...], str], part: str, regional: bool) -> str:
    """`tree` with the shape at `path` written as `part`, each opened component written back as the
    character its description now is, and the whole as the character it describes where there is one.
    A description of `char` itself stays spelt out where `regional`, `char`'s own descriptions writing
    the entry's shapes apart by region (憎 is ⿰忄曽 in J alone), so the cell names that shape."""
    made = ucv_forms._put(tree, path, part)
    if not any(ord(c) in SELECTOR for c in part):
        made = ucv_forms._folded(made, path, within)
        if not isinstance(made, str):
            plain = ucv_forms._plain(text(made))
            chars = ucv_forms._described().get(plain, set())
            if len(chars) == 1 and not (chars == {char} and regional):
                return next(iter(chars))
            made = made[0], tuple(ucv_forms._spelt(piece) for piece in made[1])
            # Spelt with its components named, it may describe `char` itself (𱪈 is ⿰氵檜).
            if not regional and ucv_forms._described().get(ucv_forms._plain(text(made))) == {char}:
                return char
    return text(made)


@cache
def grid(char: str) -> dict[str, object] | None:
    """`char`'s grid as `{"ucv", "rows", "cols", "cells"}`: each cell `[row, col, forms]`, a form
    `[value, kind, mj]` with kind `figure` (one of `char`'s registered figures), `char` (an encoded
    character) or `ids` (a description); None for a character holding neither 曾 nor 會."""
    found = _found(char)
    own = figures().get(char, ())
    if found is None and not own:
        return None
    entry = found[0] if found else own[0][1]
    layout = cells()[entry]
    rows, cols, parts = layout["rows"], layout["cols"], layout["parts"]
    assert isinstance(rows, list) and isinstance(cols, list) and isinstance(parts, dict)
    # 憎 is ⿰忄曾 and, in J, ⿰忄曽: its descriptions write two of the entry's shapes.
    regional = len({token for sequence in ucv_forms._sequences(char) for token in han_components.TOKEN.findall(sequence)} & set(cols)) > 1
    out = []
    for row in rows:
        for col in cols:
            forms = [[sequence, "figure", mj] for sequence, e, r, c, mj in own if (e, r, c) == (entry, row, col)]
            part, mj = parts[(row, col)]
            if not forms and part and found:
                _, tree, path, within = found
                value = part if not path else _written(char, tree, path, within, part, regional)  # type: ignore[arg-type]
                figure = len(value) == 2 and ord(value[1]) in SELECTOR
                # The part itself (曾󠄂 in 曽's grid) keeps its Moji_Joho name.
                forms = [[value, "figure" if figure else "char" if len(value) == 1 else "ids", mj if value == part else ""]]
            out.append([row, col, forms])
    if not any(forms for _, _, forms in out):
        return None
    return {"ucv": entry, "rows": list(rows), "cols": list(cols), "cells": out}
