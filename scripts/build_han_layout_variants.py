"""Build data/vocab/han-layout-variants.tsv: component-anchored layout alternations (構件易位, among the 異寫字) the variant graph attests.

Two written variant pairs whose Ideographic Description Sequences hold the same components in a
different arrangement attest a layout rewrite anchored on the moving or spanning component:
樵 (⿰木焦) and 𬋈 (⿱⿰木隹灬) attest `bottom_span_r` on 灬 (`⿰⬚⿱⬚灬↔⿱⿰⬚⬚灬`), and
默 (⿰黑犬) and 黙 (⿱⿰{68}犬灬) attest `bottom_span_l` on 灬 (`⿰⿱⬚灬⬚↔⿱⿰⬚⬚灬`).

Each candidate `(rule, anchor)` is kept once it has at least `han_component_variants.THRESHOLD`
attesting pairs and at least `han_component_variants.AGREEMENT` held-out agreement against the
written pairs of `data/vocab/kanji-variants.tsv`.

    .venv/bin/python scripts/build_han_layout_variants.py
    .venv/bin/python scripts/build_han_layout_variants.py --out /tmp/layout.tsv
"""

from __future__ import annotations

import argparse
from pathlib import Path

from glyph_atlas import han_component_variants as hcv
from glyph_atlas import han_components as hc
from glyph_atlas import han_layout_variants as hlv
from glyph_atlas import refs

ROOT = Path(__file__).resolve().parents[1]
VOCAB = ROOT / "data" / "vocab"
TARGET = VOCAB / "han-layout-variants.tsv"
FEEDS = (
    ("han-ids.tsv", frozenset({"babelstone-ids"})),
    ("kanji-variants.tsv", None),
    ("han-component-forms.tsv", frozenset({"unicode-ucd"})),
)
COLUMNS = ("rule", "anchor", "a", "b", "count", "predicted", "agreed", "pairs")


def feed_header(stated: set[str]) -> list[str]:
    lines: list[str] = []
    for name, read_for in FEEDS:
        cited = stated if read_for is None else read_for
        for line in (VOCAB / name).read_text(encoding="utf-8").splitlines():
            if not line.startswith("#"):
                break
            if not line.startswith(("# source ", "#   ")):
                continue
            identifier = line.removeprefix("# source ").removeprefix("#   ").split(":", 1)[0]
            if cited is not None and identifier not in cited:
                continue
            if line not in lines:
                lines.append(line)
    return lines


def header(rows: list[tuple]) -> list[str]:
    stated = {source for row in rows for pair in row[7].split(" ") for source in pair.split("=", 1)[1].split("+")}
    return [
        (
            "# Component-anchored layout alternations (異寫字 / IDS tree rotations) two written variant "
            "pairs attest, each with the pairs behind it and their sources; see "
            "scripts/build_han_layout_variants.py."
        ),
        *feed_header(stated),
        (
            f"# threshold: {hcv.THRESHOLD} distinct attesting pairs; agreement: at least "
            f"{hcv.AGREEMENT:.0%} of held-out predicted encoded pairs must be written pairs of the graph."
        ),
        "# columns: " + ", ".join(COLUMNS),
        f"# rows: {len(rows)}",
    ]


def attested_pairs() -> dict[tuple[str, str], set[str]]:
    pairs: dict[tuple[str, str], set[str]] = {}
    for edge in refs.variant_edges():
        if edge["written"] and edge["a"] != edge["b"]:
            pair = tuple(sorted((edge["a"], edge["b"]), key=ord))
            pairs.setdefault(pair, set()).add(edge["source"])
    return pairs


def format_pairs(pairs: tuple[tuple[str, str, tuple[str, ...]], ...]) -> str:
    return " ".join(f"{a}:{b}={'+'.join(sources)}" for a, b, sources in pairs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=TARGET)
    args = parser.parse_args()

    desc = hcv.Descriptions({row[1]: row[2].split(" ") for row in hc.read_rows("han-ids.tsv")}, hc.unified())
    pairs = attested_pairs()
    attested, predicted = hlv.attest(desc, ((a, b, sorted(sources)) for (a, b), sources in pairs.items()))
    kept = hlv.agreeing(attested, predicted, set(pairs))
    rows = [
        (item.rule, item.anchor, item.a, item.b, item.count, item.predicted, item.agreed, format_pairs(item.pairs))
        for item in kept
    ]
    lines = [*header(rows), "\t".join(COLUMNS), *("\t".join(map(str, row)) for row in rows)]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} layout alternation rules to {args.out}")


if __name__ == "__main__":
    main()
