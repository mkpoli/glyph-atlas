"""Run Couvreur headword-only detector and cut square Hanzi headword crops (glyph-cutter style)."""

from __future__ import annotations

import argparse
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from torchvision.ops import nms

from .model import FORMAT, PITCH, STRIDE, TARGET_WIDTH, CouvreurHeadwordDetector


def load_model(path: Path, device: str = "cuda") -> CouvreurHeadwordDetector:
    with safe_open(path, framework="pt", device="cpu") as archive:
        meta = archive.metadata() or {}
        if meta.get("format") != FORMAT:
            raise ValueError(f"Unexpected checkpoint format: {meta.get('format')}")
        model = CouvreurHeadwordDetector(pretrained=False)
        model.load_state_dict({k: archive.get_tensor(k) for k in list(archive.keys())})
    return model.to(device).eval()


def order_couvreur_boxes(boxes: list[dict], page_w: int) -> list[dict]:
    """Order headword boxes in Couvreur's 3-column reading order (col 0, 1, 2; top-to-bottom; LTR within row)."""
    # Couvreur 3-column boundaries are ~0.375*w and ~0.665*w.
    cols: list[list[dict]] = [[], [], []]
    for item in boxes:
        cx = 0.5 * (item["box"][0] + item["box"][2])
        if cx < 0.375 * page_w:
            cols[0].append(item)
        elif cx < 0.665 * page_w:
            cols[1].append(item)
        else:
            cols[2].append(item)

    row_tol = 0.020 * page_w
    ordered: list[dict] = []
    for col_idx, col_items in enumerate(cols):
        col_items.sort(key=lambda r: (r["box"][1], r["box"][0]))
        buf: list[dict] = []
        for item in col_items:
            item["column"] = col_idx
            if not buf or abs(item["box"][1] - buf[0]["box"][1]) <= row_tol:
                buf.append(item)
            else:
                ordered.extend(sorted(buf, key=lambda r: r["box"][0]))
                buf = [item]
        if buf:
            ordered.extend(sorted(buf, key=lambda r: r["box"][0]))
    return ordered


@torch.inference_mode()
def detect_page(
    model: CouvreurHeadwordDetector,
    image: Image.Image,
    *,
    threshold: float = 0.45,
    nms_iou: float = 0.35,
) -> list[dict]:
    """Predict headword-only Hanzi boxes in full source-pixel coordinates."""
    w_orig, h_orig = image.size
    scale = TARGET_WIDTH / w_orig
    size = (TARGET_WIDTH, round(h_orig * scale))
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    rgb = cv2.resize(np.asarray(image.convert("RGB")), size, interpolation=method)
    device = next(model.parameters()).device
    inp = torch.as_tensor(rgb, device=device).permute(2, 0, 1)[None].float() / 255.0
    out = model(inp)[0]
    scores = (out[0] - 3.0).sigmoid()
    ys, xs = (scores >= threshold).nonzero(as_tuple=True)
    if not len(xs):
        return []
    vals = out[:, ys, xs].T
    mid = (torch.stack([xs, ys], 1) + 0.5 + vals[:, 1:3]) * STRIDE
    half = vals[:, 3:5] * (PITCH / 2.0)
    corners = torch.cat([mid - half, mid + half], dim=1) / scale
    corners[:, [0, 2]] = corners[:, [0, 2]].clamp(0, w_orig)
    corners[:, [1, 3]] = corners[:, [1, 3]].clamp(0, h_orig)
    sc = scores[ys, xs]
    keep = nms(corners, sc, nms_iou)
    boxes = torch.cat([corners[keep, :2].floor(), corners[keep, 2:].ceil()], dim=1).int().tolist()
    kept_scores = sc[keep].tolist()
    items = [
        {"box": b, "score": round(float(s), 4)}
        for b, s in zip(boxes, kept_scores, strict=True)
        if b[2] > b[0] and b[3] > b[1]
    ]
    return order_couvreur_boxes(items, w_orig)


def cut_square(image: Image.Image, box: list[int], *, padding: float = 0.12, size: int = 0) -> Image.Image:
    """Cut a square crop centered on the headword box (glyph-cutter convention)."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    side = round(max(bw, bh) * (1.0 + 2.0 * padding))
    cx = 0.5 * (x0 + x1)
    cy = 0.5 * (y0 + y1)
    sx0 = round(cx - side / 2)
    sy0 = round(cy - side / 2)
    sx1 = sx0 + side
    sy1 = sy0 + side

    # Pad with median local border color if square extends past page edge.
    w, h = image.size
    if sx0 >= 0 and sy0 >= 0 and sx1 <= w and sy1 <= h:
        crop = image.crop((sx0, sy0, sx1, sy1))
    else:
        bg = tuple(int(v) for v in np.median(np.asarray(image.crop((max(0, x0), max(0, y0), min(w, x1), min(h, y1)))).reshape(-1, 3), axis=0))
        crop = Image.new("RGB", (side, side), bg)
        ix0, iy0 = max(0, sx0), max(0, sy0)
        ix1, iy1 = min(w, sx1), min(h, sy1)
        if ix1 > ix0 and iy1 > iy0:
            crop.paste(image.crop((ix0, iy0, ix1, iy1)), (ix0 - sx0, iy0 - sy0))
    if size > 0 and crop.width != size:
        crop = crop.resize((size, size), Image.Resampling.LANCZOS)
    return crop


def run_zip(
    model_path: Path,
    jp2_zip: Path,
    out_dir: Path,
    *,
    start_leaf: int = 17,
    end_leaf: int = 1076,
    threshold: float = 0.45,
    padding: float = 0.12,
    size: int = 0,
    device: str = "cuda",
) -> dict:
    model = load_model(model_path, device=device)
    out_dir.mkdir(parents=True, exist_ok=True)
    crops_root = out_dir / "crops"
    crops_root.mkdir(exist_ok=True)
    manifest_path = out_dir / "manifest.jsonl"

    t0 = time.time()
    total_crops = 0
    pages_done = 0
    per_page_counts: list[tuple[int, int]] = []

    with zipfile.ZipFile(jp2_zip) as zf, manifest_path.open("w", encoding="utf-8") as mf:
        members = {
            int(Path(n).stem.rsplit("_", 1)[-1]): n
            for n in zf.namelist()
            if n.endswith(".jp2") and "_" in Path(n).stem
        }
        leaf_list = [leaf for leaf in range(start_leaf, end_leaf + 1) if leaf in members]

        def _decode_and_resize(leaf_raw: tuple[int, bytes]) -> tuple[int, np.ndarray, np.ndarray]:
            leaf, raw = leaf_raw
            bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            rgb_full = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            h_orig, w_orig = rgb_full.shape[:2]
            scale = TARGET_WIDTH / w_orig
            size_xy = (TARGET_WIDTH, round(h_orig * scale))
            method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
            rgb_small = cv2.resize(rgb_full, size_xy, interpolation=method)
            return leaf, rgb_full, rgb_small

        def _save_crop(args_tuple: tuple[np.ndarray, Path]) -> None:
            rgb_crop, dst = args_tuple
            cv2.imwrite(str(dst), cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_PNG_COMPRESSION, 1])

        def _cut_square_np(rgb: np.ndarray, box: list[int]) -> np.ndarray:
            h_img, w_img = rgb.shape[:2]
            x0, y0, x1, y1 = box
            bw, bh = x1 - x0, y1 - y0
            side = round(max(bw, bh) * (1.0 + 2.0 * padding))
            cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            sx0 = round(cx - side / 2)
            sy0 = round(cy - side / 2)
            sx1, sy1 = sx0 + side, sy0 + side
            if sx0 >= 0 and sy0 >= 0 and sx1 <= w_img and sy1 <= h_img:
                crop = rgb[sy0:sy1, sx0:sx1]
            else:
                bg = np.median(rgb[max(0, y0) : min(h_img, y1), max(0, x0) : min(w_img, x1)].reshape(-1, 3), axis=0).astype(np.uint8)
                crop = np.empty((side, side, 3), dtype=np.uint8)
                crop[:] = bg
                ix0, iy0 = max(0, sx0), max(0, sy0)
                ix1, iy1 = min(w_img, sx1), min(h_img, sy1)
                if ix1 > ix0 and iy1 > iy0:
                    crop[iy0 - sy0 : iy1 - sy0, ix0 - sx0 : ix1 - sx0] = rgb[iy0:iy1, ix0:ix1]
            if size > 0 and crop.shape[1] != size:
                crop = cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)
            return crop

        with ThreadPoolExecutor(max_workers=4) as pool:
            batch_size = 12
            for start_i in range(0, len(leaf_list), batch_size):
                chunk_leaves = leaf_list[start_i : start_i + batch_size]
                raw_chunk = [(leaf, zf.read(members[leaf])) for leaf in chunk_leaves]
                decoded = list(pool.map(_decode_and_resize, raw_chunk))
                save_jobs: list[tuple[np.ndarray, Path]] = []
                for leaf, rgb_full, rgb_small in decoded:
                    h, w = rgb_full.shape[:2]
                    scale = TARGET_WIDTH / w
                    inp = torch.as_tensor(rgb_small, device=device).permute(2, 0, 1)[None].float() / 255.0
                    with torch.inference_mode():
                        out = model(inp)[0]
                        scores = (out[0] - 3.0).sigmoid()
                        ys, xs = (scores >= threshold).nonzero(as_tuple=True)
                        if len(xs):
                            vals = out[:, ys, xs].T
                            mid = (torch.stack([xs, ys], 1) + 0.5 + vals[:, 1:3]) * STRIDE
                            half = vals[:, 3:5] * (PITCH / 2.0)
                            corners = torch.cat([mid - half, mid + half], dim=1) / scale
                            corners[:, [0, 2]] = corners[:, [0, 2]].clamp(0, w)
                            corners[:, [1, 3]] = corners[:, [1, 3]].clamp(0, h)
                            sc = scores[ys, xs]
                            keep = nms(corners, sc, 0.35)
                            boxes = torch.cat([corners[keep, :2].floor(), corners[keep, 2:].ceil()], dim=1).int().tolist()
                            kept_scores = sc[keep].tolist()
                            items = [
                                {"box": b, "score": round(float(s), 4)}
                                for b, s in zip(boxes, kept_scores, strict=True)
                                if b[2] > b[0] and b[3] > b[1]
                            ]
                            dets = order_couvreur_boxes(items, w)
                        else:
                            dets = []
                    page_dir = crops_root / f"p{leaf:04d}"
                    if dets:
                        page_dir.mkdir(exist_ok=True)
                    for idx, det in enumerate(dets, start=1):
                        crop_rel = f"crops/p{leaf:04d}/{idx:04d}.png"
                        save_jobs.append((_cut_square_np(rgb_full, det["box"]), out_dir / crop_rel))
                        x0, y0, x1, y1 = det["box"]
                        rec = {
                            "source": "couvreur-1911",
                            "leaf": leaf,
                            "page": leaf - 16,
                            "index": idx,
                            "column": det["column"],
                            "box": [x0, y0, x1 - x0, y1 - y0],
                            "xyxy": [x0, y0, x1, y1],
                            "page_size": [w, h],
                            "score": det["score"],
                            "crop": crop_rel,
                        }
                        mf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        total_crops += 1
                    pages_done += 1
                    per_page_counts.append((leaf, len(dets)))
                list(pool.map(_save_crop, save_jobs))
                if pages_done % 100 < batch_size or pages_done == len(leaf_list):
                    print(
                        f"processed {pages_done}/{len(leaf_list)} pages (leaf {chunk_leaves[-1]}) | crops={total_crops} | {time.time() - t0:.1f}s",
                        flush=True,
                    )

    summary = {
        "pages": pages_done,
        "total_crops": total_crops,
        "mean_per_page": round(total_crops / max(pages_done, 1), 2),
        "zero_pages": [leaf for leaf, c in per_page_counts if c == 0],
        "min_count": min((c for _, c in per_page_counts), default=0),
        "max_count": max((c for _, c in per_page_counts), default=0),
        "elapsed_sec": round(time.time() - t0, 1),
        "start_leaf": start_leaf,
        "end_leaf": end_leaf,
        "threshold": threshold,
        "padding": padding,
        "size": size,
    }
    (out_dir / "run.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("jp2_zip", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--start-leaf", type=int, default=17)
    ap.add_argument("--end-leaf", type=int, default=1076)
    ap.add_argument("--threshold", type=float, default=0.45)
    ap.add_argument("--padding", type=float, default=0.12)
    ap.add_argument("--size", type=int, default=0)
    ap.add_argument("--device", default="cuda")
    args = ap.parse_args()
    summary = run_zip(
        args.model,
        args.jp2_zip,
        args.out_dir,
        start_leaf=args.start_leaf,
        end_leaf=args.end_leaf,
        threshold=args.threshold,
        padding=args.padding,
        size=args.size,
        device=args.device,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
