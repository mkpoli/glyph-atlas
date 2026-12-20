"""Geometry-first, topology-aware, OCR-verified crop box repair.

Repairs misplaced, clipped, split, merged, or straddling crop boxes on a page image by proposing
atomic span replacements that pass separate geometry and reading gates:

- ``refit``: independent-edge connected-component snap of a single crop box (1 -> 1)
- ``merge_v`` / ``merge_h``: merge vertically or horizontally split fragments of one character (2 -> 1)
- ``reboundary_v``: re-partition two vertically adjacent straddling boxes at a clean ink valley (2 -> 2)
- ``split_v``: split an over-merged two-character vertical box at a clean ink valley (1 -> 2)
- ``span_dp``: re-segment a multi-box run between two trusted anchors via zero-crossing valley DP (M -> K)

Every proposed replacement box must satisfy multi-threshold boundary stroke cleanliness
(``THRESHOLDS = (0.68, 0.72, 0.76)``), connected-component ink conservation for unowned strokes,
zero collision against non-superseded page boxes, and a strict reading gain from an injected
character scorer without regressing affected neighbors.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import ndimage as nd

Box = tuple[int, int, int, int]
THRESHOLDS: tuple[float, float, float] = (0.68, 0.72, 0.76)
OP_PRIORITY: dict[str, int] = {
    "span_dp": 4,
    "merge_v": 3,
    "merge_h": 3,
    "split_v": 3,
    "reboundary_v": 2,
    "refit": 1,
}


@dataclass(frozen=True)
class CutRecord:
    """One crop on a page entering span repair."""

    cut_id: str
    role: str
    box: Box
    text: str | None = None
    ok: bool = False
    score: float = 0.0
    entry: str | None = None
    at: int | None = None


@dataclass(frozen=True)
class InkMetrics:
    """Multi-threshold stroke-crossing and fill metrics for one crop box."""

    split_68: float
    split_72: float
    split_76: float
    fill: float

    @property
    def split_max(self) -> float:
        return max(self.split_68, self.split_72, self.split_76)


@dataclass(frozen=True)
class RepairChild:
    """One proposed replacement crop box and its verified reading."""

    box: Box
    text: str
    score: float
    metrics: InkMetrics
    reading: Any = None


@dataclass(frozen=True)
class RepairProposal:
    """One atomic parent-to-child span replacement."""

    op: str
    role: str
    parents: tuple[str, ...]
    parent_boxes: tuple[Box, ...]
    parent_scores: tuple[float, ...]
    parent_metrics: tuple[InkMetrics, ...]
    children: tuple[RepairChild, ...]
    gain: float
    _parent_idxs: tuple[int, ...] = field(default=(), repr=False, compare=False)


def box_area(box: Box) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def inter_area(a: Box, b: Box) -> int:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy


def overlap_min(a: Box, b: Box) -> float:
    m = min(box_area(a), box_area(b))
    return inter_area(a, b) / m if m > 0 else 0.0


def box_union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class PageInk:
    """Multi-threshold connected-component ink representation for one page."""

    def __init__(self, gray: np.ndarray, med_wh: dict[str, tuple[float, float]]) -> None:
        g = np.asarray(gray, dtype=np.float32)
        if g.ndim != 2:
            raise ValueError("gray must be a 2D grayscale array")
        self.height, self.width = g.shape
        bg = nd.uniform_filter(nd.maximum_filter(g, 9), 61)
        gm = med_wh.get("gloss") or med_wh.get("headword") or (40.0, 40.0)
        max_w, max_h = 5.5 * gm[0], 5.5 * gm[1]

        self.levels: dict[float, tuple[np.ndarray, np.ndarray, list[Any], np.ndarray]] = {}
        for t in THRESHOLDS:
            ink = g < bg * t
            lab, n = nd.label(ink, structure=np.ones((3, 3)))
            area = np.bincount(lab.ravel(), minlength=n + 1)
            sl = nd.find_objects(lab)
            bad = np.zeros(n + 1, dtype=bool)
            bad[0] = True
            bad[area < 6] = True
            for i, s2 in enumerate(sl, 1):
                if s2 is not None and (
                    (s2[0].stop - s2[0].start > max_h) or (s2[1].stop - s2[1].start > max_w)
                ):
                    bad[i] = True
            valid = (~bad[lab]) & (lab > 0)
            self.levels[t] = (lab, area, sl, valid)

    def _forbidden_cc_ids(
        self, x0: int, y0: int, x1: int, y1: int, forbidden_boxes: Sequence[Box]
    ) -> set[int]:
        lab, area, _, valid = self.levels[0.72]
        forb_ids: set[int] = set()
        for fb in forbidden_boxes:
            if fb[2] <= x0 or fb[0] >= x1 or fb[3] <= y0 or fb[1] >= y1:
                continue
            fx0, fy0 = max(0, int(fb[0])), max(0, int(fb[1]))
            fx1, fy1 = min(self.width, int(fb[2])), min(self.height, int(fb[3]))
            if fx1 <= fx0 or fy1 <= fy0:
                continue
            fv = valid[fy0:fy1, fx0:fx1]
            if not fv.any():
                continue
            fids, fcnt = np.unique(lab[fy0:fy1, fx0:fx1][fv], return_counts=True)
            for cid, c in zip(fids, fcnt):
                if c >= 0.55 * area[cid]:
                    forb_ids.add(int(cid))
        return forb_ids

    def split_ratio(self, box: Box, threshold: float = 0.72) -> tuple[float, float]:
        """Fraction of valid ink inside ``box`` belonging to CCs with <85% of pixels inside ``box``."""
        x0 = max(0, int(box[0]))
        y0 = max(0, int(box[1]))
        x1 = min(self.width, int(box[2]))
        y1 = min(self.height, int(box[3]))
        if x1 - x0 < 3 or y1 - y0 < 3:
            return 1.0, 0.0
        lab, area, _, valid = self.levels[threshold]
        sub_v = valid[y0:y1, x0:x1]
        tot = int(sub_v.sum())
        if tot == 0:
            return 0.0, 0.0
        sub_l = lab[y0:y1, x0:x1][sub_v]
        ids, cnt = np.unique(sub_l, return_counts=True)
        part = cnt / area[ids]
        split = float(cnt[part < 0.85].sum() / tot)
        fill = float(tot / ((x1 - x0) * (y1 - y0)))
        return split, fill

    def multi_metrics(self, box: Box) -> InkMetrics:
        s68, _ = self.split_ratio(box, 0.68)
        s72, f72 = self.split_ratio(box, 0.72)
        s76, _ = self.split_ratio(box, 0.76)
        return InkMetrics(round(s68, 4), round(s72, 4), round(s76, 4), round(f72, 4))

    def conserves_unowned_ccs(
        self, parent_box: Box, child_boxes: Sequence[Box], forbidden_boxes: Sequence[Box]
    ) -> bool:
        """True iff every unowned CC predominantly inside ``parent_box`` is covered by ``child_boxes``."""
        lab, area, _, valid = self.levels[0.72]
        x0, y0 = max(0, int(parent_box[0])), max(0, int(parent_box[1]))
        x1, y1 = min(self.width, int(parent_box[2])), min(self.height, int(parent_box[3]))
        if x1 <= x0 or y1 <= y0:
            return True
        sub_v = valid[y0:y1, x0:x1]
        if not sub_v.any():
            return True
        sub_l = lab[y0:y1, x0:x1]
        forb_ids = self._forbidden_cc_ids(x0, y0, x1, y1, forbidden_boxes)
        ids, cnt = np.unique(sub_l[sub_v], return_counts=True)
        owned = [int(cid) for cid, c in zip(ids, cnt) if int(cid) not in forb_ids and c >= 0.45 * area[cid]]
        if not owned:
            return True
        cov = np.zeros_like(sub_v)
        for b in child_boxes:
            bx0, by0 = max(0, int(b[0]) - x0), max(0, int(b[1]) - y0)
            bx1, by1 = min(x1 - x0, int(b[2]) - x0), min(y1 - y0, int(b[3]) - y0)
            if bx1 > bx0 and by1 > by0:
                cov[by0:by1, bx0:bx1] = True
        for cid in owned:
            mask = (sub_l == cid) & sub_v
            tot = int(mask.sum())
            if tot >= 6 and int((mask & cov).sum()) < 0.85 * tot:
                return False
        return True

    def refit_box(
        self,
        seed: Box,
        role_wh: tuple[float, float],
        forbidden_boxes: Sequence[Box],
        pad: int = 3,
    ) -> Box | None:
        """Independent-edge CC-snapped refit of ``seed``, strictly excluding neighbor-owned CCs."""
        w_r, h_r = role_wh
        lab, area, sl, valid = self.levels[0.72]
        sx0, sy0, sx1, sy1 = (round(v) for v in seed)
        mx, my = int(0.35 * w_r), int(0.40 * h_r)
        X0, Y0 = max(0, sx0 - mx), max(0, sy0 - my)
        X1, Y1 = min(self.width, sx1 + mx), min(self.height, sy1 + my)
        if X1 - X0 < 4 or Y1 - Y0 < 4:
            return None

        sub_v = valid[Y0:Y1, X0:X1]
        if not sub_v.any():
            return None
        win_ids = np.unique(lab[Y0:Y1, X0:X1][sub_v])

        local_forb = [
            fb for fb in forbidden_boxes
            if fb[2] > X0 and fb[0] < X1 and fb[3] > Y0 and fb[1] < Y1
        ]
        forb_ids = self._forbidden_cc_ids(X0, Y0, X1, Y1, local_forb)

        cx0, cy0 = max(0, sx0), max(0, sy0)
        cx1, cy1 = min(self.width, sx1), min(self.height, sy1)
        if cx1 <= cx0 or cy1 <= cy0:
            return None
        sv = valid[cy0:cy1, cx0:cx1]
        if not sv.any():
            return None
        sids, scnt = np.unique(lab[cy0:cy1, cx0:cx1][sv], return_counts=True)
        chosen = {
            int(cid) for cid, c in zip(sids, scnt)
            if int(cid) not in forb_ids and c >= 0.45 * area[cid]
        }
        if not chosen:
            return None

        def cc_bbox(cid: int) -> Box:
            s2 = sl[cid - 1]
            return (int(s2[1].start), int(s2[0].start), int(s2[1].stop), int(s2[0].stop))

        def union_chosen(cset: set[int]) -> Box:
            bs = [cc_bbox(c) for c in cset]
            return (
                min(b[0] for b in bs),
                min(b[1] for b in bs),
                max(b[2] for b in bs),
                max(b[3] for b in bs),
            )

        cur = union_chosen(chosen)
        for _ in range(2):
            added = False
            for cid in win_ids:
                cid_i = int(cid)
                if cid_i in chosen or cid_i in forb_ids:
                    continue
                cb = cc_bbox(cid_i)
                dx = max(0, max(cur[0] - cb[2], cb[0] - cur[2]))
                dy = max(0, max(cur[1] - cb[3], cb[1] - cur[3]))
                if dx > 0.16 * w_r or dy > 0.20 * h_r:
                    continue
                if any(overlap_min(cb, fb) > 0.25 for fb in local_forb):
                    continue
                cand = box_union(cur, cb)
                if (
                    cand[2] - cand[0] <= 1.38 * w_r
                    and cand[3] - cand[1] <= 1.45 * h_r
                    and all(overlap_min(cand, fb) <= 0.04 for fb in local_forb)
                ):
                    chosen.add(cid_i)
                    cur = cand
                    added = True
            if not added:
                break

        nx0, ny0 = max(0, cur[0] - pad), max(0, cur[1] - pad)
        nx1, ny1 = min(self.width, cur[2] + pad), min(self.height, cur[3] + pad)
        for fb in local_forb:
            if min(ny1, fb[3]) - max(ny0, fb[1]) > 0.2 * (ny1 - ny0):
                if fb[2] <= cur[0]:
                    nx0 = max(nx0, (fb[2] + cur[0]) // 2)
                elif fb[0] >= cur[2]:
                    nx1 = min(nx1, (cur[2] + fb[0]) // 2)
            if min(nx1, fb[2]) - max(nx0, fb[0]) > 0.2 * (nx1 - nx0):
                if fb[3] <= cur[1]:
                    ny0 = max(ny0, (fb[3] + cur[1]) // 2)
                elif fb[1] >= cur[3]:
                    ny1 = min(ny1, (cur[3] + fb[1]) // 2)

        nb: Box = (int(nx0), int(ny0), int(nx1), int(ny1))
        w, h = nb[2] - nb[0], nb[3] - nb[1]
        if not (0.35 * w_r <= w <= 1.42 * w_r and 0.30 * h_r <= h <= 1.48 * h_r):
            return None
        if any(overlap_min(nb, fb) > 0.03 for fb in forbidden_boxes):
            return None
        return nb

    def clean_vertical_splits(
        self, union_b: Box, forbidden_boxes: Sequence[Box], role_wh: tuple[float, float]
    ) -> list[tuple[Box, Box]]:
        """Find up to 3 CC-conserving horizontal split pairs inside ``union_b``."""
        _, h_r = role_wh
        x0, y0 = max(0, int(union_b[0])), max(0, int(union_b[1]))
        x1, y1 = min(self.width, int(union_b[2])), min(self.height, int(union_b[3]))
        h = y1 - y0
        if h < int(0.9 * h_r):
            return []
        lab, _, sl, valid = self.levels[0.72]
        sub_v = valid[y0:y1, x0:x1]
        sub_l = lab[y0:y1, x0:x1]
        row_ink = sub_v.sum(axis=1).astype(np.float32)

        lo, hi = int(0.25 * h), int(0.75 * h)
        cids = np.unique(sub_l[sub_v])
        cross = np.zeros(h, dtype=np.int32)
        for cid in cids:
            s2 = sl[int(cid) - 1]
            r0 = max(0, s2[0].start - y0)
            r1 = min(h, s2[0].stop - y0)
            if r1 - r0 >= 2:
                cross[r0 + 1 : r1] += 1

        cands = []
        for ry in range(lo, hi):
            if cross[ry] <= 1 and sub_v[:ry].sum() >= 15 and sub_v[ry:].sum() >= 15:
                cands.append((int(cross[ry]), float(row_ink[ry]), y0 + ry))
        cands.sort()
        picked: list[int] = []
        for _, _, ycut in cands:
            if all(abs(ycut - py) >= max(6, int(0.12 * h_r)) for py in picked):
                picked.append(ycut)
                if len(picked) >= 3:
                    break

        forb_ids = self._forbidden_cc_ids(x0, y0, x1, y1, forbidden_boxes)
        owned_mask = sub_v.copy()
        if forb_ids:
            owned_mask &= ~np.isin(sub_l, list(forb_ids))
        owned_cids = {int(c) for c in np.unique(sub_l[owned_mask])} - {0}

        out: list[tuple[Box, Box]] = []
        for ycut in picked:
            top_b = self.refit_box((x0, y0, x1, ycut), role_wh, list(forbidden_boxes) + [(x0, ycut, x1, y1)])
            bot_b = self.refit_box((x0, ycut, x1, y1), role_wh, list(forbidden_boxes) + [(x0, y0, x1, ycut)])
            if not (top_b and bot_b and overlap_min(top_b, bot_b) <= 0.03):
                continue
            if owned_cids:
                cov = np.zeros_like(owned_mask)
                for b in (top_b, bot_b):
                    bx0, by0 = max(0, b[0] - x0), max(0, b[1] - y0)
                    bx1, by1 = min(x1 - x0, b[2] - x0), min(y1 - y0, b[3] - y0)
                    if bx1 > bx0 and by1 > by0:
                        cov[by0:by1, bx0:bx1] = True
                dropped = {int(c) for c in np.unique(sub_l[owned_mask & ~cov])} - {0}
                if dropped:
                    continue
            out.append((top_b, bot_b))
        return out

    def dp_vertical_partition(
        self, strip_b: Box, count: int, forbidden_boxes: Sequence[Box], role_wh: tuple[float, float]
    ) -> list[Box] | None:
        """Partition ``strip_b`` into ``count`` CC-conserving boxes via zero-crossing valley DP."""
        _, h_r = role_wh
        x0, y0 = max(0, int(strip_b[0])), max(0, int(strip_b[1]))
        x1, y1 = min(self.width, int(strip_b[2])), min(self.height, int(strip_b[3]))
        h = y1 - y0
        if count < 2 or h < int(0.55 * count * h_r) or h > int(1.65 * count * h_r):
            return None
        lab, _, sl, valid = self.levels[0.72]
        sub_v = valid[y0:y1, x0:x1]
        sub_l = lab[y0:y1, x0:x1]
        if not sub_v.any():
            return None

        forb_ids = self._forbidden_cc_ids(x0, y0, x1, y1, forbidden_boxes)
        owned_mask = sub_v.copy()
        if forb_ids:
            owned_mask &= ~np.isin(sub_l, list(forb_ids))
        owned_cids = {int(c) for c in np.unique(sub_l[owned_mask])} - {0}
        if not owned_cids:
            return None

        cross = np.zeros(h, dtype=np.int32)
        for cid in owned_cids:
            s2 = sl[cid - 1]
            r0 = max(0, s2[0].start - y0)
            r1 = min(h, s2[0].stop - y0)
            if r1 - r0 >= 2:
                cross[r0 + 1 : r1] += 1
        row_ink = owned_mask.sum(axis=1)

        cuts_y = [0]
        ry = 1
        while ry < h - 1:
            if cross[ry] == 0:
                start = ry
                while ry < h - 1 and cross[ry] == 0:
                    ry += 1
                mid = (start + ry - 1) // 2
                if mid >= 6 and h - mid >= 6:
                    cuts_y.append(mid)
            else:
                ry += 1
        cuts_y.append(h)
        if len(cuts_y) < count + 1:
            return None

        target_h = h / count
        min_seg = max(8, int(0.35 * h_r))
        max_seg = int(1.50 * h_r)
        m_len = len(cuts_y)
        inf = 1e18
        dp = [[inf] * m_len for _ in range(count + 1)]
        prv = [[-1] * m_len for _ in range(count + 1)]
        dp[0][0] = 0.0
        cs_ink = np.r_[0, np.cumsum(row_ink)]

        for k in range(1, count + 1):
            for j in range(k, m_len):
                yj = cuts_y[j]
                for i in range(k - 1, j):
                    if dp[k - 1][i] >= inf:
                        continue
                    yi = cuts_y[i]
                    seg_h = yj - yi
                    if seg_h < min_seg or seg_h > max_seg:
                        continue
                    if cs_ink[yj] - cs_ink[yi] < 12:
                        continue
                    cost = dp[k - 1][i] + ((seg_h - target_h) / max(1.0, h_r)) ** 2
                    if cost < dp[k][j]:
                        dp[k][j] = cost
                        prv[k][j] = i

        if dp[count][m_len - 1] >= inf:
            return None

        bounds: list[tuple[int, int]] = []
        cur = m_len - 1
        for k in range(count, 0, -1):
            p_idx = prv[k][cur]
            bounds.append((y0 + cuts_y[p_idx], y0 + cuts_y[cur]))
            cur = p_idx
        bounds.reverse()

        raw_segs: list[Box] = [(x0, a, x1, b) for a, b in bounds]
        refitted: list[Box] = []
        for idx, seg in enumerate(raw_segs):
            sibs = [raw_segs[j] for j in range(count) if j != idx]
            nb = self.refit_box(seg, role_wh, list(forbidden_boxes) + sibs)
            if not nb:
                return None
            refitted.append(nb)

        for a in range(count):
            for b in range(a + 1, count):
                if overlap_min(refitted[a], refitted[b]) > 0.03:
                    return None
        cov = np.zeros_like(owned_mask)
        for b in refitted:
            bx0, by0 = max(0, b[0] - x0), max(0, b[1] - y0)
            bx1, by1 = min(x1 - x0, b[2] - x0), min(y1 - y0, b[3] - y0)
            if bx1 > bx0 and by1 > by0:
                cov[by0:by1, bx0:bx1] = True
        dropped = {int(c) for c in np.unique(sub_l[owned_mask & ~cov])} - {0}
        if dropped:
            return None
        return refitted


def build_neighbors(
    cuts: Sequence[CutRecord], med_wh: dict[str, tuple[float, float]]
) -> tuple[list[int | None], list[int | None], list[int | None]]:
    """Immediate vertical (same half-column) and intra-character horizontal neighbor links."""
    n = len(cuts)
    above: list[int | None] = [None] * n
    below: list[int | None] = [None] * n
    h_right: list[int | None] = [None] * n
    fallback = med_wh.get("gloss") or med_wh.get("headword") or (40.0, 40.0)

    for i, ci in enumerate(cuts):
        bi = ci.box
        wi, hi = bi[2] - bi[0], bi[3] - bi[1]
        cxi, cyi = (bi[0] + bi[2]) / 2.0, (bi[1] + bi[3]) / 2.0
        w_r, h_r = med_wh.get(ci.role, fallback)

        best_ab, best_ab_d = None, 1e9
        best_bl, best_bl_d = None, 1e9
        best_hr, best_hr_d = None, 1e9

        for j, cj in enumerate(cuts):
            if i == j or cj.role != ci.role:
                continue
            bj = cj.box
            wj, hj = bj[2] - bj[0], bj[3] - bj[1]
            cxj, cyj = (bj[0] + bj[2]) / 2.0, (bj[1] + bj[3]) / 2.0

            x_ov = min(bi[2], bj[2]) - max(bi[0], bj[0])
            if x_ov >= 0.40 * min(wi, wj) and abs(cxi - cxj) <= 0.45 * max(wi, wj):
                if cyj < cyi:
                    gap = bi[1] - bj[3]
                    if -0.35 * h_r <= gap <= 0.9 * h_r and (cyi - cyj) < best_ab_d:
                        best_ab_d = cyi - cyj
                        best_ab = j
                elif cyj > cyi:
                    gap = bj[1] - bi[3]
                    if -0.35 * h_r <= gap <= 0.9 * h_r and (cyj - cyi) < best_bl_d:
                        best_bl_d = cyj - cyi
                        best_bl = j

            y_ov = min(bi[3], bj[3]) - max(bi[1], bj[1])
            if y_ov >= 0.40 * min(hi, hj) and cxj > cxi:
                gap = bj[0] - bi[2]
                u_w = max(bi[2], bj[2]) - min(bi[0], bj[0])
                if (
                    -0.25 * w_r <= gap <= 0.30 * w_r
                    and min(wi, wj) < 0.72 * w_r
                    and max(wi, wj) < 0.92 * w_r
                    and u_w <= 1.38 * w_r
                    and (cxj - cxi) < best_hr_d
                ):
                    best_hr_d = cxj - cxi
                    best_hr = j

        above[i] = best_ab
        below[i] = best_bl
        h_right[i] = best_hr
    return above, below, h_right


def geometry_passes(new_metrics: InkMetrics, old_metrics: Sequence[InkMetrics]) -> bool:
    """Strict multi-threshold geometry gate."""
    if new_metrics.fill < 0.045:
        return False
    if new_metrics.split_72 > 0.04:
        return False
    if new_metrics.split_max > 0.10:
        return False
    old_mean = sum(m.split_72 for m in old_metrics) / max(1, len(old_metrics))
    return not (new_metrics.split_72 > 0.02 and new_metrics.split_72 >= old_mean - 0.03)


def resolve_proposals(proposals: Sequence[RepairProposal]) -> list[RepairProposal]:
    """Select a disjoint, mutually non-overlapping set of proposals by priority and score gain."""
    ordered = sorted(
        proposals,
        key=lambda pr: (-OP_PRIORITY.get(pr.op, 0), -pr.gain, -sum(c.score for c in pr.children)),
    )
    used_parents: set[str] = set()
    accepted_boxes: list[Box] = []
    accepted: list[RepairProposal] = []
    for pr in ordered:
        pids = set(pr.parents)
        if pids & used_parents:
            continue
        cboxes = [c.box for c in pr.children]
        if any(overlap_min(cb, ab) > 0.03 for cb in cboxes for ab in accepted_boxes):
            continue
        used_parents |= pids
        accepted_boxes.extend(cboxes)
        accepted.append(pr)
    return accepted


def propose_page_repairs(
    gray: np.ndarray,
    cuts: Sequence[CutRecord],
    score_box: Callable[[Box, str], tuple[float, Any]],
    *,
    extra_forbidden: Sequence[Box] = (),
    ref_sequences: dict[str, Sequence[str]] | None = None,
    shift_hints: dict[str, tuple[float, float]] | None = None,
    min_child_score: float = 0.65,
    min_gain: float = 0.35,
) -> list[RepairProposal]:
    """Generate and resolve verified atomic span repairs for one page.

    ``score_box(box, target_char)`` returns ``(score, reading_payload)`` for one candidate crop box.
    """
    if not cuts:
        return []
    med_wh: dict[str, tuple[float, float]] = {}
    for role in sorted({c.role for c in cuts}):
        role_boxes = [c.box for c in cuts if c.role == role]
        if role_boxes:
            med_wh[role] = (
                float(np.median([b[2] - b[0] for b in role_boxes])),
                float(np.median([b[3] - b[1] for b in role_boxes])),
            )
    fallback_wh = med_wh.get("gloss") or med_wh.get("headword") or next(iter(med_wh.values()), (40.0, 40.0))
    med_wh.setdefault("gloss", fallback_wh)
    med_wh.setdefault("headword", fallback_wh)

    pink = PageInk(gray, med_wh)
    above, below, h_right = build_neighbors(cuts, med_wh)
    all_boxes = [c.box for c in cuts]
    extra_list = list(extra_forbidden)
    old_metrics = [pink.multi_metrics(c.box) for c in cuts]
    ref_map = ref_sequences or {}
    hints = shift_hints or {}

    raw_proposals: list[dict[str, Any]] = []

    # 1. merge_v
    for i, ci in enumerate(cuts):
        j = below[i]
        if j is None:
            continue
        cj = cuts[j]
        if ci.ok and cj.ok:
            continue
        w_r, h_r = med_wh[ci.role]
        bi, bj = ci.box, cj.box
        ub = box_union(bi, bj)
        if not ((bi[3] - bi[1]) < 0.85 * h_r or (bj[3] - bj[1]) < 0.85 * h_r):
            continue
        if (ub[3] - ub[1]) > 1.48 * h_r or (ub[2] - ub[0]) > 1.40 * w_r:
            continue
        targets = [t for t in dict.fromkeys((ci.text, cj.text)) if t]
        if not targets:
            continue
        forb = [all_boxes[k] for k in range(len(cuts)) if k not in (i, j)] + extra_list
        nb = pink.refit_box(ub, (w_r, h_r), forb)
        if not nb:
            continue
        if not (pink.conserves_unowned_ccs(bi, [nb], forb) and pink.conserves_unowned_ccs(bj, [nb], forb)):
            continue
        if min(inter_area(nb, bi) / max(1, box_area(bi)), inter_area(nb, bj) / max(1, box_area(bj))) < 0.50:
            continue
        nm_b = pink.multi_metrics(nb)
        if geometry_passes(nm_b, [old_metrics[i], old_metrics[j]]):
            raw_proposals.append({"op": "merge_v", "parents": (i, j), "children": (nb,), "targets": targets, "metrics": (nm_b,)})

    # 2. merge_h
    for i, ci in enumerate(cuts):
        j = h_right[i]
        if j is None:
            continue
        cj = cuts[j]
        if ci.ok and cj.ok:
            continue
        w_r, h_r = med_wh[ci.role]
        ub = box_union(ci.box, cj.box)
        if (ub[2] - ub[0]) > 1.38 * w_r or (ub[3] - ub[1]) > 1.45 * h_r:
            continue
        targets = [t for t in dict.fromkeys((ci.text, cj.text)) if t]
        if not targets:
            continue
        forb = [all_boxes[k] for k in range(len(cuts)) if k not in (i, j)] + extra_list
        nb = pink.refit_box(ub, (w_r, h_r), forb)
        if not nb:
            continue
        if not (pink.conserves_unowned_ccs(ci.box, [nb], forb) and pink.conserves_unowned_ccs(cj.box, [nb], forb)):
            continue
        if min(inter_area(nb, ci.box) / max(1, box_area(ci.box)), inter_area(nb, cj.box) / max(1, box_area(cj.box))) < 0.50:
            continue
        nm_b = pink.multi_metrics(nb)
        if geometry_passes(nm_b, [old_metrics[i], old_metrics[j]]):
            raw_proposals.append({"op": "merge_h", "parents": (i, j), "children": (nb,), "targets": targets, "metrics": (nm_b,)})

    # 3. reboundary_v
    for i, ci in enumerate(cuts):
        j = below[i]
        if j is None:
            continue
        cj = cuts[j]
        if ci.ok and cj.ok:
            continue
        if not ci.text or not cj.text:
            continue
        if old_metrics[i].split_72 < 0.08 and old_metrics[j].split_72 < 0.08:
            continue
        w_r, h_r = med_wh[ci.role]
        ub = box_union(ci.box, cj.box)
        if not (1.15 * h_r <= (ub[3] - ub[1]) <= 2.65 * h_r):
            continue
        forb = [all_boxes[k] for k in range(len(cuts)) if k not in (i, j)] + extra_list
        for top_b, bot_b in pink.clean_vertical_splits(ub, forb, (w_r, h_r)):
            if not (
                pink.conserves_unowned_ccs(ci.box, [top_b, bot_b], forb)
                and pink.conserves_unowned_ccs(cj.box, [top_b, bot_b], forb)
            ):
                continue
            m_top, m_bot = pink.multi_metrics(top_b), pink.multi_metrics(bot_b)
            if geometry_passes(m_top, [old_metrics[i]]) and geometry_passes(m_bot, [old_metrics[j]]):
                raw_proposals.append({
                    "op": "reboundary_v",
                    "parents": (i, j),
                    "children": (top_b, bot_b),
                    "targets": [ci.text, cj.text],
                    "metrics": (m_top, m_bot),
                })

    # 4. split_v
    for i, ci in enumerate(cuts):
        if ci.ok or ci.score >= 0.40 or not ci.entry or ci.at is None or ci.entry not in ref_map:
            continue
        ref_seq = ref_map[ci.entry]
        w_r, h_r = med_wh[ci.role]
        hi = ci.box[3] - ci.box[1]
        if not (1.30 * h_r <= hi <= 2.65 * h_r):
            continue
        pair_targets: list[tuple[str, str]] = []
        ab, bl = above[i], below[i]
        if bl is not None and cuts[bl].entry == ci.entry and cuts[bl].at == ci.at + 2 and ci.at + 1 < len(ref_seq):
            pair_targets.append((ref_seq[ci.at], ref_seq[ci.at + 1]))
        if ab is not None and cuts[ab].entry == ci.entry and cuts[ab].at == ci.at - 2 and ci.at - 1 >= 1:
            pair_targets.append((ref_seq[ci.at - 1], ref_seq[ci.at]))
        if not pair_targets and ci.at + 1 < len(ref_seq):
            pair_targets.append((ref_seq[ci.at], ref_seq[ci.at + 1]))
        forb = [all_boxes[k] for k in range(len(cuts)) if k != i] + extra_list
        for top_b, bot_b in pink.clean_vertical_splits(ci.box, forb, (w_r, h_r)):
            if not pink.conserves_unowned_ccs(ci.box, [top_b, bot_b], forb):
                continue
            m_top, m_bot = pink.multi_metrics(top_b), pink.multi_metrics(bot_b)
            if geometry_passes(m_top, [old_metrics[i]]) and geometry_passes(m_bot, [old_metrics[i]]):
                for t1, t2 in pair_targets:
                    if t1 and t2:
                        raw_proposals.append({
                            "op": "split_v",
                            "parents": (i,),
                            "children": (top_b, bot_b),
                            "targets": [t1, t2],
                            "metrics": (m_top, m_bot),
                        })

    # 5. span_dp
    for a_top, ca in enumerate(cuts):
        if not ca.ok or ca.score < 0.85 or old_metrics[a_top].split_72 > 0.06:
            continue
        if not ca.entry or ca.at is None or ca.entry not in ref_map:
            continue
        ref_seq = ref_map[ca.entry]
        span_idxs: list[int] = []
        cur = below[a_top]
        a_bot: int | None = None
        for _ in range(7):
            if cur is None:
                break
            cc = cuts[cur]
            if cc.role != ca.role:
                break
            if cc.ok and cc.score >= 0.85 and old_metrics[cur].split_72 <= 0.06:
                a_bot = cur
                break
            span_idxs.append(cur)
            cur = below[cur]
        if a_bot is None or len(span_idxs) < 2:
            continue
        cb = cuts[a_bot]
        if cb.entry != ca.entry or cb.at is None:
            continue
        k_chars = cb.at - ca.at - 1
        if not (2 <= k_chars <= 5) or ca.at + k_chars >= len(ref_seq):
            continue
        bad_cnt = sum(1 for k in span_idxs if not cuts[k].ok)
        if bad_cnt < 2 and len(span_idxs) == k_chars:
            continue
        targets = [ref_seq[ca.at + 1 + step] for step in range(k_chars)]
        if not all(targets):
            continue
        w_r, h_r = med_wh[ca.role]
        x0_s = min(cuts[k].box[0] for k in span_idxs + [a_top, a_bot])
        x1_s = max(cuts[k].box[2] for k in span_idxs + [a_top, a_bot])
        y0_s, y1_s = ca.box[3], cb.box[1]
        if y1_s <= y0_s or (x1_s - x0_s) > 1.8 * w_r:
            continue
        span_set = set(span_idxs)
        forb = [all_boxes[k] for k in range(len(cuts)) if k not in span_set] + extra_list
        part = pink.dp_vertical_partition((x0_s, y0_s, x1_s, y1_s), k_chars, forb, (w_r, h_r))
        if not part:
            continue
        if not all(pink.conserves_unowned_ccs(cuts[k].box, part, forb) for k in span_idxs):
            continue
        new_ms = tuple(pink.multi_metrics(b) for b in part)
        old_ms = [old_metrics[k] for k in span_idxs]
        if all(geometry_passes(nm_b, old_ms) for nm_b in new_ms):
            raw_proposals.append({
                "op": "span_dp",
                "parents": tuple(span_idxs),
                "children": tuple(part),
                "targets": targets,
                "metrics": new_ms,
            })

    # 6. refit
    for i, ci in enumerate(cuts):
        if ci.ok or not ci.text:
            continue
        hint = hints.get(ci.cut_id)
        if hint is None and old_metrics[i].split_72 < 0.12:
            continue
        w_r, h_r = med_wh[ci.role]
        bi = ci.box
        wi, hi = bi[2] - bi[0], bi[3] - bi[1]
        forb = [all_boxes[k] for k in range(len(cuts)) if k != i] + extra_list
        seeds: list[Box] = [bi]
        if hint is not None:
            dx, dy = hint
            seeds.append((round(bi[0] + dx * wi), round(bi[1] + dy * hi), round(bi[2] + dx * wi), round(bi[3] + dy * hi)))
        else:
            for dy in (-0.30, 0.30):
                seeds.append((bi[0], round(bi[1] + dy * hi), bi[2], round(bi[3] + dy * hi)))

        seen: set[Box] = set()
        for sd in seeds:
            nb = pink.refit_box(sd, (w_r, h_r), forb)
            if not nb or nb == bi or nb in seen:
                continue
            seen.add(nb)
            if not pink.conserves_unowned_ccs(bi, [nb], forb):
                continue
            nm_b = pink.multi_metrics(nb)
            if not geometry_passes(nm_b, [old_metrics[i]]):
                continue
            if (
                old_metrics[i].split_72 < 0.08
                and inter_area(bi, nb) < 0.85 * box_area(bi)
                and not (nb[0] <= bi[0] + 4 and nb[1] <= bi[1] + 4 and nb[2] >= bi[2] - 4 and nb[3] >= bi[3] - 4)
            ):
                continue
            raw_proposals.append({
                "op": "refit",
                "parents": (i,),
                "children": (nb,),
                "targets": [ci.text],
                "metrics": (nm_b,),
            })

    # Evaluate OCR gate on geometry-passing proposals
    passing: list[RepairProposal] = []
    for pr in raw_proposals:
        op = pr["op"]
        pidxs: tuple[int, ...] = pr["parents"]
        cboxes: tuple[Box, ...] = pr["children"]
        cmetrics: tuple[InkMetrics, ...] = pr["metrics"]

        if op in ("merge_v", "merge_h"):
            i, j = pidxs
            best_t, best_sc, best_gain, best_pay = None, 0.0, -1.0, None
            for t in pr["targets"]:
                sc, pay = score_box(cboxes[0], t)
                old_max = max(cuts[i].score if cuts[i].text == t else 0.0, cuts[j].score if cuts[j].text == t else 0.0)
                gain = sc - old_max
                if sc >= min_child_score and gain >= min_gain:
                    other_ok = any(cuts[k].text and cuts[k].text != t and cuts[k].score >= 0.45 for k in (i, j))
                    if not other_ok and sc > best_sc:
                        best_t, best_sc, best_gain, best_pay = t, sc, gain, pay
            if best_t:
                passing.append(RepairProposal(
                    op=op,
                    role=cuts[i].role,
                    parents=(cuts[i].cut_id, cuts[j].cut_id),
                    parent_boxes=(cuts[i].box, cuts[j].box),
                    parent_scores=(cuts[i].score, cuts[j].score),
                    parent_metrics=(old_metrics[i], old_metrics[j]),
                    children=(RepairChild(cboxes[0], best_t, round(best_sc, 3), cmetrics[0], best_pay),),
                    gain=round(best_gain, 3),
                    _parent_idxs=pidxs,
                ))

        elif op == "reboundary_v":
            i, j = pidxs
            ti, tj = pr["targets"]
            sc_a, pay_a = score_box(cboxes[0], ti)
            sc_b, pay_b = score_box(cboxes[1], tj)
            old_a, old_b = cuts[i].score, cuts[j].score
            if (
                sc_a >= min_child_score
                and sc_b >= min_child_score
                and sc_a >= old_a - 0.02
                and sc_b >= old_b - 0.02
                and (sc_a + sc_b) >= (old_a + old_b) + max(0.40, min_gain)
            ):
                passing.append(RepairProposal(
                    op=op,
                    role=cuts[i].role,
                    parents=(cuts[i].cut_id, cuts[j].cut_id),
                    parent_boxes=(cuts[i].box, cuts[j].box),
                    parent_scores=(old_a, old_b),
                    parent_metrics=(old_metrics[i], old_metrics[j]),
                    children=(
                        RepairChild(cboxes[0], ti, round(sc_a, 3), cmetrics[0], pay_a),
                        RepairChild(cboxes[1], tj, round(sc_b, 3), cmetrics[1], pay_b),
                    ),
                    gain=round((sc_a + sc_b) - (old_a + old_b), 3),
                    _parent_idxs=pidxs,
                ))

        elif op == "split_v":
            i = pidxs[0]
            t1, t2 = pr["targets"]
            sc_a, pay_a = score_box(cboxes[0], t1)
            sc_b, pay_b = score_box(cboxes[1], t2)
            if sc_a >= min_child_score and sc_b >= min_child_score and (sc_a + sc_b) >= cuts[i].score + max(0.90, min_gain):
                passing.append(RepairProposal(
                    op=op,
                    role=cuts[i].role,
                    parents=(cuts[i].cut_id,),
                    parent_boxes=(cuts[i].box,),
                    parent_scores=(cuts[i].score,),
                    parent_metrics=(old_metrics[i],),
                    children=(
                        RepairChild(cboxes[0], t1, round(sc_a, 3), cmetrics[0], pay_a),
                        RepairChild(cboxes[1], t2, round(sc_b, 3), cmetrics[1], pay_b),
                    ),
                    gain=round((sc_a + sc_b) - cuts[i].score, 3),
                    _parent_idxs=pidxs,
                ))

        elif op == "span_dp":
            targets = pr["targets"]
            scored = [score_box(cb, t) for cb, t in zip(cboxes, targets)]
            c_scores = [s for s, _ in scored]
            old_sum = sum(cuts[k].score for k in pidxs)
            gain = sum(c_scores) - old_sum
            if min(c_scores) >= min_child_score and gain >= max(0.45 * len(targets), min_gain):
                passing.append(RepairProposal(
                    op=op,
                    role=cuts[pidxs[0]].role,
                    parents=tuple(cuts[k].cut_id for k in pidxs),
                    parent_boxes=tuple(cuts[k].box for k in pidxs),
                    parent_scores=tuple(cuts[k].score for k in pidxs),
                    parent_metrics=tuple(old_metrics[k] for k in pidxs),
                    children=tuple(
                        RepairChild(cb, t, round(sc, 3), m, pay)
                        for cb, t, (sc, pay), m in zip(cboxes, targets, scored, cmetrics)
                    ),
                    gain=round(gain, 3),
                    _parent_idxs=pidxs,
                ))

        elif op == "refit":
            i = pidxs[0]
            t = pr["targets"][0]
            sc, pay = score_box(cboxes[0], t)
            gain = sc - cuts[i].score
            if cuts[i].score < 0.30 and sc >= min_child_score and gain >= min_gain:
                passing.append(RepairProposal(
                    op=op,
                    role=cuts[i].role,
                    parents=(cuts[i].cut_id,),
                    parent_boxes=(cuts[i].box,),
                    parent_scores=(cuts[i].score,),
                    parent_metrics=(old_metrics[i],),
                    children=(RepairChild(cboxes[0], t, round(sc, 3), cmetrics[0], pay),),
                    gain=round(gain, 3),
                    _parent_idxs=pidxs,
                ))

    return resolve_proposals(passing)
