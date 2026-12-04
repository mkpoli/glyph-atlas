"""Dry-run recut trial comparing active site crops against `glyph-cutter` v0.3 + Kai/Cursive routing.

    uv run python scripts/trial_recut.py \
        --pages-dir work/atlas-v3/out/pages \
        --image-root cache/images \
        --gallery ~/.local/share/show/pages/glyph-atlas-recut-trial \
        --limit 12
"""

from __future__ import annotations

import argparse
import glob
import gzip
import html
import json
import time
from collections import defaultdict
from pathlib import Path

from glyph_cutter import cut, models, segment
from glyph_cutter.classify import Classifier
from glyph_cutter.detect import Detector
from glyph_cutter.schema import Box, Detection
from PIL import Image, ImageDraw

from glyph_atlas import layout_profile


def _find_image(img_root: Path, sha: str) -> Path | None:
    matches = glob.glob(str(img_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def _pick_sample(pages_dir: Path, img_root: Path, per_prefix: int = 3, limit: int = 12) -> list[dict]:
    wanted_prefixes = ("hl", "hk", "ws", "eap140", "codh-tensho")
    by_pref: dict[str, list[dict]] = defaultdict(list)
    for pf in sorted(pages_dir.glob("*.json.gz")):
        if sum(len(v) for v in by_pref.values()) >= limit * 2:
            break
        data = json.loads(gzip.decompress(pf.read_bytes()))
        key = data.get("key", "")
        pref = key.split(":")[0] if ":" in key else "other"
        if pref not in wanted_prefixes or len(by_pref[pref]) >= per_prefix:
            continue
        crops = data.get("crops") or []
        if len(crops) < 15:
            continue
        sha = next((c.get("image_sha256") for c in crops if c.get("image_sha256")), None)
        if not sha:
            continue
        img_path = _find_image(img_root, sha)
        if img_path is None:
            continue
        by_pref[pref].append({"key": key, "prefix": pref, "source": crops[0].get("source", ""), "crops": crops, "image": img_path})
    out: list[dict] = []
    for pref in wanted_prefixes:
        out.extend(by_pref[pref])
    return out[:limit]


def _render_pair(image: Image.Image, old_boxes: list[Box], new_boxes: list[Box], page_layout, max_side: int = 900) -> Image.Image:
    w, h = image.size
    scale = min(1.0, max_side / max(w, h))
    rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
    base = image.resize((rw, rh), Image.Resampling.LANCZOS)

    left = base.copy()
    dl = ImageDraw.Draw(left)
    for b in old_boxes:
        dl.rectangle([b.x * scale, b.y * scale, b.x2 * scale, b.y2 * scale], outline=(220, 60, 50), width=2)

    right = base.copy()
    dr = ImageDraw.Draw(right)
    pb = page_layout.page_box
    dr.rectangle([pb.x * scale, pb.y * scale, pb.x2 * scale, pb.y2 * scale], outline=(40, 120, 255), width=2)
    for inner in page_layout.inner_areas:
        dr.rectangle([inner.x * scale, inner.y * scale, inner.x2 * scale, inner.y2 * scale], outline=(0, 185, 200), width=2)
    for b in new_boxes:
        dr.rectangle([b.x * scale, b.y * scale, b.x2 * scale, b.y2 * scale], outline=(30, 195, 70), width=2)

    gap = 12
    canvas = Image.new("RGB", (rw * 2 + gap, rh), (24, 24, 28))
    canvas.paste(left, (0, 0))
    canvas.paste(right, (rw + gap, 0))
    return canvas


def _overlap_stats(old_boxes: list[Box], new_boxes: list[Box]) -> tuple[int, int, int]:
    matched_old = 0
    matched_new = set()
    for ob in old_boxes:
        best_i, best_v = -1, 0.0
        for i, nb in enumerate(new_boxes):
            v = ob.iou(nb)
            if v > best_v:
                best_v, best_i = v, i
        if best_v >= 0.5 and best_i >= 0:
            matched_old += 1
            matched_new.add(best_i)
    return matched_old, len(old_boxes) - matched_old, len(new_boxes) - len(matched_new)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--gallery", type=Path, required=True)
    parser.add_argument("--per-prefix", type=int, default=3)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    args = parser.parse_args()

    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if args.device == "cuda" else ["CPUExecutionProvider"]
    model_dir = models.ensure()
    detector = Detector(model_dir / "detector.onnx", score=0.02, nms=0.2, providers=providers)
    classifier = Classifier(model_dir / "classifier.onnx", providers=providers)
    framing = cut.Logistic(model_dir / "frame.json")

    sample = _pick_sample(args.pages_dir, args.image_root, per_prefix=args.per_prefix, limit=args.limit)
    img_dir = args.gallery / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    started = time.time()
    for idx, item in enumerate(sample):
        image = Image.open(item["image"]).convert("RGB")
        pl, profile = layout_profile.analyze_for_source(image, item["key"])
        old_boxes = []
        for c in item["crops"]:
            b = c.get("box")
            if not b or b.get("w", 0) <= 0 or b.get("h", 0) <= 0:
                continue
            sx, sy = (c.get("source_scale") or [1.0, 1.0])[:2]
            old_boxes.append(Box(float(b["x"]) * float(sx), float(b["y"]) * float(sy), float(b["w"]) * float(sx), float(b["h"]) * float(sy)))

        found = detector.boxes_sized(image)
        dets = [Detection(box=b, score=float(s)) for b, s in found]
        dets = [d for d in dets if d.box.area > 0 and d.box.intersection(pl.page_box) / d.box.area >= 0.5]
        if profile == "framed" and pl.has_border:
            dets = [d for d in dets if pl.contains_box(d.box, min_overlap=0.5)]
        style = segment.detect_style(dets)
        pieces = segment.cut_page(dets, image, classifier, framing, style=style)
        new_boxes = [p.box for p in pieces]

        matched, old_only, new_only = _overlap_stats(old_boxes, new_boxes)
        out_name = f"p{idx:02d}.jpg"
        _render_pair(image, old_boxes, new_boxes, pl).save(img_dir / out_name, quality=85)
        row = {
            "img": out_name,
            "key": item["key"],
            "prefix": item["prefix"],
            "source": item["source"],
            "profile": profile,
            "style": style,
            "has_border": pl.has_border,
            "is_spread": pl.is_spread,
            "old": len(old_boxes),
            "new": len(new_boxes),
            "matched": matched,
            "old_only": old_only,
            "new_only": new_only,
        }
        rows.append(row)
        print(
            f"  [{idx + 1:2d}/{len(sample)}] {item['key']:42s} style={style:7s} "
            f"old={len(old_boxes):3d} new={len(new_boxes):3d} matched={matched:3d} (+{new_only}/-{old_only})",
            flush=True,
        )

    elapsed = round(time.time() - started, 1)
    (args.gallery / "summary.json").write_text(json.dumps({"elapsed_seconds": elapsed, "pages": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    cards = "\n".join(
        f"""<figure>
          <figcaption><strong>{html.escape(r['source'] or r['key'])}</strong>
          <code>{html.escape(r['key'])}</code> · style=<b>{r['style']}</b> · profile={r['profile']} ·
          old={r['old']} -> new={r['new']} (matched {r['matched']}, +{r['new_only']} / -{r['old_only']})</figcaption>
          <a href="images/{r['img']}"><img src="images/{r['img']}" loading="lazy" alt="{html.escape(r['key'])}"></a>
        </figure>"""
        for r in rows
    )
    page_html = f"""<!doctype html>
<meta charset="utf-8">
<title>glyph-atlas Recut Trial (v0.3 + Kai/Cursive Routing)</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 24px; background: #141418; color: #eee; }}
  h1 {{ font-size: 20px; margin: 0 0 8px; }}
  p {{ color: #aaa; font-size: 13px; margin: 0 0 20px; }}
  figure {{ margin: 0 0 24px; padding: 12px; background: #1d1d24; border-radius: 10px; }}
  figcaption {{ font-size: 13px; margin-bottom: 10px; }}
  img {{ max-width: 100%; height: auto; border-radius: 6px; display: block; }}
  code {{ color: #9ecbff; }}
</style>
<h1>glyph-atlas Recut Trial (v0.3 Layout + Kai/Cursive Routing)</h1>
<p>Left: existing active site crops (red). Right: new recuts (green) inside detected page (blue) and inner areas (cyan). {len(rows)} pages in {elapsed}s.</p>
{cards}
"""
    (args.gallery / "index.html").write_text(page_html, encoding="utf-8")
    print(f"Gallery -> {args.gallery / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
