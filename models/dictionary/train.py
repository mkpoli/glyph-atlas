"""Train the dictionary center detector on a frozen scan manifest with CUDA."""

import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import torch
from safetensors.torch import save_file
from torch import nn
from torch.nn import functional as F

from .dataset import CHARACTER, PITCH, ROLES, manifest, sample
from .model import FORMAT, STRIDE, Detector

WINDOW = 512
BATCH = 8


class Windows:
    """Pack variable-width pages once. Focus some training crops on reviewed corrections."""

    def __init__(self, root, rows, device):
        pixels, targets, index = [], [], []
        reviewed = []
        offset = 0
        for row in rows:
            image, boxes = sample(root, row)
            height, width = image.shape[:2]
            reviewed.extend((len(index), i) for i in boxes[:, 5].nonzero()[0])
            pixels.append(torch.as_tensor(image.reshape(-1, 3), device=device))
            targets.append(torch.as_tensor(boxes, device=device))
            index.append((offset, width, height, int((boxes[:, 4] >= 0).sum())))
            offset += width * height
        self.reviewed = torch.tensor(reviewed, device=device, dtype=torch.long)
        self.index = torch.tensor(index, device=device)
        self.pixels = torch.cat(pixels)
        self.boxes = nn.utils.rnn.pad_sequence(targets, batch_first=True, padding_value=-2)
        self.device = device

    def draw(self, n, augment):
        def rand(*shape):
            return torch.rand(*shape, device=self.device)

        pages = torch.randint(len(self.index), (n,), device=self.device)
        if augment and len(self.reviewed):
            selected = self.reviewed[
                torch.randint(len(self.reviewed), (len(pages[::4]),), device=self.device)
            ]
            pages[::4] = selected[:, 0]
        offset, width, height, count = self.index[pages].T
        boxes = self.boxes[pages]
        focus_ids = (rand(n) * count).long()
        if augment and len(self.reviewed):
            focus_ids[::4] = selected[:, 1]
        focus = boxes[torch.arange(n, device=self.device), focus_ids]
        center = (focus[:, :2] + focus[:, 2:4]) / 2
        scale = torch.ones((n, 1), device=self.device)
        if augment:
            # Keep most windows near the estimated pitch, with wider variation on a third.
            span = torch.where(rand(n, 1) < 1 / 3, 1.0, 0.25)
            scale = torch.exp2((2 * rand(n, 1) - 1) * span)
        origin = center - (0.15 + 0.7 * rand(n, 2)) * WINDOW / scale
        # One window in four samples the whole scan, including margins.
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
            # Faint impressions and low-opacity reverse-side ink.
            image = (1 - (1 - image) * (0.55 + 0.6 * rand(n, 1, 1, 1))).clamp_min(0)
            image = image - 0.09 * rand(n, 1, 1, 1) * (1 - image.flip(3))
            gain = 0.9 + 0.14 * rand(n, 1, 1, 1) + 0.08 * rand(n, 3, 1, 1)
            image = (image * gain + torch.randn_like(image) * 0.015).clamp(0, 1)
        mid = ((boxes[:, :, :2] + boxes[:, :, 2:4]) / 2 - origin[:, None]) * scale[:, None] / STRIDE
        size = (boxes[:, :, 2:4] - boxes[:, :, :2]) * scale[:, None] / PITCH
        side = WINDOW // STRIDE
        cell = mid.floor()
        inside = ((mid >= 0) & (mid < side)).all(-1) & (boxes[:, :, 4] >= -1)
        # If provisional boxes share a cell, use the first archive record deterministically.
        location = (cell[:, :, 0] + cell[:, :, 1] * side).long().masked_fill(~inside, side * side)
        slots = torch.full((n, side * side + 1), boxes.size(1), device=self.device, dtype=torch.long)
        order = torch.arange(boxes.size(1), device=self.device).expand_as(location)
        slots.scatter_reduce_(1, location, order, "amin")
        role = boxes[:, :, 4:5]
        # Codes -1, 0, 1, 2 denote ignored, background, ordinary and reviewed cells.
        hit = torch.where(role < 0, -1.0, 1.0 + boxes[:, :, 5:6] if augment else 1.0)
        label = torch.cat([hit, mid - cell - 0.5, size, role.clamp_min(0)], 2)
        chosen = F.pad(label, (0, 0, 0, 1)).gather(1, slots[:, :-1, None].expand(-1, -1, 6))
        return image, chosen.reshape(n, side, side, 6).permute(0, 3, 1, 2)


def giou_loss(pred, truth, *, clipping_weight=0.0):
    """Aligned GIoU in pitch units, relative to the shared P2 cell center."""

    def corners(t):
        mid = t[:, :2] * (STRIDE / PITCH)
        half = t[:, 2:4] * 0.5
        return mid - half, mid + half

    def area(delta):
        return delta[:, 0] * delta[:, 1]

    a, b = corners(pred)
    c, d = corners(truth)
    intersection = area((torch.minimum(b, d) - torch.maximum(a, c)).clamp_min(0))
    union = area(b - a) + area(d - c) - intersection
    cover = area(torch.maximum(b, d) - torch.minimum(a, c))
    giou = intersection / union.clamp_min(1e-6) - (cover - union) / cover.clamp_min(1e-6)
    # Whole-cut credit requires every target edge to fit inside the proposal.
    clipped = 1 - intersection / area(d - c).clamp_min(1e-6)
    # Penalize the worst inward edge even when the lost area is a thin strip.
    # GIoU still charges for excess area once all four edges fit.
    inward = torch.maximum(a - c, d - b).clamp_min(0)
    worst = (inward / (d - c).clamp_min(1e-6)).amax(1)
    return 1 - giou + clipping_weight * (clipped + worst)


def loss(output, target):
    hit = target[:, 0].clamp(0, 1)
    weight = hit * torch.where(target[:, 0] == 2, 24.0, 1.0)
    role_weight = weight * (target[:, 5] != CHARACTER)
    # Headings and punctuation are scarce hard negatives for body selection.
    negative = (target[:, 5] == ROLES.index("heading")) | (target[:, 5] == ROLES.index("mark"))
    role_weight = role_weight * torch.where(negative, 3.0, 1.0)
    logit = output[:, 0] - 3
    near = F.max_pool2d(hit, 3, 1, 1) - hit
    focal = (hit - logit.sigmoid()).square() * F.binary_cross_entropy_with_logits(
        logit, hit, reduction="none"
    )
    role = F.cross_entropy(output[:, 5:], target[:, 5].long(), ignore_index=CHARACTER, reduction="none")
    box = giou_loss(output[:, 1:5], target[:, 1:5], clipping_weight=2.5)
    offset = F.smooth_l1_loss(output[:, 1:3], target[:, 1:3], reduction="none", beta=0.15)
    geometry = 0.4 * offset.sum(1) + 1.4 * box
    center = focal * (1 + 0.5 * hit - 0.65 * near) * (target[:, 0] >= 0)
    # Geometry-only scans must not reduce the weight of the dictionary role task.
    return (
        center.sum() / hit.sum().clamp_min(1)
        + (geometry * weight).sum() / weight.sum().clamp_min(1)
        + 0.55 * (role * role_weight).sum() / role_weight.sum().clamp_min(1)
    )


def save_checkpoint(checkpoint, state, metadata, *, first):
    """Publish the first complete checkpoint exclusively, then update this run's best."""
    with TemporaryDirectory(dir=checkpoint.parent) as folder:
        temp = Path(folder) / checkpoint.name
        save_file(state, temp, metadata=metadata)
        if first:
            checkpoint.hardlink_to(temp)
        else:
            temp.replace(checkpoint)


def train(path, checkpoint, steps):
    if steps < 20:
        raise ValueError("Use at least 20 training steps for the warmup")
    if checkpoint.suffix != ".safetensors":
        raise ValueError("Expected a .safetensors output path")
    if checkpoint.exists() or checkpoint.is_symlink():
        raise FileExistsError(f"Choose a new checkpoint path: {checkpoint.name}")
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    torch.manual_seed(8291)
    raw = path.read_bytes()
    groups = manifest(raw)
    training = Windows(path.parent, groups["train"], "cuda")
    dev = Windows(path.parent, groups["dev"], "cuda")
    model = Detector(pretrained=True).to("cuda", memory_format=torch.channels_last)
    print("pages", len(training.index), len(dev.index), "verified", len(training.reviewed), flush=True)
    rates = [0.0002, 0.001, 0.001]
    optimizer = torch.optim.AdamW(
        [{"params": m.parameters()} for m in (model.backbone, model.lateral, model.output)], fused=True
    )
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, rates, total_steps=steps, pct_start=0.1)
    best = float("inf")
    for step in range(1, steps + 1):
        image, target = training.draw(BATCH, True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            cost = loss(model(image), target)
        cost.backward()
        optimizer.step()
        schedule.step()
        if step % 100 and step not in (1, steps):
            continue
        model.eval()
        with torch.no_grad(), torch.random.fork_rng():
            torch.manual_seed(332)
            values = []
            for _ in range(16):
                image, target = dev.draw(BATCH, False)
                values.append(loss(model(image), target))
            score = torch.stack(values).mean().item()
        print(
            step,
            round(cost.item(), 4),
            round(score, 4),
            torch.cuda.max_memory_allocated() // 2**20,
            flush=True,
        )
        if score < best:
            metadata = {
                "format": FORMAT,
                "manifest": hashlib.sha256(raw).hexdigest(),
                "roles": ",".join(ROLES),
                "step": str(step),
            }
            state = {k: v.contiguous() for k, v in model.state_dict().items()}
            save_checkpoint(checkpoint, state, metadata, first=best == float("inf"))
            best = score
        model.train()
    if not best < float("inf"):
        raise ValueError("No finite validation loss")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--steps", type=int, default=4800)
    args = parser.parse_args()
    train(args.manifest, args.checkpoint, args.steps)
