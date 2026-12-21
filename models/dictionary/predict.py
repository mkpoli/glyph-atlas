"""Decode the detector on a scan using a gloss pitch estimate in source pixels."""

import math

import torch
from safetensors import safe_open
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
def predict(model, image, pitch, threshold=0.4):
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
    boxes = (
        torch.cat([torch.minimum(side * scale, bounds).clamp_min(0) for side in [mid - half, mid + half]], 1)
        .round()
        .int()
    )
    confidence, roles = values[:, 5:].softmax(1).max(1)
    # Competing roles must survive for review.
    keep = batched_nms(boxes.float(), scores[y, x], roles, 0.5)
    return [
        {"box": box, "role": ROLES[role], "score": score, "role_score": conf}
        for box, role, score, conf in zip(
            boxes[keep].tolist(), roles[keep].tolist(), scores[y, x][keep].tolist(), confidence[keep].tolist()
        )
        if box[0] < box[2] and box[1] < box[3]
    ]
