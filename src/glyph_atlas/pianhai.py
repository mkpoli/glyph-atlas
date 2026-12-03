"""《改併五音類聚四聲篇海》 headword stream reader for the Tencent Docs 《篇海字头索引》 export.

Reads `headwords.csv` (exported by `scripts/collect_pianhai_index.py` from Tencent Docs `DQm5tZUJtdEJST2ta`)
into an ordered stream of headword entries for `scripts/cut_stream_headwords.py`.

Each row has a headword (a single Unicode character, `X{IDS}` where the printed form differs from `X`,
or a pure IDS / curve description for an unencoded form), an optional fanqie/gloss, volume, radical,
stroke count, edition-variant flag (`异文`: `a` primary, `b` alternate edition reading for the same slot),
and `edition-page-index` coordinates (`成-37b-1`, `至-19a-1`, `日-36a-1`, ...).
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

#: Chinese volume numerals to ASCII volume strings.
_VOLUMES = {
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9", "十": "10",
    "十一": "11", "十二": "12", "十三": "13", "十四": "14", "十五": "15",
}
#: IDS operators (U+2FF0..U+2FFF) and curve-glyph marker `#`.
_IDS = re.compile(r"[\u2ff0-\u2fff#]")
#: Headword with an explicit printed-shape note, e.g. `鈌{⿰金𡗒}` or `𤞠{𤞠T}`.
_BRACED = re.compile(r"^(.)\{([^}]+)\}$")
#: Cross-edition parenthetical gloss notes, e.g. `(...[泰]; ...[日])`.
_EDITION_NOTE = re.compile(r"\([^()]*\[[^\]]+\][^()]*\)")
#: Modern punctuation not printed in the woodblock gloss.
_UNPRINTED = re.compile(r"[，。、；：？！《》「」『』〔〕（）()\[\]【】〈〉\s*/<>…·;]")
#: Edition coordinate token, e.g. `至-19a-8`.
_COORD = re.compile(r"([\u4e00-\u9fff]+)-(\d+[ab]?)-(\d+)")
#: Median gloss length of annotated entries in the table, used when `义项` is not yet transcribed.
DEFAULT_GLOSS = 6


@dataclass(frozen=True)
class PianhaiEntry:
    """One printed headword slot in 《改併五音類聚四聲篇海》."""

    entry_id: str
    volume: str
    char: str
    gloss: int
    encoded: bool
    meta: dict[str, str]


def parse_headword(raw: str) -> tuple[str, bool, str | None]:
    """Return `(char_or_raw, encoded, shape_note)` from a headword cell.

    A single non-IDS character is `encoded=True`. A `X{note}` form keeps `X` as the headword
    with `shape_note` recorded in metadata. Pure IDS or curve descriptions are kept in the stream
    as `encoded=False` so tape spacing stays accurate without labelling them as single code points.
    """
    text = raw.strip()
    if not text:
        return "", False, None
    m = _BRACED.match(text)
    if m:
        char, note = m.group(1), m.group(2)
        return char, not bool(_IDS.search(char)), note
    if len(text) == 1 and not _IDS.search(text):
        return text, True, None
    return text, False, None


def _ids_char_count(text: str) -> int:
    """Approximate printed character count of a gloss that may contain inline IDS trees."""
    # Collapse each maximal IDS run (operators + operands) roughly into 1 character per tree.
    # For an IDS tree with k binary ops (⿰⿱⿲⿳...) and operands, count = total_chars - sum(arity).
    total = 0
    skip = 0
    for ch in text:
        cp = ord(ch)
        if 0x2FF0 <= cp <= 0x2FFF:
            # Binary operators add 1 extra operand beyond the tree itself; ternary (⿲, ⿳) add 2;
            # unary (⿾, ⿿) add 0.
            if ch in ("\u2ff2", "\u2ff3"):
                skip += 2
            elif ch in ("\u2ffe", "\u2fff"):
                skip += 0
            else:
                skip += 1
        else:
            if skip > 0:
                skip -= 1
            else:
                total += 1
    return total


def gloss_length(gloss: str, fanqie: str = "") -> int:
    """Estimated printed small-character count for a headword's gloss."""
    source = gloss.strip() or fanqie.strip()
    if not source:
        return DEFAULT_GLOSS
    cleaned = _EDITION_NOTE.sub("", source)
    cleaned = _UNPRINTED.sub("", cleaned)
    if not cleaned:
        return DEFAULT_GLOSS
    return max(1, _ids_char_count(cleaned))


def _resolve_table(table: Path) -> Path:
    if table.is_file():
        return table
    candidate = table / "headwords.csv"
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"no headwords.csv in {table}")


def read_entries(table: Path, edition: str | None = None) -> list[PianhaiEntry]:
    """Read `headwords.csv` into an ordered list of printed headword slots.

    `edition` is an optional short edition code from the sheet (`成`, `至`, `日`, `泰`).
    Rows marked `异文 == 'b'` represent an alternate edition reading for the preceding `a` slot:
    when `edition` matches a coordinate on the `b` row, it replaces the preceding slot; otherwise
    it is skipped so the stream has one entry per printed headword.
    """
    path = _resolve_table(table)
    out: list[PianhaiEntry] = []
    last_vol = "2"
    last_radical = ""

    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)  # header
        for row_num, row in enumerate(reader, 1):
            if len(row) < 2:
                continue
            head_raw = row[1].strip()
            if not head_raw:
                continue
            fanqie = row[2].strip() if len(row) > 2 else ""
            gloss_raw = row[3].strip() if len(row) > 3 else ""
            vol_raw = row[4].strip() if len(row) > 4 else ""
            radical = row[5].strip() if len(row) > 5 else ""
            strokes = row[6].strip() if len(row) > 6 else ""
            yiwen = row[8].strip() if len(row) > 8 else ""
            source_mark = row[9].strip() if len(row) > 9 else ""
            related = row[10].strip() if len(row) > 10 else ""
            coords = [c.strip() for c in row[13:] if c.strip()]
            ed_map = {m.group(1): m.group(0) for c in coords for m in _COORD.finditer(c)}

            vol = _VOLUMES.get(vol_raw, vol_raw) if vol_raw else last_vol
            if vol:
                last_vol = vol
            if radical:
                last_radical = radical

            char, encoded, shape_note = parse_headword(head_raw)
            meta: dict[str, str] = {
                "row": str(row_num),
                "volume": vol,
                "radical": radical or last_radical,
            }
            if strokes:
                meta["strokes"] = strokes
            if fanqie:
                meta["反切"] = fanqie
            if source_mark:
                meta["引书符号"] = source_mark
            if related:
                meta["关联字"] = related
            if shape_note:
                meta["shape_ids"] = shape_note
            if ed_map:
                meta["editions"] = ",".join(ed_map.values())

            entry = PianhaiEntry(
                entry_id=f"r{row_num:05d}",
                volume=vol,
                char=char,
                gloss=gloss_length(gloss_raw, fanqie),
                encoded=encoded,
                meta=meta,
            )

            if yiwen and yiwen != "a":
                if edition and out and (
                    edition in ed_map
                    or f"[{edition}]" in gloss_raw
                    or f"[{edition}]" in fanqie
                ):
                    out[-1] = entry
                continue
            out.append(entry)

    return out
