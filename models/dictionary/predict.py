"""Decode the detector on a scan using a gloss pitch estimate in source pixels."""

import math

import numpy as np
import torch
from safetensors import safe_open
from scipy.spatial import cKDTree
from torchvision.ops import batched_nms

from .dataset import PITCH, ROLES, normalize
from .model import FORMAT, STRIDE, Detector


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
    confidence, roles = values[:, 5:].softmax(1).max(1)
    # Competing roles must survive for review.
    keep = batched_nms(corners.round(), scores[y, x], roles, 0.5)
    # Preserve every source pixel touched by the continuous prediction.
    boxes = torch.cat([corners[:, :2].floor(), corners[:, 2:].ceil()], 1).int()
    return [
        {"box": box, "role": ROLES[role], "score": score, "role_score": conf}
        for box, role, score, conf in zip(
            boxes[keep].tolist(), roles[keep].tolist(), scores[y, x][keep].tolist(), confidence[keep].tolist()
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
    if layout["spread"] > 0.5 and layout["support"] > 0.25:
        line = np.asarray(layout["line"])
        if line.shape != (2,) or not np.isfinite(line).all():
            raise ValueError("Expected normalized seam endpoints")
        seam = int(line.mean() * w)
        if l + 2 * pitch < seam < r - 2 * pitch:
            return [(l, t, int(seam + pitch), b), (int(seam - pitch), t, r, b)], seam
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


def predict(model, image, pitch, threshold=0.4, *, layout=None):
    """Return all proposals. A null review reason selects the active body layer."""
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Expected a center threshold in (0, 1]")
    primary = _detect(model, image, pitch, threshold)
    for cut in primary:
        _classify(cut, "page", 0.4)
    centers = [_center(cut) for cut in primary if cut["review"] is None]
    tree = cKDTree(centers) if centers else None
    windows, seam = _windows(image.size, pitch, layout)
    secondary = []
    if not windows:
        windows = [(0, 0, *image.size)]
        pitch_view = pitch / 0.8
        view = "reduced"
    else:
        pitch_view = pitch
        view = "leaf"
    for side, window in enumerate(windows):
        crop = image.crop(window) if view == "leaf" else image
        for cut in _detect(model, crop, pitch_view, threshold):
            cut["box"] = [v + shift for v, shift in zip(cut["box"], window[:2] * 2, strict=True)]
            _classify(cut, view, 0.5)
            if seam is not None and int(_center(cut)[0] >= seam) != side:
                cut["review"] = "seam"
            secondary.append(cut)
    if tree is not None and secondary:
        distances, _ = tree.query([_center(cut) for cut in secondary])
        for cut, distance in zip(secondary, distances, strict=True):
            if cut["review"] is None and distance < 0.45 * pitch:
                cut["review"] = "overlap"
    return primary + secondary
