"""Layout alternations (異構字 / 構件易位): component-anchored IDS tree rewrites attested by the variant graph.

Two written variant pairs whose Ideographic Description Sequences hold the same components in a
different arrangement attest a structural rewrite anchored on the moving or spanning component:
樵 (⿰木焦, 焦 is ⿱隹灬) and 𬋈 (⿱⿰木隹灬) attest `bottom_span_r` anchored on 灬 (`⿰⬚⿱⬚灬↔⿱⿰⬚⬚灬`),
默 (⿰黑犬, 黑 is ⿱{68}灬) and 黙 (⿱⿰{68}犬灬) attest `bottom_span_l` on 灬 (`⿰⿱⬚灬⬚↔⿱⿰⬚⬚灬`),
峰 (⿰山夆) and 峯 (⿱山夆) attest `lr_to_tb` on 山 (`⿰山⬚↔⿱山⬚`), and 秋 (⿰禾火) and 秌 (⿰火禾)
attest `flip_lr` on 禾 (`⿰禾⬚↔⿰⬚禾`).

Each `(rule, anchor)` is filtered by the same `THRESHOLD` and held-out `AGREEMENT` criteria as
component substitutions (`han_component_variants`): unconditional swaps over-generate unrelated
characters (呆 and 杏, 部 and 陪), whereas anchoring on the moving/spanning component keeps only
productive layout alternations. Each rewrite is named by its before/after IDS templates using `⬚`
placeholders (`⿰⬚⿱⬚灬` and `⿱⿰⬚⬚灬`), so derived routes record and cite layout steps in the same
shape as component substitutions.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

from glyph_atlas import han_component_variants as hcv

#: The placeholder for an arbitrary operand in a layout template (`⿰⬚⿱⬚灬`).
SLOT = "⬚"
#: Enclosure operators whose scope may shift between one side of a ⿰ and the whole character.
ENCLOSURES = ("⿸", "⿺", "⿵", "⿹")


def _usable_anchor(part: hcv.Tree) -> bool:
    return isinstance(part, str) and not hcv.stroke(part) and not hcv.UNENCODED.search(part)


def templates(rule: str, anchor: str) -> tuple[str, str]:
    """The undirected template pair `(forward_from, forward_to)` for `(rule, anchor)`."""
    if rule == "flip_lr":
        return f"⿰{anchor}{SLOT}", f"⿰{SLOT}{anchor}"
    if rule == "flip_tb":
        return f"⿱{anchor}{SLOT}", f"⿱{SLOT}{anchor}"
    if rule == "lr_to_tb":
        return f"⿰{anchor}{SLOT}", f"⿱{anchor}{SLOT}"
    if rule == "lr_to_tb_rev":
        return f"⿰{SLOT}{anchor}", f"⿱{anchor}{SLOT}"
    if rule == "bottom_span_l":
        return f"⿰⿱{SLOT}{anchor}{SLOT}", f"⿱⿰{SLOT}{SLOT}{anchor}"
    if rule == "bottom_span_r":
        return f"⿰{SLOT}⿱{SLOT}{anchor}", f"⿱⿰{SLOT}{SLOT}{anchor}"
    if rule == "top_span_l":
        return f"⿰⿱{anchor}{SLOT}{SLOT}", f"⿱{anchor}⿰{SLOT}{SLOT}"
    if rule == "top_span_r":
        return f"⿰{SLOT}⿱{anchor}{SLOT}", f"⿱{anchor}⿰{SLOT}{SLOT}"
    if rule.startswith("enclose_l_") and len(rule) == len("enclose_l_") + 1:
        op = rule[-1]
        return f"⿰{op}{anchor}{SLOT}{SLOT}", f"{op}{anchor}⿰{SLOT}{SLOT}"
    if rule.startswith("enclose_r_") and len(rule) == len("enclose_r_") + 1:
        op = rule[-1]
        return f"⿰{SLOT}{op}{anchor}{SLOT}", f"{op}{anchor}⿰{SLOT}{SLOT}"
    raise ValueError(f"unknown layout rule: {rule!r}")


def expand_once(desc: hcv.Descriptions, tree: hcv.Tree) -> list[hcv.Tree]:
    """`tree` and every tree formed by expanding one direct child one level."""
    out = [tree]
    if isinstance(tree, tuple) and len(tree[1]) == 2:
        op, (x, y) = tree
        for ex in desc.expansions(x):
            if ex != x:
                out.append((op, (ex, y)))
        for ey in desc.expansions(y):
            if ey != y:
                out.append((op, (x, ey)))
    return out


def rewrites(
    tree: hcv.Tree,
    allowed: frozenset[tuple[str, str]] | None = None,
) -> Iterator[tuple[str, str, str, str, hcv.Tree]]:
    """Yield `(rule, anchor, was, became, new_tree)` for every elementary layout rewrite of `tree`.

    When `allowed` is given, only `(rule, anchor)` pairs in `allowed` are emitted.
    """
    if not isinstance(tree, tuple) or len(tree[1]) != 2:
        return
    op, (p, q) = tree

    def emit(rule: str, anchor: str, reverse: bool, cand: hcv.Tree):
        if allowed is not None and (rule, anchor) not in allowed:
            return
        left_tpl, right_tpl = templates(rule, anchor)
        was, became = (right_tpl, left_tpl) if reverse else (left_tpl, right_tpl)
        yield rule, anchor, was, became, cand

    if op == "⿰":
        if _usable_anchor(p):
            yield from emit("lr_to_tb", p, False, ("⿱", (p, q)))
            yield from emit("flip_lr", p, False, ("⿰", (q, p)))
        if _usable_anchor(q):
            yield from emit("lr_to_tb_rev", q, False, ("⿱", (q, p)))
            yield from emit("flip_lr", q, True, ("⿰", (q, p)))
        if isinstance(p, tuple) and p[0] == "⿱" and len(p[1]) == 2:
            a, b = p[1]
            if _usable_anchor(b):
                yield from emit("bottom_span_l", b, False, ("⿱", (("⿰", (a, q)), b)))
            if _usable_anchor(a):
                yield from emit("top_span_l", a, False, ("⿱", (a, ("⿰", (b, q)))))
        if isinstance(q, tuple) and q[0] == "⿱" and len(q[1]) == 2:
            a, b = q[1]
            if _usable_anchor(b):
                yield from emit("bottom_span_r", b, False, ("⿱", (("⿰", (p, a)), b)))
            if _usable_anchor(a):
                yield from emit("top_span_r", a, False, ("⿱", (a, ("⿰", (p, b)))))
        if isinstance(p, tuple) and p[0] in ENCLOSURES and len(p[1]) == 2:
            e, a = p[1]
            if _usable_anchor(e):
                yield from emit(f"enclose_l_{p[0]}", e, False, (p[0], (e, ("⿰", (a, q)))))
        if isinstance(q, tuple) and q[0] in ENCLOSURES and len(q[1]) == 2:
            e, a = q[1]
            if _usable_anchor(e):
                yield from emit(f"enclose_r_{q[0]}", e, False, (q[0], (e, ("⿰", (p, a)))))
    elif op == "⿱":
        if _usable_anchor(p):
            yield from emit("lr_to_tb", p, True, ("⿰", (p, q)))
            yield from emit("lr_to_tb_rev", p, True, ("⿰", (q, p)))
            yield from emit("flip_tb", p, False, ("⿱", (q, p)))
        if _usable_anchor(q):
            yield from emit("flip_tb", q, True, ("⿱", (q, p)))
        if isinstance(p, tuple) and p[0] == "⿰" and len(p[1]) == 2 and _usable_anchor(q):
            a, b = p[1]
            yield from emit("bottom_span_l", q, True, ("⿰", (("⿱", (a, q)), b)))
            yield from emit("bottom_span_r", q, True, ("⿰", (a, ("⿱", (b, q)))))
        if isinstance(q, tuple) and q[0] == "⿰" and len(q[1]) == 2 and _usable_anchor(p):
            a, b = q[1]
            yield from emit("top_span_l", p, True, ("⿰", (("⿱", (p, a)), b)))
            yield from emit("top_span_r", p, True, ("⿰", (a, ("⿱", (p, b)))))
    elif op in ENCLOSURES and _usable_anchor(p) and isinstance(q, tuple) and q[0] == "⿰" and len(q[1]) == 2:
        a, b = q[1]
        yield from emit(f"enclose_l_{op}", p, True, ("⿰", ((op, (p, a)), b)))
        yield from emit(f"enclose_r_{op}", p, True, ("⿰", (a, (op, (p, b)))))


@dataclass(frozen=True)
class AttestedLayout:
    """One component-anchored layout alternation with its attesting pairs and agreement counts."""

    rule: str
    anchor: str
    a: str
    b: str
    pairs: tuple[tuple[str, str, tuple[str, ...]], ...]
    predicted: int = 0
    agreed: int = 0

    @property
    def count(self) -> int:
        return len(self.pairs)

    def held_out(self) -> bool:
        """Whether each attesting pair is predicted when held out (other pairs still pass THRESHOLD)."""
        return len(self.pairs) - 1 >= hcv.THRESHOLD


def _tree_regions(desc: hcv.Descriptions, char: str) -> list[tuple[hcv.Tree, frozenset[str]]]:
    own = {hcv.text(t) for t in desc.own.get(char, ())}
    return [
        (tree, where)
        for tree, where in zip(desc.trees.get(char, ()), desc.regions.get(char, ()), strict=True)
        if hcv.text(tree) in own
    ]


def _attested_in_common_regions(
    desc: hcv.Descriptions,
    a: str,
    b: str,
    rule: str,
    anchor: str,
) -> bool:
    """Whether `a` and `b` match under `(rule, anchor)` on trees from a common source region (when any overlap)."""
    ra, rb = _tree_regions(desc, a), _tree_regions(desc, b)
    common = [(x, y) for x, rx in ra for y, ry in rb if hcv._overlap(rx, ry)]
    pairs = common or [(x, y) for x, _ in ra for y, _ in rb]
    allowed = frozenset({(rule, anchor)})
    for x, y in pairs:
        fy = desc.folded_text(y)
        for expanded in expand_once(desc, x):
            for *_, cand in rewrites(expanded, allowed):
                if desc.folded_text(desc.whole(cand)) == fy:
                    return True
        fx = desc.folded_text(x)
        for expanded in expand_once(desc, y):
            for *_, cand in rewrites(expanded, allowed):
                if desc.folded_text(desc.whole(cand)) == fx:
                    return True
    return False


def attest(
    desc: hcv.Descriptions,
    pairs: Iterable[tuple[str, str, Iterable[str]]],
) -> tuple[dict[tuple[str, str], AttestedLayout], dict[tuple[str, str], set[tuple[str, str]]]]:
    """Every `(rule, anchor)` attested by `pairs`, alongside all encoded pairs each predicts."""
    written: dict[tuple[str, str], set[str]] = {}
    for a, b, sources in pairs:
        if a == b:
            continue
        pair = tuple(sorted((a, b), key=ord))
        written.setdefault(pair, set()).update(sources)

    predicted: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for char in desc.trees:
        for tree in desc.own.get(char, ()):
            for expanded in expand_once(desc, tree):
                for rule, anchor, _, _, cand in rewrites(expanded):
                    for other in desc.characters(desc.whole(cand)) - {char}:
                        predicted[(rule, anchor)].add(tuple(sorted((char, other), key=ord)))

    attested: dict[tuple[str, str], AttestedLayout] = {}
    for (rule, anchor), found_pairs in predicted.items():
        matched = []
        for pair in sorted(found_pairs, key=lambda p: (ord(p[0]), ord(p[1]))):
            if pair not in written:
                continue
            # Exclude pairs that already share a folded tree.
            ours = {desc.folded_text(t) for t in desc.trees.get(pair[0], ())}
            theirs = {desc.folded_text(t) for t in desc.trees.get(pair[1], ())}
            if ours & theirs:
                continue
            if not _attested_in_common_regions(desc, pair[0], pair[1], rule, anchor):
                continue
            matched.append((pair[0], pair[1], tuple(sorted(written[pair]))))
        if not matched:
            continue
        left_tpl, right_tpl = templates(rule, anchor)
        a_tpl, b_tpl = hcv.ordered(left_tpl, right_tpl)
        attested[(rule, anchor)] = AttestedLayout(rule, anchor, a_tpl, b_tpl, tuple(matched))
    return attested, predicted


def agreeing(
    attested: dict[tuple[str, str], AttestedLayout],
    predicted: dict[tuple[str, str], set[tuple[str, str]]],
    written: set[tuple[str, str]],
) -> list[AttestedLayout]:
    """Keep `(rule, anchor)` passing `THRESHOLD` attesting pairs and `AGREEMENT` held-out precision."""
    out: list[AttestedLayout] = []
    for key, item in attested.items():
        if item.count < hcv.THRESHOLD:
            continue
        attesting = {(p, q) for p, q, _ in item.pairs}
        all_pred = predicted.get(key, set())
        counted = all_pred if item.held_out() else (all_pred - attesting)
        agreed = len(counted & written)
        if counted and agreed / len(counted) >= hcv.AGREEMENT:
            out.append(replace(item, predicted=len(counted), agreed=agreed))
    out.sort(key=lambda item: (item.rule, ord(item.anchor[0]), item.anchor))
    return out
