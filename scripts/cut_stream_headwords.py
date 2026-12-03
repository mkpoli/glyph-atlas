#!/usr/bin/env python3
"""Cut a dictionary's headwords from a scan of an edition whose page breaks differ from the table's.

    uv run scripts/cut_stream_headwords.py guangyun-zecuntang jusong work/guangyun-jusong \
        --table cache/tshet-uinh-data --pdf cache/commons/jusong-guangyun \
        --fonts <serif CJK font>,cache/fonts/PlangothicP1-Regular.ttf,... \
        --report work/guangyun-jusong.report.json

Instead of requiring a page-number column for the target printing, this script reads the table as one
ordered stream of headwords across the book, locates each half-leaf's contiguous slice `[start, end)`
by finding the strongest monotonic chain of high-similarity font-anchor matches in the search window,
and then runs `glyph_atlas.tape` (`solve`, `posterior`, `unrivalled`) on that slice.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from glyph_atlas import align, guangyun, images, pianhai, tables, tape
from glyph_atlas.classify import Classifier
from glyph_atlas.detect import Detector
from glyph_atlas.importers.honkoku_data import canvas_page, canvases, fetch_manifest
from glyph_atlas.net import DownloadError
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

RUN = Path("models/align/runs/collection-v2.yaml")
SEGMENTATION = "stream-tape-v1"
POSTERIOR = 0.0
ALIKE = 0.0
FLOOR = 0.0
LEAD = 0.0
NEAR = 4
COST = 0.5
ANCHOR_HIT = 0.62
MIN_CHAIN = 4
MIN_CHAIN_SCORE = 0.8
MAX_STEP = 15
PAD = 8


@dataclass(frozen=True)
class StreamEntry:
    entry_id: str
    volume: str
    char: str
    gloss: int
    encoded: bool
    meta: dict


def read_stream(kind: str, table: Path, edition: str | None = None) -> list[StreamEntry]:
    """Read a headword table into one ordered list of `StreamEntry` records."""
    if kind == "guangyun":
        by_leaf = guangyun.read_entries(table)
        out: list[StreamEntry] = []
        for (vol, _leaf, _side), cols in sorted(by_leaf.items()):
            for _col, rows in sorted(cols.items()):
                for e in rows:
                    row = e.row
                    meta = {
                        "entry_id": e.entry_id,
                        "volume": vol,
                        "小韻號": row.get("小韻號", ""),
                        "反切": row.get("反切", ""),
                        "音韻地位": row.get("音韻地位", ""),
                    }
                    if e.corrected:
                        meta["standard_form"] = e.corrected
                    out.append(StreamEntry(
                        entry_id=e.entry_id,
                        volume=vol,
                        char=e.head.char,
                        gloss=e.head.gloss,
                        encoded=e.encoded,
                        meta=meta,
                    ))
        return out
    if kind == "pianhai":
        return [
            StreamEntry(
                entry_id=e.entry_id,
                volume=e.volume,
                char=e.char,
                gloss=e.gloss,
                encoded=e.encoded,
                meta={"entry_id": e.entry_id, **e.meta},
            )
            for e in pianhai.read_entries(table, edition=edition)
        ]
    if kind == "syp":
        tsv = table / "SYP.tsv" if table.is_dir() else table
        out = []
        header: list[str] | None = None
        for line in tsv.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if header is None:
                header = parts
                continue
            row = dict(zip(header, parts, strict=False))
            entry_id = row.get("SYID", "").strip()
            char = row.get("Entry", "").strip()
            if not entry_id or not char:
                continue
            m = re.match(r"v(\d+)#", row.get("SY_vol_radical", ""))
            vol = m.group(1) if m else "1"
            one = len(char) == 1
            cp = ord(char) if one else 0
            pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
            gloss = len(re.sub(r"[^\u3400-\u9FFF\uF900-\uFAFF\U00020000-\U0003FFFF]", "", row.get("SY_def", "")))
            out.append(StreamEntry(
                entry_id=entry_id,
                volume=vol,
                char=char,
                gloss=gloss,
                encoded=one and not pua,
                meta={
                    "entry_id": entry_id,
                    "volume": vol,
                    "vol_radical": row.get("SY_vol_radical", ""),
                    "radical": row.get("SY_radical", ""),
                },
            ))
        return out
    if kind == "kanripo":
        out = []
        files = sorted(table.glob("KR*_*.txt"))
        has_numbered = any(
            fp.stem.rsplit("_", 1)[-1].isdigit() and int(fp.stem.rsplit("_", 1)[-1]) > 0
            for fp in files
        )
        for fp in files:
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit():
                continue
            if int(m_vol) == 0 and has_numbered:
                continue
            vol = "1" if int(m_vol) == 0 else str(int(m_vol))
            lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines() if not ln.startswith("#") and not ln.startswith("<pb:")]
            body = "".join(lines).replace("¶", "").replace(")(", "")
            start_idx = body.find("○")
            if start_idx >= 0:
                body = body[start_idx:]
            pos = 0
            seq = 0
            pending: list[tuple[str, bool]] = []
            while pos < len(body):
                ch = body[pos]
                if ch == "○":
                    # Rhyme numbers (e.g. 二○冬, 十一○模) precede ○ and are not headwords.
                    pending.clear()
                    pos += 1
                elif ch == "(":
                    depth = 1
                    end = pos + 1
                    while end < len(body) and depth > 0:
                        if body[end] == "(":
                            depth += 1
                        elif body[end] == ")":
                            depth -= 1
                        end += 1
                    gloss_len = max(0, end - pos - 2)
                    if pending:
                        for k_i, (head, enc) in enumerate(pending):
                            seq += 1
                            out.append(StreamEntry(
                                entry_id=f"v{int(vol):02d}-{seq:05d}",
                                volume=vol,
                                char=head,
                                gloss=gloss_len if k_i == len(pending) - 1 else 0,
                                encoded=enc,
                                meta={"volume": vol, "seq": seq},
                            ))
                        pending.clear()
                    pos = end
                elif ch == "[":
                    depth = 1
                    end = pos + 1
                    while end < len(body) and depth > 0:
                        if body[end] == "[":
                            depth += 1
                        elif body[end] == "]":
                            depth -= 1
                        end += 1
                    pending.append((body[pos:end], False))
                    pos = end
                elif body.startswith("&KR", pos):
                    end = body.find(";", pos)
                    if end > pos:
                        pending.append((body[pos : end + 1], False))
                        pos = end + 1
                    else:
                        pos += 1
                else:
                    cp = ord(ch)
                    if (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF):
                        pending.append((ch, True))
                    pos += 1
        return out
    if kind == "kanripo-spaced":
        out = []
        tok = re.compile(r"^(&[A-Za-z0-9-]+;|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])\u3000{2,}(.*)")
        for fp in sorted(table.glob("KR*_*.txt")):
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit() or int(m_vol) == 0:
                continue
            vol = str(int(m_vol))
            seq = 0
            for ln in fp.read_text(encoding="utf-8").splitlines():
                m = tok.match(ln)
                if not m:
                    continue
                head = m.group(1)
                seq += 1
                out.append(StreamEntry(
                    entry_id=f"v{int(vol):02d}-{seq:05d}",
                    volume=vol,
                    char=head,
                    gloss=len(m.group(2).strip()),
                    encoded=len(head) == 1,
                    meta={"volume": vol, "seq": seq},
                ))
        return out
    if kind == "kanripo-kangxi":
        out = []
        kx_re = re.compile(
            r"(?:[\)\u3000\n]|^)(?:[一二三四五六七八九十廿卅]{1,3}\u3000*)?"
            r"(&[A-Za-z0-9-]+;|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])"
            r"(?:古文[^\(\n]{1,12}\u3000*)?"
            r"\((?:唐韻|廣韻|集韻|韻會|韻㑹|正韻|字彙|字彚|正字通|說文|玉篇|篇海|類篇|龍龕|海篇|五音|改併|切韻|俗|同|補|音|按|註|本|或|古)"
        )
        for fp in sorted(table.glob("KR*_*.txt")):
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit() or int(m_vol) <= 1:
                continue
            vol = str(int(m_vol))
            lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines() if not ln.startswith("#") and not ln.startswith("<pb:")]
            body = "\n".join(lines).replace("¶", "")
            for seq, m in enumerate(kx_re.finditer(body), start=1):
                head = m.group(1)
                out.append(StreamEntry(
                    entry_id=f"v{int(vol):02d}-{seq:05d}",
                    volume=vol,
                    char=head,
                    gloss=40,
                    encoded=len(head) == 1,
                    meta={"volume": vol, "seq": seq},
                ))
        return out
    raise SystemExit(f"unknown stream reader {kind!r}")


def document_of(source: dict, copy: dict, volume: str) -> Document:
    vol_cfg = next((v for v in copy.get("volumes", []) if isinstance(v, dict) and str(v["volume"]) == str(volume)), {})
    printing = vol_cfg.get("printing", copy.get("printing", source["printing"]))
    copy_dating = vol_cfg["dating"] if "dating" in vol_cfg else copy.get("dating", [])
    corpus = source.get("corpus", "guangyun")
    return Document(
        id=f"{corpus}-{copy['id']}:{volume}",
        title=f"{source['work']}{source['volumes'][volume]}（{printing}，{copy['of']}）",
        source_refs={source["id"]: source["volumes"][volume], "images": copy["repository"]},
        holder=copy["holder"],
        shelfmark=copy.get("shelfmark"),
        production="printed/woodblock",
        origin=copy.get("origin", "china"),
        genre=["dictionary"],
        text_register=Register(source["register"]),
        image_kind=copy["image_kind"],
        dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                for d in [*copy_dating, *source["dating"]]],
        image_rights=Rights(licence=Licence(copy["licence"]), holder=copy["holder"], attribution=copy["attribution"],
                            evidence=copy.get("licence_evidence", copy["repository"])),
        text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"], attribution=source["attribution"],
                           evidence=source["licence_evidence"]),
        meta={"volume": source["volumes"][volume], "edition": vol_cfg.get("title", copy["title"]), "copy": copy["id"]},
    )


def leaves(copy: dict, folder: Path | None, only: set[int] | None) -> Iterator[tuple[int, str, str | None, Image.Image | None]]:
    """Yield `(leaf_number, url, canvas_id, image)` in scan order."""
    if copy.get("kind") in ("ndl-iiif", "iiif-manifests"):
        if copy.get("kind") == "ndl-iiif":
            pids = [str(p) for p in copy["pids"]] if copy.get("pids") else [str(copy["pid"])]
            manifest_urls = [f"https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json" for pid in pids]
        else:
            manifest_urls = [str(u) for u in copy["manifests"]]
        cache = images.images_root()
        cached_rows = {r.url: r for r in images._read_index(cache) if r.superseded_by is None}
        index = 0
        for m_url in manifest_urls:
            local = None
            if "digital.archives.go.jp/api/iiif/" in m_url:
                nid = m_url.rstrip("/").split("/")[-2]
                cand = Path("cache/naj") / nid / "manifest.json"
                if cand.is_file():
                    local = json.loads(cand.read_text(encoding="utf-8"))
            manifest = local if local is not None else fetch_manifest(m_url)
            for canvas in canvases(manifest):
                index += 1
                if only is not None and index not in only:
                    continue
                if copy.get("kind") == "ndl-iiif":
                    canvas_id, url, _, _ = canvas_page(canvas)
                else:
                    canvas_id = canvas.get("@id")
                    url = canvas["images"][0]["resource"]["@id"]
                try:
                    row = cached_rows.get(url)
                    path = images._file_for(cache, row) if row is not None else None
                    if path is None or not path.is_file():
                        images.fetch(url)
                        path = images.path_for(url)
                    if path is None:
                        raise images.ImageError(f"cached image missing for {url}")
                    image = Image.open(path).convert("RGB")
                except (DownloadError, images.ImageError, OSError) as exc:
                    print(json.dumps({"leaf": index, "error": str(exc)}, ensure_ascii=False), flush=True)
                    yield index, url, canvas_id, None
                    continue
                yield index, url, canvas_id, image
        return
    if folder is None:
        raise SystemExit("--pdf is required for PDF copies")
    import pymupdf

    file_specs = copy["files"] if "files" in copy else [{"file": copy["file"], "sha1": copy.get("sha1")}]
    resolve = images.resolver()
    leaf_no = 0
    for spec in file_specs:
        fname = spec["file"] if isinstance(spec, dict) else spec
        expected_sha = spec.get("sha1") if isinstance(spec, dict) else None
        path = folder / fname
        if expected_sha and hashlib.sha1(path.read_bytes()).hexdigest() != expected_sha:
            raise SystemExit(f"{path} is not the file its source pins")
        with pymupdf.open(path) as document:
            for index in range(len(document)):
                leaf_no += 1
                if only is not None and leaf_no not in only:
                    continue
                embedded = document[index].get_images(full=True)
                if copy.get("kind") == "local-pdf":
                    url = f"{copy['repository']}#file={quote(fname)}&page={index + 1}"
                else:
                    url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname.replace(' ', '_'))}#page={index + 1}"
                if len(embedded) == 1:
                    data = document.extract_image(embedded[0][0])
                elif len(embedded) > 1:
                    pix = document[index].get_pixmap(dpi=150)
                    data = {"image": pix.tobytes("jpeg"), "ext": "jpg"}
                else:
                    continue
                if resolve(url) is None:
                    scratch = folder / f".{leaf_no}.{data['ext']}"
                    scratch.write_bytes(data["image"])
                    try:
                        images.register(scratch, url)
                    finally:
                        scratch.unlink(missing_ok=True)
                yield leaf_no, url, None, Image.open(io.BytesIO(data["image"])).convert("RGB")


def halves(image: Image.Image, boxes: list[Box], *, gutter_x: float | None = None) -> list[tuple[str, list[Box]]]:
    if image.width <= image.height:
        return [("single", boxes)]
    split = gutter_x if gutter_x is not None and 0.25 * image.width <= gutter_x <= 0.75 * image.width else image.width / 2
    return [
        ("right", [b for b in boxes if b.x + b.w / 2 > split]),
        ("left", [b for b in boxes if b.x + b.w / 2 <= split]),
    ]


def filter_boxes_by_layout(boxes: list[Box], page_layout, *, enlarge: int = 1, min_keep: int = 10) -> list[Box]:
    """Keep detections inside detected kyokaku inner areas, falling back to `boxes` if too few remain."""
    if not page_layout.has_border or not page_layout.inner_areas:
        return boxes
    kept: list[Box] = []
    for b in boxes:
        area = b.w * b.h
        if area <= 0:
            continue
        bx1, by1, bx2, by2 = b.x / enlarge, b.y / enlarge, (b.x + b.w) / enlarge, (b.y + b.h) / enlarge
        b_area = (bx2 - bx1) * (by2 - by1)
        if b_area <= 0:
            continue
        best = max(
            max(0.0, min(bx2, inner.x2) - max(bx1, inner.x))
            * max(0.0, min(by2, inner.y2) - max(by1, inner.y))
            / b_area
            for inner in page_layout.inner_areas
        )
        if best >= 0.5:
            kept.append(b)
    return kept if len(kept) >= min_keep else boxes


def native(box: Box, times: int) -> Box:
    x0, y0 = box.x // times, box.y // times
    x1, y1 = -(-(box.x + box.w) // times), -(-(box.y + box.h) // times)
    return Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0)


def locate(crops: np.ndarray, mat: np.ndarray, valid: np.ndarray, lo: int, hi: int) -> tuple[int, int, int, float] | None:
    """Find the strongest monotonic chain of font-anchor hits inside `stream[lo:hi]`."""
    if lo >= hi or len(crops) == 0:
        return None
    sub = mat[lo:hi]
    v = valid[lo:hi]
    sim = crops @ sub.T
    sim[:, ~v] = -1.0
    hits: list[tuple[int, int, float]] = []
    k = min(2, hi - lo)
    for j in range(len(crops)):
        if k == 1:
            top = [0]
        else:
            top = np.argpartition(sim[j], -k)[-k:]
        for off in top:
            val = float(sim[j, off])
            if val >= ANCHOR_HIT:
                hits.append((j, lo + int(off), val))
    if len(hits) < MIN_CHAIN:
        return None
    hits.sort()
    dp = [h[2] - 0.5 for h in hits]
    prev = [-1] * len(hits)
    for b_idx, (jb, ib, sb) in enumerate(hits):
        for a_idx in range(b_idx - 1, -1, -1):
            ja, ia, _ = hits[a_idx]
            if jb - ja > MAX_STEP:
                break
            if ja < jb and 0 < ib - ia <= MAX_STEP:
                cand = dp[a_idx] + (sb - 0.5)
                if cand > dp[b_idx]:
                    dp[b_idx] = cand
                    prev[b_idx] = a_idx
    best_end = int(np.argmax(dp))
    chain = []
    cur = best_end
    while cur != -1:
        chain.append(hits[cur])
        cur = prev[cur]
    chain.reverse()
    if len(chain) < MIN_CHAIN or dp[best_end] < MIN_CHAIN_SCORE:
        return None
    return chain[0][1], chain[-1][1] + 1, len(chain), float(dp[best_end])


def ordered(found: list[tuple[int, int, bool]]) -> set[int]:
    """Longest strictly increasing sequence of stream start positions among borne-out half-leaves."""
    tails: list[int] = []
    chain: dict[int, tuple[int, int | None]] = {}
    last_of: list[int] = []
    for index, start, good in found:
        if not good:
            continue
        at = bisect_left(tails, start)
        chain[index] = (start, last_of[at - 1] if at else None)
        if at == len(tails):
            tails.append(start)
            last_of.append(index)
        else:
            tails[at], last_of[at] = start, index
    kept: set[int] = set()
    index = last_of[-1] if last_of else None
    while index is not None:
        kept.add(index)
        index = chain[index][1]
    return kept


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("copy")
    parser.add_argument("output", type=Path)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--fonts", required=True)
    parser.add_argument("--reader", default="guangyun", help="stream reader name (default: guangyun)")
    parser.add_argument("--leaves", help="comma-separated page/frame numbers")
    parser.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                        help="use glyph-cutter kyokaku border and gutter layout gating (default: on)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    source = yaml.safe_load((SOURCES / f"{args.source}.yaml").read_text(encoding="utf-8"))
    copy = next((c for c in source["copies"] if c["id"] == args.copy), None)
    if copy is None:
        raise SystemExit(f"{args.source}.yaml lists no copy {args.copy!r}")
    stream = read_stream(args.reader, args.table, edition=copy.get("edition"))
    only = {int(n) for n in args.leaves.split(",")} if args.leaves else None

    run = align.load_run(RUN)
    detector = Detector(run.detector, score=run.score, nms=run.nms, providers=["CUDAExecutionProvider"])
    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    if classifier.features(Image.new("L", (64, 64), 255)) is None:
        raise SystemExit("the classifier export has no features")
    anchors = tape.Anchors(args.fonts.split(","), classifier.features)

    # Precompute font anchor matrix once for the entire stream.
    vecs = [anchors(e.char) if len(e.char) == 1 else None for e in stream]
    dim = next(v.shape[0] for v in vecs if v is not None)
    mat = np.zeros((len(stream), dim), dtype=np.float32)
    valid = np.zeros(len(stream), dtype=bool)
    for i, v in enumerate(vecs):
        if v is not None:
            mat[i] = v
            valid[i] = True

    enlarge = int(copy["enlarge"])
    top_cut = float(copy["top_cut"]) if copy.get("top_cut") else None
    bottom_cut = float(copy["bottom_cut"]) if copy.get("bottom_cut") else None
    heads = copy["heads"]
    rows_grid = copy["rows"]

    found: list[dict] = []
    last_end: int | None = None
    misses = 0

    pad = int(copy.get("pad", PAD))
    for leaf, url, canvas, image in leaves(copy, args.pdf, only):
        if image is None:
            found.append({"leaf": leaf, "side": "both", "url": url, "skipped": "download failed"})
            continue
        big = image if enlarge == 1 else image.resize((image.width * enlarge, image.height * enlarge), Image.Resampling.LANCZOS)
        boxes = [box for box, _ in detector.boxes_at(big, float(copy["scale"]))]
        gutter_x: float | None = None
        if args.layout:
            try:
                from glyph_atlas import layout_profile
                page_layout, _ = layout_profile.analyze_for_source(image, f"{args.source}-{args.copy}")
            except ImportError:
                page_layout = None
            if page_layout is not None:
                boxes = filter_boxes_by_layout(boxes, page_layout, enlarge=enlarge)
                if page_layout.is_spread and page_layout.gutter_box is not None:
                    gutter_x = page_layout.gutter_box.centre[0] * enlarge
        if top_cut is not None:
            lo_y = big.height * top_cut
            boxes = [b for b in boxes if b.y >= lo_y]
        if bottom_cut is not None:
            hi_y = big.height * bottom_cut
            boxes = [b for b in boxes if b.y + b.h <= hi_y]

        for side, part in halves(big, boxes, gutter_x=gutter_x):
            page = tape.half(part, *copy["pitch"])
            if page is None or len(page.candidates) < 10:
                found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "skipped": "no grid"})
                misses += 1
                continue
            page.candidates = tape.recut(big, page)
            crops = np.stack([classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for _, _, b in page.candidates])

            loc = None
            if last_end is not None and misses < 3:
                loc = locate(crops, mat, valid, max(0, last_end - 30), min(len(stream), last_end + 350))
            if loc is None and last_end is not None:
                loc = locate(crops, mat, valid, max(0, last_end - 30), min(len(stream), last_end + 2500))
            if loc is None:
                loc = locate(crops, mat, valid, 0, len(stream))

            if loc is None:
                found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "skipped": "no anchor chain"})
                misses += 1
                continue

            raw_s, raw_e, chain_len, chain_score = loc
            s = max(0, raw_s - pad)
            e = min(len(stream), raw_e + pad)
            slots = [
                tape.Slot(char=x.char if len(x.char) == 1 else None, gloss=x.gloss, entry=idx)
                for idx, x in enumerate(stream[s:e], s)
            ]
            alike = tape.similarity(slots, crops, anchors)
            best_cost, h_best, r_best = min(
                (tape.solve(slots, page, alike, h * page.pitch, r * page.pitch)[1] / len(slots), h, r)
                for h in heads
                for r in rows_grid
            )
            good = best_cost <= COST
            found.append({
                "leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size,
                "start": raw_s, "end": raw_e, "slice": (s, e), "chain": chain_len, "chain_score": round(chain_score, 2),
                "cost": float(best_cost), "head": h_best, "row": r_best, "page": page, "slots": slots, "alike": alike,
                "good": good,
            })
            if good:
                last_end = raw_e
                misses = 0
            else:
                misses += 1
            print(json.dumps({
                "leaf": leaf, "side": side, "span": [raw_s, raw_e], "chain": chain_len,
                "cost": round(best_cost, 2), "good": good,
            }), flush=True)

    in_order = ordered([(k, f["start"], f["good"]) for k, f in enumerate(found) if "start" in f])

    corpus = source.get("corpus", "guangyun")
    prefix = source.get("prefix", "gy")
    documents: dict[str, Document] = {}
    pages: dict[int, Page] = {}
    # Deduplicate overlapping margin entries by highest posterior * similarity.
    best_for_entry: dict[str, tuple[float, dict, tape.Slot, int, float, float]] = {}
    report = []

    for k, f in enumerate(found):
        row = {key: f[key] for key in ("leaf", "side", "skipped", "start", "end", "chain", "chain_score", "cost") if key in f}
        if k in in_order:
            slots = f["slots"]
            page = f["page"]
            alike = f["alike"]
            best_map, _ = tape.solve(slots, page, alike, f["head"] * page.pitch, f["row"] * page.pitch)
            post = tape.posterior(slots, page, alike, f["head"] * page.pitch, f["row"] * page.pitch)
            row["kept"] = 0
            for n, slot in enumerate(slots):
                j = best_map.get(n)
                if j is None:
                    continue
                if post[n, j] < POSTERIOR:
                    continue
                sim_val = 0.0 if np.isnan(alike[n, j]) else float(alike[n, j])
                if sim_val < FLOOR:
                    continue
                if sim_val < ALIKE and not tape.unrivalled(slots, alike, n, j, LEAD, NEAR):
                    continue
                entry = stream[slot.entry]
                score = float(post[n, j]) * sim_val
                prev_best = best_for_entry.get(entry.entry_id)
                if prev_best is None or score > prev_best[0]:
                    if prev_best is not None:
                        prev_best[6]["kept"] -= 1
                    best_for_entry[entry.entry_id] = (score, f, slot, j, float(post[n, j]), sim_val, row)
                    row["kept"] += 1
        else:
            row.setdefault("skipped", "page not borne out" if not f.get("good") else "out of order")
        report.append(row)

    lines: list[Line] = []
    units: list[Unit] = []
    for _, f, slot, j, chance, sim_val, _ in sorted(best_for_entry.values(), key=lambda x: x[2].entry):
        entry = stream[slot.entry]
        box = native(f["page"].candidates[j][2], enlarge)
        volume = entry.volume
        doc_id = f"{corpus}-{copy['id']}:{volume}"
        page_id = f"{corpus}-{copy['id']}:{f['leaf']}"
        if f["leaf"] in pages and pages[f["leaf"]].document_id != doc_id:
            continue
        documents.setdefault(volume, document_of(source, copy, volume))
        if f["leaf"] not in pages:
            pages[f["leaf"]] = Page(
                id=page_id, document_id=documents[volume].id, seq=f["leaf"] - 1, canvas=f.get("canvas"),
                image=f["url"], width=f["size"][0], height=f["size"][1], image_kind=copy["image_kind"],
                transcription={"source": source["id"], "entry": f"{f['start']}-{f['end']}", "revision": source["revision"]},
            )
        line_id = f"{prefix}-{copy['id']}:{entry.entry_id}"
        lines.append(Line(
            id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box,
            text_raw=entry.char, text=entry.char, match_method="stream-tape",
            match_confidence=float(min(chance, 1.0)),
            meta={"source": source["id"], "copy": copy["id"], "leaf": f["leaf"], "side": f["side"], **entry.meta},
        ))
        units.append(Unit(
            id=f"{line_id}:0", document_id=documents[volume].id, page_id=page_id, line_id=line_id, seq=0,
            box=box, text_source=entry.char,
            unicode=f"U+{ord(entry.char):04X}" if entry.encoded else None,
            classification=Classification.IDENTIFIED if entry.encoded else Classification.UNIDENTIFIED,
            script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
            upstream={"source": source["id"], "entry_id": entry.entry_id, "copy": copy["id"]},
            meta={"segmentation": SEGMENTATION, "posterior": round(chance, 4), "similarity": round(sim_val, 3),
                  "page_cost": round(float(f["cost"]), 3), "label": "table headword",
                  **({"standard_form": entry.meta["standard_form"]} if "standard_form" in entry.meta else {})},
        ))

    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_stream_headwords.py", *sys.argv[1:]])
    order = sorted(documents, key=lambda v: (len(v), v))
    tables.write(args.output / "documents.parquet", [documents[v] for v in order], Document)
    tables.write(args.output / "pages.parquet", [pages[leaf] for leaf in sorted(pages)], Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    totals = {
        "half_leaves": len(found),
        "used": len(in_order),
        "kept": len(units),
        "stream_headwords": len(stream),
        "skipped": dict(Counter(r["skipped"] for r in report if "skipped" in r)),
    }
    if args.report:
        fonts_sha = {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in args.fonts.split(",")}
        args.report.write_text(json.dumps({"totals": totals, "fonts": fonts_sha, "pages": report}, ensure_ascii=False, indent=1))
    print(json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
