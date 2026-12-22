"""Move a character box onto its character, score framing quality, and triage in-place polish vs whole-page recut.

A detector box is often a little off: it reaches into the next character, stops halfway down a
long stroke, or leaves a radical outside. The refiner looks at the RGB box with its surroundings
and answers how far each edge should move and the IoU it expects the box to have with the character.
Boxes that are already roughly on the character can be polished in-place (`polish_inplace`), while
out-of-range or misplaced boxes are left untouched and flagged for whole-page recut (`flag_recut`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np

from .schema import Box

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models/refiner/artifacts/refiner.onnx"
#: Default side of the square the window is resized to (v2 RGB).
SIZE = 128
#: Default channel count (v2 RGB).
CHANNELS = 3
#: How much of the box's own extent the window shows beyond each edge.
MARGIN = 0.75
#: An edge moves by at most this share of the box's extent in one round.
REACH = 0.75
BATCH = 256

TriageDecision = Literal["keep", "polish_inplace", "flag_recut"]


def _as_grey(image: np.ndarray) -> np.ndarray:
    """Convert an RGB or greyscale array to 2D uint8 luminance."""
    if image.ndim == 2:
        return image
    return (0.299 * image[:, :, 0] + 0.587 * image[:, :, 1] + 0.114 * image[:, :, 2]).astype(np.uint8)


def _as_channels(image: np.ndarray, channels: int) -> np.ndarray:
    if channels == 1:
        return _as_grey(image)
    if image.ndim == 2:
        return np.repeat(image[:, :, None], 3, axis=2)
    return image[:, :, :3]


def _paper_value(image: np.ndarray) -> int | tuple[int, int, int]:
    sample = image[::16, ::16]
    if image.ndim == 2:
        return int(np.median(sample))
    med = np.median(sample.reshape(-1, image.shape[2]), axis=0)
    return tuple(int(v) for v in med[:3])


def window(
    image: np.ndarray,
    box: Sequence[float],
    paper: int | Sequence[int],
    *,
    size: int = SIZE,
) -> np.ndarray:
    """The box `(x, y, w, h)` with `MARGIN` of surroundings, as a `size` square.

    The box always lands on the same central rectangle of the square, whatever its shape, so the
    network needs no extra channel to know which box it is asked about. Outside the page is paper.
    """
    import cv2

    x, y, w, h = box
    w, h = max(w, 2.0), max(h, 2.0)
    left, top = x - MARGIN * w, y - MARGIN * h
    scale_x, scale_y = size / ((1 + 2 * MARGIN) * w), size / ((1 + 2 * MARGIN) * h)
    matrix = np.array([[scale_x, 0, -left * scale_x], [0, scale_y, -top * scale_y]], dtype=np.float64)
    interpolation = cv2.INTER_AREA if min(scale_x, scale_y) < 1 else cv2.INTER_LINEAR
    border = int(paper) if image.ndim == 2 else tuple(int(v) for v in paper)
    return cv2.warpAffine(
        image,
        matrix,
        (size, size),
        flags=interpolation,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border,
    )


def moved(box: Sequence[float], deltas: Sequence[float]) -> tuple[float, float, float, float]:
    """The box after its edges move by `deltas` (left, top, right, bottom, in shares of its extent)."""
    x, y, w, h = box
    d = np.clip(np.asarray(deltas, dtype=np.float64), -REACH, REACH)
    left, top = x + d[0] * w, y + d[1] * h
    right, bottom = x + w + d[2] * w, y + h + d[3] * h
    if right - left < 2 or bottom - top < 2:
        return (x, y, w, h)
    return (left, top, right - left, bottom - top)


def pixels(windows: np.ndarray) -> np.ndarray:
    """Windows as the network's input: NCHW float32 in [-1, +1] (paper near +1, ink near -1)."""
    scaled = windows.astype(np.float32) / 127.5 - 1.0
    if scaled.ndim == 3:
        return scaled[:, None, :, :]
    return np.transpose(scaled, (0, 3, 1, 2))


@dataclass(frozen=True)
class InPlaceProposal:
    """One non-destructive in-place box adjustment and triage decision."""

    original: Box
    box: Box
    changed: bool
    expected_before: float
    expected_after: float
    triage: TriageDecision = "keep"
    vetoed_sides: tuple[str, ...] = ()


def box_iou(a: Box, b: Box) -> float:
    """Intersection-over-union of two integer boxes."""
    ix1, iy1 = max(a.x, b.x), max(a.y, b.y)
    ix2, iy2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def _strip_holds_radical(strip: np.ndarray, orig_w: int, orig_h: int, paper: int) -> bool:
    """Return True if a horizontally dropped strip contains a substantial radical rather than a rule or speck."""
    import cv2

    if strip.size == 0 or strip.shape[1] < max(4, round(0.14 * orig_w)):
        return False
    threshold = max(26.0, paper * 0.18)
    ink = ((paper - strip.astype(np.float32)) > threshold).astype(np.uint8)
    if not ink.any():
        return False
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    max_rule_w = max(3, round(0.08 * orig_w))
    kept = np.zeros_like(ink)
    for i in range(1, count):
        w = int(stats[i, cv2.CC_STAT_WIDTH])
        h = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        # Ignore thin vertical column rules and tiny specks.
        if area < 6 or (w <= max_rule_w and h >= 0.70 * orig_h and h / max(1, w) >= 6.0):
            continue
        kept[labels == i] = 1
    if not kept.any():
        return False
    rows = np.flatnonzero(kept.any(axis=1))
    span_y = (int(rows[-1]) - int(rows[0]) + 1) / max(1, orig_h)
    density = float(kept.sum()) / float(strip.size)
    return span_y >= 0.50 and density >= 0.07


def horizontal_radical_veto(image: np.ndarray, orig: Box, proposed: Box, paper: int) -> tuple[Box, tuple[str, ...]]:
    """Keep the original left/right edge when an inward horizontal shrink would drop a full-height radical."""
    grey = _as_grey(image)
    left, top = proposed.x, proposed.y
    right, bottom = proposed.x + proposed.w, proposed.y + proposed.h
    ox1, oy1, ox2, oy2 = orig.x, orig.y, orig.x + orig.w, orig.y + orig.h
    vetoed: list[str] = []

    if left > ox1 and (left - ox1) >= max(4, round(0.15 * orig.w)):
        strip = grey[oy1:oy2, ox1:left]
        if _strip_holds_radical(strip, orig.w, orig.h, paper):
            left = ox1
            vetoed.append("left")
    if right < ox2 and (ox2 - right) >= max(4, round(0.15 * orig.w)):
        strip = grey[oy1:oy2, right:ox2]
        if _strip_holds_radical(strip, orig.w, orig.h, paper):
            right = ox2
            vetoed.append("right")

    if not vetoed:
        return proposed, ()
    return Box(x=left, y=top, w=max(1, right - left), h=max(1, bottom - top)), tuple(vetoed)


def should_recut_page(
    proposals: Sequence[InPlaceProposal],
    *,
    min_flagged: int = 3,
    max_flag_rate: float = 0.05,
) -> bool:
    """Return True when enough crops on a page are out of range to warrant a whole-page recut."""
    if not proposals:
        return False
    flagged = sum(1 for p in proposals if p.triage == "flag_recut")
    if flagged >= min_flagged:
        return True
    return len(proposals) >= 10 and (flagged / len(proposals)) >= max_flag_rate


class Refiner:
    """The exported refiner. `refine` moves boxes and returns each with its expected IoU."""

    def __init__(
        self,
        path: Path | str = MODEL,
        *,
        session: Any = None,
        rounds: int = 2,
        channels: int | None = None,
        size: int | None = None,
    ):
        self.path = Path(path)
        self.rounds = rounds
        if session is None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.log_severity_level = 3
            providers: list[Any] = ["CPUExecutionProvider"]
            if "CUDAExecutionProvider" in ort.get_available_providers():
                ort.preload_dlls()
                providers.insert(0, ("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}))
            session = ort.InferenceSession(str(self.path), sess_options=options, providers=providers)
        self.session = session

        # Infer expected input channels and resolution from the ONNX model when available.
        in_channels, in_size = CHANNELS, SIZE
        if hasattr(session, "get_inputs"):
            inputs = session.get_inputs()
            if inputs and len(inputs[0].shape) == 4:
                shape = inputs[0].shape
                if isinstance(shape[1], int):
                    in_channels = shape[1]
                if isinstance(shape[2], int):
                    in_size = shape[2]
        self.channels = channels if channels is not None else in_channels
        self.size = size if size is not None else in_size

    def _run(
        self,
        image: np.ndarray,
        boxes: Sequence[Sequence[float]],
        paper: int | Sequence[int],
    ) -> tuple[np.ndarray, np.ndarray]:
        deltas, quality = [], []
        for start in range(0, len(boxes), BATCH):
            batch = np.stack([window(image, box, paper, size=self.size) for box in boxes[start : start + BATCH]])
            found = self.session.run(None, {"pixels": pixels(batch)})
            deltas.append(found[0])
            quality.append(found[1])
        return np.concatenate(deltas), np.concatenate(quality)

    def refine(self, image: np.ndarray, boxes: Sequence[Box]) -> list[tuple[Box, float, float]]:
        """Each box moved onto its character, with the IoU expected of the moved box and of the box as given."""
        if not boxes:
            return []
        prepared = _as_channels(image, self.channels)
        paper = _paper_value(prepared)
        current = [(float(b.x), float(b.y), float(b.w), float(b.h)) for b in boxes]
        given = None
        for _ in range(self.rounds):
            deltas, quality = self._run(prepared, current, paper)
            if given is None:
                given = quality
            current = [moved(box, delta) for box, delta in zip(current, deltas, strict=True)]
        _, final = self._run(prepared, current, paper)
        height, width = prepared.shape[:2]
        out = []
        for (x, y, w, h), after, before in zip(current, final, given, strict=True):
            left, top = min(width - 1, max(0, round(x))), min(height - 1, max(0, round(y)))
            right, bottom = min(width, round(x + w)), min(height, round(y + h))
            out.append((Box(x=left, y=top, w=max(1, right - left), h=max(1, bottom - top)), float(after), float(before)))
        return out

    def refine_inplace(
        self,
        image: np.ndarray,
        boxes: Sequence[Box],
        *,
        min_gain: float = 0.04,
        polish_min_iou: float = 0.45,
        polish_min_overlap: float = 0.50,
        recut_iou: float = 0.35,
        recut_overlap: float = 0.40,
        guard_radicals: bool = True,
    ) -> list[InPlaceProposal]:
        """Triage existing boxes into `polish_inplace`, `flag_recut`, or `keep` without recropping."""
        if not boxes:
            return []
        grey = _as_grey(image)
        paper_grey = int(np.median(grey[::16, ::16]))
        raw = self.refine(image, boxes)
        proposals: list[InPlaceProposal] = []
        for orig, (moved_box, after, before) in zip(boxes, raw, strict=True):
            raw_overlap = box_iou(orig, moved_box)
            if before < recut_iou or raw_overlap < recut_overlap:
                proposals.append(
                    InPlaceProposal(
                        original=orig,
                        box=orig,
                        changed=False,
                        expected_before=before,
                        expected_after=after,
                        triage="flag_recut",
                    )
                )
                continue

            guarded, vetoed = (
                horizontal_radical_veto(grey, orig, moved_box, paper_grey) if guard_radicals else (moved_box, ())
            )
            can_polish = (
                guarded != orig
                and before >= polish_min_iou
                and (after - before) >= min_gain
                and box_iou(orig, guarded) >= polish_min_overlap
            )
            proposals.append(
                InPlaceProposal(
                    original=orig,
                    box=guarded if can_polish else orig,
                    changed=can_polish,
                    expected_before=before,
                    expected_after=after,
                    triage="polish_inplace" if can_polish else "keep",
                    vetoed_sides=vetoed,
                )
            )
        return proposals
