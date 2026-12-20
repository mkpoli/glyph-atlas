"""Train the dictionary center detector on a frozen scan manifest with CUDA."""

import argparse
import hashlib
from pathlib import Path

import cv2
import torch
from safetensors.torch import save_file
from torch import nn
from torch.nn import functional as F

from .dataset import PITCH, ROLES, manifest, sample

WINDOW = 128
STRIDE = 4


def conv(inputs, outputs, stride=1):
    return nn.Sequential(
        nn.Conv2d(inputs, outputs, 3, stride, padding=1, bias=False), nn.BatchNorm2d(outputs), nn.SiLU()
    )


class Detector(nn.Module):
    """Per cell: center score, offset, size, role logits."""

    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            conv(1, 16, 2), conv(16, 24), conv(24, 32, 2), conv(32, 48), conv(48, 48)
        )
        self.context = nn.Sequential(conv(48, 64, 2), conv(64, 64), conv(64, 64), conv(64, 48))
        self.output = nn.Sequential(conv(96, 64), conv(64, 48), nn.Conv2d(48, 5 + len(ROLES), 1))

    def forward(self, x):
        local = self.encoder(x)
        wide = F.interpolate(self.context(local), size=local.shape[2:], mode="nearest")
        return self.output(torch.cat([local, wide], 1)).float()


class Windows:
    """Pack variable-width pages once. Sample equal numbers of windows per scan in expectation."""

    def __init__(self, root, rows, device):
        pixels, targets, index = [], [], []
        offset = 0
        for row in rows:
            image, boxes = sample(root, row)
            height, width = image.shape
            pixels.append(torch.as_tensor(image.ravel(), device=device))
            targets.append(torch.as_tensor(boxes, device=device))
            index.append((offset, width, height, len(boxes)))
            offset += image.size
        self.index = torch.tensor(index, device=device)
        self.pixels = torch.cat(pixels)
        self.boxes = nn.utils.rnn.pad_sequence(targets, batch_first=True, padding_value=-1)
        self.device = device

    def draw(self, n, augment):
        def rand(*shape):
            return torch.rand(*shape, device=self.device)

        pages = torch.randint(len(self.index), (n,), device=self.device)
        offset, width, height, count = self.index[pages].T
        boxes = self.boxes[pages]
        focus = boxes[torch.arange(n, device=self.device), (rand(n) * count).long()]
        center = (focus[:, :2] + focus[:, 2:4]) / 2
        scale = 0.8 + 0.4 * rand(n, 1) if augment else torch.ones((n, 1), device=self.device)
        origin = center - (0.15 + 0.7 * rand(n, 2)) * WINDOW / scale
        axis = (torch.arange(WINDOW, device=self.device) + 0.5) / scale
        x = (axis + origin[:, 0:1]).floor().long()
        y = (axis + origin[:, 1:2]).floor().long()
        valid = ((x >= 0) & (x < width[:, None]))[:, None, :] & ((y >= 0) & (y < height[:, None]))[:, :, None]
        ids = offset[:, None, None] + y[:, :, None] * width[:, None, None] + x[:, None, :]
        image = self.pixels[ids.masked_fill(~valid, 0)].masked_fill(~valid, 0)[:, None].float() / 255
        if augment:
            image = (image * (0.65 + 0.7 * rand(n, 1, 1, 1)) + torch.randn_like(image) * 0.04).clamp(0, 1)
        mid = ((boxes[:, :, :2] + boxes[:, :, 2:4]) / 2 - origin[:, None]) * scale[:, None] / STRIDE
        size = (boxes[:, :, 2:4] - boxes[:, :, :2]) * scale[:, None] / PITCH
        side = WINDOW // STRIDE
        cell = mid.floor()
        inside = ((mid >= 0) & (mid < side)).all(-1) & (boxes[:, :, 4] >= 0)
        # If provisional boxes share a cell, use the first archive record deterministically.
        location = (cell[:, :, 0] + cell[:, :, 1] * side).long().masked_fill(~inside, side * side)
        slots = torch.full((n, side * side + 1), boxes.size(1), device=self.device, dtype=torch.long)
        order = torch.arange(boxes.size(1), device=self.device).expand_as(location)
        slots.scatter_reduce_(1, location, order, "amin")
        label = torch.cat([torch.ones_like(size[:, :, :1]), mid - cell - 0.5, size, boxes[:, :, 4:5]], 2)
        chosen = F.pad(label, (0, 0, 0, 1)).gather(1, slots[:, :-1, None].expand(-1, -1, 6))
        return image, chosen.reshape(n, side, side, 6).permute(0, 3, 1, 2)


def loss(output, target):
    hit = target[:, 0]
    logit = output[:, 0] - 3
    near = F.max_pool2d(hit, 3, 1, 1) - hit
    focal = (hit - logit.sigmoid()).square() * F.binary_cross_entropy_with_logits(
        logit, hit, reduction="none"
    )
    role = F.cross_entropy(output[:, 5:], target[:, 5].long(), reduction="none")
    reg = F.smooth_l1_loss(output[:, 1:5], target[:, 1:5], reduction="none", beta=0.15)
    positive = 0.4 * reg[:, :2].sum(1) + 1.4 * reg[:, 2:].sum(1) + 0.55 * role
    return ((focal * (1 - 0.65 * near)).sum() + (positive * hit).sum()) / hit.sum().clamp_min(1)


def train(path, checkpoint, steps):
    if steps < 20:
        raise ValueError("Use at least 20 training steps for the warmup")
    if checkpoint.suffix != ".safetensors":
        raise ValueError("Expected a .safetensors output path")
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    torch.manual_seed(8291)
    raw = path.read_bytes()
    groups = manifest(raw)
    training = Windows(path.parent, groups["train"], "cuda")
    dev = Windows(path.parent, groups["dev"], "cuda")
    model = Detector().to("cuda", memory_format=torch.channels_last)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.003, fused=True)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 0.003, total_steps=steps, pct_start=0.1)
    best = float("inf")
    for step in range(1, steps + 1):
        image, target = training.draw(32, True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            cost = loss(model(image), target)
        cost.backward()
        optimizer.step()
        schedule.step()
        if step % 200 and step not in (1, steps):
            continue
        model.eval()
        with torch.no_grad(), torch.random.fork_rng():
            torch.manual_seed(332)
            values = []
            for _ in range(16):
                image, target = dev.draw(32, False)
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
                "manifest": hashlib.sha256(raw).hexdigest(),
                "roles": ",".join(ROLES),
                "step": str(step),
            }
            temp = checkpoint.with_suffix(".partial")
            save_file({k: v.contiguous() for k, v in model.state_dict().items()}, temp, metadata=metadata)
            temp.replace(checkpoint)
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
