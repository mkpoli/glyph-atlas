"""Audit active site crops against `glyph-cutter` page/border/inner-area layout detection.

    uv run python scripts/audit_site_layout.py \
        --pages-dir work/atlas-v3/out/pages \
        --image-root cache/images \
        --out work/layout-audit \
        --gallery ~/.local/share/show/pages/glyph-atlas-layout-audit

Runs `glyph_cutter.layout.analyze` across every active site page whose source scan is cached,
classifying each active crop as `inner`, `border_margin` (inside page, outside kyokaku/inner frame),
or `outside_page` (outside the physical book: scanner bed, placards, rulers, colour bars).
"""

from __future__ import annotations

import argparse
import glob
import gzip
import html
import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from glyph_cutter.schema import Box
from PIL import Image, ImageDraw

from glyph_atlas import layout_profile


def _find_image(img_root: Path, sha: str) -> Path | None:
    matches = glob.glob(str(img_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def _analyze_one(task: tuple[str, str]) -> dict | None:
    page_file_str, img_root_str = task
    page_file = Path(page_file_str)
    img_root = Path(img_root_str)
    data = json.loads(gzip.decompress(page_file.read_bytes()))
    key = data.get("key", "")
    pref = key.split(":")[0] if ":" in key else "other"
    crops = data.get("crops") or []
    if not crops:
        return None

    # Group crops by source image sha256 (almost always 1 per page).
    by_sha: dict[str, list[dict]] = defaultdict(list)
    for c in crops:
        sha = c.get("image_sha256")
        box = c.get("box")
        if sha and box and box.get("w", 0) > 0 and box.get("h", 0) > 0:
            by_sha[sha].append(c)

    if not by_sha:
        return None

    flagged: list[dict] = []
    counts = Counter()
    page_meta: dict | None = None

    for sha, sha_crops in by_sha.items():
        img_path = _find_image(img_root, sha)
        if img_path is None:
            continue
        try:
            with Image.open(img_path) as handle:
                image = handle.convert("RGB")
                w, h = image.size
                pl, profile = layout_profile.analyze_for_source(image, key)
        except (OSError, ValueError):
            counts["unreadable"] += 1
            continue

        counts["pages"] += 1
        counts["has_border"] += int(pl.has_border)
        counts["is_spread"] += int(pl.is_spread)

        page_out = 0
        page_bm = 0
        for c in sha_crops:
            b = c["box"]
            scale = c.get("source_scale") or [1.0, 1.0]
            sx, sy = float(scale[0]), float(scale[1])
            box = Box(float(b["x"]) * sx, float(b["y"]) * sy, float(b["w"]) * sx, float(b["h"]) * sy)
            # Skip malformed/out-of-bounds coordinate mismatches cleanly.
            if box.x2 <= 0 or box.y2 <= 0 or box.x >= w or box.y >= h:
                counts["oob"] += 1
                continue
            typed_zone = layout_profile.classify_zone(pl, box, min_overlap=0.5)
            counts["crops"] += 1
            if typed_zone == "outside":
                zone = "outside_page"
                counts["outside_page"] += 1
                page_out += 1
            elif typed_zone != "inner":
                zone = "border_margin"
                counts["border_margin"] += 1
                page_bm += 1
            else:
                counts["inner"] += 1
                continue

            flagged.append(
                {
                    "crop_id": c.get("id", ""),
                    "page_key": key,
                    "prefix": pref,
                    "source": c.get("source", ""),
                    "label": c.get("label", ""),
                    "zone": zone,
                    "typed_zone": typed_zone,
                    "profile": profile,
                    "box": list(box.rounded()),
                    "image_sha256": sha,
                    "page_size": [w, h],
                    "page_box": list(pl.page_box.rounded()),
                    "inner_areas": [list(ib.rounded()) for ib in pl.inner_areas],
                    "has_border": pl.has_border,
                    "is_spread": pl.is_spread,
                }
            )

        if page_out > 0 or page_bm > 0:
            page_meta = {
                "page_key": key,
                "prefix": pref,
                "source": sha_crops[0].get("source", ""),
                "image_path": str(img_path),
                "total_crops": len(sha_crops),
                "outside_page": page_out,
                "border_margin": page_bm,
                "page_box": list(pl.page_box.rounded()),
                "inner_areas": [list(ib.rounded()) for ib in pl.inner_areas],
                "has_border": pl.has_border,
                "is_spread": pl.is_spread,
            }

    if not counts["pages"]:
        return None
    return {"prefix": pref, "counts": dict(counts), "flagged": flagged, "page_meta": page_meta}


def _render_gallery(
    gallery_dir: Path,
    pages: list[dict],
    flagged_by_page: dict[str, list[dict]],
    summary: dict,
    *,
    limit: int = 36,
) -> None:
    gallery_dir.mkdir(parents=True, exist_ok=True)
    img_dir = gallery_dir / "images"
    img_dir.mkdir(exist_ok=True)

    # Show pages with the most `outside_page` crops first, then `border_margin`.
    ranked = sorted(pages, key=lambda p: (p["outside_page"], p["border_margin"]), reverse=True)[:limit]
    cards: list[str] = []

    for idx, p in enumerate(ranked):
        src = Path(p["image_path"])
        if not src.exists():
            continue
        with Image.open(src) as handle:
            vis = handle.convert("RGB")
        w, h = vis.size
        scale = min(1.0, 960 / max(w, h))
        if scale < 1.0:
            vis = vis.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(vis, "RGBA")

        def rxy(b: list[int], s: float = scale) -> tuple[float, float, float, float]:
            return (b[0] * s, b[1] * s, (b[0] + b[2]) * s, (b[1] + b[3]) * s)

        draw.rectangle(rxy(p["page_box"]), outline=(59, 130, 246, 255), width=3)
        for ib in p["inner_areas"]:
            draw.rectangle(rxy(ib), outline=(34, 197, 94, 255), width=3)
        for fc in flagged_by_page.get(p["page_key"], []):
            color = (239, 68, 68, 255) if fc["zone"] == "outside_page" else (245, 158, 11, 255)
            fill = (239, 68, 68, 70) if fc["zone"] == "outside_page" else (245, 158, 11, 55)
            draw.rectangle(rxy(fc["box"]), fill=fill, outline=color, width=2)

        fname = f"p{idx:03d}.jpg"
        vis.save(img_dir / fname, quality=86)
        title = html.escape(f"{p['source']} ({p['page_key']})")
        cards.append(
            f"<figure><a href='images/{fname}' target='_blank'>"
            f"<img src='images/{fname}' loading='lazy'></a>"
            f"<figcaption><strong>{title}</strong><br>"
            f"outside_page: <span class='red'>{p['outside_page']}</span> · "
            f"border/margin: <span class='amber'>{p['border_margin']}</span> / {p['total_crops']} crops"
            f"</figcaption></figure>"
        )

    tot = summary["totals"]
    rows_html = []
    for pref, c in sorted(summary["by_prefix"].items(), key=lambda kv: -kv[1]["crops"]):
        rows_html.append(
            f"<tr><td>{html.escape(pref)}</td><td>{c['pages']:,}</td><td>{c['crops']:,}</td>"
            f"<td class='red'>{c['outside_page']:,} ({c['outside_page_pct']:.2f}%)</td>"
            f"<td class='amber'>{c['border_margin']:,} ({c['border_margin_pct']:.2f}%)</td></tr>"
        )

    page_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>glyph-atlas active site layout audit</title>
<style>
  body {{ font: 14px/1.5 system-ui, sans-serif; background: #111318; color: #e6e9ef; margin: 24px; }}
  h1, h2 {{ margin: 0 0 12px; }}
  table {{ border-collapse: collapse; margin: 16px 0 28px; width: 100%; max-width: 820px; }}
  th, td {{ border: 1px solid #2c313d; padding: 6px 10px; text-align: right; }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ background: #1a1d24; }}
  .red {{ color: #f87171; font-weight: 600; }}
  .amber {{ color: #fbbf24; font-weight: 600; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 16px; }}
  figure {{ margin: 0; background: #1a1d24; border: 1px solid #2c313d; border-radius: 8px; overflow: hidden; }}
  figure img {{ width: 100%; display: block; }}
  figcaption {{ padding: 8px 10px; font-size: 12px; color: #cbd5e1; }}
</style></head><body>
<h1>Active Site Layout Audit (glyph-cutter v0.2.0)</h1>
<p>Audited <strong>{tot['pages']:,}</strong> cached active pages (<strong>{tot['crops']:,}</strong> crops):
<span class='red'>{tot['outside_page']:,} outside-book ({tot['outside_page_pct']:.2f}%)</span>,
<span class='amber'>{tot['border_margin']:,} border/margin ({tot['border_margin_pct']:.2f}%)</span>.
Blue = page box, Green = inner area(s), Red = outside-book crop, Amber = border/margin crop.</p>
<table>
  <thead><tr><th>Prefix</th><th>Pages</th><th>Crops</th><th>Outside Book</th><th>Border / Margin</th></tr></thead>
  <tbody>{"".join(rows_html)}</tbody>
</table>
<h2>Top Flagged Active Site Pages</h2>
<div class="grid">{"".join(cards)}</div>
</body></html>
"""
    (gallery_dir / "index.html").write_text(page_html, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--out", type=Path, default=Path("work/layout-audit"))
    parser.add_argument("--gallery", type=Path, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="0 = all pages")
    args = parser.parse_args()

    files = sorted(args.pages_dir.glob("*.json.gz"))
    if args.limit:
        files = files[: args.limit]
    tasks = [(str(f), str(args.image_root)) for f in files]

    started = time.time()
    by_prefix: dict[str, Counter] = defaultdict(Counter)
    totals: Counter = Counter()
    flagged_all: list[dict] = []
    flagged_by_page: dict[str, list[dict]] = defaultdict(list)
    flagged_pages: list[dict] = []
    by_book_out: Counter = Counter()
    by_book_bm: Counter = Counter()

    with ProcessPoolExecutor(max_workers=max(1, min(args.workers, 4))) as pool:
        for done, res in enumerate(pool.map(_analyze_one, tasks, chunksize=16), start=1):
            if res is not None:
                pref = res["prefix"]
                c = res["counts"]
                by_prefix[pref].update(c)
                totals.update(c)
                for fc in res["flagged"]:
                    flagged_all.append(fc)
                    flagged_by_page[fc["page_key"]].append(fc)
                    if fc["zone"] == "outside_page":
                        by_book_out[fc["source"]] += 1
                    else:
                        by_book_bm[fc["source"]] += 1
                if res["page_meta"] is not None:
                    flagged_pages.append(res["page_meta"])
            if done % 1000 == 0 or done == len(tasks):
                print(
                    f"  {done}/{len(tasks)} files ({totals['pages']} cached pages, "
                    f"{totals['outside_page']} out_page, {totals['border_margin']} border_margin, "
                    f"{time.time() - started:.1f}s)",
                    flush=True,
                )

    def _fmt(c: Counter) -> dict:
        n = max(1, c["crops"])
        return {
            "pages": c["pages"],
            "crops": c["crops"],
            "inner": c["inner"],
            "outside_page": c["outside_page"],
            "outside_page_pct": round(100.0 * c["outside_page"] / n, 3),
            "border_margin": c["border_margin"],
            "border_margin_pct": round(100.0 * c["border_margin"] / n, 3),
            "oob": c["oob"],
            "spreads": c["is_spread"],
            "borders": c["has_border"],
        }

    summary = {
        "elapsed_seconds": round(time.time() - started, 1),
        "totals": _fmt(totals),
        "by_prefix": {k: _fmt(v) for k, v in sorted(by_prefix.items())},
        "top_books_outside_page": by_book_out.most_common(20),
        "top_books_border_margin": by_book_bm.most_common(20),
    }

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (args.out / "flagged-crops.jsonl").open("w", encoding="utf-8") as fh:
        for fc in flagged_all:
            fh.write(json.dumps(fc, ensure_ascii=False) + "\n")

    if args.gallery:
        _render_gallery(args.gallery, flagged_pages, flagged_by_page, summary)
        print(f"Gallery -> {args.gallery / 'index.html'}")

    print(json.dumps(summary["totals"], ensure_ascii=False, indent=2))
    print(f"Saved -> {args.out / 'summary.json'} and {args.out / 'flagged-crops.jsonl'}")


if __name__ == "__main__":
    main()
