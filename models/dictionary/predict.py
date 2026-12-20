"""Decode the detector on a scan using a gloss pitch estimate in source pixels."""

import math

import torch
from safetensors import safe_open
from torch.nn import functional as F

from .dataset import PITCH, ROLES, normalize
from .train import STRIDE, Detector


def load(path, device="cuda"):
    with safe_open(path, framework="pt", device="cpu") as archive:
        if (archive.metadata() or {}).get("roles") != ",".join(ROLES):
            raise ValueError("Incompatible checkpoint roles")
        model = Detector()
        model.load_state_dict({k: archive.get_tensor(k) for k in list(archive.keys())})
    return model.to(device).eval()


@torch.inference_mode()
def predict(model, image, pitch, threshold=0.4):
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Expected a positive pitch")
    ink = normalize(image, PITCH / pitch)
    pixels = torch.as_tensor(ink, device=next(model.parameters()).device)
    output = model(pixels[None, None].float() / 255)[0]
    scores = (output[0] - 3).sigmoid()
    peaks = scores == F.max_pool2d(scores[None, None], 3, 1, 1)[0, 0]
    y, x = (peaks & (scores >= threshold)).nonzero(as_tuple=True)
    values = output[:, y, x].T
    mid = (torch.stack([x, y], 1) + 0.5 + values[:, 1:3]) * STRIDE
    half = values[:, 3:5] * PITCH / 2
    bounds = values.new_tensor(image.size)
    scale = bounds / values.new_tensor(ink.shape[::-1])
    boxes = (
        torch.cat([torch.minimum(side * scale, bounds).clamp_min(0) for side in [mid - half, mid + half]], 1)
        .round()
        .int()
    )
    confidence, roles = values[:, 5:].softmax(1).max(1)
    return [
        {"box": box, "role": ROLES[role], "score": score, "role_score": conf}
        for box, role, score, conf in zip(
            boxes.tolist(), roles.tolist(), scores[y, x].tolist(), confidence.tolist()
        )
        if box[0] < box[2] and box[1] < box[3]
    ]
