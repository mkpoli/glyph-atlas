"""Decode the detector on a scan using a gloss pitch estimate in source pixels."""

import math

import cv2
import numpy as np
import torch
from safetensors import safe_open
from scipy.spatial import cKDTree
from torchvision.ops import batched_nms

from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.dictionary_separators import propose, standalone_glosses
from glyph_atlas.schema import Box

from .columns import extend_strokes, recover_tips, relabel, review_columns
from .dataset import PITCH, ROLES, normalize
from .margins import review_margins, review_page_roles
from .model import FORMAT, STRIDE, Detector
from .roles import _area, _intersection, resolve_roles


def load(path, device="cuda"):
    with safe_open(path, framework="pt", device="cpu") as archive:
        if (archive.metadata() or {}).get("format") != FORMAT:
            raise ValueError("Incompatible checkpoint format")
        if (archive.metadata() or {}).get("roles") != ",".join(ROLES):
            raise ValueError("Incompatible checkpoint roles")
        model = Detector()
        model.load_state_dict({k: archive.get_tensor(k) for k in list(archive.keys())})
    return model.to(device).eval()


@torch.inference_mode()
def _detect(model, image, pitch, threshold):
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Expected a positive pitch")
    rgb = normalize(image, PITCH / pitch)
    pixels = torch.as_tensor(rgb, device=next(model.parameters()).device)
    output = model(pixels.permute(2, 0, 1)[None].float() / 255)[0]
    scores = (output[0] - 3).sigmoid()
    y, x = (scores >= threshold).nonzero(as_tuple=True)
    values = output[:, y, x].T
    mid = (torch.stack([x, y], 1) + 0.5 + values[:, 1:3]) * STRIDE
    half = values[:, 3:5] * PITCH / 2
    bounds = values.new_tensor(image.size)
    scale = bounds / values.new_tensor(rgb.shape[1::-1])
    corners = torch.cat(
        [torch.minimum(side * scale, bounds).clamp_min(0) for side in [mid - half, mid + half]], 1
    )
    probabilities = values[:, 5:].softmax(1)
    confidence, roles = probabilities.max(1)
    body = probabilities[:, ROLES.index("headword")] + probabilities[:, ROLES.index("gloss")]
    # Competing roles must survive for review.
    keep = batched_nms(corners, scores[y, x], roles, 0.5)
    # Preserve every source pixel touched by the continuous prediction.
    boxes = torch.cat([corners[:, :2].floor(), corners[:, 2:].ceil()], 1).int()
    return [
        {"box": box, "role": ROLES[role], "score": score, "role_score": conf, "body_score": mass}
        for box, role, score, conf, mass in zip(
            boxes[keep].tolist(),
            roles[keep].tolist(),
            scores[y, x][keep].tolist(),
            confidence[keep].tolist(),
            body[keep].tolist(),
            strict=True,
        )
        if box[0] < box[2] and box[1] < box[3]
    ]


def _windows(size, pitch, layout):
    """Use the layout predictor's body mask and normalized seam to plan overlapping views."""
    w, h = size
    if layout is None:
        return [], None
    frame = np.asarray(layout["frame"])
    if frame.ndim != 2 or not np.isfinite(frame).all():
        raise ValueError("Expected a finite 2D frame mask")
    y, x = np.where(frame > 0.5)
    if not len(x):
        return [], None
    sx, sy = w / frame.shape[1], h / frame.shape[0]
    l, t = max(0, int(x.min() * sx - pitch)), max(0, int(y.min() * sy - pitch))
    r, b = min(w, int((x.max() + 1) * sx + pitch)), min(h, int((y.max() + 1) * sy + pitch))
    if l >= r or t >= b:
        return [], None
    spread, support = layout["spread"], layout.get("support", 0)
    if not (0 <= spread <= 1 and 0 <= support <= 1):
        raise ValueError("Expected layout confidences in [0, 1]")
    if spread > 0.5 and support > 0.25:
        line = np.asarray(layout["line"])
        if line.shape != (2,) or not ((0 <= line) & (line <= 1)).all():
            raise ValueError("Expected normalized seam endpoints")
        seam = line * w
        if l + 2 * pitch < seam.min() and seam.max() < r - 2 * pitch:
            end = math.ceil(seam.max() + pitch)
            start = math.floor(seam.min() - pitch)
            return [(l, t, end, b), (start, t, r, b)], seam
    if (l, t, r, b) == (0, 0, w, h):
        return [], None
    return [(l, t, r, b)], None


def _center(cut):
    l, t, r, b = cut["box"]
    return (l + r) / 2, (t + b) / 2


def _classify(cut, view, floor):
    cut["view"] = view
    cut["joint_score"] = cut["score"] * cut["role_score"]
    cut["review"] = None
    if cut["role"] not in ("headword", "gloss"):
        cut["review"] = "non_body"
    elif cut["joint_score"] < floor:
        cut["review"] = "low_confidence"


def _neighbors(left, right, radius):
    """Pair nearby centers only where the two ink boxes also intersect."""
    if not left or not right:
        return
    tree = cKDTree([_center(c) for c in left])
    groups = tree.query_ball_point([_center(c) for c in right], radius)
    for indices, other in zip(groups, right, strict=True):
        x, y, r, b = other["box"]
        for i in indices:
            candidate = left[i]
            l, t, u, v = candidate["box"]
            if l < r and x < u and t < b and y < v:
                yield candidate, other


def _check_secondary(primary, secondary, pitch):
    # A weak page vote for body text needs a confident secondary reading.
    # A leaf-only center keeps its original eligibility.
    disputed = [c for c in primary if c["body_score"] < 0.9]
    for _, cut in _neighbors(disputed, secondary, 0.2 * pitch):
        if cut["role_score"] < 0.9 and cut["review"] is None:
            cut["review"] = "low_confidence"


def _calibrate(primary, secondary, pitch):
    """Separate evidence for a body center from confidence in its reading."""
    body = [c for c in primary if c["review"] != "non_body"]
    support = [c for c in secondary if c["review"] in (None, "low_confidence")]
    for cut in body:
        cut["body_joint"] = cut["score"] * cut["body_score"]
        if cut["body_score"] < 0.9:
            cut["review"] = "low_confidence"

    for page, other in _neighbors(body, support, 0.2 * pitch):
        if page["body_score"] < 0.9 or page["score"] < 0.4:
            continue
        # Require a second center for split readings. Pool center evidence only
        # where the two views agree closely enough to refer to the same glyph.
        mean = (page["score"] + other["score"]) / 2
        if other["score"] < 0.4 or mean * page["body_score"] < 0.4:
            continue
        if other["score"] >= 0.6 or (other["role"] == page["role"] and other["role_score"] >= 0.7):
            page["review"] = None

    # High-confidence readings take precedence over newly recovered proposals.
    regular = [c for c in body if c["review"] is None and c["joint_score"] >= 0.4]
    recovered = [c for c in body if c["review"] is None and c["joint_score"] < 0.4]
    for _, cut in _neighbors(regular, recovered, 0.2 * pitch):
        cut["review"] = "overlap"
    recovered.sort(key=lambda c: c["body_joint"], reverse=True)
    for other, best in _neighbors(recovered, recovered, 0.2 * pitch):
        if best["review"] is None and best is not other:
            other["review"] = "overlap"


def _review_marks(image, active):
    """Use the dictionary separator checks to flag isolated rings above headwords."""
    candidates = []
    for cut in active:
        l, t, r, b = cut["box"]
        box = Box(x=l, y=t, w=r - l, h=b - t)
        candidates.append(Candidate(box, cut["score"], (0, 0), cut["role"]))
    for mark in propose(image, candidates):
        # Require enough source pixels to distinguish small rings from square strokes.
        if min(mark.box.w, mark.box.h) >= 17:
            active[mark.gloss]["review"] = "separator"


def _review_standalone(cuts, pitch, image):
    def boxes(rows):
        return [Box(x=x, y=y, w=r - x, h=b - y) for x, y, r, b in (c["box"] for c in rows)]

    heads = [c for c in cuts if c["role"] == "headword" and c["review"] is None]
    glosses = [c for c in cuts if c["role"] == "gloss" and c["review"] is None]
    for i in standalone_glosses(image, boxes(heads), boxes(glosses), pitch):
        relabel(glosses[i], "mark")
        glosses[i]["review"] = "separator"


def _contain(active, secondary, pitch, image):
    """Recover edges seen in both views without shifting the matched center."""
    if not active or not secondary:
        return
    size = image.size
    tree = cKDTree([_center(c) for c in active])
    radius = max(math.hypot(r - l, b - t) for l, t, r, b in (c["box"] for c in active))
    limit = round(0.05 * pitch)
    for page, other in _neighbors(active, secondary, 0.15 * pitch):
        if page["view"] != "page" or page["role"] != other["role"]:
            continue
        if (
            "detected_box" in page
            or page.get("review")
            or other.get("review") in ("seam", "separator", "low_confidence")
        ):
            continue
        box = page["box"]
        gray = np.asarray(image.crop(box).convert("L"))
        paper = int(gray.max())
        for axis in (0, 1):
            lines = gray.T if axis == 0 else gray
            low, high = axis, axis + 2
            delta = max(
                box[low] - other["box"][low] if paper - int(lines[0].min()) >= 32 else 0,
                other["box"][high] - box[high] if paper - int(lines[-1].min()) >= 32 else 0,
            )
            pad = min(delta, limit, box[low], size[axis] - box[high])
            if pad <= 0:
                continue
            proposal = box.copy()
            proposal[low] -= pad
            proposal[high] += pad
            nearby = tree.query_ball_point(_center(page), radius + 2 * limit)
            if any(_grows_into(box, proposal, active[i]["box"]) for i in nearby if active[i] is not page):
                continue
            page.setdefault("detected_box", box)
            page["box"] = box = proposal


def _grows_into(before, after, neighbor):
    def intersection(box):
        w = min(box[2], neighbor[2]) - max(box[0], neighbor[0])
        h = min(box[3], neighbor[3]) - max(box[1], neighbor[1])
        return max(0, w) * max(0, h)

    return intersection(after) > intersection(before)


def _resolve_seam(left, right, pitch):
    # The two estimates can straddle the seam in either direction.
    for a, b in _neighbors(left, right, 0.45 * pitch):
        if a["review"] != b["review"] or a["review"] not in (None, "seam"):
            continue
        winner, other = sorted((a, b), key=lambda c: c["joint_score"], reverse=True)
        winner["review"] = None
        other["review"] = "overlap"


def _finish(cuts, pitch, image, *, front_matter=False):
    """Resolve text roles after the body-only confidence and seam checks."""
    for cut in cuts:
        if cut["review"] == "separator":
            relabel(cut, "mark")

    # Keep one active reading per center across page and overlapping leaf views.
    active = [c for c in cuts if c["review"] is None]
    titles = [c for c in cuts if c["role"] == "heading" and c["review"] == "non_body"]
    for cut in titles:
        cut["review"] = None
    for _, cut in _neighbors(active, titles, 0.45 * pitch):
        cut["review"] = "overlap"
    titles.sort(key=lambda c: c["joint_score"], reverse=True)
    for other, best in _neighbors(titles, titles, 0.45 * pitch):
        if best["review"] is None and best is not other:
            other["review"] = "overlap"

    review_columns(cuts, pitch, image)
    if front_matter:
        for cut in cuts:
            if cut["role"] in ("headword", "gloss"):
                relabel(cut, "other_text")
    extend_strokes(cuts, pitch, image)
    return cuts


def _wide_headwords(cuts, pitch, image):
    """Use independent full-column votes after resolving actual pairs of glosses."""
    wide = [
        c for c in cuts if c["role"] in ("headword", "gloss") and c["box"][2] - c["box"][0] >= 1.6 * pitch
    ]
    pages = [c for c in wide if c["view"] == "page" and c["review"] is None]
    votes = [
        c
        for c in wide
        if c["view"] != "page"
        and c["role"] == "headword"
        and c["review"] in ("overlap", "low_confidence")
        and c["joint_score"] >= 0.4
        and c["body_score"] >= 0.9
    ]
    confirmed = {}
    for page, vote in _neighbors(pages, votes, 0.15 * pitch):
        box = page.get("detected_box", page["box"])
        if any(abs(a - b) > 0.2 * pitch for a, b in zip(box, vote["box"], strict=True)):
            continue
        if page["role"] == "gloss":
            # Calibration rescued the center. Only prefer a stronger role vote.
            if page["joint_score"] >= 0.4 or vote["role_score"] <= page["role_score"]:
                continue
        elif min(page["joint_score"], vote["joint_score"]) < 0.6:
            continue
        confirmed[id(page)] = page

    if not confirmed:
        return
    # A mate can already be in review because its center was close to the head.
    glosses = [c for c in cuts if c["role"] == "gloss" and c["review"] in (None, "overlap", "low_confidence")]
    parts = {}
    # Opposite corners of a tall headword can lie beyond one pitch. Search
    # the whole box for mates, retaining the original radius for relabeling.
    radius = max(math.dist(c["box"][:2], c["box"][2:]) / 2 for c in confirmed.values())
    for head, gloss in _neighbors(list(confirmed.values()), glosses, max(pitch, radius)):
        if head["role"] == "gloss" and math.dist(_center(head), _center(gloss)) > pitch:
            continue
        l, t, r, b = head["box"]
        x, y = _center(gloss)
        if l < x < r and t < y < b and gloss["box"][2] - gloss["box"][0] < 0.8 * (r - l):
            parts.setdefault(id(head), []).append(gloss)
    for key, head in confirmed.items():
        group = parts.get(key, [])
        active = [c for c in group if c["review"] is None]
        if head["role"] == "gloss":
            if not active:
                relabel(head, "headword")
            continue
        if len(active) != 1:
            if len(active) == 2 and _split_headword(head, active, group, pitch, image):
                for part in active:
                    part["review"] = "overlap"
            continue
        # Multiple views of a single component count as one center.
        part = active[0]
        if any(math.dist(_center(part), _center(c)) > 0.2 * pitch for c in group):
            continue
        if _headword_component(part, head, pitch):
            part["review"] = "overlap"


def _split_headword(head, active, group, pitch, image):
    """Check for two weak, full-height readings of one confirmed headword."""
    if any(c["view"] != "page" or c["joint_score"] >= 0.5 for c in active):
        return False
    left, right = sorted(active, key=_center)
    l, t, r, b = head["box"]
    mid = (l + r) / 2
    for part, half in ((left, (l, t, mid, b)), (right, (mid, t, r, b))):
        if any(abs(x - y) > 0.25 * pitch for x, y in zip(part["box"], half, strict=True)):
            return False

    # A third center or secondary support for both sides suggests real glosses.
    supported = set()
    for other in group:
        center = _center(other)
        is_left = center[0] < mid
        if (
            math.dist(center, _center(left if is_left else right)) > 0.2 * pitch
            or other["joint_score"] >= 0.6
        ):
            return False
        if other["joint_score"] >= 0.5:
            supported.add(is_left)
    if len(supported) == 2:
        return False

    # Ignore neighboring rows and rules at the ends of the crop.
    top = max(t, left["box"][1], right["box"][1])
    bottom = min(b, left["box"][3], right["box"][3])
    if bottom - top < 1.25 * pitch:
        return False
    inset = round(0.1 * (bottom - top))
    return _shared_ink(image, (l, top + inset, r, bottom - inset), pitch)


def _shared_ink(image, core, pitch):
    """Require one ink component with substantial strokes on both sides."""
    gray = np.asarray(image.crop(core).convert("L"))
    mid = gray.shape[1] // 2
    paper = np.percentile(gray, 85)
    threshold = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[0]
    dark = gray <= min(threshold, paper - 40)
    # Require connectivity in both the original print (including faint ink)
    # and the dark strokes after allowing for small printing losses. A faint
    # smudge can span a slanted gap, while dilation can erase a thin gutter.
    faint = cv2.connectedComponents((gray < paper - 10).astype(np.uint8))[1]
    size = 2 * round(0.04 * pitch) + 1
    joined = cv2.dilate(dark.astype(np.uint8), np.ones((size, size), np.uint8))
    count, solid = cv2.connectedComponents(joined)
    # Each pair of labels identifies strokes connected in both masks.
    labels = np.where(dark, faint * count + solid, 0)
    gap = round(0.2 * pitch)
    band = labels[:, mid - gap : mid + gap]
    # One component must cross every central column and occupy at least
    # half the rows in all three strips. A horizontal rule alone cannot join them.
    strips = (labels[:, : mid - gap], band, labels[:, mid + gap :])
    for k in np.unique(labels[:, mid]):
        if not k or not np.any(band == k, axis=0).all():
            continue
        if all(np.any(strip == k, axis=1).sum() >= len(gray) / 2 for strip in strips):
            return True
    return False


def _headword_component(part, head, pitch):
    """Distinguish a lone side or corner component from an adjacent gloss."""
    box, full = part["box"], head["box"]
    l, t, r, b = full
    x, y, u, v = box
    dx = abs(_center(head)[0] - _center(part)[0])
    if (
        part["joint_score"] >= head["joint_score"]
        or not 0.2 * pitch < dx < 0.7 * pitch
        or u - x > 0.65 * (r - l)
    ):
        return False
    covered = _area(_intersection(box, full))
    dy = abs(_center(head)[1] - _center(part)[1])
    if dy < 0.2 * pitch:
        return covered >= 0.9 * _area(box)
    # Require a center in the outer third on both axes. A full-width gloss
    # or one reaching into the next row can be a distinct reading.
    return (
        b - t >= 1.75 * pitch
        and dx >= (r - l) / 6
        and (b - t) / 6 <= dy < 0.7 * pitch
        and u - x < pitch
        and v - y <= min(0.6 * (b - t), 1.1 * pitch)
        and min(abs(y - t), abs(v - b)) <= 0.15 * pitch
        and covered >= 0.85 * _area(box)
    )


def _compact_glosses(cuts):
    """Compressed type can fit two short characters in one normal cell."""
    return 2 * sum(b - t < r - l for l, t, r, b in (c["box"] for c in cuts)) > len(cuts)


def _gloss_component(part, whole, pitch, tree, active):
    """Require a short box at one end of a single full-size glyph."""
    box, full = part["box"], whole["box"]
    height = full[3] - full[1]
    if not (
        pitch <= height <= 1.5 * pitch
        and box[3] - box[1] <= 2 / 3 * height
        and _area(_intersection(box, full)) >= 0.85 * _area(box)
        and min(abs(box[1] - full[1]), abs(box[3] - full[3])) <= 0.15 * pitch
    ):
        return False
    # A second center inside the whole box suggests two real glyphs.
    column = []
    for i in tree.query_ball_point(_center(whole), 4 * pitch):
        other = active[i]
        x, y = _center(other)
        if other is not whole and other is not part and full[0] < x < full[2] and full[1] < y < full[3]:
            return False
        if abs(x - _center(whole)[0]) <= 0.35 * pitch:
            column.append(other)
    return not _compact_glosses(column)


def _same_gloss(page, other, pitch):
    box = page.get("detected_box", page["box"])
    return all(abs(a - b) <= 0.2 * pitch for a, b in zip(box, other["box"], strict=True))


def _stack_covers(box, top, bottom, *, max_overlap, coverage, min_overlap=0):
    """Count shared area only once when two stacked glyphs cover a third box."""
    if top[1] > box[1] or bottom[3] < box[3]:
        return False
    shared = _area(_intersection(top, bottom))
    smaller = min(_area(top), _area(bottom))
    if not min_overlap * smaller <= shared <= max_overlap * smaller:
        return False
    upper, lower = _intersection(box, top), _intersection(box, bottom)
    covered = _area(upper) + _area(lower) - _area(_intersection(upper, lower))
    return covered >= coverage * _area(box)


def _stack_member(box, part, pitch):
    """Require a single cell mostly inside the tall proposal in the same lane."""
    l, t, r, b = part["box"]
    return (
        0.65 * pitch <= b - t <= 1.25 * pitch
        and max(abs(box[0] - l), abs(box[2] - r)) <= 0.2 * pitch
        and _area(_intersection(box, part["box"])) >= 0.8 * _area(part["box"])
    )


def _prefer_stacked_glosses(cuts, views, pitch):
    """Recover a tighter second glyph when a tall page box suppressed it."""
    active = [c for c in cuts if c["review"] is None]
    pages = [c for c in active if c["view"] == "page" and c["role"] == "gloss"]
    if _compact_glosses(pages):
        return
    tall = [
        c
        for c in pages
        if 1.25 * pitch <= c["box"][3] - c["box"][1] <= 1.8 * pitch
        and 0.65 * pitch <= c["box"][2] - c["box"][0] <= 1.4 * pitch
    ]
    if not tall:
        return
    # Keep the crop identity at the fold. Both readings must win in one view.
    votes = {}
    for index, view in enumerate(views):
        eligible = [
            c
            for c in view
            if c["role"] == "gloss"
            and c["review"] in ("overlap", "low_confidence")
            and c["body_score"] >= 0.9
            and c["joint_score"] >= 0.4
        ]
        for across, vote in _neighbors(tall, eligible, 0.75 * pitch):
            votes.setdefault(id(across), []).append((index, vote))

    for across, first in _neighbors(tall, pages, 0.6 * pitch):
        if across["review"] or first["review"] or first["joint_score"] < across["joint_score"] + 0.1:
            continue
        box = across["box"]
        if not _stack_member(box, first, pitch):
            continue
        nearby = votes.get(id(across), [])
        if any(_same_gloss(across, c, pitch) for _, c in nearby):
            continue
        # Two weak component votes can split one tall glyph (蒼 in 埤蒼云).
        winners = [
            (i, c)
            for i, c in nearby
            if c["review"] == "overlap"
            and c["joint_score"] >= 0.6
            and c["joint_score"] > across["joint_score"]
        ]
        confirmed = {i for i, c in winners if _same_gloss(first, c, pitch)}
        options = []
        for i, other in winners:
            if i not in confirmed or not _stack_member(box, other, pitch):
                continue
            if math.dist(_center(across), _center(other)) > 0.45 * pitch:
                continue
            if abs(_center(first)[1] - _center(other)[1]) < 0.6 * pitch:
                continue
            top, bottom = sorted((first["box"], other["box"]), key=lambda a: a[1])
            if _stack_covers(box, top, bottom, max_overlap=0.4, coverage=0.9):
                options.append(other)
        if not options:
            continue
        second = max(options, key=lambda c: c["joint_score"])
        if any(not _same_gloss(second, c, pitch) for c in options):
            continue
        if any(
            c is not across and not c["review"] and math.dist(_center(c), _center(second)) <= 0.45 * pitch
            for c in active
        ):
            continue
        across["review"] = "overlap"
        second["review"] = None
        active.append(second)


def _straddles_glosses(box, stronger, pitch, *, short):
    if len(stronger) != 2:
        return False
    top, bottom = sorted((c["box"] for c in stronger), key=lambda a: a[1])
    if short:
        # A short fragment must mostly duplicate one neighbor and straddle
        # a substantial shared boundary. A narrow gap can contain 一 or 二.
        if min(top[3] - top[1], bottom[3] - bottom[1]) < 0.85 * pitch:
            return False
        if not box[1] < bottom[1] <= top[3] < box[3]:
            return False
        if max(_area(_intersection(box, c)) for c in (top, bottom)) < 0.6 * _area(box):
            return False
        return _stack_covers(box, top, bottom, min_overlap=0.1, max_overlap=0.25, coverage=0.95)
    if not all(box[1] < _center(c)[1] < box[3] for c in stronger):
        return False
    return _stack_covers(box, top, bottom, max_overlap=0.25, coverage=0.85)


def _fragment_ink(image, box, top, bottom, pitch):
    """Trace ink through the fragment edges in a crop spanning both rows."""
    l, t, r, b = box
    gray = np.asarray(image.crop((l, top[1], r, bottom[3])).convert("L"))
    t -= top[1]
    b -= top[1]
    if int(np.median(gray)) - int(gray.min()) < 24:
        return False
    ink = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    if not 0.05 <= ink[t:b].mean() <= 0.45:
        return False
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    mass = np.bincount(labels[t:b].ravel(), minlength=count)[1:]
    _, y, w, h, _ = stats[1:].T
    # A detached stroke inside the box could be a real short reading like 二.
    inside = (y >= t) & (y + h <= b)
    if np.any(inside & (np.maximum(w, h) >= 0.3 * pitch)):
        return False
    # Count only ink in the candidate itself. Ignore narrow rules and components
    # that barely extend outside the box.
    broad = w >= 0.3 * pitch
    above = broad & (y <= t - 0.15 * pitch)
    below = broad & (y + h >= b + 0.15 * pitch)
    total = mass.sum()
    carried = above | below
    if mass[carried].sum() < 0.5 * total:
        return False
    # A vertical rule can join wider strokes outside the candidate.
    if np.isin(labels[t:b], np.flatnonzero(carried) + 1).any(axis=0).sum() < 0.3 * pitch:
        return False
    # When rows touch, one connected component must cross both ends.
    if np.any(mass[above & below] >= 0.8 * total):
        return True
    # Otherwise require clear paper between strokes entering from both ends.
    if not mass[y < t].sum() or not mass[y + h > b].sum():
        return False
    mid = round((top[3] + bottom[1]) / 2) - top[1]
    radius = round(0.12 * pitch)
    pad = round(0.15 * pitch)
    rows = ink[max(mid - radius, t + pad) : min(mid + radius, b - pad)]
    width = max(2, round(0.05 * pitch))
    if len(rows) < width:
        return False
    clear = ~rows.any(axis=1)
    return np.any(np.convolve(clear, np.ones(width), "valid") == width)


def _review_gloss_fragments(active, tree, votes, support, crops, pitch, image):
    """Check short readings straddling two independently confirmed cells."""
    for cut in active:
        l, t, r, b = box = cut["box"]
        if cut["review"] or not (0.6 * pitch <= b - t < pitch and 0.65 * pitch <= r - l <= 1.35 * pitch):
            continue
        neighbors = []
        for i in tree.query_ball_point(_center(cut), 1.2 * pitch):
            other = active[i]
            if other is cut or other["review"]:
                continue
            x, _, u, _ = other["box"]
            if max(abs(l - x), abs(r - u)) > 0.2 * pitch:
                continue
            if _area(_intersection(box, other["box"])) >= 0.25 * _area(box):
                neighbors.append(other)
        if len(neighbors) != 2:
            continue
        upper, lower = sorted(neighbors, key=lambda c: c["box"][1])
        top, bottom = upper["box"], lower["box"]
        if not all(pitch <= a[3] - a[1] <= 1.5 * pitch for a in (top, bottom)):
            continue
        if not (t < top[3] < b and t < bottom[1] < b):
            continue
        if not _stack_covers(box, top, bottom, max_overlap=0.25, coverage=0.95):
            continue
        # Require two page readings corroborated together in one crop. A
        # leaf-only fragment must lose to both complete cells in its own view.
        page_score = min(c["joint_score"] for c in neighbors)
        if page_score < 0.6:
            continue
        upper_votes, lower_votes = (support.get(id(c), {}) for c in (upper, lower))
        if cut["view"] == "page":
            if page_score <= cut["joint_score"]:
                continue
            rival = votes.get(id(cut), 0)
            shared = upper_votes.keys() & lower_votes.keys()
        else:
            rival = cut["joint_score"]
            shared = {crops.get(id(cut))}
        if not any(min(upper_votes.get(i, 0), lower_votes.get(i, 0)) > max(0.55, rival) for i in shared):
            continue
        if _fragment_ink(image, box, top, bottom, pitch):
            cut["review"] = "overlap"


def _review_gloss_overlaps(cuts, pitch, image=None, *, views=()):
    """Prefer stronger same-column readings corroborated by the second view."""
    active = [c for c in cuts if c["role"] == "gloss" and c["review"] is None]
    pages = [c for c in active if c["view"] == "page"]
    secondary = [
        c
        for c in cuts
        if c["view"] != "page"
        and c["role"] == "gloss"
        and c["review"] in ("overlap", "low_confidence")
        and c["body_score"] >= 0.9
        and c["joint_score"] >= 0.4
    ]
    votes = {}
    support = {}
    crops = {id(c): i for i, view in enumerate(views) for c in view}
    for page, other in _neighbors(pages, secondary, 0.15 * pitch):
        if _same_gloss(page, other, pitch):
            votes[id(page)] = max(votes.get(id(page), 0), other["joint_score"])
            if other["review"] == "overlap" and id(other) in crops:
                group = support.setdefault(id(page), {})
                index = crops[id(other)]
                group[index] = max(group.get(index, 0), other["joint_score"])
    if not votes:
        return

    compact = _compact_glosses(pages)
    tree = cKDTree([_center(c) for c in active])
    # Resolve strongest first so a box in review never supports another.
    for cut in sorted(pages, key=lambda c: -c["joint_score"]):
        l, t, r, b = box = cut["box"]
        vote = votes.get(id(cut), 0)
        component = not compact and 0.5 * pitch <= b - t <= 0.9 * pitch and vote < 0.6
        straddle = not vote and 1.2 * pitch <= b - t <= 1.7 * pitch
        short = not compact and vote < 0.5 and 0.5 * pitch <= b - t <= 1.1 * pitch
        if not (component or straddle or short) or not 0.65 * pitch <= r - l <= 1.4 * pitch:
            continue
        stronger = []
        for i in tree.query_ball_point(_center(cut), 1.2 * pitch):
            other = active[i]
            if other["review"] or other["joint_score"] < cut["joint_score"] + 0.1:
                continue
            if votes.get(id(other), 0) < max(0.6, vote + 0.1):
                continue
            alt = other["box"]
            if abs(_center(cut)[0] - _center(other)[0]) > 0.18 * pitch:
                continue
            if max(abs(l - alt[0]), abs(r - alt[2])) > 0.25 * pitch:
                continue
            if _area(_intersection(box, alt)) >= 0.3 * _area(box):
                stronger.append(other)
        if (component and any(_gloss_component(cut, c, pitch, tree, active) for c in stronger)) or (
            (straddle or short) and _straddles_glosses(box, stronger, pitch, short=short)
        ):
            cut["review"] = "overlap"

    if not compact and image is not None and support:
        _review_gloss_fragments(active, tree, votes, support, crops, pitch, image)


def predict(model, image, pitch, threshold=0.4, *, layout=None, front_matter=False):
    """Return every proposal. Set front_matter for known preface or contents pages."""
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Expected a center threshold in (0, 1]")
    primary = _detect(model, image, pitch, threshold)
    for cut in primary:
        _classify(cut, "page", 0.4)
    windows, seam = _windows(image.size, pitch, layout)
    views = []
    if not windows:
        windows = [(0, 0, *image.size)]
        pitch_view = pitch / 0.8
        view = "reduced"
    else:
        pitch_view = pitch
        view = "leaf"
    for side, window in enumerate(windows):
        crop = image.crop(window) if view == "leaf" else image
        cuts = _detect(model, crop, pitch_view, threshold)
        views.append(cuts)
        for cut in cuts:
            cut["box"] = [v + shift for v, shift in zip(cut["box"], window[:2] * 2, strict=True)]
            _classify(cut, view, 0.5)
        _check_secondary(primary, cuts, pitch)
        for cut in cuts:
            if seam is not None and cut["review"] is None:
                x, y = _center(cut)
                boundary = seam[0] + (seam[1] - seam[0]) * y / image.height
                if int(x >= boundary) != side:
                    cut["review"] = "seam"
    if seam is not None:
        _resolve_seam(*views, pitch)
    secondary = [cut for view_cuts in views for cut in view_cuts]
    _calibrate(primary, secondary, pitch)
    active = [cut for cut in primary if cut["review"] is None]
    for _, cut in _neighbors(active, secondary, 0.45 * pitch):
        if cut["review"] is None:
            cut["review"] = "overlap"
    active.extend(c for c in secondary if c["review"] is None)
    _review_marks(image, active)
    _contain(active, secondary, pitch, image)
    cuts = _finish(primary + secondary, pitch, image, front_matter=front_matter)
    _prefer_stacked_glosses(cuts, views, pitch)
    resolve_roles(cuts, pitch, image, layout, views=views)
    _wide_headwords(cuts, pitch, image)
    review_margins(cuts, pitch, image, layout)
    recover_tips(cuts, pitch, image)
    review_page_roles(cuts, pitch, image)
    _review_gloss_overlaps(cuts, pitch, image, views=views)
    _review_standalone(cuts, pitch, image)
    return cuts
