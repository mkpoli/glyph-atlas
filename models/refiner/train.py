"""Train the box refiner on CODH's boxes and export it to ONNX.

    python models/refiner/train.py --steps 4000
    python models/refiner/train.py --evaluate models/refiner/artifacts/refiner.pt

A sample is one ground-truth box moved off its character the ways a detector moves it: every edge
jittered a little, and now and then one edge pushed into the next character, pulled back to cut the
character short, or the box taken around two characters. The network sees the moved box with its
surroundings (`glyph_atlas.refine.window`) and learns how far each edge is from the character the
box overlaps most, and the IoU of the two. A box that overlaps no character by 0.3 teaches the IoU
alone.

Pages come from `work/cut-bench` (`models/benchmark/cuts.py build` for the held-out books,
`train-pages.jsonl` for the training books). The split is by book, as everywhere.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch

from glyph_atlas import refine

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "work/cut-bench"
OUT = ROOT / "models/refiner/artifacts"
PER_PAGE = 48


def pages_of(name: str) -> list[dict]:
    rows = [json.loads(row) for row in (BENCH / name).read_text(encoding="utf-8").splitlines()]
    return [row for row in rows if len(row["units"]) >= 4]


def overlaps(box, truth: np.ndarray) -> np.ndarray:
    """IoU of one `(x, y, w, h)` box with every row of `truth`."""
    left = np.maximum(box[0], truth[:, 0])
    top = np.maximum(box[1], truth[:, 1])
    right = np.minimum(box[0] + box[2], truth[:, 0] + truth[:, 2])
    bottom = np.minimum(box[1] + box[3], truth[:, 1] + truth[:, 3])
    shared = np.clip(right - left, 0, None) * np.clip(bottom - top, 0, None)
    return shared / (box[2] * box[3] + truth[:, 2] * truth[:, 3] - shared)


def disturbed(truth: np.ndarray, index: int, rng: random.Random) -> tuple[float, float, float, float]:
    """One ground-truth box moved the way a detector's box is off."""
    x, y, w, h = truth[index]
    left, top, right, bottom = x, y, x + w, y + h
    roll = rng.random()
    if roll < 0.08 and index + 1 < len(truth):
        other = truth[index + 1]
        if abs((other[0] + other[2] / 2) - (x + w / 2)) < w:  # the next character of the same column
            left, top = min(left, other[0]), min(top, other[1])
            right, bottom = max(right, other[0] + other[2]), max(bottom, other[1] + other[3])
    elif roll < 0.30:
        amount = rng.uniform(0.15, 0.9) * h
        if rng.random() < 0.5:
            top -= amount
        else:
            bottom += amount
    elif roll < 0.48:
        amount = rng.uniform(0.15, 0.55) * h
        if rng.random() < 0.5:
            top += amount
        else:
            bottom -= amount
    elif roll < 0.58:
        amount = rng.uniform(0.15, 0.8) * w
        if rng.random() < 0.5:
            left -= amount
        else:
            right += amount
    elif roll < 0.68:
        amount = rng.uniform(0.15, 0.45) * w
        if rng.random() < 0.5:
            left += amount
        else:
            right -= amount
    elif roll < 0.73:
        left += rng.uniform(-1.5, 1.5) * w
        top += rng.uniform(-1.5, 1.5) * h
        right, bottom = left + w * rng.uniform(0.6, 1.6), top + h * rng.uniform(0.6, 1.6)
    spread = 0.06
    left += rng.gauss(0, spread) * w
    right += rng.gauss(0, spread) * w
    top += rng.gauss(0, spread) * h
    bottom += rng.gauss(0, spread) * h
    if right - left < 4 or bottom - top < 4:
        return (x, y, w, h)
    return (left, top, right - left, bottom - top)


def samples_of(page: dict, rng: random.Random, count: int, *, augment: bool, bench: Path = BENCH):
    """`count` RGB samples of one page: windows, edge targets, whether the edges count, and the IoU."""
    from PIL import Image, ImageFilter

    with Image.open(bench / page["image"]) as handle:
        image = handle.convert("RGB")
        if augment and rng.random() < 0.3:
            image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.5, 1.4)))
        rgb = np.asarray(image)
    if augment:
        gain = np.array([rng.uniform(0.82, 1.18) for _ in range(3)], dtype=np.float32)
        shift = rng.uniform(-22, 22)
        rgb = np.clip(rgb.astype(np.float32) * gain + shift, 0, 255).astype(np.uint8)
    paper = tuple(int(v) for v in np.median(rgb[::16, ::16].reshape(-1, 3), axis=0))
    truth = np.array([[u["box"]["x"], u["box"]["y"], u["box"]["w"], u["box"]["h"]] for u in page["units"]],
                     dtype=np.float64)
    windows, targets, counted, ious = [], [], [], []
    for index in (rng.randrange(len(truth)) for _ in range(count)):
        box = disturbed(truth, index, rng)
        found = overlaps(box, truth)
        best = int(np.argmax(found))
        goal = truth[best]
        windows.append(refine.window(rgb, box, paper, size=refine.SIZE))
        targets.append([(goal[0] - box[0]) / box[2], (goal[1] - box[1]) / box[3],
                        (goal[0] + goal[2] - box[0] - box[2]) / box[2],
                        (goal[1] + goal[3] - box[1] - box[3]) / box[3]])
        counted.append(found[best] >= 0.3)
        ious.append(found[best])
    return (np.stack(windows), np.clip(np.array(targets, dtype=np.float32), -refine.REACH, refine.REACH),
            np.array(counted, dtype=np.float32), np.array(ious, dtype=np.float32))


class Pages(torch.utils.data.IterableDataset):
    def __init__(self, pages: list[dict], *, seed: int, augment: bool, endless: bool, bench: Path = BENCH):
        self.pages, self.seed, self.augment, self.endless, self.bench = pages, seed, augment, endless, bench

    def __iter__(self):
        info = torch.utils.data.get_worker_info()
        worker = info.id if info is not None else 0
        workers = info.num_workers if info is not None else 1
        rng = random.Random(self.seed * 1000 + worker)
        own = self.pages[worker::workers]
        while True:
            order = list(own)
            if self.endless:
                rng.shuffle(order)
            for page in order:
                windows, targets, counted, ious = samples_of(page, rng, PER_PAGE, augment=self.augment, bench=self.bench)
                yield (torch.from_numpy(refine.pixels(windows)), torch.from_numpy(targets),
                       torch.from_numpy(counted), torch.from_numpy(ious))
            if not self.endless:
                return


def joined(rows):
    """A batch from several pages' samples."""
    return tuple(torch.cat(part) for part in zip(*rows, strict=True))


def network():
    import timm

    return timm.create_model("resnet18", pretrained=False, in_chans=refine.CHANNELS, num_classes=5)


def load_warm_start(model: torch.nn.Module, path: Path, device: str) -> None:
    """Load checkpoint weights, adapting 1-channel conv1 to 3-channel RGB when needed."""
    state = torch.load(path, map_location=device)
    w = state.get("conv1.weight")
    if w is not None and w.ndim == 4 and w.shape[1] == 1 and refine.CHANNELS == 3:
        state["conv1.weight"] = w.repeat(1, 3, 1, 1) / 3.0
    model.load_state_dict(state)


class Exported(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, pixels):
        out = self.model(pixels)
        return out[:, :4], torch.sigmoid(out[:, 4])


def loss_of(out, targets, counted, ious):
    edges = torch.nn.functional.smooth_l1_loss(out[:, :4], targets, beta=0.05, reduction="none").sum(dim=1)
    edges = (edges * counted).sum() / counted.sum().clamp(min=1)
    quality = torch.nn.functional.binary_cross_entropy_with_logits(out[:, 4], ious)
    return 4 * edges + quality


def evaluate(model, device, *, pages: int = 120) -> dict:
    """Held-out books: the IoU of disturbed boxes before and after one and two rounds of refinement."""
    chosen = [p for p in pages_of("pages.jsonl") if p["split"] == "val"]
    random.Random(0).shuffle(chosen)
    rng = random.Random(0)
    model.eval()
    before, once, twice, expected = [], [], [], []
    from PIL import Image

    for page in chosen[:pages]:
        with Image.open(BENCH / page["image"]) as handle:
            rgb = np.asarray(handle.convert("RGB"))
        paper = tuple(int(v) for v in np.median(rgb[::16, ::16].reshape(-1, 3), axis=0))
        truth = np.array([[u["box"]["x"], u["box"]["y"], u["box"]["w"], u["box"]["h"]] for u in page["units"]],
                         dtype=np.float64)
        boxes = [disturbed(truth, rng.randrange(len(truth)), rng) for _ in range(PER_PAGE)]
        goals = [int(np.argmax(overlaps(box, truth))) for box in boxes]
        before += [float(overlaps(box, truth)[goal]) for box, goal in zip(boxes, goals, strict=True)]
        current = boxes
        for rounds in (1, 2, 3):
            batch = torch.from_numpy(
                refine.pixels(np.stack([refine.window(rgb, box, paper, size=refine.SIZE) for box in current]))
            )
            with torch.no_grad():
                out = model(batch.to(device)).float().cpu().numpy()
            if rounds == 3:
                expected += [float(1 / (1 + math.exp(-value))) for value in out[:, 4]]
                break
            current = [refine.moved(box, delta) for box, delta in zip(current, out[:, :4], strict=True)]
            scores = [float(overlaps(box, truth)[goal]) for box, goal in zip(current, goals, strict=True)]
            (once if rounds == 1 else twice).extend(scores)
    report = {"boxes": len(before)}
    for name, values in (("given", before), ("one_round", once), ("two_rounds", twice)):
        values = np.array(values)
        report[name] = {"mean_iou": round(float(values.mean()), 4), "iou_0.7": round(float((values >= 0.7).mean()), 4),
                        "iou_0.85": round(float((values >= 0.85).mean()), 4)}
    report["expected_iou_error"] = round(float(np.abs(np.array(expected) - np.array(twice)).mean()), 4)
    return report


def export(model, path: Path):
    wrapped = Exported(model).eval().cpu().float()
    torch.onnx.export(wrapped, torch.zeros(2, refine.CHANNELS, refine.SIZE, refine.SIZE), str(path), input_names=["pixels"],
                      output_names=["deltas", "quality"], opset_version=17, dynamo=False,
                      dynamic_axes={"pixels": {0: "batch"}, "deltas": {0: "batch"}, "quality": {0: "batch"}})


def _preload_crops(rows: list[dict]) -> list[dict]:
    """Extract compact padded RGB patches around each box once so training does zero disk I/O."""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image

    def load_one(row: dict) -> dict | None:
        ox, oy, ow, oh = row["orig"]
        hx, hy, hw, hh = row["human"]
        x1, y1 = min(ox, hx), min(oy, hy)
        x2, y2 = max(ox + ow, hx + hw), max(oy + oh, hy + hh)
        pad = max(x2 - x1, y2 - y1) * 1.6 + 16
        with Image.open(row["image"]) as handle:
            iw, ih = handle.size
            cx1, cy1 = max(0, int(x1 - pad)), max(0, int(y1 - pad))
            cx2, cy2 = min(iw, int(x2 + pad)), min(ih, int(y2 + pad))
            patch = np.asarray(handle.crop((cx1, cy1, cx2, cy2)).convert("RGB"))
        paper = tuple(int(v) for v in np.median(patch[::4, ::4].reshape(-1, 3), axis=0))
        return {
            "rgb": patch,
            "paper": paper,
            "orig": [ox - cx1, oy - cy1, ow, oh],
            "human": [hx - cx1, hy - cy1, hw, hh],
            "iou": row.get("iou", 0.0),
        }

    with ThreadPoolExecutor(max_workers=12) as pool:
        loaded = [item for item in pool.map(load_one, rows) if item is not None]
    return loaded


def _human_batch(
    rows: list[dict],
    rng: random.Random,
    count: int,
    *,
    augment: bool,
    prefer_orig: float = 0.55,
):
    """Sample real RGB human recrop pairs and lightly disturbed verified woodblock boxes."""
    from PIL import Image, ImageFilter

    windows, targets, counted, ious = [], [], [], []
    for _ in range(count):
        row = rng.choice(rows)
        base, paper = row["rgb"], row["paper"]
        goal = np.array(row["human"], dtype=np.float64)
        orig = np.array(row["orig"], dtype=np.float64)
        if prefer_orig > 0 and row.get("iou", 0.0) >= 0.3 and rng.random() < prefer_orig:
            box = tuple(orig.tolist())
        else:
            box = disturbed(goal[None, :], 0, rng)
        iou = float(overlaps(box, goal[None, :])[0])
        patch = refine.window(base, box, paper, size=refine.SIZE)
        if augment:
            if rng.random() < 0.25:
                patch = np.asarray(Image.fromarray(patch).filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 1.2))))
            gain = np.array([rng.uniform(0.84, 1.16) for _ in range(3)], dtype=np.float32)
            shift = rng.uniform(-18, 18)
            patch = np.clip(patch.astype(np.float32) * gain + shift, 0, 255).astype(np.uint8)
        windows.append(patch)
        targets.append([
            (goal[0] - box[0]) / box[2],
            (goal[1] - box[1]) / box[3],
            (goal[0] + goal[2] - box[0] - box[2]) / box[2],
            (goal[1] + goal[3] - box[1] - box[3]) / box[3],
        ])
        counted.append(iou >= 0.3)
        ious.append(iou)
    return (
        torch.from_numpy(refine.pixels(np.stack(windows))),
        torch.from_numpy(np.clip(np.array(targets, dtype=np.float32), -refine.REACH, refine.REACH)),
        torch.from_numpy(np.array(counted, dtype=np.float32)),
        torch.from_numpy(np.array(ious, dtype=np.float32)),
    )


def main():
    global BENCH
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--steps", type=int, default=4000)
    parser.add_argument("--batch-pages", type=int, default=6, help=f"pages a batch, {PER_PAGE} boxes each")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--lr", type=float, default=2e-3)
    parser.add_argument("--init", type=Path, help="checkpoint to fine-tune from (1ch or 3ch)")
    parser.add_argument("--human-jsonl", type=Path, help="JSONL of human recrop pairs to mix into training")
    parser.add_argument("--human-batch", type=int, default=64, help="human recrop samples mixed per step")
    parser.add_argument("--match-jsonl", type=Path, help="JSONL of verified match woodblock boxes to mix into training")
    parser.add_argument("--match-batch", type=int, default=64, help="verified match samples mixed per step")
    parser.add_argument("--out", type=Path, default=OUT, help="artifact output directory")
    parser.add_argument("--bench", type=Path, default=BENCH, help="cut-bench directory containing train-pages.jsonl")
    parser.add_argument("--evaluate", type=Path)
    args = parser.parse_args()
    BENCH = args.bench
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = network().to(device)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.evaluate:
        load_warm_start(model, args.evaluate, device)
        print(json.dumps(evaluate(model, device), indent=1))
        return
    if args.init:
        load_warm_start(model, args.init, device)
    human_rows = (
        _preload_crops([json.loads(line) for line in args.human_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()])
        if args.human_jsonl
        else []
    )
    match_rows = (
        _preload_crops([json.loads(line) for line in args.match_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()])
        if args.match_jsonl
        else []
    )
    print(f"Preloaded {len(human_rows)} human + {len(match_rows)} match RGB patches", flush=True)
    human_rng = random.Random(42)
    match_rng = random.Random(99)
    loader = torch.utils.data.DataLoader(
        Pages(pages_of("train-pages.jsonl"), seed=0, augment=True, endless=True, bench=args.bench),
        batch_size=args.batch_pages,
        num_workers=args.workers,
        collate_fn=joined,
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, max_lr=args.lr, total_steps=args.steps, pct_start=0.05)
    started = time.time()
    running = 0.0
    model.train()
    for step, (pixels, targets, counted, ious) in enumerate(loader, start=1):
        extra = []
        if human_rows and args.human_batch > 0:
            extra.append(_human_batch(human_rows, human_rng, args.human_batch, augment=True, prefer_orig=0.55))
        if match_rows and args.match_batch > 0:
            extra.append(_human_batch(match_rows, match_rng, args.match_batch, augment=True, prefer_orig=0.0))
        if extra:
            pixels = torch.cat([pixels, *(e[0] for e in extra)])
            targets = torch.cat([targets, *(e[1] for e in extra)])
            counted = torch.cat([counted, *(e[2] for e in extra)])
            ious = torch.cat([ious, *(e[3] for e in extra)])
        with torch.autocast(device, dtype=torch.bfloat16, enabled=device == "cuda"):
            out = model(pixels.to(device, non_blocking=True))
        loss = loss_of(out.float(), targets.to(device), counted.to(device), ious.to(device))
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        schedule.step()
        running += float(loss.detach())
        if step % 50 == 0 or step == args.steps:
            print(f"step {step}/{args.steps} loss {running / min(50, step):.4f} {time.time() - started:.0f} s", flush=True)
            running = 0.0
        if step >= args.steps:
            break
    torch.save(model.state_dict(), args.out / "refiner.pt")
    report = evaluate(model, device)
    report["steps"] = args.steps
    report["channels"] = refine.CHANNELS
    report["size"] = refine.SIZE
    report["boxes_seen"] = args.steps * (
        args.batch_pages * PER_PAGE
        + (args.human_batch if human_rows else 0)
        + (args.match_batch if match_rows else 0)
    )
    (args.out / "metrics.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))
    export(model, args.out / "refiner.onnx")


if __name__ == "__main__":
    main()
