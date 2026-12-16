"""Align Honkoku (`hl:`/`hk:`) gapfill crops to human-proofread Honkoku page transcriptions.

Provides:
- Ground-truth transcription lookup for Honkoku (`page_texts.parquet`) and Wikisource pages,
  used as a guard in `ocr_type_books.py` and `fill_honkoku_gaps.py` so blind OCR is never run
  when human-proofread transcription text already exists.
- Two-level visual-anchored DP alignment (columns-to-lines, then boxes-to-characters) using
  existing `ex:` crops as hard anchors and the local ONNX classifier for unlabelled or
  OCR-polluted `hl-gap:` crops.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from . import koji, refs
from .rare_chars import DOCUMENT_ROLES, NOTATION

DEFAULT_HONKOKU_ROOT = Path("work/honkoku-collection/books")

# Sentence punctuation and structural markers that are not filed as character graphemes.
_NON_CHAR_RE = re.compile(
    r"[\s\u3000。、，．・「」『』（）()【】《》〔〕〈〉！？!?:：;；…‥—―〜～・･.,'\"`~^|\\/\\*+=<>#@$%&○●◎□■△▲▽▼◇◆※]+"
)


@lru_cache(maxsize=512)
def _load_doc_page_texts(doc_dir: str) -> dict[int, str]:
    """Load `{1-based page_number: text_raw}` for one Honkoku book directory."""
    path = Path(doc_dir) / "page_texts.parquet"
    if not path.exists():
        return {}
    table = pq.read_table(path, columns=["page_id", "text_raw"])
    out: dict[int, str] = {}
    for row in table.to_pylist():
        pid = row.get("page_id") or ""
        tail = pid.rsplit(":", 1)[-1]
        if tail.isdigit():
            out[int(tail)] = row.get("text_raw") or ""
    return out


def parse_honkoku_page_key(page_key: str) -> tuple[str, int] | None:
    """Return `(doc_id, 1-based page_number)` for an `hl:` or `hk:` page key, else None.

    `hl:<doc>:<idx>` uses 0-based page indices; `hk:<doc>:<num>` uses 1-based page numbers.
    """
    parts = page_key.split(":")
    if len(parts) != 3 or parts[0] not in ("hl", "hk") or not parts[2].isdigit():
        return None
    prefix, doc_id, num_s = parts
    num = int(num_s)
    page_num = num + 1 if prefix == "hl" else num
    return doc_id, page_num


def honkoku_page_text(
    page_key: str,
    *,
    collection_root: Path = DEFAULT_HONKOKU_ROOT,
) -> str | None:
    """Return the non-empty Honkoku transcription for `page_key`, or None if unavailable."""
    parsed = parse_honkoku_page_key(page_key)
    if parsed is None:
        return None
    doc_id, page_num = parsed
    doc_dir = collection_root / doc_id
    if not doc_dir.exists():
        return None
    texts = _load_doc_page_texts(str(doc_dir))
    raw = texts.get(page_num, "")
    return raw if raw.strip() else None


def has_ground_truth_transcription(
    page_key: str,
    *,
    honkoku_root: Path = DEFAULT_HONKOKU_ROOT,
    ws_pages: set[str] | frozenset[str] | None = None,
) -> bool:
    """Return True when `page_key` already has human-proofread transcription text."""
    if ws_pages and page_key in ws_pages:
        return True
    return honkoku_page_text(page_key, collection_root=honkoku_root) is not None


def clean_honkoku_line(raw_line: str) -> str:
    """Extract document-text characters from one raw Honkoku transcription line."""
    line = raw_line.strip()
    if not line:
        return ""
    if NOTATION.search(line):
        chars = [
            c.text
            for c in koji.parse(line).chars
            if c.role in DOCUMENT_ROLES or (c.role == "gap" and c.text == "〓")
        ]
        line = "".join(chars)
    return _NON_CHAR_RE.sub("", line)


def extract_honkoku_lines(text_raw: str) -> list[str]:
    """Return non-empty cleaned transcription lines in reading order."""
    out: list[str] = []
    for raw_line in text_raw.split("\n"):
        cleaned = clean_honkoku_line(raw_line)
        if cleaned:
            out.append(cleaned)
    return out


@lru_cache(maxsize=16384)
def equiv_codes(ch: str) -> frozenset[str]:
    if len(ch) != 1:
        return frozenset()
    codes = {f"U+{ord(ch):04X}"}
    for v, _ in refs.variants(ch):
        if len(v) == 1:
            codes.add(f"U+{ord(v):04X}")
    return frozenset(codes)


def are_variants(a: str, b: str, family_head: dict[str, str] | None = None) -> bool:
    """Return True if `a` and `b` are identical, share a grapheme family head, or are variant-linked."""
    if a == b:
        return True
    if family_head and family_head.get(a) and family_head.get(a) == family_head.get(b):
        return True
    if len(a) != 1 or len(b) != 1:
        return False
    return f"U+{ord(b):04X}" in equiv_codes(a) or f"U+{ord(a):04X}" in equiv_codes(b)


def score_char(
    probs: np.ndarray,
    cls_index: dict[str, int],
    other_idx: int,
    ch: str,
) -> float:
    """Visual classifier probability for character `ch` (summed across variants)."""
    codes = equiv_codes(ch)
    s = 0.0
    any_in_vocab = False
    for cp in codes:
        idx = cls_index.get(cp)
        if idx is not None:
            any_in_vocab = True
            s += float(probs[idx])
    if not any_in_vocab and other_idx >= 0:
        return max(float(probs[other_idx]), 0.05)
    return s


def order_column_boxes(boxes: list[dict[str, Any]], col_cx: float, main_w: float) -> list[dict[str, Any]]:
    """Order boxes in a vertical column top-to-bottom, splitting warigaki runs right-then-left."""
    if not boxes:
        return []
    by_y = sorted(boxes, key=lambda c: c["box"]["y"] + c["box"]["h"] / 2)
    ordered: list[dict[str, Any]] = []
    warigaki_run: list[dict[str, Any]] = []

    def flush_warigaki() -> None:
        if not warigaki_run:
            return
        xs = [c["box"]["x"] + c["box"]["w"] / 2 for c in warigaki_run]
        mid = col_cx if (max(xs) - min(xs)) < 0.35 * main_w else (min(xs) + max(xs)) / 2
        right = sorted(
            [c for c in warigaki_run if (c["box"]["x"] + c["box"]["w"] / 2) >= mid],
            key=lambda c: c["box"]["y"] + c["box"]["h"] / 2,
        )
        left = sorted(
            [c for c in warigaki_run if (c["box"]["x"] + c["box"]["w"] / 2) < mid],
            key=lambda c: c["box"]["y"] + c["box"]["h"] / 2,
        )
        ordered.extend(right)
        ordered.extend(left)
        warigaki_run.clear()

    w_thresh = 0.72 * main_w
    for c in by_y:
        if c["box"]["w"] < w_thresh:
            warigaki_run.append(c)
        else:
            flush_warigaki()
            ordered.append(c)
    flush_warigaki()
    return ordered


def cluster_columns(crops: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group page crops into vertical columns ordered right-to-left, top-to-bottom."""
    boxed = [c for c in crops if c.get("box")]
    if not boxed:
        return []
    widths = [c["box"]["w"] for c in boxed]
    med_w = float(np.median(widths))
    main_w = float(np.percentile(widths, 75))
    x_gap = max(med_w * 0.85, 16.0)

    by_x = sorted(boxed, key=lambda c: c["box"]["x"] + c["box"]["w"] / 2)
    clusters: list[list[dict[str, Any]]] = []
    medians: list[float] = []
    for c in by_x:
        cx = c["box"]["x"] + c["box"]["w"] / 2
        if not clusters or cx - medians[-1] > x_gap:
            clusters.append([c])
            medians.append(cx)
        else:
            clusters[-1].append(c)
            medians[-1] = float(np.median([x["box"]["x"] + x["box"]["w"] / 2 for x in clusters[-1]]))

    # Order columns right-to-left (traditional vertical reading order).
    paired = sorted(zip(medians, clusters), key=lambda t: -t[0])
    return [order_column_boxes(items, cx, main_w) for cx, items in paired]


def dp_align_column(
    col_boxes: list[dict[str, Any]],
    col_probs: list[np.ndarray | None],
    text: str,
    cls_index: dict[str, int],
    other_idx: int,
    *,
    anchor_ids: set[str] | frozenset[str] = frozenset(),
    family_head: dict[str, str] | None = None,
    main_w: float = 40.0,
    main_h: float = 40.0,
    skip_box_cost: float = 6.5,
    skip_char_cost: float = 5.5,
) -> tuple[float, list[tuple[int, int, float, bool]]]:
    """Align one vertical column's boxes to one Honkoku line.

    Returns `(gain, aligned)` where `aligned` is a list of `(box_idx, char_idx, score, is_anchor)`.
    `gain` is higher for better matches (0.0 or negative when no meaningful alignment exists).
    """
    m = len(col_boxes)
    n = len(text)
    if m == 0 or n == 0:
        return 0.0, []

    # Use plain Python lists for the inner DP loop (~10x faster than scalar numpy indexing).
    inf = 1e9
    is_small_box = [
        c["box"]["w"] < 0.65 * main_w and c["box"]["h"] < 0.65 * main_h
        for c in col_boxes
    ]
    box_skip_costs = [skip_box_cost * 0.4 if small else skip_box_cost for small in is_small_box]

    dp = [[inf] * (n + 1) for _ in range(m + 1)]
    bt = [[0] * (n + 1) for _ in range(m + 1)]  # 1=match, 2=skip_box, 3=skip_char
    dp[0][0] = 0.0
    for i in range(1, m + 1):
        dp[i][0] = dp[i - 1][0] + box_skip_costs[i - 1]
        bt[i][0] = 2
    for j in range(1, n + 1):
        dp[0][j] = j * skip_char_cost
        bt[0][j] = 3

    scores = [[0.0] * n for _ in range(m)]
    costs = [[0.0] * n for _ in range(m)]
    is_anchor_box = [c["id"] in anchor_ids and bool(c.get("label")) for c in col_boxes]

    # Precompute per-character codepoint/variant sets and classifier indices once per line.
    line_equiv = [equiv_codes(ch) for ch in text]
    line_heads = [family_head.get(ch) if family_head else None for ch in text]
    line_cls_idxs = [[cls_index[cp] for cp in eq if cp in cls_index] for eq in line_equiv]

    for i, (c, p) in enumerate(zip(col_boxes, col_probs)):
        lbl = c.get("label") or ""
        lbl_cp = f"U+{ord(lbl):04X}" if len(lbl) == 1 else ""
        lbl_head = family_head.get(lbl) if (family_head and lbl) else None
        small_pen = 2.0 if is_small_box[i] else 0.0
        s_row = scores[i]
        c_row = costs[i]
        if is_anchor_box[i]:
            for j, ch in enumerate(text):
                if lbl == ch or (lbl_head and lbl_head == line_heads[j]) or (lbl_cp and lbl_cp in line_equiv[j]):
                    s_row[j] = 1.0
                    c_row[j] = 0.0
                else:
                    s_row[j] = 0.0
                    c_row[j] = 12.0
        else:
            other_dp_p = max(float(p[other_idx]), 0.05) if (p is not None and other_idx >= 0) else 0.0
            for j, ch in enumerate(text):
                if ch == "〓":
                    s_row[j] = 0.0
                    c_row[j] = 4.0 + small_pen
                else:
                    if p is None:
                        sc = 0.0
                        dp_p = 0.0
                    else:
                        idxs = line_cls_idxs[j]
                        if idxs:
                            sc = float(sum(p[k] for k in idxs))
                            dp_p = sc
                        else:
                            # Keep OOV fallback out of relabel evidence so OOV chars require positional support.
                            sc = 0.0
                            dp_p = other_dp_p
                    # Soft agreement boost when an existing OCR label already matches the Honkoku char/variant.
                    if lbl and (
                        lbl == ch
                        or (lbl_head and lbl_head == line_heads[j])
                        or (lbl_cp and lbl_cp in line_equiv[j])
                    ):
                        sc = max(sc, 0.50)
                        dp_p = max(dp_p, 0.50)
                    s_row[j] = sc
                    c_row[j] = -math.log(max(dp_p, 1e-4)) + small_pen

    for i in range(1, m + 1):
        s_box = box_skip_costs[i - 1]
        dp_i = dp[i]
        dp_prev = dp[i - 1]
        bt_i = bt[i]
        c_row = costs[i - 1]
        for j in range(1, n + 1):
            c_match = dp_prev[j - 1] + c_row[j - 1]
            c_sbox = dp_prev[j] + s_box
            c_schar = dp_i[j - 1] + skip_char_cost
            if c_match <= c_sbox and c_match <= c_schar:
                dp_i[j] = c_match
                bt_i[j] = 1
            elif c_sbox <= c_schar:
                dp_i[j] = c_sbox
                bt_i[j] = 2
            else:
                dp_i[j] = c_schar
                bt_i[j] = 3

    aligned: list[tuple[int, int, float, bool]] = []
    i, j = m, n
    while i > 0 or j > 0:
        move = bt[i][j]
        if move == 1:
            bi, tj = i - 1, j - 1
            aligned.append((bi, tj, scores[bi][tj], is_anchor_box[bi]))
            i -= 1
            j -= 1
        elif move == 2:
            i -= 1
        else:
            j -= 1
    aligned.reverse()

    # Compute column-to-line match gain: reward confident matches, penalize low-score pairings.
    n_strong = 0
    gain = 0.0
    for bi, tj, sc, is_anc in aligned:
        if is_anc and sc >= 0.99:
            gain += 3.5
            n_strong += 1
        elif sc >= 0.05:
            gain += 2.0 + min(sc, 1.0)
            n_strong += 1
        elif sc >= 0.01:
            gain += 0.6
        else:
            gain -= 1.0

    # Anchor bonus if an ex: crop on this column carries this exact line's text.
    col_ex_texts = {
        clean_honkoku_line(c.get("text") or "")
        for c in col_boxes
        if c["id"] in anchor_ids and c.get("text")
    }
    has_text_anchor = text in col_ex_texts or any(
        len(t) >= 3 and (t in text or text in t) for t in col_ex_texts if t
    )
    if has_text_anchor:
        gain += 12.0

    # Require at least 2 strong matches (or 1 strong match on a very short 1-2 char line, or text anchor).
    min_strong = 1 if (n <= 2 or has_text_anchor) else 2
    if n_strong < min_strong:
        return 0.0, aligned
    return gain, aligned


def align_honkoku_page(
    crops: list[dict[str, Any]],
    honkoku_lines: list[str],
    probs_by_id: dict[str, np.ndarray],
    cls_index: dict[str, int],
    other_idx: int,
    *,
    anchor_ids: set[str] | frozenset[str] = frozenset(),
    target_ids: set[str] | frozenset[str] | None = None,
    family_head: dict[str, str] | None = None,
    preserve_variants: bool = True,
) -> list[tuple[dict[str, Any], str, float]]:
    """Align target crops on a page against `honkoku_lines`.

    Returns `(crop_dict, new_char, score)` for every target crop whose label should be set or corrected.
    """
    columns = cluster_columns(crops)
    if not columns or not honkoku_lines:
        return []

    widths = [c["box"]["w"] for c in crops if c.get("box")]
    heights = [c["box"]["h"] for c in crops if c.get("box")]
    main_w = float(np.percentile(widths, 75)) if widths else 40.0
    main_h = float(np.percentile(heights, 75)) if heights else 40.0

    nc = len(columns)
    nl = len(honkoku_lines)
    pair_gain = np.zeros((nc, nl), dtype=np.float64)
    pair_aligned: dict[tuple[int, int], list[tuple[int, int, float, bool]]] = {}

    # Precompute per-column top candidate codepoints + anchor texts to skip impossible (col, line) pairs.
    inv_cls = [None] * len(cls_index)
    for cp, idx in cls_index.items():
        if idx < len(inv_cls):
            inv_cls[idx] = cp
    line_cp_sets = [
        frozenset().union(*(equiv_codes(ch) for ch in line if ch != "〓")) if line else frozenset()
        for line in honkoku_lines
    ]
    col_cand_sets: list[set[str]] = []
    col_ex_text_sets: list[set[str]] = []
    for col in columns:
        cands: set[str] = set()
        ex_txts: set[str] = set()
        for c in col:
            uid = c["id"]
            if uid in anchor_ids and c.get("label"):
                cands.update(equiv_codes(c["label"]))
                if c.get("text"):
                    cleaned_t = clean_honkoku_line(c["text"])
                    if cleaned_t:
                        ex_txts.add(cleaned_t)
            else:
                if c.get("label"):
                    cands.update(equiv_codes(c["label"]))
                p = probs_by_id.get(uid)
                if p is not None:
                    # Any class with probability >= 0.05 (the strong-match threshold) is a candidate.
                    for idx in np.flatnonzero(p >= 0.05):
                        cp = inv_cls[int(idx)]
                        if cp and cp != "other":
                            cands.add(cp)
        col_cand_sets.append(cands)
        col_ex_text_sets.append(ex_txts)

    for ci, col in enumerate(columns):
        col_probs = [probs_by_id.get(c["id"]) for c in col]
        cands = col_cand_sets[ci]
        ex_txts = col_ex_text_sets[ci]
        # Rank candidate lines by codepoint overlap and run full DP only on top candidates + anchored lines.
        scored_lines: list[tuple[int, int]] = []
        anchored_lines: set[int] = set()
        for li, line in enumerate(honkoku_lines):
            if ex_txts and (
                line in ex_txts or any(len(t) >= 3 and (t in line or line in t) for t in ex_txts)
            ):
                anchored_lines.add(li)
                continue
            hits = len(cands & line_cp_sets[li])
            min_hits = 1 if len(line) <= 2 else 2
            if hits >= min_hits:
                scored_lines.append((hits, li))
        scored_lines.sort(reverse=True)
        cand_lis = sorted(anchored_lines | {li for _, li in scored_lines[:8]})
        for li in cand_lis:
            line = honkoku_lines[li]
            gain, aligned = dp_align_column(
                col,
                col_probs,
                line,
                cls_index,
                other_idx,
                anchor_ids=anchor_ids,
                family_head=family_head,
                main_w=main_w,
                main_h=main_h,
            )
            if gain > 0.0:
                pair_gain[ci, li] = gain
                pair_aligned[(ci, li)] = aligned

    # Monotonic 2D DP matching columns (R->L) to Honkoku lines (top->bottom).
    dp = np.zeros((nc + 1, nl + 1), dtype=np.float64)
    bt = np.zeros((nc + 1, nl + 1), dtype=np.int8)  # 1=match, 2=skip_col, 3=skip_line
    for ci in range(1, nc + 1):
        for li in range(1, nl + 1):
            best = dp[ci - 1, li]
            move = 2
            if dp[ci, li - 1] > best:
                best = dp[ci, li - 1]
                move = 3
            g = pair_gain[ci - 1, li - 1]
            if g > 0.0 and dp[ci - 1, li - 1] + g > best:
                best = dp[ci - 1, li - 1] + g
                move = 1
            dp[ci, li] = best
            bt[ci, li] = move

    matched_cols: list[tuple[int, int]] = []
    ci, li = nc, nl
    while ci > 0 and li > 0:
        move = bt[ci, li]
        if move == 1:
            matched_cols.append((ci - 1, li - 1))
            ci -= 1
            li -= 1
        elif move == 2:
            ci -= 1
        else:
            li -= 1
    matched_cols.reverse()

    out: list[tuple[dict[str, Any], str, float]] = []
    for ci, li in matched_cols:
        col = columns[ci]
        line = honkoku_lines[li]
        aligned = pair_aligned[(ci, li)]
        confident = [
            (is_anc and sc >= 0.99) or (not is_anc and sc >= 0.05)
            for _, _, sc, is_anc in aligned
        ]

        for k, (bi, tj, sc, is_anc) in enumerate(aligned):
            c = col[bi]
            if is_anc:
                continue
            if target_ids is not None and c["id"] not in target_ids:
                continue
            ch = line[tj]
            if ch == "〓":
                continue

            # Allow up to 1 skipped small punctuation box between adjacent aligned characters.
            def _small_gap(lo: int, hi: int, _col: list[dict[str, Any]] = col) -> bool:
                if hi - lo == 1:
                    return True
                if hi - lo == 2:
                    mid_box = _col[lo + 1]["box"]
                    return mid_box["w"] < 0.75 * main_w or mid_box["h"] < 0.75 * main_h
                return False

            prev_ok = (
                k > 0
                and confident[k - 1]
                and aligned[k - 1][1] == tj - 1
                and _small_gap(aligned[k - 1][0], bi)
            )
            next_ok = (
                k + 1 < len(aligned)
                and confident[k + 1]
                and aligned[k + 1][1] == tj + 1
                and _small_gap(bi, aligned[k + 1][0])
            )
            box = c["box"]
            if not (sc >= 0.02 or (prev_ok and next_ok and box["w"] >= 20 and box["h"] >= 20)):
                continue

            cur = c.get("label") or ""
            if cur:
                if cur == ch:
                    continue
                if preserve_variants and are_variants(cur, ch, family_head):
                    continue
            out.append((c, ch, sc))

    return out
