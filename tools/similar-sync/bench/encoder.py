"""Trace the encoder for the Rust program, and freeze images for both versions to embed.

    python3 tools/similar-sync/bench/encoder.py trace CHECKPOINT MODEL
    python3 tools/similar-sync/bench/encoder.py images PACKS MEDIA OUTPUT --count 20480
    python3 tools/similar-sync/bench/encoder.py embed CHECKPOINT IMAGES OUTPUT [--threads N]

`trace` writes `encoder.pt`, from grey bytes to normalised vectors, and `encoder.json`. `images` takes images of
the packs on this disk, in pack order, as a sync run reads them. `embed` is the Python step over the same file:
decode, scale and run the model as `embed_pending` does.
"""

import argparse
import gzip
import io
import json
import resource
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

BATCH = 512


def trace(checkpoint: Path, output: Path) -> None:
    import torch

    if not torch.cuda.is_bf16_supported():
        raise SystemExit("the encoder is traced in bfloat16, which this GPU lacks")

    from glyph_atlas.classify import MEAN, STD
    from glyph_atlas.form_clusters import Encoder

    encoder = Encoder(checkpoint)

    class Vectors(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = encoder.model

        def forward(self, pixels):
            x = pixels.float().div_(255).sub_(MEAN).div_(STD)[:, None].expand(-1, 3, -1, -1)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, cache_enabled=False):
                features = self.model.forward_head(self.model.forward_features(x), pre_logits=True)
            return torch.nn.functional.normalize(features.float(), dim=1)

    output.mkdir(parents=True, exist_ok=True)
    sample = torch.randint(0, 256, (4, encoder.size, encoder.size), dtype=torch.uint8, device="cuda")
    with torch.inference_mode(False), torch.no_grad():
        traced = torch.jit.trace(Vectors().eval(), sample, check_trace=False)
    traced.save(str(output / "encoder.pt"))
    (output / "encoder.json").write_text(json.dumps({"size": encoder.size}))


def images(packs: Path, media: Path, output: Path, count: int) -> None:
    here = {f"packs/{path.name}": path for path in packs.glob("*/*.bin")}
    places = []
    for shard in sorted(media.glob("*.json.gz")):
        held = json.loads(gzip.decompress(shard.read_bytes()))
        known = {n: name for n, name in enumerate(held["objects"]) if name in here}
        # Crops alone: an image of over 40 KB is a page or a context picture.
        places += [(known[place[0]], place[1], place[2]) for place in held["keys"].values() if place[0] in known and place[2] < 40_000]
    places.sort()
    step = max(1, len(places) // count)
    output.mkdir(parents=True, exist_ok=True)
    ends, end = [], 0
    with open(output / "images.bin", "wb") as out:
        for name, offset, size in places[::step][:count]:
            with open(here[name], "rb") as pack:
                pack.seek(offset)
                end += out.write(pack.read(size))
            ends.append(end)
    np.array(ends, np.uint64).tofile(output / "images.u64")
    print(len(ends), "images,", end, "bytes, from", len({name for name, *_ in places}), "packs")


def embed(checkpoint: Path, folder: Path, output: Path, threads: int) -> None:
    from PIL import Image

    from glyph_atlas.classify import preprocess
    from glyph_atlas.form_clusters import Encoder

    raw = (folder / "images.bin").read_bytes()
    ends = np.fromfile(folder / "images.u64", np.uint64).tolist()
    parts = [raw[start:end] for start, end in zip([0, *ends], ends, strict=False)]
    encoder = Encoder(checkpoint)
    begun, cpu, prepared, on_gpu = time.perf_counter(), time.process_time(), 0.0, 0.0

    def one(part: bytes) -> np.ndarray:
        with Image.open(io.BytesIO(part)) as image:
            return np.asarray(preprocess(image, size=encoder.size), dtype=np.uint8)

    with ThreadPoolExecutor(threads) as pool, open(output, "wb") as out:
        for start in range(0, len(parts), BATCH):
            at = time.perf_counter()
            chosen = parts[start:start + BATCH]
            pixels = np.stack(list(pool.map(one, chosen) if threads > 1 else map(one, chosen)))
            ready = time.perf_counter()
            out.write(encoder(pixels).astype(np.float16).tobytes())
            prepared += ready - at
            on_gpu += time.perf_counter() - ready
    print(json.dumps({"images": len(parts), "seconds": round(time.perf_counter() - begun, 1), "prepare_seconds": round(prepared, 1),
                      "gpu_seconds": round(on_gpu, 1), "cpu": round(time.process_time() - cpu, 1),
                      "peak_gib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2)}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("trace", "images", "embed"))
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--count", type=int, default=20480)
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()
    if args.step == "trace":
        trace(*args.paths)
    elif args.step == "images":
        images(*args.paths, args.count)
    else:
        embed(*args.paths, args.threads)


if __name__ == "__main__":
    main()
