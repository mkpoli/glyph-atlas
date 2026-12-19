#!/usr/bin/env python3
"""Cut Chữ Nôm / Hán-Nôm headwords from *Đại Nam Quấc âm tự vị* (1895–1896) page-by-page.

    uv run scripts/cut_dainam_headwords.py work/dainam-quac-am-tu-vi \
        --headwords cache/wikisource/dainam-quac-am-tu-vi/headwords.json \
        --fonts /usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc,cache/fonts/PlangothicP1-Regular.ttf,cache/fonts/PlangothicP2-Regular.ttf

Each page is two-column movable type with every Hán-Nôm headword standing isolated in the left margin of
its column before the Quốc ngữ entry. We extract left-margin ink clusters for both columns in reading order
and run a strictly increasing 1-to-1 monotone DP per page against that page's Wikisource
`{{DNQATV/mục|...}}` headwords (transcriptions vary in proofreading status) using classifier font-anchor
similarity. Every detected margin candidate is kept: matched candidates carry their aligned headword, and
unmatched or low-confidence candidates are emitted unlabelled (`unidentified`) for on-site review.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from glyph_atlas import images, tables, tape
from glyph_atlas.classify import Classifier
from glyph_atlas.registry import SOURCES
from glyph_atlas.review.suggestions import classifier_path
from glyph_atlas.schema import (
    Box,
    Classification,
    Dating,
    Document,
    Licence,
    Line,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
)

SEGMENTATION = "dainam-margin-v1"


def is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF)


def find_margin_headwords(image: Image.Image) -> list[Box]:
    """Extract left-margin Hán-Nôm headword boxes in reading order (left column top-to-bottom, then right)."""
    arr = np.asarray(image.convert("L"))
    h, w = arr.shape
    ink = arr < 180
    mid_lo, mid_hi = int(0.45 * w), int(0.55 * w)
    mid_x = mid_lo + int(np.argmax(ink[int(0.10 * h) : int(0.90 * h), mid_lo:mid_hi].mean(axis=0)))

    y_off = int(0.065 * h)
    y_end = int(0.992 * h)
    min_h, max_h = max(14, int(0.010 * h)), int(0.042 * h)
    min_w, max_w = max(14, int(0.012 * w)), int(0.058 * w)
    gap_v = max(5, int(0.004 * h))
    gap_h = max(6, int(0.0065 * w))

    boxes: list[Box] = []
    cols_spec = [
        (int(0.022 * w), int(0.088 * w), int(0.135 * w)),
        (mid_x + int(0.006 * w), mid_x + int(0.060 * w), mid_x + int(0.110 * w)),
    ]
    for col_x0, trig_x1, max_x1 in cols_spec:
        strip = ink[y_off:y_end, col_x0:trig_x1]
        row_ink = strip.sum(axis=1) >= 2
        in_b, bands, s, g = False, [], 0, 0
        for y, has in enumerate(row_ink):
            if has:
                if not in_b:
                    s = y
                    in_b = True
                g = 0
            elif in_b:
                g += 1
                if g > gap_v:
                    bands.append((s, y - g + 1))
                    in_b = False
        if in_b:
            bands.append((s, len(row_ink) - g))
        for y1, y2 in bands:
            if not (min_h <= y2 - y1 <= max_h):
                continue
            col_ink = ink[y_off + y1 : y_off + y2, col_x0:max_x1].sum(axis=0) >= 1
            xs = np.where(col_ink)[0]
            if len(xs) == 0:
                continue
            cx0 = int(xs[0])
            cx1 = cx0
            wgap = 0
            for x in range(cx0, len(col_ink)):
                if col_ink[x]:
                    cx1 = x
                    wgap = 0
                else:
                    wgap += 1
                    if wgap >= gap_h:
                        break
            bw = cx1 - cx0 + 1
            if not (min_w <= bw <= max_w):
                continue
            ry = np.where(ink[y_off + y1 : y_off + y2, col_x0 + cx0 : col_x0 + cx1 + 1].sum(axis=1) >= 1)[0]
            if len(ry) == 0:
                continue
            bh = int(ry[-1] - ry[0] + 1)
            if bh < min_h:
                continue
            boxes.append(Box(x=col_x0 + cx0, y=y_off + y1 + int(ry[0]), w=bw, h=bh))
    return boxes


def align_page(sim: np.ndarray, floor: float = 0.28) -> list[tuple[int, int, float]]:
    """Strictly increasing 1-to-1 DP maximizing sum(sim[i, j] - floor + 0.05) over valid pairs."""
    n, m = sim.shape
    if n == 0 or m == 0:
        return []
    dp = np.zeros((n + 1, m + 1), dtype=np.float64)
    back = np.zeros((n + 1, m + 1), dtype=np.int8)  # 1=skip i, 2=skip j, 3=match
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best = dp[i - 1, j]
            b = 1
            if dp[i, j - 1] > best:
                best = dp[i, j - 1]
                b = 2
            val = float(sim[i - 1, j - 1])
            if np.isfinite(val) and val >= floor:
                cand = dp[i - 1, j - 1] + (val - floor + 0.05)
                if cand > best:
                    best = cand
                    b = 3
            dp[i, j] = best
            back[i, j] = b
    pairs: list[tuple[int, int, float]] = []
    i, j = n, m
    while i > 0 and j > 0:
        b = int(back[i, j])
        if b == 3:
            pairs.append((i - 1, j - 1, float(sim[i - 1, j - 1])))
            i -= 1
            j -= 1
        elif b == 1:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def build_page_entries(
    cands: list[Box],
    heads: list[dict],
    h_chars: list[str | None],
    pairs: list[tuple[int, int, float]],
) -> list[dict]:
    """Build per-candidate entries in reading order, keeping every margin cut (寧濫毋缺)."""
    matched: dict[int, tuple[int, float]] = {cj: (hi, sim_val) for hi, cj, sim_val in pairs}
    entries: list[dict] = []
    for cj, box in enumerate(cands):
        hit = matched.get(cj)
        if hit is not None:
            hi, sim_val = hit
            ch = h_chars[hi]
            if ch:
                entries.append({
                    "box": box,
                    "ch": ch,
                    "hi": hi,
                    "quoc_ngu": heads[hi].get("quoc_ngu", ""),
                    "similarity": float(sim_val),
                })
                continue
        entries.append({
            "box": box,
            "ch": None,
            "hi": None,
            "quoc_ngu": "",
            "similarity": None,
        })
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    parser.add_argument("--headwords", type=Path, required=True)
    parser.add_argument("--fonts", required=True)
    parser.add_argument("--floor", type=float, default=0.30)
    args = parser.parse_args()

    source = yaml.safe_load((SOURCES / "dainam-quac-am-tu-vi.yaml").read_text(encoding="utf-8"))
    copy = source["copies"][0]
    hw_pages = json.loads(args.headwords.read_text(encoding="utf-8"))

    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    anchors = tape.Anchors(args.fonts.split(","), classifier.features)

    corpus = source["corpus"]
    prefix = source["prefix"]
    files = copy["files"]
    documents: dict[str, Document] = {}
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []

    kept_pages = 0
    for rec in hw_pages:
        vol = str(rec["vol"])
        pno = int(rec["page"])
        heads = rec["heads"]
        fname = files[int(vol) - 1]
        url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname)}#page={pno}"
        im_path = images.path_for(url)
        if im_path is None:
            continue
        im = Image.open(im_path).convert("RGB")
        w, h = im.size
        cands = find_margin_headwords(im)
        if not cands:
            continue
        crops = np.stack([
            classifier.features(im.crop((max(0, b.x - 4), max(0, b.y - 4), min(w, b.x + b.w + 4), min(h, b.y + b.h + 4))))
            for b in cands
        ])
        h_chars = [next((c for c in item["head"] if is_cjk(c)), None) for item in heads]
        sim = np.full((len(heads), len(cands)), np.nan, dtype=np.float32)
        for i, ch in enumerate(h_chars):
            v = anchors(ch) if ch else None
            if v is not None:
                sim[i] = crops @ v
        pairs = align_page(sim, floor=args.floor)
        page_entries = build_page_entries(cands, heads, h_chars, pairs)
        kept_pages += 1
        doc_id = f"{corpus}:{vol}"
        if vol not in documents:
            documents[vol] = Document(
                id=doc_id,
                title=f"{source['work']}{source['volumes'][vol]}（{copy['printing']}）",
                source_refs={source["id"]: source["volumes"][vol], "images": copy["repository"]},
                holder=copy["holder"],
                production=copy.get("production", "printed/type/metal/lead"),
                origin=copy.get("origin", "vietnam"),
                genre=["dictionary"],
                text_register=Register(source["register"]),
                image_kind=copy["image_kind"],
                dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                        for d in [*copy["dating"], *source["dating"]]],
                image_rights=Rights(licence=Licence(copy["licence"]), holder=copy["holder"], attribution=copy["attribution"],
                                    evidence=copy["licence_evidence"]),
                text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"], attribution=source["attribution"],
                                   evidence=source["licence_evidence"]),
                meta={"volume": source["volumes"][vol], "edition": copy["title"], "copy": copy["id"]},
            )
        page_id = f"{corpus}:{vol}-{pno:03d}"
        pages.append(Page(
            id=page_id, document_id=doc_id, seq=pno - 1, image=url, width=w, height=h,
            image_kind=copy["image_kind"],
            transcription={"source": source["id"], "entry": f"v{vol}-p{pno}", "revision": source["revision"]},
        ))
        for idx_in_page, entry in enumerate(page_entries):
            ch = entry["ch"]
            box = entry["box"]
            qn = entry["quoc_ngu"]
            sim_val = entry["similarity"]
            line_id = f"{prefix}:v{vol}-p{pno:03d}-{idx_in_page:02d}"
            lines.append(Line(
                id=line_id, page_id=page_id, seq=len(lines), vertical=False, box=box,
                text_raw=ch or "", text=ch or "", match_method="dainam-margin",
                match_confidence=float(min(max(sim_val, 0.0), 1.0)) if sim_val is not None else 0.0,
                meta={"source": source["id"], "vol": vol, "page": pno, "quoc_ngu": qn},
            ))
            if ch is not None and sim_val is not None:
                units.append(Unit(
                    id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0,
                    box=box, text_source=ch, unicode=f"U+{ord(ch):04X}",
                    classification=Classification.IDENTIFIED,
                    script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
                    upstream={"source": source["id"], "entry_id": f"v{vol}-p{pno:03d}-{entry['hi']:02d}"},
                    meta={"segmentation": SEGMENTATION, "similarity": round(sim_val, 3), "quoc_ngu": qn, "label": "table headword"},
                ))
            else:
                units.append(Unit(
                    id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0,
                    box=box, text_source=None, unicode=None,
                    classification=Classification.UNIDENTIFIED,
                    script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
                    meta={"segmentation": SEGMENTATION, "label": "unmatched margin candidate"},
                ))

    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_dainam_headwords.py", *sys.argv[1:]])
    tables.write(args.output / "documents.parquet", [documents[v] for v in sorted(documents)], Document)
    tables.write(args.output / "pages.parquet", pages, Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    print(json.dumps({
        "pages_with_heads": len(hw_pages),
        "pages_used": kept_pages,
        "kept": len(units),
        "unique": len({u.text_source for u in units}),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
