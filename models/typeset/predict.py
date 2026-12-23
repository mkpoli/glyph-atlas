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


def resolve_spread_split(
    image: Image.Image,
    *,
    gutter_x: float | None = None,
    source_key: str = "",
) -> int | None:
    """Resolve the physical spread fold x-coordinate using `glyph_atlas.layout_profile`.

    Returns `None` when the scan is a single leaf (`is_spread=False` or portrait), or the
    integer fold x-coordinate in source pixels for a double-page spread.
    """
    w, h = image.size
    if gutter_x is not None:
        gx = round(float(gutter_x))
        return gx if 0 < gx < w else None
    try:
        from glyph_atlas import layout_profile

        lay, _ = layout_profile.analyze_for_source(image, source_key)
        gx = layout_profile.gutter_split_x(lay, w)
        if gx is not None:
            return round(gx)
        if not lay.is_spread:
            return None
    except ImportError:
        pass
    return (w // 2) if w >= h else None


def _filter_ruby_speckles(cuts: list[dict], norm_arr: np.ndarray, pitch: float) -> list[dict]:
    """Drop tiny scanner-dust / ink-speckle false positives tagged as ruby.

    Checks actual dark-ink extent inside each ruby box on the contrast-normalized page so
    genuine small kana (し, く, の, り) survive while 2-6px dust dots are discarded.
    """
    if not cuts:
        return cuts
    gray = cv2.cvtColor(norm_arr, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    min_span = max(7, round(0.18 * pitch))
    min_px = max(12, round(0.004 * pitch * pitch))
    kept: list[dict] = []
    for cut in cuts:
        if cut.get("role") != "ruby":
            kept.append(cut)
            continue
        x1, y1, x2, y2 = cut["box"]
        cx1, cy1 = max(0, x1), max(0, y1)
        cx2, cy2 = min(w, x2), min(h, y2)
        if cx2 <= cx1 or cy2 <= cy1:
            continue
        ink = gray[cy1:cy2, cx1:cx2] < 145
        n_ink = int(ink.sum())
        if n_ink < min_px:
            continue
        ys, xs = np.nonzero(ink)
        ink_w = int(xs.max() - xs.min()) + 1
        ink_h = int(ys.max() - ys.min()) + 1
        if max(ink_w, ink_h) < min_span:
            continue
        kept.append(cut)
    return kept


def _dedupe_overlapping_cuts(cuts: list[dict]) -> list[dict]:
    """Remove duplicate stacked boxes (especially overlapping ruby) and ruby fragments inside main glyphs."""
    if len(cuts) <= 1:
        return cuts
    ordered = sorted(cuts, key=lambda c: (0 if c.get("role") != "ruby" else 1, -float(c.get("score", 0.0))))
    kept: list[dict] = []
    for cand in ordered:
        ax1, ay1, ax2, ay2 = cand["box"]
        a_area = max(1, (ax2 - ax1) * (ay2 - ay1))
        a_role = cand.get("role")
        drop = False
        for prev in kept:
            bx1, by1, bx2, by2 = prev["box"]
            ix = max(0, min(ax2, bx2) - max(ax1, bx1))
            if ix == 0:
                continue
            iy = max(0, min(ay2, by2) - max(ay1, by1))
            if iy == 0:
                continue
            inter = ix * iy
            b_area = max(1, (bx2 - bx1) * (by2 - by1))
            b_role = prev.get("role")
            if a_role == "ruby" and b_role != "ruby":
                if inter / a_area >= 0.85:
                    drop = True
                    break
            elif a_role == b_role and inter / min(a_area, b_area) >= 0.40:
                drop = True
                break
        if not drop:
            kept.append(cand)
    return kept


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
    gutter_x: float | None = None,
    source_key: str = "",
    header_head: HeaderHead | None = None,
) -> list[dict]:
    """Detect characters and roles on a movable-type spread or single leaf."""
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Expected a threshold in (0, 1]")
    rgb_img = image.convert("RGB")
    norm_arr = page_contrast_normalize(np.asarray(rgb_img))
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
        split_x: int | None = None
        if spread is False:
            split_x = None
        else:
            split_x = resolve_spread_split(rgb_img, gutter_x=gutter_x, source_key=source_key)
            if spread is True and split_x is None:
                split_x = w // 2
        if split_x is not None:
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

    cuts = _filter_ruby_speckles(cuts, norm_arr, eff_pitch)
    cuts = _dedupe_overlapping_cuts(cuts)
    if header_head is not None and cuts:
        header_head.apply(cuts, w, h)
    return cuts
