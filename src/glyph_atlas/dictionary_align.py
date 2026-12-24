"""Open-vocabulary dictionary alignment combining han2ids IDS matching, local-window
bipartite headword assignment, and variant-aware double-row gloss alignment.

Historical rhyme dictionaries (e.g. 廣韻・四庫全書原本 vs 澤存堂本) contain rare/Ext-B
headwords outside closed-vocabulary classifiers and frequently permute headwords within a
homophone group (小韻). Matching predicted IDS strings via fixed-point atomic-leaf
expansion and solving local bipartite assignment handles both without trusting stale
published labels as hard anchors.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

_EDITORIAL_DEL = re.compile(r"［[^［］]*］")
_EDITORIAL_REPL = re.compile(r"([^〈〉]+)〈[^〈〉]+〉")
_BRACKETS = re.compile(r"[〈〉［］｛｝（）〖〗｟｠〘〙\s，。、；：！？]")
_TAG_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}|[A-Za-z0-9.,^$#\-]+")
_IDC_RE = re.compile(r"[⿰-⿿㇯]")

COMPONENT_VARIANTS: dict[str, str] = {
    "宫": "宮",
    "艹": "艸",
    "𥫗": "竹",
    "忄": "心",
    "氵": "水",
    "冫": "水",
    "扌": "手",
    "亻": "人",
    "訁": "言",
    "飠": "食",
    "𩙿": "食",
    "糹": "糸",
    "釒": "金",
    "钅": "金",
    "阝": "阜",
    "辶": "辵",
    "⻌": "辵",
    "灬": "火",
    "犭": "犬",
    "礻": "示",
    "衤": "衣",
    "月": "肉",
    "⺼": "肉",
    "⺝": "肉",
    "𤣩": "王",
    "⺮": "竹",
    "⺶": "羊",
    "⺗": "心",
    "⻊": "足",
    "匑": "躬",
    "卝": "艸",
    "风": "風",
    "马": "馬",
    "鸟": "鳥",
    "鱼": "魚",
    "门": "門",
}

# Common historical woodblock gloss allograph pairs (bidirectional lookup)
#: Characters both readers mistake for the key, from the 澤存堂 廣韻 check of 2026-12-24: each pair came
#: up at least three times, and every print sampled showed the key. A box read as one of them where
#: the text has the key is not evidence of a printed variant.
READER_CONFUSIONS: dict[str, str] = {
    "一": "二",
    "七": "士",
    "三": "亖",
    "世": "卌曲",
    "丸": "九",
    "之": "尐",
    "也": "曲",
    "二": "三亖",
    "人": "乂入",
    "以": "州",
    "佳": "隹",
    "兆": "非",
    "兒": "見",
    "兗": "充",
    "內": "禸",
    "刺": "剌",
    "十": "卝",
    "千": "干",
    "卑": "甲",
    "又": "㕛乂叉",
    "填": "埧",
    "子": "于",
    "字": "宇",
    "山": "屾",
    "日": "目",
    "昭": "眧",
    "曰": "日旦目",
    "曾": "會",
    "氏": "民",
    "水": "木",
    "津": "聿",
    "爲": "為",
    "狂": "彺",
    "白": "自",
    "百": "𦣻",
    "皃": "兒見",
    "皆": "眥",
    "真": "具",
    "稽": "㮷",
    "穀": "榖",
    "羽": "非",
    "肉": "禸",
    "臾": "更",
    "說": "訧誜",
    "豎": "堅",
    "郎": "郖",
    "銳": "銃",
    "閒": "間",
    "龍": "龖",
}

GLOSS_VARIANTS: dict[str, tuple[str, ...]] = {
    "慙": ("慚",),
    "慚": ("慙",),
    "崐": ("崑",),
    "崑": ("崐",),
    "崘": ("崙",),
    "崙": ("崘",),
    "高": ("髙",),
    "髙": ("高",),
    "國": ("国",),
    "国": ("國",),
    "獸": ("獣",),
    "獣": ("獸",),
    "聲": ("声",),
    "声": ("聲",),
    "皃": ("貌", "兒"),
    "貌": ("皃",),
    "爲": ("為",),
    "為": ("爲",),
    "説": ("說",),
    "說": ("説",),
    "於": ("于",),
    "羣": ("群",),
    "群": ("羣",),
    "峯": ("峰",),
    "峰": ("峯",),
    "竝": ("並", "并"),
    "並": ("竝",),
    "裏": ("裡",),
    "裡": ("裏",),
    "衆": ("眾",),
    "眾": ("衆",),
    "畧": ("略",),
    "略": ("畧",),
    "牀": ("床",),
    "床": ("牀",),
    "嬾": ("懶",),
    "懶": ("嬾",),
    "噐": ("器",),
    "器": ("噐",),
    "濶": ("闊",),
    "闊": ("濶",),
    "譌": ("訛",),
    "訛": ("譌",),
    "蘪": ("麋",),
    "麋": ("蘪",),
}

# Forms whose Japanese/simplified classifier classes can fire on traditional woodblock crops;
# disambiguate visually via han2ids IDS similarity rather than blindly converting.
DISAMBIGUATE_SHINJITAI: frozenset[str] = frozenset({"声", "聲", "国", "國", "獣", "獸"})

_FANQIE_TAIL_RE = re.compile(r"^(.+?)([一-龥𠀀-𯿽]{2}切)([一二三四五六七八九十百又]+)?$")


def clean_printed(text: str) -> str:
    """Keep printed characters from tshet-uinh-data markup (drop ［…］, keep A in A〈B〉)."""
    s = _EDITORIAL_DEL.sub("", text or "")
    s = _EDITORIAL_REPL.sub(r"\1", s)
    return _BRACKETS.sub("", s)


def load_guangyun_entries(csv_path: Path) -> list[tuple[str, str]]:
    """Load (headword, cleaned_gloss) tuples in order from 廣韻.csv."""
    entries: list[tuple[str, str]] = []
    with csv_path.open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            hw = clean_printed(row.get("字頭", ""))
            gl = clean_printed(row.get("釋義", ""))
            if not hw:
                continue
            entries.append((hw[0] if len(hw) == 1 else hw, gl))
    return entries


def load_rhyme_starts(csv_path: Path) -> set[int]:
    """Indices, as numbered by `load_guangyun_entries`, of each rhyme's first entry."""
    starts: set[int] = set()
    index = 0
    previous = None
    with csv_path.open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            if not clean_printed(row.get("字頭", "")):
                continue
            rhyme = row.get("韻目原貌", "")
            if rhyme != previous:
                starts.add(index)
                previous = rhyme
            index += 1
    return starts


def load_ids_table(ids_corpus_gz: Path) -> dict[str, list[str]]:
    """Load character -> list of IDS decompositions from ids-input's `ids-corpus.json.gz`."""
    c2ids: dict[str, list[str]] = {}
    if not ids_corpus_gz or not ids_corpus_gz.exists():
        return c2ids
    with gzip.open(ids_corpus_gz, "rt", encoding="utf-8") as fh:
        corpus = json.load(fh)
    rows = (corpus.get("descriptions") or {}).get("rows") or []
    for row in rows:
        if len(row) < 7 or row[6] != "ready":
            continue
        subj = row[0]
        if not isinstance(subj, str) or not subj.startswith("ucs:"):
            continue
        try:
            ch = chr(int(subj[4:], 16))
        except ValueError:
            continue
        raw = row[2] or row[1]
        if not isinstance(raw, str):
            continue
        s = _TAG_RE.sub("", raw).strip()
        if s and s not in c2ids.get(ch, ()):
            c2ids.setdefault(ch, []).append(s)
    return c2ids


def norm_ids(s: str, var_map: Mapping[str, str] = COMPONENT_VARIANTS) -> str:
    return "".join(var_map.get(ch, ch) for ch in s)


def leaves(s: str, var_map: Mapping[str, str] = COMPONENT_VARIANTS) -> set[str]:
    return {var_map.get(ch, ch) for ch in _IDC_RE.sub("", s) if ch.strip()}


def expand_atomic_leaves(
    s: str,
    c2ids: Mapping[str, Sequence[str]],
    var_map: Mapping[str, str] = COMPONENT_VARIANTS,
    max_depth: int = 8,
) -> set[str]:
    """Expand IDS components to fixed-point atomic leaves so different bracketings or depths match."""
    cur = leaves(s, var_map)
    seen: set[str] = set()
    for _ in range(max_depth):
        nxt: set[str] = set()
        changed = False
        for ch in cur:
            decs = c2ids.get(ch)
            if decs and decs[0] != ch and ch not in seen:
                sub = leaves(decs[0], var_map)
                if sub and sub != {ch}:
                    seen.add(ch)
                    nxt |= sub
                    changed = True
                    continue
            nxt.add(ch)
        cur = nxt
        if not changed:
            break
    return cur


def ids_similarity(
    pred_ids: str,
    cand_char: str,
    c2ids: Mapping[str, Sequence[str]],
    var_map: Mapping[str, str] = COMPONENT_VARIANTS,
) -> float:
    """Similarity in [0, 1] between a predicted IDS string and a candidate character."""
    if not pred_ids or not cand_char:
        return 0.0
    if pred_ids == cand_char:
        return 1.0
    p_norm = norm_ids(pred_ids, var_map)
    if p_norm == norm_ids(cand_char, var_map):
        return 1.0

    cand_decs = c2ids.get(cand_char) or (cand_char,)
    best = 0.0
    p_top = leaves(pred_ids, var_map)
    p_atom = expand_atomic_leaves(pred_ids, c2ids, var_map)
    for dec in cand_decs:
        d_norm = norm_ids(dec, var_map)
        if p_norm == d_norm:
            return 1.0
        d_top = leaves(dec, var_map)
        d_atom = expand_atomic_leaves(dec, c2ids, var_map)
        top_j = len(p_top & d_top) / len(p_top | d_top) if (p_top and d_top) else 0.0
        atom_j = len(p_atom & d_atom) / len(p_atom | d_atom) if (p_atom and d_atom) else 0.0
        seq = SequenceMatcher(None, p_norm, d_norm).ratio()
        score = max(0.82 * atom_j + 0.18 * seq, 0.45 * top_j + 0.40 * atom_j + 0.15 * seq)
        best = max(best, score)
    return best


def locate_page_window(
    preds: Sequence[tuple[str, float]],
    entries: Sequence[tuple[str, str]],
    c2ids: Mapping[str, Sequence[str]],
    var_map: Mapping[str, str] = COMPONENT_VARIANTS,
) -> tuple[int, int]:
    """Locate the candidate entry slice [start, end) for a page via inverted IDS voting."""
    n = len(preds)
    if n == 0 or not entries:
        return 0, 0
    inv: dict[str, list[int]] = {}
    for idx, (hw, _) in enumerate(entries):
        inv.setdefault(norm_ids(hw, var_map), []).append(idx)
        for dec in c2ids.get(hw, ()):
            inv.setdefault(norm_ids(dec, var_map), []).append(idx)

    votes: dict[int, float] = {}
    for pos, (pids, conf) in enumerate(preds):
        if conf < 0.35:
            continue
        hits = set(inv.get(norm_ids(pids, var_map), ()))
        if not hits or len(hits) > 40:
            continue
        weight = conf / (1.0 + 0.15 * len(hits))
        for eidx in hits:
            anchor = eidx - pos
            for b in range((anchor // 6) - 1, (anchor // 6) + 2):
                votes[b] = votes.get(b, 0.0) + weight
    if not votes:
        return 0, 0
    best_bin = max(votes, key=votes.__getitem__)
    center = best_bin * 6
    margin = max(25, n)
    return max(0, center - margin), min(len(entries), center + n + margin)


def match_headwords_bipartite(
    preds: Sequence[tuple[str, float]],
    cand_hws: Sequence[str],
    c2ids: Mapping[str, Sequence[str]],
    var_map: Mapping[str, str] = COMPONENT_VARIANTS,
    *,
    min_sim: float = 0.42,
    max_dist: float = 12.0,
    exact_max_dist: float = 28.0,
    hw_probs: np.ndarray | None = None,
    class_to_idx: Mapping[str, int] | None = None,
    other_idx: int = 0,
) -> dict[int, tuple[int, str, float]]:
    """Match headword predictions to candidate entries using monotonic anchoring followed
    by local-window maximum-weight bipartite assignment (handles within-小韻 permutations
    while penalizing jumps across anchored group boundaries).

    When `hw_probs` and `class_to_idx` are provided (e.g. from the 20k han2ids CosFace head),
    the similarity matrix fuses `max(ids_similarity, char_probability)` so characters whose
    han2ids stroke formulas diverge from canonical IDS (e.g. 烏, 麤, 胥, 疋, 毋) still anchor.
    """
    n, m = len(preds), len(cand_hws)
    if n == 0 or m == 0:
        return {}
    sim = np.zeros((n, m), dtype=np.float64)
    for i in range(n):
        for j in range(m):
            s = ids_similarity(preds[i][0], cand_hws[j], c2ids, var_map)
            if hw_probs is not None and class_to_idx is not None:
                p_ch, in_v, _ = char_probability(hw_probs[i], cand_hws[j], class_to_idx, other_idx)
                if in_v and p_ch > s:
                    s = p_ch
            sim[i, j] = s

    # Pass 1: monotonic DP on high-confidence matches only (>=0.78) to build smooth position curve
    neg = -1e9
    dp = np.full((n + 1, m + 1), neg)
    bt = np.zeros((n + 1, m + 1), dtype=np.int8)
    dp[0, :] = 0.0
    bt[0, 1:] = 3
    for i in range(1, n + 1):
        dp[i, 0] = dp[i - 1, 0] - 0.35
        bt[i, 0] = 2
        for j in range(1, m + 1):
            s = sim[i - 1, j - 1]
            m_sc = dp[i - 1, j - 1] + (3.0 * s - 1.8 if s >= 0.78 else -1.2)
            sb = dp[i - 1, j] - 0.35
            se = dp[i, j - 1] - 0.08
            if m_sc >= sb and m_sc >= se:
                dp[i, j], bt[i, j] = m_sc, 1
            elif sb >= se:
                dp[i, j], bt[i, j] = sb, 2
            else:
                dp[i, j], bt[i, j] = se, 3

    best_j = int(np.argmax(dp[n]))
    i, j = n, best_j
    anchors: dict[int, int] = {}
    while i > 0:
        op = int(bt[i, j])
        if op == 1:
            if sim[i - 1, j - 1] >= 0.85:
                anchors[i - 1] = j - 1
            i -= 1
            j -= 1
        elif op == 2:
            i -= 1
        else:
            j -= 1

    if anchors:
        sorted_a = sorted(anchors.keys())
        ax = np.array(sorted_a, dtype=np.float64)
        ay = np.array([anchors[k] for k in sorted_a], dtype=np.float64)
        expected = np.interp(np.arange(n, dtype=np.float64), ax, ay)
        if ax[0] > 0:
            for k in range(int(ax[0])):
                expected[k] = ay[0] - (ax[0] - k)
        if ax[-1] < n - 1:
            for k in range(int(ax[-1]) + 1, n):
                expected[k] = ay[-1] + (k - ax[-1])
    else:
        sorted_a = []
        expected = np.linspace(0, max(0, m - 1), n)

    # Pass 2: local bipartite assignment with soft anchor-bracket guard
    # Jumping far behind the nearest preceding anchor (e.g. matching distant 躬 before 穹)
    # incurs an extra boundary penalty so local variant 匑 wins cleanly.
    score_mat = np.full((n, m), -1e6, dtype=np.float64)
    for i in range(n):
        prev_anchors = [anchors[k] for k in sorted_a if k < i]
        next_anchors = [anchors[k] for k in sorted_a if k > i]
        prev_bound = max(prev_anchors) if prev_anchors else None
        next_bound = min(next_anchors) if next_anchors else None
        for j in range(m):
            dist = abs(j - expected[i])
            cap = exact_max_dist if sim[i, j] >= 0.90 else max_dist
            if dist <= cap and sim[i, j] >= min_sim:
                margin = 10 if sim[i, j] >= 0.90 else 6
                out_of_bracket = (prev_bound is not None and j < prev_bound - margin) or (
                    next_bound is not None and j > next_bound + margin
                )
                boundary_pen = (0.35 if sim[i, j] >= 0.99 else 0.50) if out_of_bracket else 0.0
                score_mat[i, j] = sim[i, j] - 0.010 * dist - boundary_pen

    out: dict[int, tuple[int, str, float]] = {}
    try:
        from scipy.optimize import linear_sum_assignment

        pad = np.full((n, n), 0.40, dtype=np.float64)
        full = np.hstack([score_mat, pad])
        row_ind, col_ind = linear_sum_assignment(-full)
        for r, c in zip(row_ind, col_ind, strict=True):
            if c < m and score_mat[r, c] > 0.40:
                out[int(r)] = (int(c), cand_hws[c], float(sim[r, c]))
    except ImportError:
        pairs = [
            (score_mat[r, c], r, c)
            for r in range(n)
            for c in range(m)
            if score_mat[r, c] > 0.40
        ]
        pairs.sort(reverse=True)
        used_r: set[int] = set()
        used_c: set[int] = set()
        for _, r, c in pairs:
            if r not in used_r and c not in used_c:
                used_r.add(r)
                used_c.add(c)
                out[r] = (c, cand_hws[c], float(sim[r, c]))
    return out


def fill_headword_slots(
    matched: Mapping[int, int],
    n_heads: int,
) -> dict[int, int]:
    """Place unmatched headwords whose entry is fixed by their matched neighbours.

    `matched` maps reading position to entry index. A run of unmatched positions is placed
    only when the entries still free between its two neighbours number exactly the run.
    """
    used = set(matched.values())
    placed: dict[int, int] = {}
    known = sorted(matched)
    for left, right in pairwise(known):
        run = range(left + 1, right)
        free = [e for e in range(matched[left] + 1, matched[right]) if e not in used]
        if run and len(free) == len(run):
            placed.update(zip(run, free, strict=True))
            used.update(free)
    return {pos: entry for pos, entry in placed.items() if pos < n_heads}


def rhyme_number_heads(matched: Mapping[int, int], rhyme_starts: set[int]) -> set[int]:
    """Positions of rhyme numbers (五○支) that were cut as headwords.

    They stand directly before a rhyme's first entry, with no entry missing in between.
    """
    used = set(matched.values())
    found: set[int] = set()
    known = sorted(matched)
    for left, right in pairwise(known):
        first = matched[right]
        missing = any(e not in used for e in range(matched[left] + 1, first))
        if first in rhyme_starts and matched[left] < first and not missing:
            found.update(range(left + 1, right))
    return found


def entry_head_count(
    matched: Mapping[int, int],
    n_heads: int,
    last_entry: int,
    *,
    min_share: float = 0.75,
    min_tail: int = 5,
) -> int:
    """Count the leading headwords on a page that belong to dictionary entries.

    Entries follow the list closely, so a real match has a neighbour on the page whose entry
    is a neighbour in the list. Chance matches in appendices do not. The page is cut where
    that sequence stops; a shorter tail than `min_tail` is left to the caller as unread heads.
    """

    def in_sequence(pos: int) -> bool:
        entry = matched.get(pos)
        return entry is not None and any(
            abs(matched[other] - entry) <= 3
            for other in range(pos - 3, pos + 4)
            if other != pos and other in matched
        )

    best = count = score = 0
    for pos in range(n_heads):
        score += 1 if in_sequence(pos) else -1
        if score > best:
            best, count = score, pos + 1
    if not count or (count + best) / 2 < min_share * count:
        return 0
    last = max(pos for pos in range(count) if in_sequence(pos))
    for pos in range(count, n_heads):
        # The sequence resumes where it should after a damaged stretch
        if in_sequence(pos) and abs(matched[pos] - matched[last] - (pos - last)) <= 3:
            last, count = pos, pos + 1
    if n_heads - count < min_tail:
        return n_heads
    owed = last_entry - max(matched[pos] for pos in range(count) if in_sequence(pos))
    if owed < min_tail:
        # Heads still owed before the last entry were unread, not absent
        return min(n_heads, count + owed)
    return count if count >= min_tail else 0


def gloss_supports_entry(
    alignment: Mapping[int, tuple[str, float, bool]],
    n_boxes: int,
    *,
    min_prob: float = 0.05,
) -> bool:
    """Whether at least half of the gloss boxes read as the entry's own gloss."""
    hits = sum(1 for _, prob, _ in alignment.values() if prob >= min_prob)
    return n_boxes == 0 or hits * 2 >= n_boxes


def group_columns(cuts: Sequence[tuple[int, Mapping[str, Any]]]) -> list[list[tuple[int, Mapping[str, Any]]]]:
    """Group active body cuts into vertical columns ordered right-to-left."""
    hw_ws = [c["b"][2] - c["b"][0] for _, c in cuts if c["r"] == "headword"]
    col_w = float(np.median(hw_ws)) if hw_ws else 110.0
    items = sorted(cuts, key=lambda ic: -(ic[1]["b"][0] + ic[1]["b"][2]) * 0.5)
    cols: list[list[tuple[int, Mapping[str, Any]]]] = []
    col_xs: list[float] = []
    for ic in items:
        cx = (ic[1]["b"][0] + ic[1]["b"][2]) * 0.5
        best_j, best_d = -1, 1e9
        for j, mx in enumerate(col_xs):
            d = abs(cx - mx)
            if d < best_d:
                best_d, best_j = d, j
        if best_j >= 0 and best_d <= 0.58 * col_w:
            cols[best_j].append(ic)
            hxs = [(x[1]["b"][0] + x[1]["b"][2]) * 0.5 for x in cols[best_j] if x[1]["r"] == "headword"]
            all_xs = [(x[1]["b"][0] + x[1]["b"][2]) * 0.5 for x in cols[best_j]]
            col_xs[best_j] = float(np.median(hxs)) if hxs else float(np.median(all_xs))
        else:
            cols.append([ic])
            col_xs.append(cx)
    order = sorted(range(len(cols)), key=lambda j: -col_xs[j])
    return [cols[j] for j in order]


def order_page_stream(
    active: Sequence[Mapping[str, Any]],
) -> tuple[list[int], list[tuple[int, list[int]]]]:
    """Return ordered headword indices and (headword_idx_or_-1, gloss_box_indices) segments."""
    body = [(i, c) for i, c in enumerate(active) if c["r"] in ("headword", "gloss")]
    if not body:
        return [], []
    cols = group_columns(body)
    hw_ws = [c["b"][2] - c["b"][0] for _, c in body if c["r"] == "headword"]
    col_w = float(np.median(hw_ws)) if hw_ws else 110.0

    stream: list[tuple[int, list[int]]] = []
    cur_hw = -1
    cur_glosses: list[int] = []

    for col in cols:
        col_sorted = sorted(col, key=lambda ic: (ic[1]["b"][1] + ic[1]["b"][3]) * 0.5)
        seg_glosses: list[tuple[int, Mapping[str, Any]]] = []

        def flush_seg(sg: list[tuple[int, Mapping[str, Any]]], dest: list[int]) -> None:
            if not sg:
                return
            xs = [(c["b"][0] + c["b"][2]) * 0.5 for _, c in sg]
            if len(xs) >= 2 and (max(xs) - min(xs)) >= 0.28 * col_w:
                mid = (max(xs) + min(xs)) * 0.5
                right = sorted([ic for ic in sg if (ic[1]["b"][0] + ic[1]["b"][2]) * 0.5 >= mid], key=lambda ic: ic[1]["b"][1])
                left = sorted([ic for ic in sg if (ic[1]["b"][0] + ic[1]["b"][2]) * 0.5 < mid], key=lambda ic: ic[1]["b"][1])
                dest.extend(idx for idx, _ in right)
                dest.extend(idx for idx, _ in left)
            else:
                dest.extend(idx for idx, _ in sorted(sg, key=lambda ic: ic[1]["b"][1]))
            sg.clear()

        for ic in col_sorted:
            if ic[1]["r"] == "headword":
                flush_seg(seg_glosses, cur_glosses)
                if cur_hw >= 0 or cur_glosses:
                    stream.append((cur_hw, cur_glosses))
                cur_hw = ic[0]
                cur_glosses = []
            else:
                seg_glosses.append(ic)
        flush_seg(seg_glosses, cur_glosses)

    if cur_hw >= 0 or cur_glosses:
        stream.append((cur_hw, cur_glosses))
    hw_indices = [hw for hw, _ in stream if hw >= 0]
    return hw_indices, stream


def _decode_class_label(label: str) -> str | None:
    if not label or label == "other":
        return None
    if len(label) == 1:
        return label
    if label.startswith("U+"):
        try:
            return chr(int("0x" + label.removeprefix("U+"), 0))
        except ValueError:
            return None
    return None


def gloss_order_candidates(gloss_text: str) -> list[str]:
    """Return gloss text in original order plus 反切-first order (e.g. 去宮切高也七 for 四庫全書)."""
    if not gloss_text:
        return []
    out = [gloss_text]
    m = _FANQIE_TAIL_RE.match(gloss_text)
    if m:
        body, fanqie, count = m.group(1), m.group(2), m.group(3) or ""
        reordered = f"{fanqie}{body}{count}"
        if reordered != gloss_text:
            out.append(reordered)
    return out


def char_probability(
    probs_row: np.ndarray,
    ch: str,
    class_to_idx: Mapping[str, int],
    other_idx: int,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
) -> tuple[float, bool, str]:
    """Return (best_prob_across_char_and_allographs, is_in_vocab, winning_printed_char)."""
    cands = [ch, *variant_map.get(ch, ())]
    best = -1.0
    best_cand = ch
    in_vocab = False
    for cand in cands:
        idx = class_to_idx.get(cand)
        if idx is None and len(cand) == 1:
            idx = class_to_idx.get(f"U+{ord(cand):04X}")
        if idx is not None:
            in_vocab = True
            p = float(probs_row[idx])
            if p > best:
                best = p
                best_cand = cand
    if not in_vocab:
        return float(probs_row[other_idx]), False, ch
    return max(best, 0.0), True, best_cand


def _best_ids_candidate(
    pred_ids: str,
    ch: str,
    c2ids: Mapping[str, Sequence[str]],
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
) -> tuple[float, str]:
    best_sim = -1.0
    best_cand = ch
    for cand in (ch, *variant_map.get(ch, ())):
        sc = ids_similarity(pred_ids, cand, c2ids)
        if sc > best_sim:
            best_sim = sc
            best_cand = cand
    return max(best_sim, 0.0), best_cand


def _misread_as(
    probs_row: np.ndarray, expected: str, idx_to_class: Sequence[str] | None, floor: float = 0.05
) -> float:
    """The classifier's confidence in a known misreading of `expected`, or 0 if that is not its first choice."""
    if idx_to_class is None or expected not in READER_CONFUSIONS:
        return 0.0
    top_k = int(np.argmax(probs_row))
    top_p = float(probs_row[top_k])
    if top_k >= len(idx_to_class) or top_p < floor:
        return 0.0
    return top_p if _decode_class_label(idx_to_class[top_k]) in READER_CONFUSIONS[expected] else 0.0


def _printed_variant(
    probs_row: np.ndarray,
    pred_ids: str,
    expected: str,
    idx_to_class: Sequence[str],
    c2ids: Mapping[str, Sequence[str]],
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
) -> str | None:
    """The classifier's first choice, if han2ids spells exactly that and not the expected character."""
    top_k = int(np.argmax(probs_row))
    if top_k >= len(idx_to_class) or float(probs_row[top_k]) < 0.25:
        return None
    ch = _decode_class_label(idx_to_class[top_k])
    forms = (expected, *variant_map.get(expected, ()))
    if not ch or ch in forms or ch in READER_CONFUSIONS.get(expected, "") or pred_ids not in c2ids.get(ch, ()):
        return None
    return None if any(pred_ids in c2ids.get(c, ()) for c in forms) else ch


def align_gloss_sequence(
    probs: np.ndarray,
    box_indices: Sequence[int],
    target_chars: Sequence[str],
    class_to_idx: Mapping[str, int],
    other_idx: int,
    *,
    skip_box_pen: float = -3.0,
    skip_char_pen: float = -2.2,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
    oov_ids: Mapping[int, str] | None = None,
    c2ids: Mapping[str, Sequence[str]] | None = None,
    idx_to_class: Sequence[str] | None = None,
    veto_thresh: float = 0.85,
    visual_fallback_thresh: float = 0.80,
) -> dict[int, tuple[str, float, bool]]:
    """Bounded DP aligning gloss boxes to target characters with allograph emission,
    optional han2ids OOV scoring, and high-confidence visual veto/fallback."""
    out, _ = _align_gloss_dp(
        probs,
        box_indices,
        target_chars,
        class_to_idx,
        other_idx,
        skip_box_pen=skip_box_pen,
        skip_char_pen=skip_char_pen,
        variant_map=variant_map,
        oov_ids=oov_ids,
        c2ids=c2ids,
        idx_to_class=idx_to_class,
        veto_thresh=veto_thresh,
        visual_fallback_thresh=visual_fallback_thresh,
    )
    return out


def _align_gloss_dp(
    probs: np.ndarray,
    box_indices: Sequence[int],
    target_chars: Sequence[str],
    class_to_idx: Mapping[str, int],
    other_idx: int,
    *,
    skip_box_pen: float = -3.0,
    skip_char_pen: float = -2.2,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
    oov_ids: Mapping[int, str] | None = None,
    c2ids: Mapping[str, Sequence[str]] | None = None,
    idx_to_class: Sequence[str] | None = None,
    veto_thresh: float = 0.85,
    visual_fallback_thresh: float = 0.80,
) -> tuple[dict[int, tuple[str, float, bool]], float]:
    n, m = len(box_indices), len(target_chars)
    if n == 0 or m == 0:
        return {}, 0.0
    neg = -1e18
    dp = np.full((n + 1, m + 1), neg, dtype=np.float64)
    bt = np.zeros((n + 1, m + 1), dtype=np.int8)
    dp[0, 0] = 0.0
    for i in range(1, n + 1):
        dp[i, 0] = dp[i - 1, 0] + skip_box_pen
        bt[i, 0] = 2
    for j in range(1, m + 1):
        dp[0, j] = dp[0, j - 1] + skip_char_pen
        bt[0, j] = 3

    def score_cell(bidx: int, ch: str) -> tuple[float, float, bool, str]:
        row = probs[bidx]
        p, in_vocab, cand = char_probability(row, ch, class_to_idx, other_idx, variant_map)
        if misread := _misread_as(row, ch, idx_to_class):
            # A known misreading is evidence for the text, unless han2ids spells an allograph of it
            if oov_ids and c2ids and bidx in oov_ids:
                sim, ids_cand = _best_ids_candidate(oov_ids[bidx], ch, c2ids, variant_map)
                if sim >= 0.55 and ids_cand not in READER_CONFUSIONS[ch]:
                    return math.log(max(sim, misread)), max(sim, misread), True, ids_cand
            return math.log(misread), misread, True, ch
        if oov_ids and c2ids and bidx in oov_ids:
            if not in_vocab or p < 0.05:
                sim, ids_cand = _best_ids_candidate(oov_ids[bidx], ch, c2ids, variant_map)
                if sim >= 0.55:
                    # A similar printed character holds the slot under its own name
                    printed = None
                    if idx_to_class is not None:
                        printed = _printed_variant(row, oov_ids[bidx], ch, idx_to_class, c2ids, variant_map)
                    return math.log(max(sim, 1e-4)), sim, True, printed or ids_cand
            elif cand in DISAMBIGUATE_SHINJITAI:
                # Inspect the actual printed structure (e.g. 聲 vs 声) via han2ids instead of blindly converting
                sim, ids_cand = _best_ids_candidate(oov_ids[bidx], ch, c2ids, variant_map)
                if sim >= 0.45:
                    cand = ids_cand
        emit = math.log(max(p, 0.008)) if in_vocab else math.log(max(p, 0.05)) - 0.5
        return emit, p, in_vocab, cand

    for i in range(1, n + 1):
        bidx = box_indices[i - 1]
        for j in range(1, m + 1):
            emit, _, _, _ = score_cell(bidx, target_chars[j - 1])
            m_sc = dp[i - 1, j - 1] + emit
            sb = dp[i - 1, j] + skip_box_pen
            se = dp[i, j - 1] + skip_char_pen
            if m_sc >= sb and m_sc >= se:
                dp[i, j], bt[i, j] = m_sc, 1
            elif sb >= se:
                dp[i, j], bt[i, j] = sb, 2
            else:
                dp[i, j], bt[i, j] = se, 3

    out: dict[int, tuple[str, float, bool]] = {}
    i, j = n, m
    while i > 0 or j > 0:
        op = int(bt[i, j])
        if op == 1 and i > 0 and j > 0:
            bidx = box_indices[i - 1]
            _, p, in_vocab, cand = score_cell(bidx, target_chars[j - 1])
            out[bidx] = (cand, p, in_vocab)
            i -= 1
            j -= 1
        elif op == 2 and i > 0:
            i -= 1
        else:
            j -= 1

    # High-confidence visual veto and fallback for edition textual variants (e.g. 獸如豕 vs 獸似豕)
    if idx_to_class is not None:
        for bidx in box_indices:
            row = probs[bidx]
            top_k = int(np.argmax(row))
            top_p = float(row[top_k])
            vis_ch = _decode_class_label(idx_to_class[top_k]) if top_k < len(idx_to_class) else None
            if not vis_ch:
                continue
            if oov_ids and c2ids and bidx in oov_ids and vis_ch in DISAMBIGUATE_SHINJITAI:
                sim, ids_cand = _best_ids_candidate(oov_ids[bidx], vis_ch, c2ids, variant_map)
                if sim >= 0.45:
                    vis_ch = ids_cand
            if bidx in out:
                al_ch, al_p, _ = out[bidx]
                equiv = {al_ch, *variant_map.get(al_ch, ())}
                if vis_ch not in equiv and top_p >= veto_thresh and al_p < 0.05:
                    out[bidx] = (vis_ch, top_p, True)
            elif top_p >= visual_fallback_thresh:
                out[bidx] = (vis_ch, top_p, True)

    return out, float(dp[n, m])


def align_gloss_best_order(
    probs: np.ndarray,
    box_indices: Sequence[int],
    gloss_text: str,
    class_to_idx: Mapping[str, int],
    other_idx: int,
    *,
    skip_box_pen: float = -3.0,
    skip_char_pen: float = -2.2,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
    oov_ids: Mapping[int, str] | None = None,
    c2ids: Mapping[str, Sequence[str]] | None = None,
    idx_to_class: Sequence[str] | None = None,
    is_page_end: bool = False,
) -> dict[int, tuple[str, float, bool]]:
    """Align gloss boxes against both 釋義+反切 and 反切+釋義 orderings, returning the higher-scoring fit.

    Only truncates the candidate gloss when `is_page_end=True` (where the final entry may spill onto
    the next page); mid-page entries are kept in full so edition abbreviations (e.g. 四庫's 楓 gloss
    omitting middle clauses before 山海經曰黃帝殺蚩尤…) still reach the trailing text.
    """
    best_out: dict[int, tuple[str, float, bool]] = {}
    best_score = -1e18
    cap = max(len(box_indices) + 8, int(len(box_indices) * 1.4)) if is_page_end else None
    for cand_text in gloss_order_candidates(gloss_text):
        seq = list(cand_text[:cap]) if cap is not None else list(cand_text)
        out, sc = _align_gloss_dp(
            probs,
            box_indices,
            seq,
            class_to_idx,
            other_idx,
            skip_box_pen=skip_box_pen,
            skip_char_pen=skip_char_pen,
            variant_map=variant_map,
            oov_ids=oov_ids,
            c2ids=c2ids,
            idx_to_class=idx_to_class,
        )
        if sc > best_score:
            best_score = sc
            best_out = out
    return best_out


def align_leading_gloss(
    probs: np.ndarray,
    gloss_boxes: Sequence[int],
    entries: Sequence[tuple[str, str]],
    first_entry_idx: int,
    class_to_idx: Mapping[str, int],
    other_idx: int,
    *,
    lookback: int = 6,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
    oov_ids: Mapping[int, str] | None = None,
    c2ids: Mapping[str, Sequence[str]] | None = None,
    idx_to_class: Sequence[str] | None = None,
) -> dict[int, tuple[str, float, bool]]:
    """Align top-of-page continuation gloss boxes (hw_idx < 0) against entries preceding first_entry_idx."""
    if not gloss_boxes or first_entry_idx <= 0:
        return {}
    best_aligned: dict[int, tuple[str, float, bool]] = {}
    best_hits = -1
    for cand_epos in range(max(0, first_entry_idx - lookback), first_entry_idx):
        gloss_text = entries[cand_epos][1]
        if not gloss_text:
            continue
        al = align_gloss_sequence(
            probs,
            gloss_boxes,
            list(gloss_text),
            class_to_idx,
            other_idx,
            skip_box_pen=-3.0,
            skip_char_pen=-1.6,
            variant_map=variant_map,
            oov_ids=oov_ids,
            c2ids=c2ids,
            idx_to_class=idx_to_class,
        )
        hits = sum(1 for _, (_, gp, _) in al.items() if gp >= 0.05)
        if hits > best_hits:
            best_hits = hits
            best_aligned = al
    return best_aligned


def resolve_low_prob_gloss(
    aligned_char: str,
    aligned_prob: float,
    probs_row: np.ndarray,
    idx_to_class: Sequence[str],
    pred_ids: str,
    c2ids: Mapping[str, Sequence[str]],
    *,
    seg_confident: bool = False,
    variant_map: Mapping[str, Sequence[str]] = GLOSS_VARIANTS,
) -> str | None:
    """Resolve a low-probability DP-aligned gloss box using han2ids structural verification.

    - If the classifier's first choice is another character and han2ids spells exactly that
      character, accept it, however similar it is to the aligned one (e.g. 俗作𪔢 vs 俗作𪔴).
    - If han2ids structurally confirms the aligned character (or an allograph, sim >= 0.55),
      accept the confirmed form (rescues lookalikes such as 聞 vs 眀 where classifier top-1 fired).
    - If the first choice is a known misreading of the aligned character (READER_CONFUSIONS), keep the
      aligned one.
    - Otherwise, if the classifier strongly favors a different character (top_p >= 0.40,
      aligned_prob < 1e-4) and han2ids does not support the aligned character (sim < 0.30) in a
      confident segment, accept the edition's printed variant (e.g. 去弓切 vs 去宮切).
    """
    top_k = int(np.argmax(probs_row))
    top_p = float(probs_row[top_k])
    vis_ch = _decode_class_label(idx_to_class[top_k]) if top_k < len(idx_to_class) else None
    if printed := _printed_variant(probs_row, pred_ids, aligned_char, idx_to_class, c2ids, variant_map):
        return printed
    al_sim, al_cand = _best_ids_candidate(pred_ids, aligned_char, c2ids, variant_map)
    if al_sim >= 0.55:
        return aligned_char if al_cand in READER_CONFUSIONS.get(aligned_char, "") else al_cand
    if vis_ch and vis_ch in READER_CONFUSIONS.get(aligned_char, ""):
        return aligned_char
    if vis_ch and vis_ch != aligned_char and top_p >= 0.40 and aligned_prob < 1e-4 and al_sim < 0.30:
        vis_sim, vis_cand = _best_ids_candidate(pred_ids, vis_ch, c2ids, variant_map)
        if vis_sim >= 0.55 or seg_confident:
            return vis_cand if vis_sim >= 0.55 else vis_ch
    return None
