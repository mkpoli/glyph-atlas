"""The IDS bot: every ideographic description in the community chat gets its rendered IDS Workshop card.

The bot is the Matrix account @idsbot:glyphatlas.org. It joins every public room of its homeserver
and follows the homeserver's sync stream; a message holding a description (⿱⿻韦丷吋) is
answered with the rendered PNG card from https://ids.mkpo.li/og/<description>.png uploaded as a
Matrix image (falling back to a link only if rendering or upload fails). The caption names what the
description already is: the encoded characters the IDS Workshop corpus gives it (⿰書史→「𭨡」U+2DA21) and the
records of https://rare.glyphatlas.org that it or those characters describe. Edits, its own messages
and messages that already link the Workshop are left alone.

The file uses the standard library only, so a copy of it runs on the chat server without the
project's environment:

    python3 ids_bot.py --token-file /etc/ids-bot/token --state /var/lib/ids-bot/state.json

The IDS Workshop corpus (`ids-corpus.json.gz`) is downloaded into ids.sqlite3 beside the state file and
renewed once it is a month old.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import http.client
import io
import json
import logging
import os
import re
import sqlite3
import struct
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

WORKSHOP = "https://ids.mkpo.li/"
CARD_TIMEOUT = 20.0
MAX_CARD_BYTES = 10 * 1024 * 1024
CARD_CACHE_SIZE = 256
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# Cloudflare in front of the homeserver refuses the default urllib agent, so the bot names itself.
USER_AGENT = "glyph-atlas-ids-bot/1 (+https://glyphatlas.org)"
HOMESERVER = "https://matrix.glyphatlas.org"
# Merged IDS corpus from ids-input (BabelStone, CHISE Basic–Ext J, Yi Bai, curated project rows).
IDS_CORPUS_URL = "https://raw.githubusercontent.com/mkpoli/ids-input/main/data/ids-corpus.json.gz"
IDS_TABLE_MAX_AGE = 30 * 86400
IDS_INDEX_VERSION = "ids-corpus-v1"
UCS_SUBJECT = re.compile(r"^ucs:([0-9A-Fa-f]{4,6})$")
CORPUS_STATUSES = frozenset(("ready", "unresolved", "unsupported"))
# The rare-character collection (RCC); its open /api/match answers the records a description or a code names.
RARE = "https://rare.glyphatlas.org/"
RARE_TIMEOUT = 5.0
RARE_PAUSE = 60.0

# The operators the Workshop reads, each with how many descriptions it takes (its `OPERATORS`).
OPERATORS = {
    "⿰": 2, "⿱": 2, "⿲": 3, "⿳": 3, "⿴": 2, "⿵": 2, "⿶": 2, "⿷": 2, "⿸": 2, "⿹": 2,
    "⿺": 2, "⿻": 2, "⿼": 2, "⿽": 2, "⿾": 1, "⿿": 1, "㇯": 2, "〾": 1,
}
# zi.tools two-letter uppercase operator abbreviations, used only as a backup when literal parsing fails.
ABBR_OPERATORS = {
    "LR": "⿰", "LL": "⿲", "UD": "⿱", "UU": "⿳",
    "RD": "⿸", "RU": "⿺", "LD": "⿹", "LU": "⿽",
    "OD": "⿵", "OR": "⿷", "OU": "⿶", "OL": "⿼",
    "OC": "⿴", "XX": "⿻", "MI": "⿾", "RO": "⿿",
    "SU": "㇯",
}
EMPTY = frozenset("⬚＋")
# Characters that cannot appear in a plain URL path segment on ids.mkpo.li; sequences containing
# them still compose and render via /og/<encoded>.png, and link via /?ids=<encoded>.
PATH_UNSAFE = frozenset("/?#%")
# The operators a zi.tools modifier may follow (its `MODIFIABLE`), and the characters one holds.
MODIFIABLE = frozenset("⿻⿴⿵⿶⿷⿼㇯")
MODIFIER = re.compile(r"[0-9:,._xabcdlr|-]+")
# The longest description the Workshop serves by path (worker/page.js caps paths at 200);
# a longer one is read only to find where it ends, so the bot stays silent instead of linking its fragments.
LONGEST = 200
LONGEST_READ = 8192
CUSTOM_LONGEST = 48
TONES = frozenset("\u302e\u302f")
CUSTOM_FORMS = (
    ("{", "}", re.compile(r"[0-9]{1,4}")),
    ("&", ";", re.compile(r"[A-Za-z][A-Za-z0-9+_-]*")),
    ("#(", ")", re.compile(r"[^\s()\[\]{}#&;]+")),
)
# Default ignorables han-compose reads neither as a component nor as a mark: the combining grapheme
# joiner, the Khmer inherent vowels, the Mongolian selectors and the Hangul fillers.
IGNORABLE = frozenset("\u034f\u17b4\u17b5\u180b\u180c\u180d\u180e\u180f\u115f\u1160\u3164\uffa0")
# What stays in a grapheme cluster although its category is no mark: ZWNJ, the halfwidth kana voicing
# marks (Extend) and the Thai and Lao AM vowels (SpacingMark).
CLUSTER_EXTRA = frozenset("\u200c\uff9e\uff9f\u0e33\u0eb3")
# The loose marks of han-compose's data/unicode/properties.json (Unicode 18.0.0) that Python 3.12's
# Unicode 15.0 database does not know.
EXTRA_MARK_RANGES = (
    (0x558, 0x558), (0x58B, 0x58C), (0x5C8, 0x5C9), (0x897, 0x897), (0xB53, 0xB54), (0x1ACF, 0x1AF0),
    (0x208F, 0x208F), (0x209D, 0x209F), (0xA7F1, 0xA7F1), (0x107BB, 0x107BF), (0x10D4E, 0x10D4E),
    (0x10D69, 0x10D6D), (0x10D6F, 0x10D6F), (0x10EC5, 0x10EC5), (0x10ECB, 0x10ECF), (0x10EF0, 0x10EFC),
    (0x113B8, 0x113C0), (0x113C2, 0x113C2), (0x113C5, 0x113C5), (0x113C7, 0x113CA), (0x113CC, 0x113D0),
    (0x113D2, 0x113D2), (0x113E1, 0x113E2), (0x11B60, 0x11B67), (0x11DD9, 0x11DD9), (0x11DF0, 0x11DF0),
    (0x11F5A, 0x11F5A), (0x1611E, 0x1612F), (0x16D40, 0x16D42), (0x16D6B, 0x16D6C), (0x16FF2, 0x16FF3),
    (0x1D127, 0x1D128), (0x1D250, 0x1D252), (0x1D25B, 0x1D25C), (0x1D25F, 0x1D25F), (0x1D280, 0x1D281),
    (0x1DFCD, 0x1DFFF), (0x1E5EE, 0x1E5EF), (0x1E6E3, 0x1E6E3), (0x1E6E6, 0x1E6E6), (0x1E6EE, 0x1E6EF),
    (0x1E6F5, 0x1E6F5), (0x1E6FF, 0x1E6FF),
)
EXTRA_MARK_ENDS = tuple(first for first, _ in EXTRA_MARK_RANGES)
# Extended_Pictographic (emoji-data.txt, the same in Unicode 15.1 and 17.0), so a symbol such as ⬚ or ㇀
# is not read as an Emoji.
EXTENDED_PICTOGRAPHIC_RANGES = (
    (0xA9, 0xA9), (0xAE, 0xAE), (0x203C, 0x203C), (0x2049, 0x2049), (0x2122, 0x2122), (0x2139, 0x2139),
    (0x2194, 0x2199), (0x21A9, 0x21AA), (0x231A, 0x231B), (0x2328, 0x2328), (0x23CF, 0x23CF),
    (0x23E9, 0x23F3), (0x23F8, 0x23FA), (0x24C2, 0x24C2), (0x25AA, 0x25AB), (0x25B6, 0x25B6),
    (0x25C0, 0x25C0), (0x25FB, 0x25FE), (0x2600, 0x2604), (0x260E, 0x260E), (0x2611, 0x2611),
    (0x2614, 0x2615), (0x2618, 0x2618), (0x261D, 0x261D), (0x2620, 0x2620), (0x2622, 0x2623),
    (0x2626, 0x2626), (0x262A, 0x262A), (0x262E, 0x262F), (0x2638, 0x263A), (0x2640, 0x2640),
    (0x2642, 0x2642), (0x2648, 0x2653), (0x265F, 0x2660), (0x2663, 0x2663), (0x2665, 0x2666),
    (0x2668, 0x2668), (0x267B, 0x267B), (0x267E, 0x267F), (0x2692, 0x2697), (0x2699, 0x2699),
    (0x269B, 0x269C), (0x26A0, 0x26A1), (0x26A7, 0x26A7), (0x26AA, 0x26AB), (0x26B0, 0x26B1),
    (0x26BD, 0x26BE), (0x26C4, 0x26C5), (0x26C8, 0x26C8), (0x26CE, 0x26CF), (0x26D1, 0x26D1),
    (0x26D3, 0x26D4), (0x26E9, 0x26EA), (0x26F0, 0x26F5), (0x26F7, 0x26FA), (0x26FD, 0x26FD),
    (0x2702, 0x2702), (0x2705, 0x2705), (0x2708, 0x270D), (0x270F, 0x270F), (0x2712, 0x2712),
    (0x2714, 0x2714), (0x2716, 0x2716), (0x271D, 0x271D), (0x2721, 0x2721), (0x2728, 0x2728),
    (0x2733, 0x2734), (0x2744, 0x2744), (0x2747, 0x2747), (0x274C, 0x274C), (0x274E, 0x274E),
    (0x2753, 0x2755), (0x2757, 0x2757), (0x2763, 0x2764), (0x2795, 0x2797), (0x27A1, 0x27A1),
    (0x27B0, 0x27B0), (0x27BF, 0x27BF), (0x2934, 0x2935), (0x2B05, 0x2B07), (0x2B1B, 0x2B1C),
    (0x2B50, 0x2B50), (0x2B55, 0x2B55), (0x3030, 0x3030), (0x303D, 0x303D), (0x3297, 0x3297),
    (0x3299, 0x3299), (0x1F004, 0x1F004), (0x1F02C, 0x1F02F), (0x1F094, 0x1F09F), (0x1F0AF, 0x1F0B0),
    (0x1F0C0, 0x1F0C0), (0x1F0CF, 0x1F0D0), (0x1F0F6, 0x1F0FF), (0x1F170, 0x1F171), (0x1F17E, 0x1F17F),
    (0x1F18E, 0x1F18E), (0x1F191, 0x1F19A), (0x1F1AE, 0x1F1E5), (0x1F201, 0x1F20F), (0x1F21A, 0x1F21A),
    (0x1F22F, 0x1F22F), (0x1F232, 0x1F23A), (0x1F23C, 0x1F23F), (0x1F249, 0x1F25F), (0x1F266, 0x1F321),
    (0x1F324, 0x1F393), (0x1F396, 0x1F397), (0x1F399, 0x1F39B), (0x1F39E, 0x1F3F0), (0x1F3F3, 0x1F3F5),
    (0x1F3F7, 0x1F3FA), (0x1F400, 0x1F4FD), (0x1F4FF, 0x1F53D), (0x1F549, 0x1F54E), (0x1F550, 0x1F567),
    (0x1F56F, 0x1F570), (0x1F573, 0x1F57A), (0x1F587, 0x1F587), (0x1F58A, 0x1F58D), (0x1F590, 0x1F590),
    (0x1F595, 0x1F596), (0x1F5A4, 0x1F5A5), (0x1F5A8, 0x1F5A8), (0x1F5B1, 0x1F5B2), (0x1F5BC, 0x1F5BC),
    (0x1F5C2, 0x1F5C4), (0x1F5D1, 0x1F5D3), (0x1F5DC, 0x1F5DE), (0x1F5E1, 0x1F5E1), (0x1F5E3, 0x1F5E3),
    (0x1F5E8, 0x1F5E8), (0x1F5EF, 0x1F5EF), (0x1F5F3, 0x1F5F3), (0x1F5FA, 0x1F64F), (0x1F680, 0x1F6C5),
    (0x1F6CB, 0x1F6D2), (0x1F6D5, 0x1F6E5), (0x1F6E9, 0x1F6E9), (0x1F6EB, 0x1F6F0), (0x1F6F3, 0x1F6FF),
    (0x1F7DA, 0x1F7FF), (0x1F80C, 0x1F80F), (0x1F848, 0x1F84F), (0x1F85A, 0x1F85F), (0x1F888, 0x1F88F),
    (0x1F8AE, 0x1F8AF), (0x1F8BC, 0x1F8BF), (0x1F8C2, 0x1F8CF), (0x1F8D9, 0x1F8FF), (0x1F90C, 0x1F93A),
    (0x1F93C, 0x1F945), (0x1F947, 0x1F9FF), (0x1FA58, 0x1FA5F), (0x1FA6E, 0x1FAFF), (0x1FC00, 0x1FFFD),
)
EXTENDED_PICTOGRAPHIC_STARTS = tuple(first for first, _ in EXTENDED_PICTOGRAPHIC_RANGES)
JAMO_RANGES = (
    ("L", 0x1100, 0x115E), ("L", 0xA960, 0xA97C),
    ("V", 0x1161, 0x11A7), ("V", 0xD7B0, 0xD7C6),
    ("T", 0x11A8, 0x11FF), ("T", 0xD7CB, 0xD7FB),
)
KEYCAP_BASES = frozenset("0123456789#*")
KEYCAP = re.compile("[0-9#*]\ufe0f?\u20e3")
# The most long probes one message gets, so a run of operators with no description cannot stall the
# sync loop.
PROBES = 16
# A message longer than this is read only this far: chat messages need no more, and the scan stays bounded.
SCAN = 8192
# The most links one message gets; a wall of descriptions should not become a wall of replies.
MOST = 10
# How long /sync is asked to hold a request open, and how much longer the socket waits for the answer.
SYNC_TIMEOUT_MS = 30_000
SYNC_READ_TIMEOUT = SYNC_TIMEOUT_MS / 1000 + 15
# The timeline the bot reads; room state and ephemeral events are of no use to it.
FILTER = json.dumps({"room": {"timeline": {"limit": 50}, "state": {"limit": 0}, "ephemeral": {"limit": 0}}})
REFRESH_SECONDS = 3600

log = logging.getLogger("ids-bot")


def _selector(char: str) -> bool:
    point = ord(char)
    return 0xFE00 <= point <= 0xFE0F or 0xE0100 <= point <= 0xE01EF


def _in_ranges(point: int, ranges: tuple[tuple[int, int], ...], starts: tuple[int, ...]) -> bool:
    idx = bisect_right(starts, point) - 1
    return idx >= 0 and point <= ranges[idx][1]


def _is_mark(char: str, *, include_tones: bool = False) -> bool:
    """Whether `char` may trail a description as a loose mark (han-compose `is_mark` / `unicodeProperty`)."""
    point = ord(char)
    if (not include_tones and char in TONES) or char in IGNORABLE or _selector(char):
        return False
    if _in_ranges(point, EXTRA_MARK_RANGES, EXTRA_MARK_ENDS):
        return True
    category = unicodedata.category(char)
    if category.startswith("M") or category == "Lm":
        return True
    if category == "No":
        return point in (0xB2, 0xB3, 0xB9) or 0x2070 <= point <= 0x209F
    if category == "Sk":
        return (
            point in (0xA8, 0xAF, 0xB4, 0xB8)
            or 0x2D2 <= point <= 0x2DF
            or 0x2E5 <= point <= 0x2ED
            or 0x309B <= point <= 0x309C
            or 0xA700 <= point <= 0xA71F
        )
    return False


def _jamo_class(char: str) -> str | None:
    point = ord(char)
    return next((role for role, first, last in JAMO_RANGES if first <= point <= last), None)


def _jamo_run_end(text: str, at: int) -> tuple[int, int]:
    """`(cluster_end, initial_end)` for a conjoining jamo syllable (`L+ V+ T*`).

    `cluster_end` is 0 when no valid syllable starts at `text[at]`; `initial_end` is where the
    initial `L+` run ended so consecutive `L`s without a following `V` need not be re-scanned.
    """
    if at >= len(text) or _jamo_class(text[at]) != "L":
        return 0, 0
    end = at
    while end < len(text) and _jamo_class(text[end]) == "L":
        end += 1
    v_start = end
    while end < len(text) and _jamo_class(text[end]) == "V":
        end += 1
    if end == v_start:
        return 0, v_start
    while end < len(text) and _jamo_class(text[end]) == "T":
        end += 1
    return end, v_start


def _pictographic(char: str) -> bool:
    return _in_ranges(ord(char), EXTENDED_PICTOGRAPHIC_RANGES, EXTENDED_PICTOGRAPHIC_STARTS)


def _extends(char: str) -> bool:
    """Whether `char` stays in the grapheme cluster before it (Grapheme_Cluster_Break Extend or
    SpacingMark), approximated from the general category this Python knows."""
    point = ord(char)
    return (
        unicodedata.category(char) in ("Mn", "Me", "Mc")
        or char in CLUSTER_EXTRA
        or _selector(char)
        or 0x1F3FB <= point <= 0x1F3FF
        or 0xE0020 <= point <= 0xE007F
        or _in_ranges(point, EXTRA_MARK_RANGES, EXTRA_MARK_ENDS)
    )


def _emoji_end(text: str, at: int) -> int:
    """Where the Emoji sequence starting at `text[at]` ends, or 0 where none starts there.

    han-compose reads the first grapheme cluster (Intl.Segmenter) as one component when it starts with
    an Extended_Pictographic, a regional indicator or a keycap base, and holds an Emoji.
    """
    char = text[at]
    regional = 0x1F1E6 <= ord(char) <= 0x1F1FF
    if not (regional or char in KEYCAP_BASES or _pictographic(char)):
        return 0
    end = at + 1
    if regional and end < len(text) and 0x1F1E6 <= ord(text[end]) <= 0x1F1FF:
        end += 1
    # A ZWJ joins the next pictograph only after a pictograph and its Extend run (UAX #29 GB11).
    joinable = _pictographic(char)
    while end < len(text):
        nxt = text[end]
        if nxt == "\u200d":
            end += 1
            if joinable and end < len(text) and _pictographic(text[end]):
                end += 1
            else:
                joinable = False
            continue
        if not _extends(nxt):
            break
        joinable = joinable and unicodedata.category(nxt) != "Mc"
        end += 1
    cluster = text[at:end]
    if regional or _pictographic(char) or KEYCAP.match(cluster):
        return end
    return 0


def _custom_end(text: str, at: int) -> tuple[int, bool] | None:
    """`(end, is_chain)` for a `{n}`, `&entity;` or `#(chain)` component at `text[at]`, or `None`."""
    for opener, closer, pattern in CUSTOM_FORMS:
        if not text.startswith(opener, at):
            continue
        start = at + len(opener)
        close = text.find(closer, start, min(len(text), at + CUSTOM_LONGEST + 1))
        if close < 0:
            continue
        if pattern.fullmatch(text[start:close]):
            return close + len(closer), opener == "#("
    return None


def _tones_end(text: str, at: int) -> int:
    while at < len(text) and text[at] in TONES:
        at += 1
    return at


def _component(char: str) -> bool:
    """Whether the Workshop reads `char` as a component: one graphic character, no operator or slot.

    The Workshop draws mixed-script descriptions, so a component is any graphic character a message
    can carry against the Unicode version this Python knows: an unassigned code point is read as a
    component the Workshop may know by a later version.
    """
    if char in OPERATORS or char in EMPTY or char in IGNORABLE or _selector(char):
        return False
    category = unicodedata.category(char)
    return not category.startswith("Z") and category not in ("Cc", "Cf", "Cs")


def _modifier_length(text: str, at: int) -> int:
    """How many characters the zi.tools modifier at `text[at]` takes, 0 where none starts there."""
    if at >= len(text) or text[at] != "[":
        return 0
    end = text.find("]", at + 1)
    if end < 0 or end - at > 65 or not MODIFIER.fullmatch(text[at + 1:end]):
        return 0
    return end - at + 1


DELIMITER_PAIRS = {
    "(": ")", "[": "]", "{": "}",
    "（": "）", "［": "］", "｛": "｝",
    "「": "」", "『": "』", "【": "】", "《": "》", "〈": "〉",
    "〔": "〕", "〖": "〗", "〘": "〙", "〚": "〛",
    "“": "”", "‘": "’", "«": "»", "‹": "›",
}
CLOSING_DELIMITERS = frozenset(DELIMITER_PAIRS.values())


def _track_delimiter(char: str, stack: list[str]) -> bool:
    """Track paired bracket/quote delimiters on literal components; returns False on mismatch."""
    closer = DELIMITER_PAIRS.get(char)
    if closer is not None:
        stack.append(closer)
        return True
    if char in CLOSING_DELIMITERS:
        if not stack or stack[-1] != char:
            return False
        stack.pop()
        return True
    category = unicodedata.category(char)
    if category == "Ps":
        stack.append("Pe")
    elif category == "Pi":
        stack.append("Pf")
    elif category in ("Pe", "Pf"):
        if not stack or stack[-1] != category:
            return False
        stack.pop()
    return True


def _end_of(text: str, at: int, longest: int, *, customs: bool) -> tuple[int, bool]:
    """Read one description under `customs`; answers `(end, overflowed_longest)`."""
    if at >= len(text) or text[at] not in OPERATORS:
        return -1, False
    start = at
    cap = start + longest
    limit = min(len(text), cap)
    skip_jamo_before = 0
    required = 1
    delimiters: list[str] = []
    while required:
        if at >= limit:
            return -1, at >= cap
        char = text[at]
        arity = OPERATORS.get(char)
        if arity is not None:
            at += 1
            if char in MODIFIABLE:
                skip = _modifier_length(text, at)
                if at + skip > limit:
                    return -1, at + skip > cap
                at += skip
            required += arity - 1
            continue
        if customs:
            custom = _custom_end(text, at)
            if custom is not None:
                at, is_chain = custom
                if is_chain:
                    if at < len(text) and _selector(text[at]):
                        at += 1
                    at = _tones_end(text, at)
                if at > limit:
                    return -1, True
                required -= 1
                continue
        emoji = _emoji_end(text, at)
        if emoji:
            at = _tones_end(text, emoji)
            if at > limit:
                return -1, True
            required -= 1
            continue
        if at >= skip_jamo_before:
            jamo, l_end = _jamo_run_end(text, at)
            if jamo:
                at = _tones_end(text, jamo)
                if at > limit:
                    return -1, True
                required -= 1
                continue
            skip_jamo_before = max(skip_jamo_before, l_end)
        if not _component(char):
            return -1, False
        if not _track_delimiter(char, delimiters):
            return -1, False
        at += 1
        if at < len(text) and _selector(text[at]):
            at += 1
        at = _tones_end(text, at)
        if at > limit:
            return -1, True
        required -= 1
    if delimiters:
        return -1, False
    while at < len(text) and _is_mark(text[at], include_tones=True):
        at += 1
        if at > limit:
            return -1, True
    return (at, False) if at > start else (-1, False)


def description_end(text: str, at: int = 0, longest: int = LONGEST) -> int:
    """Where the description starting at `text[at]` ends, or -1 when none well formed starts there.

    Matches han-compose's grammar: operators with modifiers, custom components (with literal fallback),
    multi-codepoint Emoji runs, conjoining Hangul jamo clusters, Middle Korean tone marks, and
    trailing loose marks.
    """
    # Nothing past the longest description and the character after it can change the answer, so a long
    # run of marks or jamo is read once per message rather than once per operator before it.
    window = text[: at + longest + 1]
    end, overflow = _end_of(window, at, longest, customs=True)
    if end >= 0 or overflow:
        return end
    return _end_of(window, at, longest, customs=False)[0]


def _abbr_at(text: str, at: int) -> str | None:
    """The Unicode operator for a two-letter uppercase zi.tools abbreviation at `text[at]`, or None."""
    return ABBR_OPERATORS.get(text[at:at + 2])


def _abbr_literal_component(char: str) -> bool:
    """Whether `char` may be a literal component when reading zi.tools abbreviations.

    Excludes punctuation and math/currency symbols so prose like `MI。`, `OR...`, or `MI→⿾`
    is not mistaken for a description, and ASCII letters and digits so an acronym before other
    script (`OCR과`, `SUV車`) is not read as an operator and its components.
    """
    if not _component(char) or (char.isascii() and char.isalnum()):
        return False
    category = unicodedata.category(char)
    return not category.startswith("P") and category not in ("Sm", "Sc")


def _substantive_component(char: str) -> bool:
    """Whether a literal component is a non-ASCII script, ideograph, radical, or stroke character."""
    point = ord(char)
    if point < 0x80:
        return False
    category = unicodedata.category(char)
    if category[0] == "L" or category in ("Nl", "Cn"):
        return True
    return 0x2E80 <= point <= 0x2FDF or 0x31C0 <= point <= 0x31EF


def _end_of_abbr(text: str, at: int, longest: int) -> tuple[int, str, bool]:
    """Backup parser that accepts uppercase zi.tools abbreviations and normalizes them to Unicode IDCs.

    Returns `(end, normalized_sequence, overflowed_longest)`. Requires at least one abbreviation and
    at least one substantive non-ASCII or custom component so pure-ASCII acronyms and words stay out.
    """
    if at >= len(text) or (text[at] not in OPERATORS and _abbr_at(text, at) is None):
        return -1, "", False
    start = at
    limit = len(text)
    skip_jamo_before = 0
    required = 1
    delimiters: list[str] = []
    parts: list[str] = []
    norm_len = 0
    used_abbr = False
    has_substantive = False
    while required:
        if at >= limit:
            return -1, "", norm_len >= longest
        char = text[at]
        arity = OPERATORS.get(char)
        if arity is not None:
            at += 1
            parts.append(char)
            norm_len += 1
            if char in MODIFIABLE:
                skip = _modifier_length(text, at)
                if skip:
                    parts.append(text[at:at + skip])
                    at += skip
                    norm_len += skip
            if norm_len > longest:
                return -1, "", True
            required += arity - 1
            continue
        abbr = _abbr_at(text, at)
        if abbr is not None:
            used_abbr = True
            at += 2
            parts.append(abbr)
            norm_len += 1
            if abbr in MODIFIABLE:
                skip = _modifier_length(text, at)
                if skip:
                    parts.append(text[at:at + skip])
                    at += skip
                    norm_len += skip
            if norm_len > longest:
                return -1, "", True
            required += OPERATORS[abbr] - 1
            continue
        custom = _custom_end(text, at)
        if custom is not None:
            end, is_chain = custom
            if is_chain:
                if end < limit and _selector(text[end]):
                    end += 1
                end = _tones_end(text, end)
            chunk = text[at:end]
            parts.append(chunk)
            norm_len += len(chunk)
            at = end
            if norm_len > longest:
                return -1, "", True
            has_substantive = True
            required -= 1
            continue
        emoji = _emoji_end(text, at)
        if emoji and (emoji > at + 1 or ord(char) >= 0x2600):
            end = _tones_end(text, emoji)
            chunk = text[at:end]
            parts.append(chunk)
            norm_len += len(chunk)
            at = end
            if norm_len > longest:
                return -1, "", True
            has_substantive = True
            required -= 1
            continue
        if at >= skip_jamo_before:
            jamo, l_end = _jamo_run_end(text, at)
            if jamo:
                end = _tones_end(text, jamo)
                chunk = text[at:end]
                parts.append(chunk)
                norm_len += len(chunk)
                at = end
                if norm_len > longest:
                    return -1, "", True
                has_substantive = True
                required -= 1
                continue
            skip_jamo_before = max(skip_jamo_before, l_end)
        if not _abbr_literal_component(char):
            return -1, "", False
        if not _track_delimiter(char, delimiters):
            return -1, "", False
        if _substantive_component(char):
            has_substantive = True
        end = at + 1
        if end < limit and _selector(text[end]):
            end += 1
        end = _tones_end(text, end)
        chunk = text[at:end]
        parts.append(chunk)
        norm_len += len(chunk)
        at = end
        if norm_len > longest:
            return -1, "", True
        required -= 1
    if delimiters or not used_abbr or not has_substantive:
        return -1, "", False
    while at < limit and _is_mark(text[at], include_tones=True):
        parts.append(text[at])
        at += 1
        norm_len += 1
        if norm_len > longest:
            return -1, "", True
    return (at, "".join(parts), False) if at > start else (-1, "", False)


URL_RE = re.compile(r"https?://\S+")


def _in_spans(at: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= at < end for start, end in spans)


def _abbr_description(text: str, at: int = 0, longest: int = LONGEST) -> tuple[int, str, bool]:
    """`(end, normalized, overflow)` for an abbreviated description at `text[at]`."""
    window = text[at : at + 2 * longest + 1]
    end, normalized, overflow = _end_of_abbr(window, 0, longest)
    return (at + end if end >= 0 else -1), normalized, overflow


def _skip_operator_run(text: str, at: int, limit: int) -> int:
    """Advance past the rest of an incomplete operator run (Unicode IDCs, zi.tools abbrs, and modifiers)."""
    started = False
    while at < limit:
        if text[at] in OPERATORS:
            op = text[at]
            at += 1
        else:
            op = _abbr_at(text, at)
            if op is None:
                break
            at += 2
        started = True
        if op in MODIFIABLE:
            at += _modifier_length(text, at)
    return at if started else at + 1


def _edge(char: str) -> bool:
    """Whether `char` separates a description from prose: a description never ends against a letter,
    a digit, a mark or an unassigned script code point (用⿰表示)."""
    category = unicodedata.category(char)
    return (
        category[0] not in ("L", "N", "M")
        and (category != "Cn" or _pictographic(char))
        and not _is_mark(char, include_tones=True)
    )


def _right_edge(text: str, end: int) -> bool:
    """Whether `end` is a valid right boundary: end of text, non-operator break, or the start of
    another valid description (so `⿰氵.⿱[:-1]一.冉K(J)` does not emit `⿰氵.`)."""
    if end >= len(text):
        return True
    char = text[end]
    if char in OPERATORS:
        return description_end(text, end) > 0 or _abbr_description(text, end)[0] > 0
    return _edge(char)


def _delimited(text: str, at: int, end: int, after: int = -1) -> bool:
    """Whether a description between `at` and `end` stands apart: at the start, beside a break, or
    directly after `after`, the end of the description before it (⿰木木⿰日曰, ⿰土蘇⿰土格𡔔)."""
    if at == after:
        return True
    return (at == 0 or _edge(text[at - 1])) and _right_edge(text, end)


def sequences(text: str) -> list[str]:
    """The descriptions in `text`, in reading order and once each.

    A description is read from its operator to the exact end its operators ask for, so the prose after
    it is not taken for components. It must stand as a word of its own, between the start or a space or
    punctuation and the end or another such break: 用⿰表示 names no description, while ⿰木木、是林
    names ⿰木木. A text may carry several (⿱⿻韦丷吋 ⿳⿻韦丷一吋). A description too long for the
    Workshop's ordinary parser is skipped whole, so none of its parts is linked on its own.

    Uppercase zi.tools two-letter abbreviations (LR, UD, …) are accepted only as a backup when literal
    Unicode IDS parsing does not yield a delimited description, and are normalized to Unicode IDCs.
    """
    found: list[str] = []
    seen: set[str] = set()
    at = 0
    after = -1
    probes = 0
    limit = min(len(text), SCAN)
    url_spans = (
        [(m.start(), m.end()) for m in URL_RE.finditer(text, 0, limit)]
        if "://" in text[:limit]
        else []
    )
    while at < limit:
        is_op = text[at] in OPERATORS
        is_abbr = not is_op and _abbr_at(text, at) is not None and not _in_spans(at, url_spans)
        if is_op or is_abbr:
            if is_op:
                end = description_end(text, at)
                if end > 0 and _delimited(text, at, end, after):
                    right_delimited = end >= len(text) or _edge(text[end])
                    if not right_delimited and at == after and not _in_spans(at, url_spans):
                        abbr_end, abbr_seq, _ = _abbr_description(text, at)
                        if abbr_end > end and (abbr_end >= len(text) or _edge(text[abbr_end])):
                            if abbr_seq not in seen:
                                seen.add(abbr_seq)
                                found.append(abbr_seq)
                            after = abbr_end
                            at = abbr_end
                            continue
                    sequence = text[at:end]
                    if sequence not in seen:
                        seen.add(sequence)
                        found.append(sequence)
                    after = end
                    at = end
                    continue
            if not _in_spans(at, url_spans):
                abbr_end, abbr_seq, abbr_overflow = _abbr_description(text, at)
                if abbr_end > 0 and _delimited(text, at, abbr_end, after):
                    if abbr_seq not in seen:
                        seen.add(abbr_seq)
                        found.append(abbr_seq)
                    after = abbr_end
                    at = abbr_end
                    continue
            else:
                abbr_overflow = False
            if probes < PROBES and (is_op or abbr_overflow):
                probes += 1
                if is_op:
                    long_end = description_end(text, at, LONGEST_READ)
                    if long_end > at + LONGEST:
                        at = long_end
                        continue
                if abbr_overflow:
                    long_end, long_seq, _ = _abbr_description(text, at, LONGEST_READ)
                    if long_end > 0 and len(long_seq) > LONGEST:
                        at = long_end
                        continue
            # An operator run belongs to one description, even when it is incomplete.
            at = _skip_operator_run(text, at, limit)
            continue
        at += 1
    return found


def _unquoted(body: str) -> str:
    """The part of a message below Matrix's quoted reply fallback, the `> …` lines it starts with."""
    lines = body.splitlines()
    while lines and lines[0].lstrip().startswith(">"):
        lines.pop(0)
    return "\n".join(lines).strip()


def wanted(event: dict[str, Any], user_id: str) -> list[str]:
    """The descriptions in a message that deserve a reply, or none for a message the bot leaves alone."""
    if event.get("type") != "m.room.message" or event.get("sender") == user_id:
        return []
    content = event.get("content")
    if not isinstance(content, dict) or content.get("msgtype") not in ("m.text", "m.emote"):
        return []
    relates = content.get("m.relates_to")
    if content.get("m.new_content") or (isinstance(relates, dict) and relates.get("rel_type") == "m.replace"):
        return []
    body = content.get("body")
    if not isinstance(body, str):
        return []
    body = _unquoted(body)
    if not body or "ids.mkpo.li" in body:
        return []
    return sequences(body)[:MOST]


def link(sequence: str) -> str:
    """The Workshop page a description opens, percent-encoded so plain-text clients keep it clickable."""
    encoded = urllib.parse.quote(sequence, safe="")
    if not PATH_UNSAFE.isdisjoint(sequence):
        return f"{WORKSHOP}?ids={encoded}"
    return WORKSHOP + encoded


def card_url(sequence: str) -> str:
    """The rendered PNG card URL the IDS Workshop serves for a description."""
    return f"{WORKSHOP}og/{urllib.parse.quote(sequence, safe='')}.png"


def card_filename(sequence: str) -> str:
    """An ASCII PNG filename for a description, safe across Matrix bridges and clients."""
    return f"ids-{hashlib.sha256(sequence.encode()).hexdigest()[:12]}.png"


def list_filename(sequences_list: list[str]) -> str:
    """An ASCII PNG filename for a combined multi-description list image."""
    digest = hashlib.sha256("\0".join(sequences_list).encode()).hexdigest()[:12]
    return f"ids-list-{digest}.png"


def code_point(char: str) -> str:
    return f"U+{ord(char):04X}"


def record_code(record: int) -> str:
    """A rare-character record's public code, R+ and at least four hexadecimal digits (unencoded-db `recordCode`)."""
    return f"R+{record:04X}"


def record_url(record: int) -> str:
    return RARE + record_code(record)


class Found:
    """What a description already names: encoded characters, and RCC records with the character each is encoded as."""

    def __init__(self, chars: list[str] | None = None, records: list[tuple[int, str]] | None = None):
        self.chars = chars or []
        self.records = records or []

    def __bool__(self) -> bool:
        return bool(self.chars or self.records)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Found) and (self.chars, self.records) == (other.chars, other.records)

    def __repr__(self) -> str:
        return f"Found({self.chars!r}, {self.records!r})"

    def text(self) -> str:
        """`→「𭨡」U+2DA21 / 「𭛝」R+0001 https://rare.glyphatlas.org/R+0001`, or nothing."""
        if not self:
            return ""
        parts = [f"「{char}」{code_point(char)}" for char in self.chars]
        parts += [
            (f"「{char}」" if char else "") + f"{record_code(record)} {record_url(record)}"
            for record, char in self.records
        ]
        return "→" + " / ".join(parts)

    def html(self) -> str:
        if not self:
            return ""
        parts = [f"「{html.escape(char)}」{code_point(char)}" for char in self.chars]
        parts += [
            (f"「{html.escape(char)}」" if char else "")
            + f'{record_code(record)} <a href="{record_url(record)}">{record_url(record)}</a>'
            for record, char in self.records
        ]
        return "→" + " / ".join(parts)


def _corpus_source_rank(source_id: str) -> int:
    if source_id == "babelstone":
        return 0
    if source_id == "ids-project":
        return 1
    if source_id.startswith("chise"):
        return 2
    if source_id in ("yibai-lv1", "yibai-lv2"):
        return 3
    return 4


def ids_corpus_rows(data: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Each `(description, encoded character)` pair of ids-input's `ids-corpus.json.gz`, ordered by source priority and code point."""
    if not isinstance(data, dict) or data.get("format") != "ids-input/ids-corpus":
        return
    descriptions = data.get("descriptions")
    if not isinstance(descriptions, dict):
        return
    columns = descriptions.get("columns")
    rows = descriptions.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return
    try:
        subject_at = columns.index("subject")
        text_at = columns.index("text")
        prov_at = columns.index("prov")
        status_at = columns.index("status")
    except ValueError:
        return
    ranks = [
        _corpus_source_rank(str(source.get("id", ""))) if isinstance(source, dict) else 4
        for source in (data.get("sources") or [])
    ]
    candidates: list[tuple[int, int, str, str]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(subject_at, text_at, prov_at, status_at):
            continue
        if row[status_at] not in CORPUS_STATUSES:
            continue
        match = UCS_SUBJECT.fullmatch(str(row[subject_at] or ""))
        if match is None:
            continue
        text = str(row[text_at] or "")
        if not text or "." in text or text[0] not in OPERATORS:
            continue
        cp = int(match.group(1), 16)
        char = chr(cp)
        if text == char:
            continue
        rank = 99
        for idx in row[prov_at] or ():
            if isinstance(idx, int) and 0 <= idx < len(ranks) and ranks[idx] < rank:
                rank = ranks[idx]
        candidates.append((rank, cp, text, char))
    candidates.sort(key=lambda item: (item[0], item[1]))
    for _, _, text, char in candidates:
        yield text, char


def _get(url: str, accept: str, timeout: float, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{url} exceeds {limit} bytes")
    return data


def fetch_ids_corpus() -> dict[str, Any]:
    raw = _get(IDS_CORPUS_URL, "application/gzip, application/octet-stream", 60.0, 32 * 1024 * 1024)
    return json.loads(gzip.decompress(raw).decode("utf-8"))


def fetch_rare(params: dict[str, str]) -> Any:
    url = f"{RARE}api/match?{urllib.parse.urlencode(params)}"
    return json.loads(_get(url, "application/json", RARE_TIMEOUT, 1024 * 1024))


FETCH_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError)


class Lookup:
    """Reads what a description already names, from the IDS Workshop corpus and the RCC; a source that fails is left out.

    The corpus is kept as an SQLite index at `index_path` (in memory without one), so its descriptions
    stay on disk instead of in the bot's memory.
    """

    def __init__(
        self,
        index_path: str | Path | None = None,
        *,
        fetch_corpus: Callable[[], dict[str, Any]] = fetch_ids_corpus,
        fetch_rare: Callable[[dict[str, str]], Any] = fetch_rare,
        max_age: float = IDS_TABLE_MAX_AGE,
    ):
        self.index_path = Path(index_path) if index_path else None
        self._fetch_corpus = fetch_corpus
        self._fetch_rare = fetch_rare
        self.max_age = max_age
        self._db: sqlite3.Connection | None = None
        self._next_read = 0.0
        self._rare_paused_until = 0.0

    def refresh(self) -> None:
        """Open the kept index, or build it from a download when there is none, it is from an older schema,
        or it is `max_age` old. A failed or empty download keeps the index there was, stale or not, and is
        tried again in an hour; an index that cannot be written or read leaves the captions without encoded
        characters, never the bot stopped."""
        try:
            self._refresh()
        except (OSError, sqlite3.Error) as error:
            log.warning("IDS corpus index at %s: %s", self.index_path, error)
            self._next_read = time.time() + 3600

    def _refresh(self) -> None:
        now = time.time()
        if now < self._next_read:
            return
        age = self._index_age(now)
        if age is not None and age < self.max_age and self._index_version_matches():
            self._open()
            self._next_read = now + self.max_age - age
            return
        try:
            corpus = self._fetch_corpus()
        except FETCH_ERRORS as error:
            log.warning("IDS corpus download: %s", error)
        else:
            if self._build(corpus):
                self._next_read = now + self.max_age
                return
            log.warning("IDS corpus download held no descriptions")
        self._next_read = now + 3600
        if self._db is None and age is not None:
            self._open()

    def _index_age(self, now: float) -> float | None:
        if self.index_path is None:
            return None
        try:
            return now - self.index_path.stat().st_mtime
        except OSError:
            return None

    def _index_version_matches(self) -> bool:
        if self.index_path is None:
            return False
        try:
            db = sqlite3.connect(f"{self.index_path.absolute().as_uri()}?mode=ro", uri=True)
            try:
                row = db.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
                return row is not None and row[0] == IDS_INDEX_VERSION
            finally:
                db.close()
        except sqlite3.Error:
            return False

    def _open(self) -> None:
        if self.index_path is not None:
            if self._db is not None:
                self._db.close()
            self._db = sqlite3.connect(f"{self.index_path.absolute().as_uri()}?mode=ro", uri=True)

    def _build(self, corpus: dict[str, Any]) -> int:
        """Write the corpus's rows to a new index and put it in place of the old one; the rows written."""
        temporary = None
        if self.index_path is None:
            db = sqlite3.connect(":memory:")
        else:
            temporary = self.index_path.with_suffix(self.index_path.suffix + ".tmp")
            self.index_path.parent.mkdir(parents=True, exist_ok=True)
            temporary.unlink(missing_ok=True)
            db = sqlite3.connect(temporary)
        try:
            db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO meta VALUES ('version', ?)", (IDS_INDEX_VERSION,))
            db.execute("CREATE TABLE ids (sequence TEXT NOT NULL, char TEXT NOT NULL, UNIQUE (sequence, char))")
            db.executemany("INSERT OR IGNORE INTO ids VALUES (?, ?)", ids_corpus_rows(corpus))
            count = db.execute("SELECT count(*) FROM ids").fetchone()[0]
            db.commit()
        except sqlite3.Error as error:
            log.warning("building the IDS corpus index: %s", error)
            count = 0
        if temporary is None:
            if count:
                self._db = db
            log.info("IDS corpus: %d descriptions", count)
            return count
        db.close()
        if count:
            os.replace(temporary, self.index_path)
            self._open()
            log.info("IDS corpus: %d descriptions", count)
        else:
            temporary.unlink(missing_ok=True)
        return count

    def encoded(self, sequence: str) -> list[str]:
        """The encoded characters the IDS corpus describes as `sequence`, in source-priority and code-point order."""
        if self._db is None:
            return []
        try:
            rows = self._db.execute("SELECT char FROM ids WHERE sequence = ? ORDER BY rowid", (sequence,))
            return [char for (char,) in rows]
        except sqlite3.Error as error:
            log.warning("reading the IDS corpus index: %s", error)
            return []

    def _rare(self, params: dict[str, str]) -> list[int]:
        """The live RCC records `params` names; after a failure the RCC is skipped for `RARE_PAUSE` seconds."""
        if time.monotonic() < self._rare_paused_until:
            return []
        try:
            answer = self._fetch_rare(params)
        except FETCH_ERRORS as error:
            log.warning("rare.glyphatlas.org match %s: %s", params, error)
            self._rare_paused_until = time.monotonic() + RARE_PAUSE
            return []
        if not isinstance(answer, list):
            return []
        return [
            row["id"] for row in answer
            if isinstance(row, dict) and isinstance(row.get("id"), int) and not isinstance(row["id"], bool)
            and row["id"] > 0
        ]

    def find(self, sequence: str) -> Found:
        chars = self.encoded(sequence)
        records: dict[int, str] = {}
        for char in chars:
            for record in self._rare({"code": code_point(char)}):
                records.setdefault(record, char)
        if len(sequence) <= LONGEST:
            for record in self._rare({"ids": sequence}):
                records.setdefault(record, "")
        return Found(chars, sorted(records.items()))


class CardError(Exception):
    """Fetching or reading a rendered Workshop card failed."""


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Return `(width, height)` from a PNG's IHDR chunk, or raise `CardError` if not a valid PNG."""
    if len(data) < 24 or data[:8] != PNG_MAGIC or data[12:16] != b"IHDR":
        raise CardError("card response is not a valid PNG")
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise CardError("PNG header carries non-positive dimensions")
    return width, height


def _parse_png(data: bytes) -> tuple[int, int, int, int, bytes]:
    """Parse an 8-bit non-interlaced RGB/RGBA PNG into `(width, height, bit_depth, color_type, raw_scanlines)`."""
    if len(data) < 33 or data[:8] != PNG_MAGIC:
        raise CardError("card response is not a valid PNG")
    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    seen_ihdr = False
    idats: list[bytes] = []
    while pos + 12 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 8 + length
        if end + 4 > len(data):
            raise CardError("truncated PNG chunk")
        chunk = data[pos + 8:end]
        pos = end + 4
        if ctype == b"IHDR":
            if length != 13:
                raise CardError("invalid PNG IHDR length")
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk)
            if width <= 0 or height <= 0 or comp != 0 or filt != 0:
                raise CardError("unsupported PNG header")
            seen_ihdr = True
        elif ctype == b"IDAT":
            idats.append(chunk)
        elif ctype == b"IEND":
            break
    if not seen_ihdr or not idats:
        raise CardError("incomplete PNG image")
    if bit_depth != 8 or color_type not in (2, 6) or interlace != 0:
        raise CardError(f"unsupported PNG format (depth={bit_depth}, color={color_type}, interlace={interlace})")
    try:
        raw = zlib.decompress(b"".join(idats))
    except zlib.error as error:
        raise CardError(f"corrupt PNG stream: {error}") from None
    bpp = 4 if color_type == 6 else 3
    if len(raw) != height * (1 + width * bpp):
        raise CardError("unexpected PNG scanline length")
    return width, height, bit_depth, color_type, raw


def _unfilter_first_row(filt: int, row: bytes, bpp: int) -> bytes:
    """Reconstruct row 0 of a PNG (where the prior scanline is all zeros) into filter-0 raw pixels."""
    if filt in (0, 2):
        return row
    out = bytearray(row)
    if filt in (1, 4):  # For row 0 with zero prior row, Paeth(a, 0, 0) == a (same as Sub).
        for i in range(bpp, len(out)):
            out[i] = (out[i] + out[i - bpp]) & 0xFF
        return bytes(out)
    if filt == 3:
        for i in range(bpp, len(out)):
            out[i] = (out[i] + (out[i - bpp] >> 1)) & 0xFF
        return bytes(out)
    raise CardError(f"unknown PNG filter {filt}")


def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)


def stack_pngs(cards: list[bytes], *, divider: int = 8) -> bytes:
    """Vertically stack equal-width 8-bit RGB/RGBA PNG cards into one list image using stdlib only."""
    if not cards:
        raise CardError("no cards to combine")
    if len(cards) == 1:
        return cards[0]
    parsed = [_parse_png(card) for card in cards]
    width, _, bit_depth, color_type, _ = parsed[0]
    for cw, _, cbd, cct, _ in parsed[1:]:
        if (cw, cbd, cct) != (width, bit_depth, color_type):
            raise CardError("card dimensions or color types do not match")
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    pixel = bytes((220, 224, 230, 255)) if color_type == 6 else bytes((220, 224, 230))
    divider_row = b"\x00" + pixel * width
    total_height = sum(ch for _, ch, _, _, _ in parsed) + divider * (len(parsed) - 1)
    compressor = zlib.compressobj(level=6)
    idat = bytearray()
    for idx, (_, ch, _, _, raw) in enumerate(parsed):
        if idx > 0 and divider > 0:
            for _ in range(divider):
                idat += compressor.compress(divider_row)
        row0 = _unfilter_first_row(raw[0], raw[1:1 + stride], bpp)
        idat += compressor.compress(b"\x00" + row0)
        if ch > 1:
            idat += compressor.compress(raw[1 + stride:])
    idat += compressor.flush()
    ihdr = struct.pack(">IIBBBBB", width, total_height, bit_depth, color_type, 0, 0, 0)
    combined = PNG_MAGIC + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", bytes(idat)) + _png_chunk(b"IEND", b"")
    if len(combined) > MAX_CARD_BYTES:
        raise CardError(f"combined card exceeds {MAX_CARD_BYTES} bytes")
    return combined


def fetch_card(sequence: str, *, timeout: float = CARD_TIMEOUT) -> bytes:
    """Download the rendered PNG card for `sequence` from the IDS Workshop."""
    request = urllib.request.Request(card_url(sequence), headers={
        "User-Agent": USER_AGENT,
        "Accept": "image/png",
        "Cache-Control": "no-cache",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_CARD_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise CardError(f"{error.code}: {error.reason}") from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
        raise CardError(str(getattr(error, "reason", error))) from None
    if len(data) > MAX_CARD_BYTES:
        raise CardError(f"card exceeds {MAX_CARD_BYTES} bytes")
    return data


def image_reply_content(
    sequence: str,
    mxc_uri: str,
    *,
    size: int,
    width: int,
    height: int,
    event_id: str,
    found: Found | None = None,
) -> dict[str, Any]:
    """The image message that answers `event_id` with a rendered Workshop card and encoded link."""
    url = link(sequence)
    found = found or Found()
    return {
        "msgtype": "m.image",
        "body": f"{sequence}{found.text()}\n{url}",
        "filename": card_filename(sequence),
        "format": "org.matrix.custom.html",
        "formatted_body": f'{html.escape(sequence)}{found.html()}<br /><a href="{url}">{url}</a>',
        "url": mxc_uri,
        "info": {
            "mimetype": "image/png",
            "size": size,
            "w": width,
            "h": height,
        },
        "m.relates_to": {"m.in_reply_to": {"event_id": event_id}},
    }


def image_list_reply_content(
    descriptions: list[str],
    mxc_uri: str,
    *,
    size: int,
    width: int,
    height: int,
    event_id: str,
    found: dict[str, Found] | None = None,
) -> dict[str, Any]:
    """The single image message answering `event_id` with a combined list image of multiple cards."""
    body, formatted = _listing(descriptions, found or {})
    return {
        "msgtype": "m.image",
        "body": body,
        "filename": list_filename(descriptions),
        "format": "org.matrix.custom.html",
        "formatted_body": formatted,
        "url": mxc_uri,
        "info": {
            "mimetype": "image/png",
            "size": size,
            "w": width,
            "h": height,
        },
        "m.relates_to": {"m.in_reply_to": {"event_id": event_id}},
    }


def _listing(descriptions: list[str], found: dict[str, Found]) -> tuple[str, str]:
    """One line for each description, plain and as HTML: the description, what it is, and its Workshop link."""
    none = Found()
    body = "\n".join(
        f"{sequence}{found.get(sequence, none).text()} {link(sequence)}" for sequence in descriptions
    )
    formatted = "<br />".join(
        f'{html.escape(sequence)}{found.get(sequence, none).html()} <a href="{link(sequence)}">{link(sequence)}</a>'
        for sequence in descriptions
    )
    return body, formatted


def reply_content(descriptions: list[str], event_id: str, found: dict[str, Found] | None = None) -> dict[str, Any]:
    """Fallback text message when a description's card could not be rendered or uploaded."""
    body, formatted = _listing(descriptions, found or {})
    return {
        "msgtype": "m.text",
        "body": body,
        "format": "org.matrix.custom.html",
        "formatted_body": formatted,
        "m.relates_to": {"m.in_reply_to": {"event_id": event_id}},
    }


def transaction_id(event_id: str, part: int | str | None = None) -> str:
    """The send transaction that answers `event_id`: the same answer is sent once, even across restarts."""
    key = event_id if part is None else f"{event_id}\0{part}"
    return "ids-" + hashlib.sha256(key.encode()).hexdigest()[:48]


class MatrixError(Exception):
    """An answer from the homeserver that is not the one asked for."""

    def __init__(self, status: int | None, message: str = "", retry_after_ms: int | None = None,
                 code: str | None = None):
        super().__init__(f"{status}: {message}" if status is not None else message)
        self.status = status
        self.retry_after_ms = retry_after_ms
        self.code = code


class Matrix:
    """The handful of client API calls the bot makes, over the standard library."""

    def __init__(self, homeserver: str = HOMESERVER, token: str = "", timeout: float = 45.0):
        self.homeserver = homeserver.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request_json(self, request: urllib.request.Request, *, timeout: float | None = None) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            payload: dict[str, Any] = {}
            try:
                payload = json.loads(error.read() or b"{}")
            except ValueError:
                pass
            retry = payload.get("retry_after_ms")
            code = payload.get("errcode")
            raise MatrixError(error.code, str(payload.get("error") or error.reason),
                              retry if isinstance(retry, int) else None,
                              code if isinstance(code, str) else None) from None
        except ValueError as error:
            raise MatrixError(None, f"the homeserver answered with JSON that could not be read: {error}") from None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
            raise MatrixError(None, str(getattr(error, "reason", error))) from None

    def call(self, method: str, path: str, *, params: dict[str, str] | None = None,
             body: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        url = self.homeserver + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        })
        return self._request_json(request, timeout=timeout)

    def upload(self, data: bytes, content_type: str, filename: str, *, timeout: float | None = None) -> str:
        """Upload raw media bytes to the homeserver and return its `mxc://` content URI."""
        url = f"{self.homeserver}/_matrix/media/v3/upload?" + urllib.parse.urlencode({"filename": filename})
        request = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {self.token}",
            "User-Agent": USER_AGENT,
            "Content-Type": content_type,
        })
        answer = self._request_json(request, timeout=timeout)
        uri = answer.get("content_uri")
        if not isinstance(uri, str) or not uri.startswith("mxc://"):
            raise MatrixError(None, "the upload answer carries no content_uri")
        return uri


class State:
    """The sync token to resume from, kept in a file so a restart does not replay the rooms."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None

    def load(self) -> str | None:
        if self.path is None:
            return None
        try:
            token = json.loads(self.path.read_text(encoding="utf-8")).get("since")
        except (OSError, ValueError, AttributeError):
            return None
        return token if isinstance(token, str) else None

    def save(self, since: str) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps({"since": since}), encoding="utf-8")
        os.replace(temporary, self.path)

    def forget(self) -> None:
        """Drop the saved token, after the homeserver no longer knows it."""
        if self.path is not None:
            self.path.unlink(missing_ok=True)


def _room(room_id: str) -> str:
    return urllib.parse.quote(room_id, safe="")


class Bot:
    """The account, the rooms it answers in, and the sync loop that carries their messages to it."""

    def __init__(
        self,
        matrix: Matrix,
        state: State,
        *,
        refresh_seconds: float = REFRESH_SECONDS,
        fetch_card: Callable[[str], bytes] = fetch_card,
        dedup_seconds: float = 90.0,
        lookup: Lookup | None = None,
    ):
        self.matrix = matrix
        self.state = state
        self.lookup = lookup
        self.refresh_seconds = refresh_seconds
        self._fetch_card = fetch_card
        self._uploads: OrderedDict[bytes, str] = OrderedDict()
        self._dedup_seconds = dedup_seconds
        self._recent: dict[tuple[str, str], float] = {}
        self.user_id = ""
        self._joined_at = 0.0

    def _retry(self, label: str, fn: Callable[[], T]) -> T:
        """Retry transient homeserver failures with capped exponential backoff until `fn` answers."""
        wait = 1
        while True:
            try:
                return fn()
            except MatrixError as error:
                if error.status in (401, 403):
                    raise
                log.warning("%s: %s", label, error)
                time.sleep(wait)
                wait = min(wait * 2, 60)

    def run(self) -> None:
        self.user_id = self._retry(
            "whoami", lambda: self.matrix.call("GET", "/_matrix/client/v3/account/whoami")
        )["user_id"]
        log.info("signed in as %s", self.user_id)
        if self.lookup is not None:
            self.lookup.refresh()
        self.join_public_rooms()
        since = self.state.load()
        if since is None:
            since = self._retry("initial sync", self.initial_sync)
        wait = 1
        while True:
            try:
                since = self.cycle(since)
                wait = 1
            except MatrixError as error:
                if error.status in (401, 403):
                    raise
                if error.status == 400 and error.code in ("M_UNKNOWN_POS", "M_UNKNOWN"):
                    log.warning("sync position refused: %s; reading the rooms again", error)
                    self.state.forget()
                    since = self._retry("initial sync", self.initial_sync)
                    wait = 1
                    continue
                log.warning("sync: %s", error)
                time.sleep(wait)
                wait = min(wait * 2, 60)
            if time.monotonic() - self._joined_at >= self.refresh_seconds:
                self.join_public_rooms()
                if self.lookup is not None:
                    self.lookup.refresh()

    def initial_sync(self) -> str:
        """Read the rooms once without answering them, and keep the token the next sync resumes from."""
        response = self.matrix.call("GET", "/_matrix/client/v3/sync", params={"timeout": "0", "filter": FILTER},
                                    timeout=60)
        since = self._token(response)
        self.state.save(since)
        return since

    def cycle(self, since: str) -> str:
        """Wait for the next events, answer them, and keep the token the next cycle resumes from."""
        response = self.matrix.call(
            "GET", "/_matrix/client/v3/sync",
            params={"since": since, "timeout": str(SYNC_TIMEOUT_MS), "filter": FILTER},
            timeout=SYNC_READ_TIMEOUT,
        )
        self.process(response)
        token = self._token(response)
        self.state.save(token)
        return token

    @staticmethod
    def _token(response: dict[str, Any]) -> str:
        token = response.get("next_batch") if isinstance(response, dict) else None
        if not isinstance(token, str):
            raise MatrixError(None, "the sync answer carries no next_batch")
        return token

    def process(self, response: dict[str, Any]) -> None:
        rooms = response.get("rooms") if isinstance(response, dict) else None
        joined = rooms.get("join") if isinstance(rooms, dict) else None
        if not isinstance(joined, dict):
            return
        for room_id, room in joined.items():
            timeline = room.get("timeline") if isinstance(room, dict) else None
            if not isinstance(timeline, dict):
                continue
            if timeline.get("limited"):
                log.warning("the timeline of %s was cut; some messages went unread", room_id)
            for event in timeline.get("events") or []:
                if not isinstance(event, dict):
                    continue
                try:
                    self.answer(room_id, event)
                except Exception:
                    # A room's events are not trusted to have this code's shape; one bad event must not
                    # stop the stream or replay it after a restart.
                    log.exception("answering in %s", room_id)

    def _find(self, sequence: str) -> Found:
        if self.lookup is None:
            return Found()
        try:
            return self.lookup.find(sequence)
        except Exception:
            log.exception("looking up %s", sequence)
            return Found()

    def _send_single_card(self, room_id: str, event_id: str, sequence: str, index: int, found: Found) -> bool:
        try:
            data = self._fetch_card(sequence)
            width, height = png_dimensions(data)
            mxc_uri = self._upload_card(data, card_filename(sequence))
        except (CardError, MatrixError) as error:
            log.warning("card for %s in %s: %s; falling back to link", sequence, room_id, error)
            return False
        txn = transaction_id(event_id, index)
        path = f"/_matrix/client/v3/rooms/{_room(room_id)}/send/m.room.message/{txn}"
        content = image_reply_content(
            sequence,
            mxc_uri,
            size=len(data),
            width=width,
            height=height,
            event_id=event_id,
            found=found,
        )
        try:
            self.send(path, content)
        except MatrixError as error:
            log.warning("reply in %s: %s", room_id, error)
        return True

    def answer(self, room_id: str, event: dict[str, Any]) -> None:
        descriptions = wanted(event, self.user_id)
        event_id = event.get("event_id")
        if not descriptions or not isinstance(event_id, str):
            return
        if self._dedup_seconds > 0:
            now = time.monotonic()
            cutoff = now - self._dedup_seconds
            self._recent = {k: ts for k, ts in self._recent.items() if ts > cutoff}
            sender = str(event.get("sender") or "")
            localpart = sender[1:].split(":", 1)[0].lower() if sender.startswith("@") else sender.lower()
            is_bot_sender = localpart == "bigfatfish" or localpart.endswith(("bot", "_bot", "-bot"))
            if is_bot_sender:
                descriptions = [seq for seq in descriptions if (room_id, seq) not in self._recent]
                if not descriptions:
                    return
            for seq in descriptions:
                self._recent[(room_id, seq)] = now
        found = {sequence: self._find(sequence) for sequence in descriptions}
        fallback: list[str] = []
        if len(descriptions) == 1:
            if not self._send_single_card(room_id, event_id, descriptions[0], 0, found[descriptions[0]]):
                fallback.append(descriptions[0])
        else:
            fetched: list[tuple[str, bytes]] = []
            for sequence in descriptions:
                try:
                    data = self._fetch_card(sequence)
                    png_dimensions(data)
                except CardError as error:
                    log.warning("card for %s in %s: %s; falling back to link", sequence, room_id, error)
                    fallback.append(sequence)
                    continue
                fetched.append((sequence, data))
            if len(fetched) == 1:
                seq, data = fetched[0]
                width, height = png_dimensions(data)
                try:
                    mxc_uri = self._upload_card(data, card_filename(seq))
                    txn = transaction_id(event_id, 0)
                    path = f"/_matrix/client/v3/rooms/{_room(room_id)}/send/m.room.message/{txn}"
                    self.send(path, image_reply_content(
                        seq, mxc_uri, size=len(data), width=width, height=height, event_id=event_id,
                        found=found[seq],
                    ))
                except MatrixError as error:
                    log.warning("card upload/send for %s in %s: %s; falling back to link", seq, room_id, error)
                    fallback.append(seq)
            elif len(fetched) >= 2:
                seqs = [seq for seq, _ in fetched]
                try:
                    combined = stack_pngs([data for _, data in fetched])
                except CardError as error:
                    log.warning("combining %d cards in %s: %s; sending individually", len(fetched), room_id, error)
                    for idx, (seq, data) in enumerate(fetched):
                        width, height = png_dimensions(data)
                        try:
                            mxc_uri = self._upload_card(data, card_filename(seq))
                            txn = transaction_id(event_id, idx)
                            path = f"/_matrix/client/v3/rooms/{_room(room_id)}/send/m.room.message/{txn}"
                            self.send(path, image_reply_content(
                                seq, mxc_uri, size=len(data), width=width, height=height, event_id=event_id,
                                found=found[seq],
                            ))
                        except MatrixError as send_error:
                            log.warning("card for %s in %s: %s; falling back to link", seq, room_id, send_error)
                            fallback.append(seq)
                else:
                    width, height = png_dimensions(combined)
                    try:
                        mxc_uri = self._upload_card(combined, list_filename(seqs))
                        txn = transaction_id(event_id, "list")
                        path = f"/_matrix/client/v3/rooms/{_room(room_id)}/send/m.room.message/{txn}"
                        self.send(path, image_list_reply_content(
                            seqs, mxc_uri, size=len(combined), width=width, height=height, event_id=event_id,
                            found=found,
                        ))
                    except MatrixError as error:
                        log.warning("combined card in %s: %s; falling back to links", room_id, error)
                        fallback.extend(seqs)
        if fallback:
            txn = transaction_id(event_id, "fallback")
            path = f"/_matrix/client/v3/rooms/{_room(room_id)}/send/m.room.message/{txn}"
            try:
                self.send(path, reply_content(fallback, event_id, found))
            except MatrixError as error:
                log.warning("fallback reply in %s: %s", room_id, error)

    def _with_rate_limit(self, fn: Callable[[], T]) -> T:
        """Run one Matrix write, waiting out up to two 429 rate-limit responses."""
        for attempt in range(3):
            try:
                return fn()
            except MatrixError as error:
                if error.status == 429 and attempt < 2:
                    wait = error.retry_after_ms if error.retry_after_ms is not None else 1000
                    time.sleep(wait / 1000)
                    continue
                raise
        raise AssertionError("unreachable")

    def _upload_card(self, data: bytes, filename: str) -> str:
        """Reuse an upload only when the current single or stacked PNG has identical bytes."""
        digest = hashlib.sha256(data).digest()
        cached = self._uploads.get(digest)
        if cached is not None:
            self._uploads.move_to_end(digest)
            return cached
        uri = self._with_rate_limit(lambda: self.matrix.upload(data, "image/png", filename))
        self._uploads[digest] = uri
        if len(self._uploads) > CARD_CACHE_SIZE:
            self._uploads.popitem(last=False)
        return uri

    def send(self, path: str, content: dict[str, Any]) -> None:
        """Send one message, waiting out a rate limit instead of losing the answer to it."""
        self._with_rate_limit(lambda: self.matrix.call("PUT", path, body=content))

    def join_public_rooms(self) -> None:
        """Join every public room on the bot's homeserver, so a room added later is covered too.

        The homeserver's room directory is the list of public rooms; a room it names that refuses the
        join is left alone, and the listing is read a page at a time.
        """
        self._joined_at = time.monotonic()
        try:
            answer = self.matrix.call("GET", "/_matrix/client/v3/joined_rooms")
            joined = set(answer.get("joined_rooms") or []) if isinstance(answer, dict) else set()
            since = None
            for _ in range(20):
                params = {"limit": "100"}
                if since:
                    params["since"] = since
                answer = self.matrix.call("GET", "/_matrix/client/v3/publicRooms", params=params)
                if not isinstance(answer, dict):
                    break
                for room in answer.get("chunk") or []:
                    room_id = room.get("room_id") if isinstance(room, dict) else None
                    if isinstance(room_id, str) and room_id not in joined:
                        self._join(room_id)
                since = answer.get("next_batch")
                if not since:
                    break
        except (MatrixError, KeyError, TypeError, AttributeError) as error:
            log.warning("joining the public rooms: %s", error)

    def _join(self, room_id: str) -> None:
        try:
            self.matrix.call("POST", f"/_matrix/client/v3/join/{_room(room_id)}", body={})
        except MatrixError as error:
            # One room refusing (or failing) the join must not leave the rooms after it unread.
            if error.status in (403, 404):
                log.info("not joining %s: %s", room_id, error)
            else:
                log.warning("joining %s: %s", room_id, error)


def read_token(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8").strip()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Answer a description in the community chat with its rendered IDS Workshop card.")
    parser.add_argument("--homeserver", default=os.environ.get("MATRIX_HOMESERVER", HOMESERVER))
    parser.add_argument("--token", default=os.environ.get("MATRIX_ACCESS_TOKEN"),
                        help="the bot's access token; or give --token-file")
    parser.add_argument("--token-file", type=Path, help="file holding the bot's access token")
    parser.add_argument("--state", type=Path, help="file keeping the sync position between starts")
    parser.add_argument("--ids-index", type=Path,
                        help="where the BabelStone IDS index is kept; ids.sqlite3 beside --state by default")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    token = args.token or (read_token(args.token_file) if args.token_file else "")
    if not token:
        parser.error("a token is needed: --token-file, --token or MATRIX_ACCESS_TOKEN")
    index = args.ids_index or (args.state.parent / "ids.sqlite3" if args.state else None)
    Bot(Matrix(args.homeserver, token), State(args.state), lookup=Lookup(index)).run()


if __name__ == "__main__":
    main()
