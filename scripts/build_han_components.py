"""Build the component tables that let a search name a character by its parts (水骨 or 氵骨 finds 滑).

`data/vocab/han-ids.tsv`, one row per ideograph: its Ideographic Description Sequences from BabelStone's
IDS.TXT, every alternative the file gives, each with the source regions it describes (`⿰氵骨(GHTJKPV)`).
The maintainer's `*` notes on unifications and earlier sequences are left out.
Unencoded components keep BabelStone's numbers (`{108}`) and an unrepresentable one stays `？`.

`data/vocab/han-component-forms.tsv`, one row per component form that stands for another character:

`unified`   the CJK Radicals Supplement or Kangxi Radicals character and the unified ideograph Unicode
            names as its equivalent (EquivalentUnifiedIdeograph.txt: ⺡ is 氵, ⺼ is 肉)
`radical`   a radical's variant form and the radical it writes (cjkvi radical-variants.txt, tags
            radical-variant and radical-variant-simplified: 氵 is 水, 扌 is 手, 钅 is 金). A variant
            that is itself one of the 214 radicals keeps its own identity: 月 writes 肉 on the left of a
            character, and it is also the moon radical, so it is not listed as 肉.

    uv sync --extra data
    .venv/bin/python scripts/build_han_components.py

`data/vocab/han-component-ucv.tsv`, one row per entry of the IRG's lists of unifiable and non-unifiable
component variations (IWDS `iwds.xml`): the entry's number, its list, its level and the component
shapes it names (戶 户 戸), each a character or a description, with ⬚ for any component, and the
characters it lists as encoded apart all the same (丷八).

`data/vocab/han-component-ucv-unified.tsv`, one row per entry that lists characters in which the
variation is unified (UCV 186 東 柬: 欄 煉 練). A level 2 entry holds only in such characters.

Downloads are cached under `cache/components/`. IDS.TXT is not versioned upstream, so its own `File Date`
header and the file's digest go into the table header; `--refresh` fetches everything again.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from glyph_atlas.han_components import TOKEN, _parse
from glyph_atlas.net import download
from glyph_atlas.representation import described

ROOT = Path(__file__).resolve().parents[1]
VOCAB = ROOT / "data" / "vocab"
SOURCES = ROOT / "data" / "sources"

IDS_URL = "https://www.babelstone.co.uk/CJK/IDS.TXT"
YI_BAI_IDS_REVISION = "da1e9f8a09e2ec8faaf176bac99203f978282041"
YI_BAI_IDS_URL = f"https://raw.githubusercontent.com/yi-bai/ids/{YI_BAI_IDS_REVISION}/ids_lv1.txt"
YI_BAI_IDS_SHA256 = "51f78d7d84f52fd73e5bc155c2239b737c58ce627d446894a809f1a36547ae18"
UNICODE_VERSION = "18.0.0"
EQUIVALENT_URL = f"https://www.unicode.org/Public/{UNICODE_VERSION}/ucd/EquivalentUnifiedIdeograph.txt"
CJKVI_REVISION = "e4f1da248c9737a243f9930b5dc497cef5d5ae16"
RADICALS_URL = f"https://raw.githubusercontent.com/cjkvi/cjkvi-variants/{CJKVI_REVISION}/radical-variants.txt"
RADICAL_TAGS = {"cjkvi/radical-variant", "cjkvi/radical-variant-simplified"}
IWDS_REVISION = "8302302d615ff1c1f60ae335b118b10060be0ed4"
IWDS_URL = f"https://raw.githubusercontent.com/yi-bai/iwds/{IWDS_REVISION}/iwds.xml"
IWDS_SHA256 = "886b426ea3d1d329749e02b32cccd5082d31d6cf1b996ea37bdae5ac593ca491"

SEQUENCE = re.compile(r"^\^(?P<ids>[^$]+)\$(?:\((?P<regions>[^)]*)\))?$")
YI_BAI_REGIONS = frozenset("GHTJKPVSUBM")
YI_BAI_TRAILING_TAG = re.compile(r"\(([^()]*)\)$")
YI_BAI_LEADING_LABEL = re.compile(r"^\{[^}]+\}")
YI_BAI_BRACKET_HINT = re.compile(r"\[[^\]]*\]")
YI_BAI_STROKE_CHAIN = re.compile(r"#\([^)]*\)")


def _clean_yi_bai_sequence(raw: str) -> str | None:
    """Convert one zi.tools/yi-bai IDS segment into a BabelStone-compatible IDS with optional region tag."""
    text = raw.strip()
    if not text or text.startswith("#"):
        return None
    regions = ""
    if match := YI_BAI_TRAILING_TAG.search(text):
        tags = [tok.strip() for tok in match.group(1).split(",")]
        letters = "".join(dict.fromkeys(ch for tok in tags if len(tok) == 1 and tok in YI_BAI_REGIONS for ch in tok))
        regions = letters
        text = text[:match.start()]
    text = YI_BAI_LEADING_LABEL.sub("", text)
    text = YI_BAI_BRACKET_HINT.sub("", text)
    text = YI_BAI_STROKE_CHAIN.sub("？", text)
    if not text or any(ch in text for ch in "#[]{}@();"):
        return None
    tokens = TOKEN.findall(text)
    if not tokens:
        return None
    try:
        _, end = _parse(tokens, 0)
    except (IndexError, ValueError):
        return None
    if end != len(tokens) or not described(text):
        return None
    return text + (f"({regions})" if regions else "")


CJK_IDEOGRAPH_RANGES = (
    (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
    (0x20000, 0x2A6DF), (0x2A700, 0x2B73F), (0x2B740, 0x2B81F),
    (0x2B820, 0x2CEAF), (0x2CEB0, 0x2EBEF), (0x2EBF0, 0x2EE5F),
    (0x2F800, 0x2FA1F), (0x30000, 0x3134F), (0x31350, 0x323AF),
    (0x323B0, 0x3347F),
)


def _is_cjk_ideograph(char: str) -> bool:
    code = ord(char)
    return any(lo <= code <= hi for lo, hi in CJK_IDEOGRAPH_RANGES)


def yi_bai_ids_rows(text: str, existing: set[str]) -> list[tuple[str, str, str]]:
    """(code point, character, sequences) for CJK ideographs in yi-bai/ids absent from `existing`."""
    rows = []
    for line in text.lstrip("\ufeff").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.rstrip("\r").split("\t")
        if len(parts) < 2:
            continue
        char = parts[0]
        if len(char) != 1 or char in existing or not _is_cjk_ideograph(char):
            continue
        written: list[str] = []
        seen: set[str] = set()
        for alt in parts[1:]:
            for segment in alt.split(";"):
                cleaned = _clean_yi_bai_sequence(segment)
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    written.append(cleaned)
        if written:
            rows.append((f"U+{ord(char):04X}", char, " ".join(written)))
    rows.sort(key=lambda row: ord(row[1]))
    return rows


def ids_rows(text: str) -> list[tuple[str, str, str]]:
    """(code point, character, sequences) for every ideograph in IDS.TXT, in file order."""
    rows = []
    for line in text.lstrip("﻿").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        code_point, char, *sequences = line.rstrip("\r").split("\t")
        written = []
        for sequence in sequences:
            if sequence.startswith("*"):
                # The maintainer's notes on unifications and earlier sequences, not a description.
                continue
            match = SEQUENCE.match(sequence.strip())
            if not match:
                raise ValueError(f"unreadable IDS for {code_point}: {sequence!r}")
            regions = match["regions"]
            written.append(match["ids"] + (f"({regions})" if regions else ""))
        if f"U+{ord(char):04X}" != code_point:
            raise ValueError(f"{code_point} is written {char!r}")
        rows.append((code_point, char, " ".join(written)))
    return rows


def file_date(text: str) -> str:
    match = re.search(r"^# File Date: (\S+)", text.lstrip("﻿"), re.MULTILINE)
    if not match:
        raise ValueError("IDS.TXT has no File Date header")
    return match[1]


def unified_forms(text: str) -> list[tuple[str, str, str, str]]:
    """(form, character, source, detail) for each radical Unicode maps to a unified ideograph, and for
    each Kangxi Radicals character, whose compatibility decomposition names it."""
    rows = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        form, unified = (part.strip() for part in line.split(";"))
        firsts = [int(value, 16) for value in form.split("..")]
        for code in range(firsts[0], firsts[-1] + 1):
            rows.append((chr(code), chr(int(unified, 16)), "unicode-ucd", "EquivalentUnifiedIdeograph"))
    for code in range(0x2F00, 0x2FD6):
        unified = unicodedata.normalize("NFKC", chr(code))
        if unified != chr(code):
            rows.append((chr(code), unified, "unicode-ucd", "Kangxi Radicals decomposition"))
    return rows


def radical_forms(text: str) -> list[tuple[str, str, str, str]]:
    rows = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        proper, tag, variant, *position = line.split(",")
        if tag in RADICAL_TAGS:
            rows.append(
                (
                    variant,
                    proper,
                    "cjkvi-variants",
                    tag.split("/", 1)[1] + (f" {position[0]}" if position else ""),
                )
            )
    return rows


def component_forms(unified: list, radical: list) -> list[tuple[str, str, str, str]]:
    """Every form row, less the variants that are themselves radicals (月 for 肉); first row per form wins."""
    radicals = {unicodedata.normalize("NFKC", chr(code)) for code in range(0x2F00, 0x2FD6)}
    seen: dict[str, tuple] = {}
    for row in unified + [row for row in radical if row[0] not in radicals]:
        if row[0] != row[1]:
            seen.setdefault(row[0], row)
    return sorted(seen.values(), key=lambda row: (row[0], row[1]))


def ucv_rows(text: str) -> list[tuple[str, str, str, str, str]]:
    """(entry, list, level, components, disunified) for every entry of the IWDS file, in its order.

    `<components>` writes an entry's shapes one after another; each is cut where its description
    ends (`⿱宀丯⿱宀丰` is two shapes, `戶户戸` three). `<disunified>` lists the characters encoded
    apart although they differ by the variation, a group to a comma; its chart marks are dropped.
    """
    rows = []
    for entry in ET.fromstring(text).iter("entry"):
        tokens = TOKEN.findall("".join((entry.findtext("components") or "").split()))
        shapes, at = [], 0
        while at < len(tokens):
            _, end = _parse(tokens, at)
            shapes.append("".join(tokens[at:end]))
            at = end
        apart = [re.sub(r"[\s*$#…]", "", group) for group in (entry.findtext("disunified") or "").split(",")]
        rows.append((entry.get("id", ""), entry.get("kind", ""), entry.get("level", ""), " ".join(shapes),
                     " ".join(group for group in apart if group)))
    return rows


def ucv_unified(text: str) -> list[tuple[str, str]]:
    """(entry, characters) for every entry of the IWDS file whose `<unified>` lists characters, in its
    order; the file's marks (`$`, `*`, `…`) are dropped."""
    rows = []
    for entry in ET.fromstring(text).iter("entry"):
        chars = re.sub(r"[\s*$#…,]", "", entry.findtext("unified") or "")
        if chars:
            rows.append((entry.get("id", ""), chars))
    return rows


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def header(title: str, identifiers: list[str], lines: list[str]) -> list[str]:
    out = [f"# {title}; see scripts/build_han_components.py."]
    for identifier in identifiers:
        record = yaml.safe_load((SOURCES / f"{identifier}.yaml").read_text(encoding="utf-8"))
        out.append(
            f"# source {identifier}: {record['name']}; {record['licence']} ({record['licence_evidence']}); "
            f"{record['attribution']}"
        )
    return out + lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=ROOT / "cache")
    parser.add_argument("--out", type=Path, default=VOCAB)
    parser.add_argument("--refresh", action="store_true", help="download again even when cached")
    args = parser.parse_args(argv)
    cache = args.cache / "components"

    def fetch(url: str, dest: Path) -> Path:
        return download(url, dest, expected="text", refresh=args.refresh, timeout=300)

    ids_path = fetch(IDS_URL, cache / "IDS.TXT")
    yi_bai_path = fetch(YI_BAI_IDS_URL, cache / "yi-bai-ids" / YI_BAI_IDS_REVISION / "ids_lv1.txt")
    if hashlib.sha256(yi_bai_path.read_bytes()).hexdigest() != YI_BAI_IDS_SHA256:
        raise ValueError(f"{yi_bai_path} is not the pinned yi-bai ids_lv1.txt")
    equivalent_path = fetch(EQUIVALENT_URL, cache / UNICODE_VERSION / "EquivalentUnifiedIdeograph.txt")
    radicals_path = fetch(RADICALS_URL, cache / "cjkvi" / "radical-variants.txt")
    iwds_path = fetch(IWDS_URL, cache / "iwds" / IWDS_REVISION / "iwds.xml")
    if hashlib.sha256(iwds_path.read_bytes()).hexdigest() != IWDS_SHA256:
        raise ValueError(f"{iwds_path} is not the pinned iwds.xml")

    ids_text = ids_path.read_text(encoding="utf-8")
    babel_rows = ids_rows(ids_text)
    yi_bai_rows = yi_bai_ids_rows(yi_bai_path.read_text(encoding="utf-8"), {row[1] for row in babel_rows})
    rows = babel_rows + yi_bai_rows
    forms = component_forms(
        unified_forms(equivalent_path.read_text(encoding="utf-8")),
        radical_forms(radicals_path.read_text(encoding="utf-8")),
    )

    args.out.mkdir(parents=True, exist_ok=True)
    ids_lines = header(
        "Ideographic Description Sequences, one row per ideograph",
        ["babelstone-ids", "yi-bai-ids"],
        [
            f"#   babelstone-ids: {IDS_URL}, File Date {file_date(ids_text)}, sha256:{digest(ids_path)}",
            f"#   yi-bai-ids: {YI_BAI_IDS_URL} sha256:{YI_BAI_IDS_SHA256[:16]} ({len(yi_bai_rows)} supplemental rows)",
            (
                "# sequences: space-separated, each with the source regions it describes; {n} is BabelStone's "
                "unencoded component n, ？ an unrepresentable one."
            ),
            "# columns: code_point, char, sequences",
            f"# rows: {len(rows)}",
            "code_point\tchar\tsequences",
        ],
    )
    (args.out / "han-ids.tsv").write_text(
        "\n".join(ids_lines + ["\t".join(row) for row in rows]) + "\n", encoding="utf-8"
    )
    form_lines = header(
        "Component forms that stand for another character",
        ["unicode-ucd", "cjkvi-variants"],
        [
            f"#   unicode-ucd: {EQUIVALENT_URL} sha256:{digest(equivalent_path)}; Kangxi Radicals by NFKC",
            f"#   cjkvi-variants: {RADICALS_URL}",
            "# columns: form, char, source, detail",
            f"# rows: {len(forms)}",
            "form\tchar\tsource\tdetail",
        ],
    )
    (args.out / "han-component-forms.tsv").write_text(
        "\n".join(form_lines + ["\t".join(row) for row in forms]) + "\n", encoding="utf-8"
    )
    variations = ucv_rows(iwds_path.read_text(encoding="utf-8"))
    ucv_lines = header(
        "Component variations the IRG lists as unifiable or not unifiable",
        ["iwds"],
        [
            f"#   iwds: {IWDS_URL} sha256:{IWDS_SHA256[:16]}",
            "# components: space-separated shapes, each a character or a description; ⬚ is any component.",
            "# disunified: space-separated groups of characters encoded apart although they differ by the variation.",
            "# columns: entry, list, level, components, disunified",
            f"# rows: {len(variations)}",
            "entry\tlist\tlevel\tcomponents\tdisunified",
        ],
    )
    (args.out / "han-component-ucv.tsv").write_text(
        "\n".join(ucv_lines + ["\t".join(row) for row in variations]) + "\n", encoding="utf-8"
    )
    listed = ucv_unified(iwds_path.read_text(encoding="utf-8"))
    unified_lines = header(
        "Characters in which the IRG unifies a component variation",
        ["iwds"],
        [
            f"#   iwds: {IWDS_URL} sha256:{IWDS_SHA256[:16]}",
            "# chars: the characters the entry lists as unified, one after another.",
            "# columns: entry, chars",
            f"# rows: {len(listed)}",
            "entry\tchars",
        ],
    )
    (args.out / "han-component-ucv-unified.tsv").write_text(
        "\n".join(unified_lines + ["\t".join(row) for row in listed]) + "\n", encoding="utf-8"
    )
    print(f"{len(rows)} ideographs, {len(forms)} component forms, {len(variations)} variations -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
