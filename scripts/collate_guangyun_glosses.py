#!/usr/bin/env python3
"""Pilot collating Guangyun entry glosses and fanqie (反切) across editions.

Extracts the double-column small-character gloss strip directly beneath each
shared headword from its live context_image, runs NDLkotenOCR on both
sub-columns (right-to-left vertical reading order), aligns each edition's
reading against the reference Zecuntang Guangyun table (cache/tshet-uinh-data),
and writes both JSON data and a side-by-side HTML collation report.

Usage:
  uv run python scripts/collate_guangyun_glosses.py --limit 20 --out ~/.local/share/show/pages/guangyun-gloss-pilot
"""
from __future__ import annotations

import argparse
import csv
import difflib
import html
import io
import json
import math
import re
import sqlite3
import sys
import urllib.request
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_edition_stemma import DEFAULT_DB  # noqa: E402
from edition_stemma import book_base, public_id  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DEFAULT_GUANGYUN_CSV = REPO / "cache/tshet-uinh-data/韻書/廣韻.csv"
DEFAULT_OUT = Path.home() / ".local/share/show/pages/guangyun-gloss-pilot"

GUANGYUN_EDITIONS: list[tuple[str, str]] = [
    ("guangyun-song", "宋刊本（日本國會）"),
    ("guangyun-jusong", "鉅宋乾道（上圖）"),
    ("guangyun-naj", "鉅宋乾道（內閣文庫）"),
    ("guangyun-photographs", "澤存堂（早大）"),
    ("guangyun-ioc", "澤存堂（東大倉石）"),
    ("guangyun-chongxiu", "大宋重修（四庫）"),
    ("guangyun-siku", "原本廣韻（四庫）"),
]

FANQIE_RE = re.compile(r"([\u3400-\u9FFF\U00020000-\U0003FFFF]{2})([切反])")


def load_guangyun_reference(csv_path: Path) -> dict[str, dict[str, str]]:
    """Load unique single-occurrence Guangyun headwords with fanqie and gloss."""
    counts: dict[str, int] = defaultdict(int)
    rows_by_char: dict[str, dict[str, str]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            ch = (row.get("字頭") or "").strip()
            if len(ch) != 1:
                continue
            counts[ch] += 1
            rows_by_char[ch] = {
                "char": ch,
                "rhyme": (row.get("韻目原貌") or "").strip(),
                "phonology": (row.get("音韻地位") or "").strip(),
                "fanqie": (row.get("反切") or "").strip(),
                "gloss": (row.get("釋義") or "").strip(),
                "xiao_yun": (row.get("小韻號") or "").strip(),
                "xiao_yun_pos": (row.get("小韻字號") or "").strip(),
            }
    return {ch: info for ch, info in rows_by_char.items() if counts[ch] == 1 and info["gloss"]}


def extract_fanqie_match(text: str) -> tuple[str, str] | None:
    """Extract the first (pair, suffix) XX切 / XX反 match from an OCR'd gloss string."""
    m = FANQIE_RE.search(text or "")
    return (m.group(1), m.group(2)) if m else None


def extract_fanqie(text: str) -> str | None:
    """Extract the first XX切 / XX反 spelling from an OCR'd gloss string."""
    match = extract_fanqie_match(text)
    return match[0] if match else None


def gloss_similarity(ocr_text: str, ref_gloss: str) -> float:
    """Normalized character-level similarity between OCR gloss and reference gloss."""
    a = re.sub(r"\s+", "", ocr_text or "")
    b = re.sub(r"\s+", "", ref_gloss or "")
    if not a or not b:
        return 0.0
    # Compare against the prefix of ref_gloss roughly matching the OCR window length
    window = b[: max(len(a) + 4, 12)]
    return round(difflib.SequenceMatcher(None, a, window).ratio(), 4)


def crop_double_column_gloss(
    im: Image.Image,
    context_box: dict[str, Any],
    box: dict[str, Any],
    height_mult: float = 3.2,
    source_scale: Sequence[float] | None = None,
) -> tuple[Image.Image, Image.Image, Image.Image] | None:
    """Crop (full_strip, right_subcol, left_subcol) directly below a headword box.

    `context_box` is in source-image pixels, while `box` is in page-space pixels;
    `source_scale` ([sx, sy], defaulting to [1.0, 1.0]) converts `box` into
    source-image pixels before projecting onto `im`.
    """
    if source_scale is None:
        scale_x, scale_y = 1.0, 1.0
    else:
        if len(source_scale) < 2:
            return None
        try:
            scale_x = float(source_scale[0])
            scale_y = float(source_scale[1])
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(scale_x) and math.isfinite(scale_y) and scale_x > 0 and scale_y > 0):
            return None
    cw = float(context_box.get("w") or 0)
    ch = float(context_box.get("h") or 0)
    bw = float(box.get("w") or 0) * scale_x
    bh = float(box.get("h") or 0) * scale_y
    if cw <= 0 or ch <= 0 or bw <= 0 or bh <= 0:
        return None
    cx = float(context_box.get("x") or 0)
    cy = float(context_box.get("y") or 0)
    bx = float(box.get("x") or 0) * scale_x
    by = float(box.get("y") or 0) * scale_y
    sx = im.width / cw
    sy = im.height / ch
    x0 = max(0, int(round((bx - cx) * sx)))
    x1 = min(im.width, int(round((bx + bw - cx) * sx)))
    y0 = max(0, int(round((by + bh - cy) * sy)))
    y1 = min(im.height, int(round(y0 + bh * sy * height_mult)))
    if x1 - x0 < 12 or y1 - y0 < 16:
        return None
    xm = (x0 + x1) // 2
    full = im.crop((x0, y0, x1, y1))
    right_col = im.crop((xm, y0, x1, y1))
    left_col = im.crop((x0, y0, xm, y1))
    return full, right_col, left_col


def _best_ndl_text(result: dict[str, Any]) -> tuple[str, float]:
    for cand in result.get("candidates", []):
        if cand.get("engine") == "NDLkotenOCR" and cand.get("text"):
            return str(cand["text"]), float(cand.get("score") or 0.0)
    return "", 0.0


def load_guangyun_crops_by_char(db_path: Path) -> dict[str, dict[str, str]]:
    """Map headword char -> {guangyun_edition_id: public_crop_id}."""
    target_eds = {ed for ed, _ in GUANGYUN_EDITIONS}
    by_char: dict[str, dict[str, str]] = defaultdict(dict)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True, timeout=30)
    try:
        rows = conn.execute(
            """
            SELECT b.key, c.id, g.text
            FROM crops c
            JOIN books b ON b.id = c.book
            JOIN graphemes g ON g.id = c.char
            WHERE c.kind < 2 AND g.text IS NOT NULL AND g.text != ''
            ORDER BY b.key, c.id
            """
        )
        for book_key, crop_id, ch in rows:
            ed = book_base(book_key)
            if ed in target_eds and ed not in by_char[ch]:
                by_char[ch][ed] = public_id(int(crop_id))
    finally:
        conn.close()
    return by_char


def select_pilot_headwords(
    ref_map: dict[str, dict[str, str]],
    crops_by_char: dict[str, dict[str, str]],
    limit: int = 20,
    min_editions: int = 5,
) -> list[dict[str, Any]]:
    """Pick shared single-occurrence headwords with concise glosses and fanqie."""
    candidates: list[tuple[tuple[int, int, int, str], dict[str, Any]]] = []
    for ch, info in ref_map.items():
        eds = crops_by_char.get(ch, {})
        if len(eds) < min_editions:
            continue
        gloss = info["gloss"]
        # Prefer first-in-homophone entries (carry explicit 反切 in gloss) and concise glosses (5..22 chars)
        has_fanqie_in_gloss = 1 if (info["fanqie"] and info["fanqie"] in gloss) else 0
        if not (5 <= len(gloss) <= 22):
            continue
        score = (-has_fanqie_in_gloss, -len(eds), abs(len(gloss) - 12), ch)
        candidates.append((score, {**info, "crops": eds}))
    candidates.sort(key=lambda t: t[0])
    return [item for _, item in candidates[:limit]]


def render_html_report(
    report: dict[str, Any],
    out_dir: Path,
    api_base: str = "https://glyphatlas.org",
) -> None:
    """Write a standalone HTML collation report with side-by-side gloss strips."""
    base = api_base.rstrip("/")
    rows_html: list[str] = []
    for entry in report["entries"]:
        ref_gloss = html.escape(entry["gloss"])
        ref_fq = entry["fanqie"]
        ref_fq_html = f"反切：{html.escape(ref_fq)}切" if ref_fq else "反切：—"
        cells: list[str] = []
        for ed_id, ed_name in GUANGYUN_EDITIONS:
            w = entry["witnesses"].get(ed_id)
            if not w:
                cells.append('<td class="miss">—</td>')
                continue
            if w.get("error"):
                cid_attr = html.escape(str(w.get("crop_id") or ""))
                err_msg = html.escape(str(w["error"]))
                cells.append(f'<td class="err" title="{err_msg}">錯誤（{cid_attr}）：{err_msg}</td>')
                continue
            ocr = html.escape(w["ocr_text"] or "∅")
            sim = w["similarity"]
            sim_cls = "good" if sim >= 0.55 else ("warn" if sim >= 0.3 else "low")
            fq_badge = ""
            if w.get("ocr_fanqie"):
                fq_ok = bool(ref_fq) and w["ocr_fanqie"] == ref_fq
                fq_suffix = html.escape(str(w.get("ocr_fanqie_suffix") or "切"))
                fq_badge = f'<span class="fq {"ok" if fq_ok else "diff"}">{html.escape(w["ocr_fanqie"])}{fq_suffix}</span>'
            img_tag = f'<img src="strips/{html.escape(w["strip_file"])}" alt="{html.escape(entry["char"])} {html.escape(ed_name)}" loading="lazy" />' if w.get("strip_file") else ""
            crop_url = f'{html.escape(base)}/zh-Hant/crop/{html.escape(w["crop_id"])}'
            cells.append(
                f'<td><div class="w-cell">'
                f'<a class="strip-link" href="{crop_url}" target="_blank" rel="noopener">{img_tag}</a>'
                f'<div class="w-text"><div class="ocr">{ocr}</div>'
                f'<div class="meta"><span class="sim {sim_cls}">sim {sim:.2f}</span>{fq_badge}</div></div>'
                f'</div></td>'
            )
        rows_html.append(
            f'<tr>'
            f'<th class="head-col"><div class="hw">{html.escape(entry["char"])}</div>'
            f'<div class="ph">{html.escape(entry["rhyme"])} · {html.escape(entry["phonology"])}</div>'
            f'<div class="ref"><strong>澤存堂基準：</strong>{ref_gloss}</div>'
            f'<div class="fq-ref">{ref_fq_html}</div></th>'
            + "".join(cells)
            + "</tr>"
        )

    th_eds = "".join(f"<th>{html.escape(label)}</th>" for _, label in GUANGYUN_EDITIONS)
    page = f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>廣韻內文・反切與釋義對校試點</title>
<style>
  :root {{ --bg:#faf9f6; --surface:#fff; --ink:#1f2328; --muted:#5c6470; --line:#e3e1dc; --accent:#4b42b8; --good:#1b7f4b; --warn:#b26a00; --low:#b42318; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg:#121316; --surface:#1a1c21; --ink:#eceef2; --muted:#9aa3b2; --line:#2c303a; --accent:#8c84ff; --good:#3fb97a; --warn:#e09f3e; --low:#f07167; }} }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--ink); font:14px/1.55 system-ui,-apple-system,"Noto Sans CJK TC",sans-serif; }}
  h1 {{ margin:0 0 6px; font-size:22px; }}
  .sub {{ color:var(--muted); margin:0 0 18px; font-size:13px; }}
  .wrap {{ overflow-x:auto; background:var(--surface); border:1px solid var(--line); border-radius:10px; }}
  table {{ border-collapse:collapse; width:100%; min-width:1180px; }}
  th, td {{ border-bottom:1px solid var(--line); border-right:1px solid var(--line); padding:10px; vertical-align:top; text-align:left; }}
  thead th {{ background:var(--bg); font-size:12px; color:var(--muted); position:sticky; top:0; z-index:2; }}
  .head-col {{ width:210px; background:var(--surface); }}
  .hw {{ font-size:28px; font-weight:600; line-height:1.1; margin-bottom:4px; }}
  .ph {{ font-size:11px; color:var(--muted); margin-bottom:6px; }}
  .ref {{ font-size:13px; line-height:1.5; }}
  .fq-ref {{ font-size:12px; color:var(--accent); font-weight:600; margin-top:4px; }}
  .w-cell {{ display:flex; gap:8px; align-items:flex-start; }}
  .strip-link img {{ width:46px; height:auto; max-height:140px; object-fit:contain; background:#fff; border:1px solid var(--line); border-radius:4px; display:block; }}
  .w-text {{ min-width:0; flex:1; }}
  .ocr {{ font-size:13px; word-break:break-all; margin-bottom:4px; }}
  .meta {{ display:flex; flex-wrap:wrap; gap:4px; font-size:11px; font-family:ui-monospace,monospace; }}
  .sim.good {{ color:var(--good); font-weight:600; }}
  .sim.warn {{ color:var(--warn); }}
  .sim.low {{ color:var(--low); }}
  .fq {{ padding:0 4px; border-radius:3px; border:1px solid var(--line); }}
  .fq.ok {{ color:var(--good); border-color:var(--good); }}
  .fq.diff {{ color:var(--low); border-color:var(--low); }}
  .miss {{ color:var(--muted); text-align:center; }}
  .err {{ color:var(--low); font-size:12px; word-break:break-word; }}
</style>
</head>
<body>
  <h1>廣韻內文・反切與釋義對校試點（NDLkotenOCR）</h1>
  <p class="sub">共 {len(report["entries"])} 個跨版本共有字頭 · 基準釋義取自 nk2028 <code>tshet-uinh-data</code> 澤存堂本《廣韻》· 點擊切圖條可直達字形大圖譜檢視書影</p>
  <div class="wrap">
    <table>
      <thead><tr><th>字頭與基準釋義</th>{th_eds}</tr></thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
  </div>
</body>
</html>
"""
    (out_dir / "index.html").write_text(page, encoding="utf-8")


def fetch_character_meta(cid: str, api_base: str) -> dict[str, Any]:
    """Fetch character metadata JSON for `cid`; raises on network or JSON errors."""
    base = api_base.rstrip("/")
    req = urllib.request.Request(
        f"{base}/atlas/characters/{cid}",
        headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object for {cid}, got {type(data).__name__}")
    return data


def fetch_gloss_strip(
    cid: str,
    meta: dict[str, Any],
    api_base: str,
) -> tuple[Image.Image, Image.Image, Image.Image]:
    """Download the context image for `cid` and crop its double-column gloss strip."""
    context_image = meta.get("context_image")
    context_box = meta.get("context_box")
    if meta.get("box"):
        box = meta["box"]
        source_scale = meta.get("source_scale")
    elif meta.get("crop_box"):
        box = meta["crop_box"]
        source_scale = (1.0, 1.0)
    else:
        box = None
        source_scale = None
    if not context_image or not context_box or not box:
        raise ValueError(f"Missing context_image/context_box/box metadata for {cid}")
    base = api_base.rstrip("/")
    url = context_image if context_image.startswith("http") else f"{base}{context_image}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        im = Image.open(io.BytesIO(resp.read()))
        im.load()
    trio = crop_double_column_gloss(im, context_box, box, source_scale=source_scale)
    if trio is None:
        raise ValueError(f"Gloss crop out of bounds or invalid geometry for {cid}")
    return trio


def _ensure_ndl_recognizer(recognizer: Any | None) -> Any:
    if recognizer is None:
        from glyph_atlas.review.suggestions import Recognizer

        recognizer = Recognizer()
    engines = getattr(recognizer, "engines", ())
    if not any(isinstance(eng, dict) and eng.get("name") == "NDLkotenOCR" for eng in engines):
        raise RuntimeError(
            "NDLkotenOCR model is not loaded (missing parseq.onnx / characters.yaml in ATLAS_OCR_MODEL_DIR)"
        )
    return recognizer


def run_pilot(
    db_path: Path,
    csv_path: Path,
    out_dir: Path,
    api_base: str = "https://glyphatlas.org",
    limit: int = 20,
    min_editions: int = 5,
    allow_partial: bool = False,
    recognizer: Any | None = None,
) -> dict[str, Any]:
    """Run the Guangyun gloss/fanqie OCR collation pilot and write JSON + HTML."""
    rec = _ensure_ndl_recognizer(recognizer)

    ref_map = load_guangyun_reference(csv_path)
    crops_by_char = load_guangyun_crops_by_char(db_path)
    selected = select_pilot_headwords(ref_map, crops_by_char, limit=limit, min_editions=min_editions)

    strips_dir = out_dir / "strips"
    strips_dir.mkdir(parents=True, exist_ok=True)
    base = api_base.rstrip("/")

    all_cids = sorted({cid for item in selected for cid in item["crops"].values()})
    fetch_errors: dict[str, str] = {}

    def fetch_meta(cid: str) -> tuple[str, dict[str, Any] | None, str | None]:
        try:
            return cid, fetch_character_meta(cid, base), None
        except Exception as exc:
            return cid, None, f"meta fetch failed: {type(exc).__name__}: {exc}"

    meta_map: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for cid, meta, err in pool.map(fetch_meta, all_cids):
            if err is not None:
                fetch_errors[cid] = err
            elif meta is not None:
                meta_map[cid] = meta

    def fetch_strip(cid: str) -> tuple[str, tuple[Image.Image, Image.Image, Image.Image] | None, str | None]:
        try:
            return cid, fetch_gloss_strip(cid, meta_map[cid], base), None
        except Exception as exc:
            return cid, None, f"strip fetch failed: {type(exc).__name__}: {exc}"

    strips_map: dict[str, tuple[Image.Image, Image.Image, Image.Image]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cid, trio, err in pool.map(fetch_strip, sorted(meta_map)):
            if err is not None:
                fetch_errors[cid] = err
            elif trio is not None:
                strips_map[cid] = trio

    if fetch_errors:
        sample = "; ".join(f"{cid}: {msg}" for cid, msg in sorted(fetch_errors.items())[:5])
        if not allow_partial:
            raise RuntimeError(
                f"Failed to fetch or crop {len(fetch_errors)}/{len(all_cids)} witness(es): {sample}"
            )
        for cid, msg in sorted(fetch_errors.items()):
            print(f"[warn] {cid}: {msg}", file=sys.stderr)

    entries: list[dict[str, Any]] = []
    for item in selected:
        witnesses: dict[str, Any] = {}
        for ed_id, _ in GUANGYUN_EDITIONS:
            cid = item["crops"].get(ed_id)
            if not cid:
                continue
            if cid in fetch_errors:
                witnesses[ed_id] = {"crop_id": cid, "error": fetch_errors[cid]}
                continue
            if cid not in strips_map:
                continue
            full, right_col, left_col = strips_map[cid]
            strip_name = f"{cid}.png"
            full.save(strips_dir / strip_name)
            r_text, r_score = _best_ndl_text(rec.read(right_col))
            l_text, l_score = _best_ndl_text(rec.read(left_col))
            ocr_text = (r_text + l_text).strip()
            fq_match = extract_fanqie_match(ocr_text)
            witnesses[ed_id] = {
                "crop_id": cid,
                "strip_file": strip_name,
                "right_ocr": r_text,
                "left_ocr": l_text,
                "ocr_text": ocr_text,
                "ocr_score": round((r_score + l_score) / 2.0, 4),
                "ocr_fanqie": fq_match[0] if fq_match else None,
                "ocr_fanqie_suffix": fq_match[1] if fq_match else None,
                "similarity": gloss_similarity(ocr_text, item["gloss"]),
            }
        entries.append(
            {
                "char": item["char"],
                "rhyme": item["rhyme"],
                "phonology": item["phonology"],
                "fanqie": item["fanqie"],
                "gloss": item["gloss"],
                "witnesses": witnesses,
            }
        )

    report: dict[str, Any] = {
        "editions": [{"id": ed, "label": lbl} for ed, lbl in GUANGYUN_EDITIONS],
        "entries": entries,
    }
    if fetch_errors:
        report["errors"] = fetch_errors
    (out_dir / "guangyun_gloss_pilot.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    render_html_report(report, out_dir, api_base=base)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to atlas.sqlite")
    ap.add_argument("--csv", type=Path, default=DEFAULT_GUANGYUN_CSV, help="Path to tshet-uinh-data 廣韻.csv")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory for JSON + HTML report")
    ap.add_argument("--api-base", default="https://glyphatlas.org", help="Live API base URL")
    ap.add_argument("--limit", type=int, default=20, help="Number of shared headwords to collate")
    ap.add_argument(
        "--allow-partial",
        action="store_true",
        help="Record failed witness fetches in the report instead of aborting",
    )
    args = ap.parse_args()
    report = run_pilot(
        args.db,
        args.csv,
        args.out,
        api_base=args.api_base,
        limit=args.limit,
        allow_partial=args.allow_partial,
    )
    total_w = sum(1 for e in report["entries"] for w in e["witnesses"].values() if not w.get("error"))
    err_w = len(report.get("errors") or {})
    print(
        f"Collated {len(report['entries'])} headwords ({total_w} edition gloss strips, {err_w} errors) -> {args.out}"
    )


if __name__ == "__main__":
    main()
