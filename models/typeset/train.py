"""Train the movable-type (活字體) character detector and outer-margin layout header head."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from safetensors.torch import save_file
from torch import nn
from torch.nn import functional as F

from .header_head import HeaderHead
from .model import CHARACTER, FORMAT, PITCH, ROLES, STRIDE, TARGET_PITCH, Detector
from .predict import page_contrast_normalize

WINDOW = 512
BATCH = 8


def _normalize_rgb(image: Image.Image, scale: float) -> np.ndarray:
    arr = page_contrast_normalize(np.asarray(image.convert("RGB")))
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(arr, size, interpolation=method)


def load_scan(root: Path, row: dict) -> tuple[np.ndarray, np.ndarray]:
    scan = json.loads((root / row["labels"]).read_text(encoding="utf-8"))
    verified = 0.0 if row.get("provisional", False) else 1.0
    rows = []
    for cut in scan["cuts"]:
        x1, y1, x2, y2 = cut["box"]
        if not (0 <= x1 < x2 <= scan["width"] and 0 <= y1 < y2 <= scan["height"]):
            continue
        raw_role = cut.get("role", "character")
        if verified > 0.5 and raw_role in ROLES:
            role_id = ROLES.index(raw_role)
        elif verified > 0.5:
            role_id = ROLES.index("main")
        else:
            role_id = CHARACTER
        rows.append((x1, y1, x2, y2, role_id, verified))
    boxes = np.asarray(rows, dtype=np.float32).reshape(-1, 6)
    non_ruby = boxes[boxes[:, 4] != ROLES.index("ruby")]
    w_boxes = non_ruby[non_ruby[:, 4] == ROLES.index("warichu")]
    ref_b = w_boxes if len(w_boxes) >= 20 else (non_ruby if len(non_ruby) > 0 else boxes)
    areas = (ref_b[:, 2] - ref_b[:, 0]) * (ref_b[:, 3] - ref_b[:, 1])
    char_sz = float(np.median(np.sqrt(areas))) if len(areas) > 0 else 40.0
    scale = TARGET_PITCH / max(12.0, char_sz * (1.0 if len(w_boxes) >= 20 else 0.78))
    with Image.open(root / row["image"]) as im:
        rgb = _normalize_rgb(im, scale)
        boxes[:, [0, 2]] *= rgb.shape[1] / im.width
        boxes[:, [1, 3]] *= rgb.shape[0] / im.height
    return rgb, boxes


class Windows:
    def __init__(self, root: Path, rows: list[dict], device: torch.device) -> None:
        pixels, targets, index = [], [], []
        gold_ids, prov_ids = [], []
        offset = 0
        for i, row in enumerate(rows):
            image, boxes = load_scan(root, row)
            h, w = image.shape[:2]
            pixels.append(torch.as_tensor(image.reshape(-1, 3), device=device))
            targets.append(torch.as_tensor(boxes, device=device))
            index.append((offset, w, h, len(boxes)))
            if row.get("provisional", False):
                prov_ids.append(i)
            else:
                gold_ids.append(i)
            offset += w * h
        self.index = torch.tensor(index, device=device)
        self.pixels = torch.cat(pixels)
        self.boxes = nn.utils.rnn.pad_sequence(targets, batch_first=True, padding_value=-2)
        self.gold_ids = torch.tensor(gold_ids, device=device, dtype=torch.long)
        self.prov_ids = torch.tensor(prov_ids, device=device, dtype=torch.long)
        self.device = device

    def draw(self, n: int, *, augment: bool, balanced: bool = False) -> tuple[torch.Tensor, torch.Tensor]:
        def rand(*shape: int) -> torch.Tensor:
            return torch.rand(*shape, device=self.device)

        if balanced and len(self.gold_ids) > 0 and len(self.prov_ids) > 0:
            n_gold = 5 if n >= 8 else max(1, n // 2)
            n_prov = n - n_gold
            pages = torch.cat(
                [
                    self.gold_ids[torch.randint(len(self.gold_ids), (n_gold,), device=self.device)],
                    self.prov_ids[torch.randint(len(self.prov_ids), (n_prov,), device=self.device)],
                ]
            )
        else:
            pages = torch.randint(len(self.index), (n,), device=self.device)

        offset, width, height, count = self.index[pages].T
        boxes = self.boxes[pages]
        focus_ids = (rand(n) * count).long()
        focus = boxes[torch.arange(n, device=self.device), focus_ids]
        center = (focus[:, :2] + focus[:, 2:4]) / 2
        scale = torch.ones((n, 1), device=self.device)
        if augment:
            span = torch.where(rand(n, 1) < 1 / 3, 0.70, 0.25)
            scale = torch.exp2((2 * rand(n, 1) - 1) * span)
        origin = center - (0.15 + 0.7 * rand(n, 2)) * WINDOW / scale
        background = rand(n, 2) * self.index[pages, 1:3] - WINDOW / (2 * scale)
        origin[3::4] = background[3::4]
        axis = (torch.arange(WINDOW, device=self.device) + 0.5) / scale
        x = (axis + origin[:, 0:1]).floor().long()
        y = (axis + origin[:, 1:2]).floor().long()
        valid = ((x >= 0) & (x < width[:, None]))[:, None, :] & ((y >= 0) & (y < height[:, None]))[:, :, None]
        ids = offset[:, None, None] + y[:, :, None] * width[:, None, None] + x[:, None, :]
        rgb = self.pixels[ids.masked_fill(~valid, 0)].masked_fill(~valid[..., None], 255)
        image = rgb.permute(0, 3, 1, 2).float() / 255
        if augment:
            image = (1 - (1 - image) * (0.85 + 0.25 * rand(n, 1, 1, 1))).clamp(0, 1)
            perm = torch.randperm(n, device=self.device)
            bleed = image[perm].flip(3)
            shift_y = int(torch.randint(-64, 65, (1,)).item())
            shift_x = int(torch.randint(-64, 65, (1,)).item())
            bleed = torch.roll(bleed, shifts=(shift_y, shift_x), dims=(2, 3))
            bleed = F.avg_pool2d(bleed, kernel_size=3, stride=1, padding=1)
            bleed_on = (rand(n, 1, 1, 1) < 0.60).float()
            bleed_str = (0.10 + 0.28 * rand(n, 1, 1, 1)) * bleed_on
            image = (image - bleed_str * (1.0 - bleed)).clamp(0, 1)
            bin_mask = (rand(n, 1, 1, 1) < 0.18).float()
            if bin_mask.any():
                thr = 0.55 + 0.22 * rand(n, 1, 1, 1)
                steep = torch.sigmoid((image - thr) * 18.0)
                image = image * (1.0 - bin_mask) + steep * bin_mask
            gain = 0.94 + 0.08 * rand(n, 1, 1, 1) + 0.05 * rand(n, 3, 1, 1)
            image = (image * gain + torch.randn_like(image) * 0.012).clamp(0, 1)

        mid = ((boxes[:, :, :2] + boxes[:, :, 2:4]) / 2 - origin[:, None]) * scale[:, None] / STRIDE
        size = (boxes[:, :, 2:4] - boxes[:, :, :2]) * scale[:, None] / PITCH
        side = WINDOW // STRIDE
        cell = mid.floor()
        inside = ((mid >= 0) & (mid < side)).all(-1) & (boxes[:, :, 4] >= 0)
        location = (cell[:, :, 0] + cell[:, :, 1] * side).long().masked_fill(~inside, side * side)
        slots = torch.full((n, side * side + 1), boxes.size(1), device=self.device, dtype=torch.long)
        order = torch.arange(boxes.size(1), device=self.device).expand_as(location)
        slots.scatter_reduce_(1, location, order, "amin")
        role = boxes[:, :, 4:5]
        ver = boxes[:, :, 5:6].clamp_min(0)
        hit = torch.where(role < 0, -1.0, 1.0)
        label = torch.cat([hit, mid - cell - 0.5, size, role.clamp_min(0), ver], 2)
        chosen = F.pad(label, (0, 0, 0, 1)).gather(1, slots[:, :-1, None].expand(-1, -1, 7))
        out = chosen.reshape(n, side, side, 7).permute(0, 3, 1, 2)
        page_ver = (boxes[:, 0, 5] > 0.5).float().view(n, 1, 1)
        out[:, 6] = page_ver.expand(-1, side, side)
        return image, out


def giou_loss(pred: torch.Tensor, truth: torch.Tensor, *, clipping_weight: float = 2.5) -> torch.Tensor:
    def corners(t: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        mid = t[:, :2] * (STRIDE / PITCH)
        half = t[:, 2:4] * 0.5
        return mid - half, mid + half

    def area(delta: torch.Tensor) -> torch.Tensor:
        return delta[:, 0] * delta[:, 1]

    a, b = corners(pred)
    c, d = corners(truth)
    inter = area((torch.minimum(b, d) - torch.maximum(a, c)).clamp_min(0))
    union = area(b - a) + area(d - c) - inter
    cover = area(torch.maximum(b, d) - torch.minimum(a, c))
    giou = inter / union.clamp_min(1e-6) - (cover - union) / cover.clamp_min(1e-6)
    clipped = 1 - inter / area(d - c).clamp_min(1e-6)
    inward = torch.maximum(a - c, d - b).clamp_min(0)
    worst = (inward / (d - c).clamp_min(1e-6)).amax(1)
    return 1 - giou + clipping_weight * (clipped + worst)


def compute_loss(output: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    hit = target[:, 0].clamp(0, 1)
    ver = target[:, 6]
    role_ids = target[:, 5].long()
    is_ruby = (hit > 0.5) & (role_ids == ROLES.index("ruby"))
    sample_w = torch.where(ver > 0.5, 2.0, 1.0) * torch.where(is_ruby, 2.0, 1.0)

    has_role = (hit > 0.5) & (role_ids < CHARACTER)
    rare = (
        (role_ids == ROLES.index("warichu"))
        | (role_ids == ROLES.index("ruby"))
        | (role_ids == ROLES.index("header"))
    )
    role_weight = has_role.float() * torch.where(rare, 3.5, 1.0)

    logit = output[:, 0] - 3
    near = F.max_pool2d(hit, 3, 1, 1) - hit
    focal = (hit - logit.sigmoid()).square() * F.binary_cross_entropy_with_logits(logit, hit, reduction="none")
    role = F.cross_entropy(
        output[:, 5:], role_ids.masked_fill(~has_role, CHARACTER), ignore_index=CHARACTER, reduction="none"
    )
    box = giou_loss(output[:, 1:5], target[:, 1:5], clipping_weight=2.5)
    offset = F.smooth_l1_loss(output[:, 1:3], target[:, 1:3], reduction="none", beta=0.15)
    geometry = 0.4 * offset.sum(1) + 1.4 * box

    center = focal * (1 + 0.5 * hit - 0.65 * near) * (target[:, 0] >= 0) * sample_w
    hit_w = hit * sample_w
    loss_center = center.sum() / hit_w.sum().clamp_min(1)
    loss_geom = (geometry * hit_w).sum() / hit_w.sum().clamp_min(1)
    loss_role = (
        (role * role_weight).sum() / role_weight.sum().clamp_min(1)
        if role_weight.sum() > 0
        else output.sum() * 0.0
    )
    return loss_center + loss_geom + 0.55 * loss_role


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Path to typeset dataset manifest JSON")
    parser.add_argument("output", type=Path, help="Output .safetensors checkpoint path (must not exist)")
    parser.add_argument("--warm-start", type=Path, default=None, help="Optional v2 checkpoint to warm-start")
    parser.add_argument("--header-head-out", type=Path, default=None, help="Optional output path for HeaderHead JSON")
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args(argv)

    if args.output.exists():
        raise FileExistsError(f"Refusing to overwrite existing checkpoint: {args.output}")

    root = args.manifest.parent
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    train_rows = [s for s in manifest["scans"] if s["split"] == "train"]
    dev_rows = [s for s in manifest["scans"] if s["split"] == "dev"]
    held_eds = {s["edition"] for s in manifest["scans"] if s["split"] in ("dev", "blind")}
    train_eds = {s["edition"] for s in train_rows}
    if train_eds & held_eds:
        raise ValueError(f"Edition leakage across splits: {train_eds & held_eds}")

    device = torch.device(args.device)
    torch.manual_seed(args.seed)
    train_win = Windows(root, train_rows, device)
    dev_win = Windows(root, dev_rows, device)
    torch.manual_seed(1234)
    dev_batches = [dev_win.draw(BATCH, augment=False) for _ in range(16)]
    torch.manual_seed(args.seed)

    model = Detector(pretrained=args.warm_start is None).to(device)
    if args.warm_start is not None:
        with safe_open(args.warm_start, framework="pt", device="cpu") as arch:
            model.load_state_dict({k: arch.get_tensor(k) for k in list(arch.keys())}, strict=True)
        with torch.no_grad():
            nn.init.normal_(model.output[2].weight[5:], std=0.01)
            model.output[2].bias[5:].zero_()

    opt = torch.optim.AdamW(
        [
            {"params": list(model.backbone.parameters()) + list(model.lateral.parameters()), "lr": 3e-5},
            {"params": list(model.output.parameters()), "lr": 3e-4},
        ],
        weight_decay=1e-4,
    )
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=5e-6)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    best_dev = float("inf")
    t0 = time.monotonic()

    for step in range(1, args.steps + 1):
        model.train()
        imgs, tgts = train_win.draw(BATCH, augment=True, balanced=True)
        opt.zero_grad(set_to_none=True)
        with torch.amp.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
            loss = compute_loss(model(imgs), tgts)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 5.0)
        opt.step()
        sched.step()

        if step % 200 == 0 or step == 1:
            model.eval()
            with torch.inference_mode():
                dev_l = float(np.mean([float(compute_loss(model(di), dt)) for di, dt in dev_batches]))
            if dev_l < best_dev:
                best_dev = dev_l
                save_file(
                    {k: v.detach().cpu().contiguous() for k, v in model.state_dict().items()},
                    args.output,
                    metadata={
                        "format": FORMAT,
                        "roles": ",".join(ROLES),
                        "target_pitch": str(TARGET_PITCH),
                        "contrast_norm": "p1_p95",
                        "step": str(step),
                        "dev_loss": f"{dev_l:.4f}",
                    },
                )
            print(f"step {step:4d}/{args.steps} | train={float(loss.detach()):.4f} | dev={dev_l:.4f} | {time.monotonic()-t0:.1f}s")

    if args.header_head_out is not None:
        gold_pages = []
        for row in train_rows:
            if row.get("provisional", False):
                continue
            lbl = json.loads((root / row["labels"]).read_text(encoding="utf-8"))
            gold_pages.append((lbl["cuts"], int(lbl["width"]), int(lbl["height"])))
        head = HeaderHead.fit(gold_pages)
        head.save(args.header_head_out)
        print(f"Saved layout HeaderHead to {args.header_head_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
