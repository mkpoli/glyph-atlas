"""Write what stands for a grapheme (字種): its 旧字体, its head, its most frequent attested member
shapes up to 3 display characters, and its 简体字, each once (圖図图, 國国圀, 殺𢁛杀, は𛂞𛂦).

The 旧字体 is the older form the 常用漢字表 (2010) prints beside the head, as 仮（假）. Its pairs are the
`joyo/variant` edges of `data/vocab/kanji-variants.tsv`, which CJKVI names 異体字（常用漢字表）, and they are
those of the 文化庁 index of the table (`joyo-2010` in `graphemes.yaml`). A pair whose older form is of another
grapheme (弁 辨) gives none, as the two are counted apart, and neither does a compatibility ideograph.

The 简体字 is a character of the same grapheme that the 通用规范汉字表 (2013) lists and that Unihan gives as the
simplified form of another of its characters (kSimplifiedVariant and kTraditionalVariant, the `simplified`
edges of source `unihan`), the first in the table's order where there are more (线 before 缐). There is none
where the table lists the head too (确), nor where the simplified form it lists of the head or of the 旧字体 is
of another grapheme (豊 豐: 丰; 発 發: 发): a 简体字 left in the grapheme is then some other member's.

A head the 常用漢字表 prints no older form of stands after the character Unihan simplifies to the 简体字 instead,
where the head is neither that character nor another that simplifies in the grapheme (線): 彎弯, whose head is
the 简体字, and 壺壷壶. One of the same 構形 as the head (`glyph_atlas.structures`: 說 説, 稅 税) differs from it by
a near-identical glyph, and is not added.

When a grapheme's base label has fewer than 3 characters, the most frequent attested member forms from
`data/vocab/grapheme-label-counts.tsv` (same grapheme, single NFC code point, covered by bundled or
system fonts — including registered drawn forms and Small Seal) supplement it up to 3 characters, placed
before any trailing 简体字. Non-seal forms with a distinct 構形 fill first, then non-seal forms sharing a
構形, then Small Seal forms. A grapheme keeps its head as its key, address and place in a list: the label
is what it is shown as.

    uv run scripts/build_grapheme_labels.py [--unihan cache/variants/18.0.0/Unihan.zip] [--fetch-counts | --counts counts.json]

Writes `apps/cloudflare/src/graphemeLabels.json` (each head with its label) and
`apps/cloudflare/src/graphemeLabelSimplified.json` (the set of trailing 简体字 characters), which the
Worker and the review app read. `--unihan` first writes `data/vocab/tongyong-guifan.tsv`, and
`--fetch-counts` / `--counts` first writes `data/vocab/grapheme-label-counts.tsv`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
import urllib.request
import zipfile
from collections import defaultdict
from functools import cache
from pathlib import Path

import yaml

from glyph_atlas import refs, structures

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ROOT / "data" / "vocab" / "kanji-variants.tsv"
TONGYONG = ROOT / "data" / "vocab" / "tongyong-guifan.tsv"
COUNTS = ROOT / "data" / "vocab" / "grapheme-label-counts.tsv"
DRAWN_FORMS = ROOT / "data" / "vocab" / "drawn-forms.yaml"
UNIHAN = ROOT / "data" / "sources" / "unihan.yaml"
LABELS = ROOT / "apps" / "cloudflare" / "src" / "graphemeLabels.json"
SIMPLIFIED_LABELS = ROOT / "apps" / "cloudflare" / "src" / "graphemeLabelSimplified.json"

#: Live endpoint returning `[label, grapheme_code_point, collected, corpus, ...]` rows.
LIVE_COUNTS_URL = "https://glyphatlas.org/atlas/graphemes/counts"
#: Target display length (in IVS-aware character clusters) for supplemented grapheme labels.
TARGET_SIZE = 3
#: The file `unihan.yaml` describes, as `ids-parts.yaml` records it too.
UNIHAN_SHA256 = "4c93ea9c1f636451729a840978f1667a53886af37ba854fdcce109721c63d43e"
#: The characters of the 通用规范汉字表.
TONGYONG_SIZE = 8105
#: Bundled historic kana ranges covered by `GenZuiSans-Kana.woff2` (matches `ReferenceGlyph.svelte`).
BUNDLED_KANA_RANGES = (
    (0x1AFF0, 0x1AFF3),
    (0x1AFF5, 0x1AFFB),
    (0x1AFFD, 0x1AFFE),
    (0x1B000, 0x1B128),
    (0x1B132, 0x1B132),
    (0x1B150, 0x1B152),
    (0x1B155, 0x1B155),
    (0x1B164, 0x1B168),
)
#: Grapheme heads whose canonical display form is a registered IVS figure rather than the bare character
#: (which Noto CJK JP draws in its Japanese shinjitai shape): 器 U+5668 is drawn ⿳吅大吅 under JP,
#: whereas the canonical grapheme form is 器󠄃 (U+5668 U+E0103, MJ030252, ⿳吅犬吅).
CANONICAL_LABELS: dict[str, str] = {
    "器": "器\U000E0103",
}


def label_clusters(text: str) -> list[str]:
    """Split a grapheme label into display units, keeping any IVS with its base."""
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if out and 0xE0100 <= cp <= 0xE01EF:
            out[-1] += ch
        else:
            out.append(ch)
    return out


@cache
def drawn_form_chars() -> frozenset[str]:
    """Registered drawn-form characters from `data/vocab/drawn-forms.yaml` (rendered in the site's drawn-forms font)."""
    if not DRAWN_FORMS.exists():
        return frozenset()
    data = yaml.safe_load(DRAWN_FORMS.read_text(encoding="utf-8")) or {}
    return frozenset(refs.to_char(cp) for cp in (data.get("forms") or {}) if refs.to_char(cp))


def is_small_seal(char: str) -> bool:
    """Whether `char` is a Small Seal character (U+3D000–U+3FFFF, rendered in Sealie)."""
    return len(char) == 1 and 0x3D000 <= ord(char) <= 0x3FFFF


def is_eligible_supplement(char: str) -> bool:
    """Whether `char` can supplement a grapheme label (single NFC covered character, including Small Seal and registered drawn forms)."""
    if len(char) != 1 or unicodedata.normalize("NFC", char) != char:
        return False
    cp = ord(char)
    # Exclude unregistered Private Use Areas (keep registered drawn forms that ship in the site's own font).
    if (0xE000 <= cp <= 0xF8FF or cp >= 0xF0000) and char not in drawn_form_chars():
        return False
    # Exclude historic kana outside the bundled GenZuiSans-Kana cmap so labels never fall back to code points.
    if 0x1AFF0 <= cp <= 0x1B1FF and not any(lo <= cp <= hi for lo, hi in BUNDLED_KANA_RANGES):
        return False
    return True


def tongyong_table(archive: Path) -> str:
    """The 通用规范汉字表 in Unihan's archive, as `data/vocab/tongyong-guifan.tsv` holds it."""
    if (found := hashlib.sha256(archive.read_bytes()).hexdigest()) != UNIHAN_SHA256:
        raise SystemExit(f"{archive}: sha256 {found}, not the {UNIHAN_SHA256} of Unihan 18.0.0")
    positions: dict[int, str] = {}
    with zipfile.ZipFile(archive) as files:
        for line in files.read("Unihan_OtherMappings.txt").decode("utf-8").splitlines():
            cells = line.split("\t")
            if len(cells) == 3 and cells[1] == "kTGH":
                year, position = cells[2].split(":")
                if year != "2013" or int(position) in positions:
                    raise SystemExit(f"{cells[0]}: kTGH {cells[2]}")
                positions[int(position)] = chr(int(cells[0].removeprefix("U+"), 16))
    if sorted(positions) != list(range(1, TONGYONG_SIZE + 1)):
        raise SystemExit(f"kTGH numbers {len(positions)} characters, not 1 to {TONGYONG_SIZE}")
    record = yaml.safe_load(UNIHAN.read_text(encoding="utf-8"))
    origin = f"{record['name'].partition(',')[0]} {record['version']}, kTGH (Unihan_OtherMappings.txt, `2013:<position>`)"
    header = [
        "# The 通用规范汉字表 (2013): its 8,105 characters by their number in it; see scripts/build_grapheme_labels.py.",
        f"# source unihan: {origin}; {record['licence']} ({record['licence_evidence']}); {record['attribution']}",
        f"#   {record['access']['zip']} sha256:{UNIHAN_SHA256[:16]}",
        "position\tcode_point\tchar",
    ]
    rows = [f"{position}\t{refs.to_code_point(char)}\t{char}" for position, char in sorted(positions.items())]
    return "\n".join([*header, *rows]) + "\n"


def tongyong() -> dict[str, int]:
    """The characters of the 通用规范汉字表, each with its number in it."""
    rows = [line.split("\t") for line in TONGYONG.read_text(encoding="utf-8").splitlines() if line[:1].isdigit()]
    return {char: int(position) for position, _, char in rows}


def edges() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The 常用漢字表's pairs, each 新字体 with a 旧字体 it prints beside it, and Unihan's, each character with
    a simplified form of it."""
    joyo, simplified = set(), set()
    for line in VARIANTS.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        a, b, relation, source, detail = line.split("\t")
        if relation == "simplified" and source == "unihan":
            simplified.add((a, b))
        if "joyo/variant" in detail:
            for edge in detail.split(" | "):
                named, _, kind = edge.partition(" ")
                if kind == "joyo/variant":
                    new, old = named.split("→")
                    joyo.add((new, old))
    return sorted(joyo), sorted(simplified)


def grapheme(char: str) -> str:
    """The head of the grapheme a character is of."""
    key = refs.grapheme(refs.to_code_point(char))
    return refs.to_char(key) if key else char


def older_forms(joyo: list[tuple[str, str]]) -> dict[str, str]:
    """Each head the 常用漢字表 prints an older form of, in the same grapheme, with that form."""
    out: dict[str, str] = {}
    for new, old in joyo:
        if unicodedata.normalize("NFC", old) != old or not (grapheme(new) == grapheme(old) == new):
            continue
        if new in out:
            raise SystemExit(f"{new}: two older forms in its grapheme, {out[new]} and {old}")
        out[new] = old
    return out


def counts_table(items: list[list]) -> str:
    """Build `data/vocab/grapheme-label-counts.tsv` from `/atlas/graphemes/counts` rows."""
    by_head: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in items:
        label, grapheme_cp, collected, corpus = row[0], row[1], int(row[2]), int(row[3])
        total = collected + corpus
        if total <= 0 or not is_eligible_supplement(label):
            continue
        head = refs.to_char(grapheme_cp)
        if not head or len(head) != 1 or grapheme(label) != head:
            continue
        by_head[head][label] += total
    lines = [
        "# Attested member-form counts per grapheme head from /atlas/graphemes/counts; see scripts/build_grapheme_labels.py.",
        "head\tchar\tcount",
    ]
    for head in sorted(by_head, key=ord):
        members = by_head[head]
        if len(members) < 2 and head in members:
            continue
        ranked = sorted(members.items(), key=lambda kv: (-kv[1], ord(kv[0])))
        for char, count in ranked:
            lines.append(f"{head}\t{char}\t{count}")
    return "\n".join(lines) + "\n"


def member_counts(path: Path = COUNTS) -> dict[str, list[tuple[str, int]]]:
    """Attested member counts per grapheme head from `data/vocab/grapheme-label-counts.tsv`."""
    if not path.exists():
        return {}
    by_head: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("head\t"):
            continue
        head, char, count = line.split("\t")
        by_head[head].append((char, int(count)))
    return by_head


def build_labels(counts: dict[str, list[tuple[str, int]]] | None = None) -> tuple[dict[str, str], str]:
    """Build `(labels, simplified_endings)` for every grapheme head whose label differs from its head."""
    joyo, pairs = edges()
    older, listed = older_forms(joyo), tongyong()
    simplified: dict[str, list[str]] = defaultdict(list)
    for char, simple in pairs:
        if simple in listed and simple != char:
            simplified[char].append(simple)
    within: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    for char, forms in simplified.items():
        for simple in forms:
            if (head := grapheme(char)) == grapheme(simple):
                within[head].append((listed[simple], simple, char))

    freq = member_counts() if counts is None else counts
    all_heads = older.keys() | within.keys() | CANONICAL_LABELS.keys() | freq.keys()
    out: dict[str, str] = {}
    simplified_endings: set[str] = set()

    for head in sorted(all_heads):
        old, found = older.get(head, ""), min(within.get(head, []), default=None)
        simple, full = found[1:] if found else ("", "")
        own = [form for char in (head, old) for form in simplified.get(char, [])]
        if simple != head and (head in listed or own and not any(grapheme(form) == head for form in own)):
            simple = full = ""
        if simplified.get(head) or full and structures.for_character(full) == structures.for_character(head):
            full = ""

        # Canonical IVS override replaces the bare head cluster (e.g., 器 -> 器󠄃).
        head_cluster = CANONICAL_LABELS.get(head, head)
        lead = [c for c in dict.fromkeys([old or full]) if c and c != head]
        tail = simple if simple and simple != head and simple not in lead else ""

        base_clusters = [*lead, head_cluster]
        used_chars = {head, *lead, *( [tail] if tail else [] )}
        used_structs = {s for c in used_chars if len(c) == 1 and (s := structures.for_character(c))}

        need = TARGET_SIZE - len(base_clusters) - (1 if tail else 0)
        supplements: list[str] = []
        if need > 0 and head in freq:
            eligible = [
                cand
                for cand, n in freq[head]
                if n > 0 and cand not in used_chars and is_eligible_supplement(cand) and grapheme(cand) == head
            ]
            # Fill in three passes: non-seal with distinct 構形, non-seal with shared 構形, then Small Seal.
            for allow_seal, require_distinct_struct in ((False, True), (False, False), (True, False)):
                for cand in eligible:
                    if len(supplements) >= need:
                        break
                    if cand in used_chars or is_small_seal(cand) != allow_seal:
                        continue
                    s = structures.for_character(cand)
                    if require_distinct_struct and s and s in used_structs:
                        continue
                    supplements.append(cand)
                    used_chars.add(cand)
                    if s:
                        used_structs.add(s)
                if len(supplements) >= need:
                    break

        final_clusters = [*base_clusters, *supplements, *([tail] if tail else [])]
        label = "".join(final_clusters)
        if label != head:
            out[head] = label
            if tail:
                simplified_endings.add(tail)

    return dict(sorted(out.items())), "".join(sorted(simplified_endings))


def labels(counts: dict[str, list[tuple[str, int]]] | None = None) -> dict[str, str]:
    """Each head that is not a grapheme's whole label, with the label, in code point order."""
    return build_labels(counts)[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--unihan", type=Path, help="Unihan.zip, to write data/vocab/tongyong-guifan.tsv from")
    parser.add_argument("--counts", type=Path, help="Local /atlas/graphemes/counts JSON file to refresh grapheme-label-counts.tsv")
    parser.add_argument("--fetch-counts", action="store_true", help=f"Fetch {LIVE_COUNTS_URL} to refresh grapheme-label-counts.tsv")
    args = parser.parse_args()
    if args.unihan:
        TONGYONG.write_text(tongyong_table(args.unihan), encoding="utf-8")
        print(f"wrote {TONGYONG.relative_to(ROOT)} ({TONGYONG_SIZE} characters)")
    if args.counts or args.fetch_counts:
        if args.counts:
            payload = json.loads(args.counts.read_text(encoding="utf-8"))
        else:
            req = urllib.request.Request(LIVE_COUNTS_URL, headers={"User-Agent": "glyph-atlas-build/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        COUNTS.write_text(counts_table(payload["items"]), encoding="utf-8")
        print(f"wrote {COUNTS.relative_to(ROOT)}")
    table, simplified = build_labels()
    LABELS.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    SIMPLIFIED_LABELS.write_text(json.dumps(simplified, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {LABELS.relative_to(ROOT)} ({len(table)} graphemes, {len(simplified)} simplified endings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
