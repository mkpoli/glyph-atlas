"""Build data/vocab/kanji-yixie.tsv, the 異寫字 among the pairs of the 異体字 graph.

異寫字 are one character written in two ways: its components stand elsewhere (嶋 島, 羣 群, 畧 略,
裡 裏) or are drawn otherwise (說 説). A pair whose components differ in kind, number or function is
異構字 and is not listed; it stays the 異体字 its sources call it. No source states the difference, so
it is read from BabelStone's descriptions (`glyph_atlas.structures.same_parts`).

A pair is listed when

- a source of `data/vocab/kanji-variants.tsv` says the one is written for the other, in all its senses:
  characters of the same components that no source relates (呆 杏) are left out;
- none relates them as different characters (`DIFFERENT`), or as one encoded twice;
- no source gives one as the 旧字体 of the other. For a pair whose components only stand elsewhere,
  that source has to be the 常用漢字表, as Unihan repeats it: the other tables pair by font (cjkvi's
  jp-old-style) or by dictionary entry (OpenCC) and give 羣 as the 旧字体 of 群;
- it is no simplification: where a source calls it one, neither may hold a simplified component (秌 秋
  is listed, 鏷 镤 is not).

    uv run python scripts/build_kanji_yixie.py
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path

from glyph_atlas import refs, structures

TARGET = refs.VOCAB / "kanji-yixie.tsv"
COLUMNS = ("a", "b", "differs")
#: What the two differ in: where a component stands, or only how it is drawn.
PLACE, DRAWING = "place", "drawing"
DIFFERENT = frozenset({"borrowed", "substitute", "non-cognate", "spoofing", "compatibility", "small-seal"})
#: Relations too weak to say that one character is written for the other.
PARTIAL = frozenset({"overlap", "specialized-semantic"})


def difference(a: str, b: str, edges: list[Mapping[str, str]]) -> str | None:
    """What two 異寫字 differ in, `None` for a pair that is none."""
    if frozenset((a, b)) in refs.register_only():
        return None
    relations = {edge["relation"] for edge in edges}
    if relations & DIFFERENT or not any(edge["written"] and edge["relation"] not in PARTIAL for edge in edges):
        return None
    if refs.old_form(edges, ("unihan", "joyokanjihyo")) or not structures.same_parts(a, b):
        return None
    if "simplified" in relations and not structures.same_parts(a, b, traditional=True):
        return None
    one, other = structures.for_character(a), structures.for_character(b)
    if one is None or other is None or one.label != other.label:
        # 曻 and 昇 are one arrangement: only the component 升 is drawn otherwise.
        return DRAWING if one and other and one.label.replace("舛", "升") == other.label.replace("舛", "升") else PLACE
    return None if refs.old_form(edges) else DRAWING


def rows() -> list[tuple[str, str, str]]:
    pairs: dict[tuple[str, str], list[Mapping[str, str]]] = defaultdict(list)
    for edge in refs.variant_edges():
        if edge["a"] != edge["b"]:
            pairs[min(edge["a"], edge["b"]), max(edge["a"], edge["b"])].append(edge)
    return [(a, b, found) for (a, b), edges in sorted(pairs.items()) if (found := difference(a, b, edges))]


def main() -> None:
    found = rows()
    counts = {kind: sum(row[2] == kind for row in found) for kind in (PLACE, DRAWING)}
    digests = [f"#   {name} sha256:{hashlib.sha256((refs.VOCAB / name).read_bytes()).hexdigest()[:16]}"
               for name in (refs.VARIANTS_TSV, "han-ids.tsv")]
    lines = ["# 異寫字 among the pairs of kanji-variants.tsv, inferred from their components and stated by no source;",
             "# see scripts/build_kanji_yixie.py. differs: where a component stands (place) or how it is drawn (drawing).",
             *digests, "# rows: " + ", ".join(f"{kind} {count}" for kind, count in counts.items()),
             "\t".join(COLUMNS), *("\t".join(row) for row in found)]
    Path(TARGET).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(counts)


if __name__ == "__main__":
    main()
