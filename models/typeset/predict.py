"""Inference for the movable-type (活字體) character detector."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from torchvision.ops import batched_nms

from .header_head import HeaderHead
from .model import FORMAT, PITCH, ROLES, STRIDE, TARGET_PITCH, Detector

DEFAULT_MODEL_DIR = Path.home() / ".local/share/glyph-atlas/models/typeset"
DEFAULT_CHECKPOINT = DEFAULT_MODEL_DIR / "typeset-v2.safetensors"
DEFAULT_HEADER_HEAD = DEFAULT_MODEL_DIR / "header-head.json"


def page_contrast_normalize(arr: np.ndarray) -> np.ndarray:
    """Linearly stretch page [p1, p95] luminance to [0, 255].

    Keeps foreground ink dark and reverse-side show-through (紙背滲透) pale even inside blank margins.
    """
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    inner = gray[int(h * 0.08) : int(h * 0.92), int(w * 0.08) : int(w * 0.92)]
    if inner.size == 0:
        inner = gray
    lo = float(np.percentile(inner, 1))
    hi = float(np.percentile(inner, 95))
    if hi - lo < 25.0:
        return arr
    out = (arr.astype(np.float32) - lo) * (255.0 / (hi - lo))
    return np.clip(out, 0, 255).astype(np.uint8)


def find_spread_gutter(norm_arr: np.ndarray) -> int:
    """Locate the book binding gutter in the central [38%, 62%] band of a spread.

    Handles both dark binding spines (1-bit/microfilm scans) and bright blank gutters so
    per-half-page deskewing never slices a text column near w // 2.
    """
    h, w = norm_arr.shape[:2]
    lo, hi = int(w * 0.43), int(w * 0.57)
    if hi <= lo + 8:
        return w // 2
    gray = cv2.cvtColor(norm_arr[int(h * 0.15) : int(h * 0.85), lo:hi], cv2.COLOR_RGB2GRAY)
    # 1. Check for a dark binding spine bar (e.g. thick black center fold in 1-bit scans)
    col_mean = gray.mean(axis=0)
    dark = col_mean < 100.0
    if dark.any():
        # Find longest contiguous dark run (must be at least 0.4% of page width)
        best_len, best_mid = 0, -1
        run_start = -1
        for i, is_d in enumerate(dark):
            if is_d and run_start < 0:
                run_start = i
            elif not is_d and run_start >= 0:
                if i - run_start > best_len:
                    best_len = i - run_start
                    best_mid = (run_start + i) // 2
                run_start = -1
        if run_start >= 0 and len(dark) - run_start > best_len:
            best_len = len(dark) - run_start
            best_mid = (run_start + len(dark)) // 2
        if max(4, int(w * 0.004)) <= best_len <= int(w * 0.08):
            return lo + best_mid

    # 2. Otherwise find the widest/deepest low-ink blank valley closest to center
    ink = (gray < 150).mean(axis=0).astype(np.float64)
    k = max(5, int(w * 0.015) | 1)
    smooth = np.convolve(ink, np.ones(k) / k, mode="same")
    xs = np.arange(len(smooth), dtype=np.float64)
    center_penalty = 0.02 * np.abs(xs - (w * 0.5 - lo)) / max(1.0, hi - lo)
    best_idx = int(np.argmin(smooth + center_penalty))
    return lo + best_idx


def estimate_skew(half_rgb: Image.Image) -> float:
    """Estimate vertical-column tilt in degrees over [-4, +4] by maximizing vertical ink-projection variance."""
    w, h = half_rgb.size
    inner = half_rgb.crop((int(w * 0.12), int(h * 0.15), int(w * 0.88), int(h * 0.85)))
    if inner.width < 16 or inner.height < 16:
        return 0.0
    small = np.asarray(
        inner.resize((max(1, inner.width // 2), max(1, inner.height // 2)), Image.Resampling.BILINEAR).convert("L")
    )
    bg = float(np.percentile(small, 85))
    ink = (small < max(30.0, bg - 35.0)).astype(np.uint8)
    if int(ink.sum()) < 50:
        return 0.0
    sh, sw = ink.shape
    center = (sw / 2.0, sh / 2.0)
    best_ang, best_s = 0.0, -1.0
    for ang in np.arange(-4.0, 4.01, 0.25):
        rot = cv2.warpAffine(
            ink,
            cv2.getRotationMatrix2D(center, float(ang), 1.0),
            (sw, sh),
            flags=cv2.INTER_NEAREST,
            borderValue=0,
        )
        score = float(np.var(rot.sum(axis=0).astype(np.float64)))
        if score > best_s:
            best_s, best_ang = score, float(ang)
    for ang in np.arange(best_ang - 0.3, best_ang + 0.31, 0.05):
        rot = cv2.warpAffine(
            ink,
            cv2.getRotationMatrix2D(center, float(ang), 1.0),
            (sw, sh),
            flags=cv2.INTER_NEAREST,
            borderValue=0,
        )
        score = float(np.var(rot.sum(axis=0).astype(np.float64)))
        if score > best_s:
            best_s, best_ang = score, float(ang)
    return best_ang


def load(
    path: Path | str = DEFAULT_CHECKPOINT,
    *,
    header_head_path: Path | str | None = DEFAULT_HEADER_HEAD,
    device: str = "cuda",
) -> tuple[Detector, HeaderHead | None]:
    """Load a typeset-v2 checkpoint and optional learned layout-header head."""
    ckpt = Path(path)
    with safe_open(ckpt, framework="pt", device="cpu") as archive:
        meta = archive.metadata() or {}
        if meta.get("format") != FORMAT:
            raise ValueError(f"Incompatible checkpoint format: {meta.get('format')!r}")
        if meta.get("roles") != ",".join(ROLES):
            raise ValueError(f"Incompatible checkpoint roles: {meta.get('roles')!r}")
        model = Detector()
        model.load_state_dict({k: archive.get_tensor(k) for k in list(archive.keys())})
        model.target_pitch = float(meta.get("target_pitch", TARGET_PITCH))
    head = None
    if header_head_path is not None and Path(header_head_path).exists():
        head = HeaderHead.load(Path(header_head_path))
    return model.to(device).eval(), head


@torch.inference_mode()
def _detect_normalized(
    model: Detector,
    norm_arr: np.ndarray,
    pitch: float,
    threshold: float,
    target_pitch: float = TARGET_PITCH,
) -> list[dict]:
    if not math.isfinite(pitch) or pitch <= 0:
        raise ValueError("Expected a positive pitch")
    h, w = norm_arr.shape[:2]
    scale_f = target_pitch / pitch
    size = (max(1, round(w * scale_f)), max(1, round(h * scale_f)))
    method = cv2.INTER_AREA if scale_f < 1 else cv2.INTER_CUBIC
    rgb_small = cv2.resize(norm_arr, size, interpolation=method)
    device = next(model.parameters()).device
    pixels = torch.as_tensor(rgb_small, device=device)
    out = model(pixels.permute(2, 0, 1)[None].float() / 255)[0]
    scores = (out[0] - 3).sigmoid()
    y, x = (scores >= threshold).nonzero(as_tuple=True)
    if len(x) == 0:
        return []
    vals = out[:, y, x].T
    mid = (torch.stack([x, y], 1) + 0.5 + vals[:, 1:3]) * STRIDE
    half = vals[:, 3:5] * PITCH / 2
    bounds = vals.new_tensor((w, h))
    scale = bounds / vals.new_tensor(rgb_small.shape[1::-1])
    corners = torch.cat([torch.minimum(side * scale, bounds).clamp_min(0) for side in [mid - half, mid + half]], 1)
    probs = vals[:, 5:].softmax(1)
    conf, roles = probs.max(1)
    keep = batched_nms(corners, scores[y, x], torch.zeros_like(roles), 0.45)
    boxes = torch.cat([corners[:, :2].floor(), corners[:, 2:].ceil()], 1).int()
    return [
        {"box": b, "role": ROLES[r], "score": float(s), "role_score": float(c)}
        for b, r, s, c in zip(
            boxes[keep].tolist(),
            roles[keep].tolist(),
            scores[y, x][keep].tolist(),
            conf[keep].tolist(),
            strict=True,
        )
        if b[0] < b[2] and b[1] < b[3]
    ]


def estimate_pitch(
    model: Detector,
    norm_arr: np.ndarray,
    *,
    threshold: float = 0.35,
    target_pitch: float = TARGET_PITCH,
) -> float:
    """Estimate character pitch from a coarse pass when no external line pitch is supplied."""
    w = norm_arr.shape[1]
    init_p = max(24.0, min(72.0, (w / 2.0) / 42.0))
    coarse = _detect_normalized(model, norm_arr, pitch=init_p, threshold=threshold, target_pitch=target_pitch)
    main = [c for c in coarse if c["role"] != "ruby"]
    if len(main) < 16:
        return round(init_p, 1)
    boxes = np.asarray([c["box"] for c in main], dtype=np.float64)
    med_sz = float(np.median(np.sqrt((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]))))
    return max(18.0, min(72.0, round(med_sz * 0.78, 1)))


def _inverse_rotate_box(
    box: list[int],
    m_inv: np.ndarray,
    *,
    x_off: int,
    width: int,
    height: int,
) -> list[int] | None:
    """Map all four corners of a deskewed-crop box back to source coordinates and round outward."""
    x1, y1, x2, y2 = box
    corners = np.array([[x1, y1, 1.0], [x2, y1, 1.0], [x2, y2, 1.0], [x1, y2, 1.0]], dtype=np.float64)
    mapped = corners @ m_inv.T
    ox1 = max(0, math.floor(float(mapped[:, 0].min()) + x_off))
    oy1 = max(0, math.floor(float(mapped[:, 1].min())))
    ox2 = min(width, math.ceil(float(mapped[:, 0].max()) + x_off))
    oy2 = min(height, math.ceil(float(mapped[:, 1].max())))
    if ox2 <= ox1 or oy2 <= oy1:
        return None
    return [ox1, oy1, ox2, oy2]


def predict(
    model: Detector,
    image: Image.Image,
    *,
    pitch: float | None = None,
    threshold: float = 0.35,
    deskew: bool = True,
    spread: bool | None = None,
    header_head: HeaderHead | None = None,
) -> list[dict]:
    """Detect characters and roles on a movable-type spread or single leaf."""
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Expected a threshold in (0, 1]")
    norm_arr = page_contrast_normalize(np.asarray(image.convert("RGB")))
    h, w = norm_arr.shape[:2]
    target_pitch = float(getattr(model, "target_pitch", TARGET_PITCH))
    eff_pitch = (
        float(pitch)
        if pitch is not None
        else estimate_pitch(model, norm_arr, threshold=threshold, target_pitch=target_pitch)
    )

    if not deskew:
        cuts = _detect_normalized(
            model, norm_arr, pitch=eff_pitch, threshold=threshold, target_pitch=target_pitch
        )
    else:
        is_spread = (w >= h) if spread is None else spread
        if is_spread:
            split_x = find_spread_gutter(norm_arr)
            pad = max(16, round(eff_pitch * 0.8))
            spans = ((0, min(w, split_x + pad), 0, split_x), (max(0, split_x - pad), w, split_x, w))
        else:
            spans = ((0, w, 0, w),)
        cuts = []
        norm_full = Image.fromarray(norm_arr)
        for x_off, x_end, own_x0, own_x1 in spans:
            half = norm_full.crop((x_off, 0, x_end, h))
            ang = estimate_skew(half)
            hw, hh = half.size
            center = (hw / 2.0, hh / 2.0)
            arr = np.asarray(half)
            bg_rgb = tuple(int(np.percentile(arr[:, :, ch], 85)) for ch in range(3))
            rot_arr = cv2.warpAffine(
                arr,
                cv2.getRotationMatrix2D(center, ang, 1.0),
                (hw, hh),
                flags=cv2.INTER_CUBIC,
                borderValue=bg_rgb,
            )
            m_inv = cv2.getRotationMatrix2D(center, -ang, 1.0)
            for cut in _detect_normalized(
                model, rot_arr, pitch=eff_pitch, threshold=threshold, target_pitch=target_pitch
            ):
                mapped = _inverse_rotate_box(cut["box"], m_inv, x_off=x_off, width=w, height=h)
                if mapped is None:
                    continue
                cx = 0.5 * (mapped[0] + mapped[2])
                if not (own_x0 <= cx < own_x1):
                    continue
                cuts.append(
                    {
                        "box": mapped,
                        "role": cut["role"],
                        "score": cut["score"],
                        "role_score": cut["role_score"],
                    }
                )

    if header_head is not None and cuts:
        header_head.apply(cuts, w, h)
    return cuts
