"""Import historical Chinese woodblock pages from `ByteDance/AncientDoc` (CC0-1.0).

`ByteDance/AncientDoc` provides CC0-1.0 digitized woodblock spreads (primarily Harvard-Yenching
Library scans) across 14 classical categories alongside page-level OCR transcriptions in
`label.csv`. This importer downloads a chosen category (or all categories), detects character
boxes on GPU via `glyph_atlas.detect.Detector` (at 1.5× upscale with containment NMS, then a second pass
at a lower score that only fills the gaps and marks its cuts `detection_pass: 2`), classifies
each crop via `glyph_atlas.classify.Classifier`, and aligns the column-ordered detections to the
page's `label.csv` transcription via dynamic programming with `align-v1` character equivalence.

For a fresh corpus, --native-frame takes the page cutter’s frame.json and fills remaining column gaps
using native layout and adaptive scaling. Pass 3 leaves page text to the two earlier passes.

Every detected box is preserved under the keep-all-cuts policy (寧濫毋缺):
- Boxes that align cleanly to `label.csv` (or high-confidence classifier top-1 on simplified-OCR
  pages so Traditional woodblock glyphs are not mislabelled as Simplified) are emitted as
  `Classification.IDENTIFIED`.
- Unmatched boxes (e.g. running-title margins, folio numbers, or low-confidence cuts) are kept as
  unlabelled (`unicode=None`, `Classification.UNIDENTIFIED` / `AMBIGUOUS`).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from PIL import Image

from .. import images, refs, tables
from ..classify import Classifier
from ..context import reach
from ..detect import THIN, Detector, fill_empty, written
from ..page_cut import MARGIN
from ..schema import (
    Box,
    Classification,
    Confidence,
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
    UnitKind,
)
from .nom_ocr_data import is_standard_cjk
from .shadowscript import group_vertical_columns

DATASET_URL = "https://huggingface.co/datasets/ByteDance/AncientDoc"
HF_API_URL = "https://huggingface.co/api/datasets/ByteDance/AncientDoc"
PAGE_RE = re.compile(r"page_(\d+)\.png$")

SIMPLIFIED_MARKERS = frozenset("师国为书与义经传论说见长门马鸟鱼龙风车东来时")
TRADITIONAL_MARKERS = frozenset("師國爲書與義經傳論說見長門馬鳥魚龍風車東來時")


#: The classifier's summed probability over a text character's equivalents that confirms it.
ACCEPT_CLASSIFIER = 0.1
#: The score of a reading's best character that confirms a text character of the same grapheme.
ACCEPT_READING = 0.5
#: The classifier probability at which its top character, read the same by a reading, labels a cut
#: the page text does not confirm.
AGREE_CLASSIFIER = 0.5

#: The lowest score of a cut, and the score a second pass takes for a cut where the first left a gap.
#: Characters the detector sees score just under the first on some books (issue #1049).
DETECT = 0.02
DETECT_AGAIN = 0.016

#: Another image model's reading of one cut (han2ids beams resolved to characters), best first.
Reading = Sequence[tuple[str, float]]


@dataclass(frozen=True)
class AlignedBox:
    box: Box
    box_score: float
    unicode: str | None
    #: The page text's character for this cut, set only when an image reading confirms it.
    text_source: str | None
    match_prob: float | None
    aligned: bool
    top1_char: str | None
    top1_prob: float
    #: The text character the alignment placed on this cut, confirmed or not.
    aligned_text: str | None = None
    #: What the label rests on: `text` (page text confirmed by the image), `readers` (the classifier
    #: and the reading agree with no text to confirm), or None.
    basis: str | None = None
    reading: str | None = None
    #: 1 at DETECT, 2 at DETECT_AGAIN, 3 from native layout with a framing score.
    detection_pass: int = 1


def is_simplified_dominant(text: str) -> bool:
    """Return True if OCR text predominantly uses Simplified Chinese forms."""
    sc = sum(1 for ch in text if ch in SIMPLIFIED_MARKERS)
    tc = sum(1 for ch in text if ch in TRADITIONAL_MARKERS)
    return sc > tc and sc >= 3


def suppress_contained(
    boxes: Sequence[tuple[Box, float]],
    containment: float = 0.75,
) -> list[tuple[Box, float]]:
    """Drop smaller boxes mostly contained inside a larger detected box."""
    kept: list[tuple[Box, float]] = []
    for i, (bi, si) in enumerate(boxes):
        ai = bi.w * bi.h
        if ai <= 0:
            continue
        dropped = False
        for j, (bj, _) in enumerate(boxes):
            if i == j:
                continue
            aj = bj.w * bj.h
            if aj <= ai:
                continue
            ix1 = max(bi.x, bj.x)
            iy1 = max(bi.y, bj.y)
            ix2 = min(bi.x + bi.w, bj.x + bj.w)
            iy2 = min(bi.y + bi.h, bj.y + bj.h)
            if ix2 > ix1 and iy2 > iy1 and ((ix2 - ix1) * (iy2 - iy1)) / ai >= containment:
                dropped = True
                break
        if not dropped:
            kept.append((bi, si))
    return kept


def _unscaled(
    found: Sequence[tuple[Box, float]], scale: float, width: int, height: int
) -> list[tuple[Box, float]]:
    """Boxes of the page enlarged by `scale` as boxes of the page itself, without those under 4 px a side."""
    out: list[tuple[Box, float]] = []
    for b, sc in found:
        x1 = max(0, min(width - 1, round(b.x / scale)))
        y1 = max(0, min(height - 1, round(b.y / scale)))
        x2 = max(0, min(width, round((b.x + b.w) / scale)))
        y2 = max(0, min(height, round((b.y + b.h) / scale)))
        if x2 - x1 >= 4 and y2 - y1 >= 4:
            out.append((Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1), float(sc)))
    return out


def page_boxes(
    detector: Any, page: Image.Image, scale: float = 1.5
) -> tuple[list[tuple[Box, float]], list[tuple[Box, float]]]:
    """The page's cuts, found on the page enlarged by `scale`, and the cuts a second pass adds in their gaps."""
    width, height = page.size
    enlarged = (
        page.resize((round(width * scale), round(height * scale)), Image.Resampling.BICUBIC)
        if scale != 1.0
        else page
    )
    first, lower = (
        suppress_contained(_unscaled(found, scale, width, height))
        for found in detector.boxes_twice(enlarged, DETECT_AGAIN)
    )
    return first, fill_empty(page, first, lower)


def native_boxes(page: Image.Image, detector: Any, classifier: Any, framing: Any) -> list[tuple[Box, float]]:
    """Run the page cutter on native inner areas, sharing both loaded ONNX sessions.

    The score here is the probability of framing one character, not a detector score.
    """
    from glyph_cutter import layout, segment
    from glyph_cutter.bounds import snap_boxes
    from glyph_cutter.ink import ink_map

    pieces = segment.cut_inner_areas(page, detector, classifier, framing, layout.analyze(page))
    boxes = snap_boxes(ink_map(page, include_faint=True), [piece.box for piece in pieces])
    return [
        (Box(x=round(b.x), y=round(b.y), w=round(b.w), h=round(b.h)), piece.probability)
        for b, piece in zip(boxes, pieces, strict=True)
    ]


def native_gaps(
    page: Image.Image, standing: Sequence[Box], native: Sequence[tuple[Box, float]]
) -> list[tuple[Box, float]]:
    """Fill free places in established columns, including the margins in the overlap check."""
    if not standing or not native:
        return []

    occupied = np.zeros((page.height, page.width), dtype=bool)

    def window(b: Box) -> np.ndarray:
        left, top, right, bottom = reach(b.x, b.y, b.w, b.h, *page.size, MARGIN)
        return occupied[top:bottom, left:right]

    for box in standing:
        window(box)[:] = True

    def in_column(b: Box) -> bool:
        # Two nearby cells of similar width establish a column. Allow a short 一
        # between cells, but avoid horizontal rules beyond either end of the text.
        x, y = b.x + b.w / 2, b.y + b.h / 2
        centres = [
            s.y + s.h / 2
            for s in standing
            if s.x <= x <= s.x + s.w
            and s.w / 2 <= b.w <= 2 * s.w
            and b.h <= 1.5 * max(s.w, s.h)
            and abs(y - (s.y + s.h / 2)) <= 4 * max(s.w, s.h)
        ]
        return len(centres) >= 2 and (3 * b.h >= b.w or min(centres) < y < max(centres))

    candidates = [
        (b, score)
        for b, score in native
        if min(b.w, b.h) >= 4 and b.h <= THIN * b.w and not window(b).any() and in_column(b)
    ]
    candidates.sort(key=lambda item: item[1], reverse=True)
    ink = written(page, standing, [b for b, _ in candidates])
    taken = []
    for (box, score), holds in zip(candidates, ink, strict=True):
        area = window(box)
        if holds and not area.any():
            area[:] = True
            taken.append((box, score))
    return taken


def _grapheme(char: str | None) -> str | None:
    """The grapheme family a character is filed under, as the site files labels."""
    if not char:
        return None
    own = " ".join(refs.to_code_points(char))
    return refs.grapheme(own) or own


def reading_order(boxes: Sequence[Box]) -> list[int]:
    """Indices of `boxes` in reading order: vertical bands right to left, each top to bottom.

    A box joins the band its horizontal extent mostly overlaps, and a band never grows past 1.5 times
    the page's large-character width, so neighbouring columns stay apart. Within a band, a run of boxes
    narrower than the band is a two-line note (雙行小注): its right line is read before its left.
    """
    if not boxes:
        return []
    big = float(np.percentile([b.w for b in boxes], 90))
    bands: list[list[Any]] = []  # [x1, x2, indices]
    for i in sorted(range(len(boxes)), key=lambda k: boxes[k].x):
        b = boxes[i]
        joined = None
        for band in bands[-3:]:
            overlap = min(band[1], b.x + b.w) - max(band[0], b.x)
            if overlap >= 0.4 * b.w and max(band[1], b.x + b.w) - min(band[0], b.x) <= 1.5 * big:
                joined = band
        if joined is None:
            bands.append([b.x, b.x + b.w, [i]])
        else:
            joined[0] = min(joined[0], b.x)
            joined[1] = max(joined[1], b.x + b.w)
            joined[2].append(i)
    bands.sort(key=lambda band: -(band[0] + band[1]))

    order: list[int] = []
    for x1, x2, members in bands:
        centre = (x1 + x2) / 2
        members.sort(key=lambda k: boxes[k].y + boxes[k].h / 2)
        run: list[int] = []
        for k in [*members, None]:
            if k is not None and boxes[k].w < 0.7 * (x2 - x1):
                run.append(k)
                continue
            right = [r for r in run if boxes[r].x + boxes[r].w / 2 >= centre]
            left = [r for r in run if boxes[r].x + boxes[r].w / 2 < centre]
            # Two lines stand apart; a slanting column of ordinary characters only drifts.
            apart = (
                right
                and left
                and min(boxes[r].x + boxes[r].w / 2 for r in right)
                - max(boxes[r].x + boxes[r].w / 2 for r in left)
                >= 0.2 * (x2 - x1)
            )
            order.extend(right + left if apart else run)
            run = []
            if k is not None:
                order.append(k)
    return order


def _align(score: list[list[float]], gap: float) -> dict[int, int]:
    """Global alignment of rows (cuts) to columns (text characters): the column each matched row takes."""
    n = len(score)
    m = len(score[0]) if n else 0
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    bt = [[0] * (m + 1) for _ in range(n + 1)]  # 1 match, 2 skip a cut, 3 skip a character
    for i in range(1, n + 1):
        dp[i][0], bt[i][0] = i * gap, 2
    for j in range(1, m + 1):
        dp[0][j], bt[0][j] = j * gap, 3
    for i in range(1, n + 1):
        prev, cur, row, back = dp[i - 1], dp[i], score[i - 1], bt[i]
        for j in range(1, m + 1):
            a, s, c = prev[j - 1] + row[j - 1], prev[j] + gap, cur[j - 1] + gap
            if a >= s and a >= c:
                cur[j], back[j] = a, 1
            elif s >= c:
                cur[j], back[j] = s, 2
            else:
                cur[j], back[j] = c, 3
    pairs: dict[int, int] = {}
    i, j = n, m
    while i > 0 or j > 0:
        if bt[i][j] == 1:
            pairs[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif bt[i][j] == 2:
            i -= 1
        else:
            j -= 1
    return pairs


def _basic(char: str) -> bool:
    """Whether a character is in the basic CJK block or its compatibility-free extension A."""
    return len(char) == 1 and (0x4E00 <= ord(char) <= 0x9FFF or 0x3400 <= ord(char) <= 0x4DBF)


def _printed_form(
    text: str, t1: str | None, t1p: float, r1: str | None, r1p: float, simplified_page: bool
) -> str | None:
    """The character a cut is labelled with when the page text's `text` is taken for it.

    The text may be a simplified or otherwise normalised rendering of what the block prints. The
    reading (`r1`, from the glyph's structure) names the printed form when it is a variant of the text
    character in the basic blocks; the classifier's (`t1`) does when both readers agree on it, or on a
    simplified page. A simplified marker the image does not show in another form gives no label.
    """
    eq = refs.equivalents(text, "align-v1")
    same = _grapheme(text)
    if r1 and r1 != text and r1p >= ACCEPT_READING and _basic(r1) and (r1 in eq or _grapheme(r1) == same):
        return r1
    if t1 and t1 != text and t1 in eq and t1p >= AGREE_CLASSIFIER and (r1 == t1 or simplified_page):
        return t1
    if simplified_page and text in SIMPLIFIED_MARKERS:
        return None
    return text


def align_boxes_to_ocr(
    ordered_boxes: Sequence[tuple[Box, float]],
    probs: np.ndarray,
    classes: Sequence[str],
    ocr_text: str,
    *,
    readings: Sequence[Reading | None] | None = None,
    earlier: Sequence[str | None] | None = None,
    detection_passes: Sequence[int] | None = None,
    gap: float = -3.8,
    prob_floor: float = 1e-3,
    simp_clf_threshold: float = 0.65,
) -> list[AlignedBox]:
    """Align a page's cuts to its text and label each cut only where the image confirms it.

    The dataset's `OCR` field is not a faithful transcription: it often holds only part of a page,
    leaves out the two-line notes, and runs on with text from elsewhere in the work, repeated. A text
    character therefore labels a cut only when an image reading supports it: the classifier's summed
    probability over its equivalents reaches `ACCEPT_CLASSIFIER`, or the best character of the cut's
    `readings` entry (another model's reading, han2ids) is of its grapheme at `ACCEPT_READING`. A cut
    the text does not confirm is labelled when the classifier's top character and the reading's best
    agree on a grapheme; any other cut stays unlabelled, with the text character it was placed against
    kept in `aligned_text` only. `earlier` names, per cut, the text character an earlier alignment
    placed on it, taken when this alignment leaves the cut unconfirmed and one reader names it. A
    taken text character is written in the printed form the readers see (`_printed_form`). Cuts are
    aligned in `reading_order`, and the result follows `ordered_boxes`.
    """
    n = len(ordered_boxes)
    if n == 0:
        return []
    readings = list(readings) if readings is not None else [None] * n

    cls_to_idx: dict[str, int] = {}
    idx_to_char: dict[int, str] = {}
    for idx, name in enumerate(classes):
        if name.startswith("U+"):
            ch = chr(int(name.removeprefix("U+"), 16))
            cls_to_idx[ch] = idx
            idx_to_char[idx] = ch
    top_idx = np.argmax(probs, axis=1)
    top_p = probs[np.arange(n), top_idx]

    chars = [ch for ch in ocr_text if is_standard_cjk(ch)]
    simplified_page = is_simplified_dominant(ocr_text)
    equivalents = {ch: refs.equivalents(ch, "align-v1") for ch in set(chars)}
    graphemes = {ch: _grapheme(ch) for ch in set(chars)}

    def read_score(i: int, ch: str) -> float:
        reading = readings[i]
        if not reading:
            return 0.0
        g = graphemes.get(ch) or _grapheme(ch)
        return max((s for c, s in reading if _grapheme(c) == g), default=0.0)

    # A native gap may be a fragment or a rule. Keep it out of both the column
    # geometry and the page-text alignment. A later pair of image readings can label it.
    passes = list(detection_passes) if detection_passes is not None else [1] * n
    indices = [i for i, stage in enumerate(passes) if stage != 3]
    order = [indices[i] for i in reading_order([ordered_boxes[j][0] for j in indices])]
    clf_p = np.zeros((n, len(chars)), dtype=np.float32)
    for j, ch in enumerate(chars):
        idxs = [cls_to_idx[e] for e in equivalents[ch] if e in cls_to_idx]
        if idxs:
            clf_p[:, j] = probs[:, idxs].sum(axis=1)
    read_p = np.zeros_like(clf_p)
    for i in range(n):
        if readings[i]:
            for j, ch in enumerate(chars):
                read_p[i, j] = read_score(i, ch)
    evidence = np.maximum(clf_p, read_p)
    score = np.log(np.maximum(evidence[order], prob_floor)).tolist()
    placed = {order[a]: j for a, j in _align(score, gap).items()} if chars else {}

    results: list[AlignedBox] = []
    for i, (box, det) in enumerate(ordered_boxes):
        t1 = idx_to_char.get(int(top_idx[i]))
        t1p = float(top_p[i])
        reading = readings[i]
        r1, r1p = (reading[0][0], float(reading[0][1])) if reading else (None, 0.0)
        j = placed.get(i)
        ch = chars[j] if j is not None else None
        label: str | None = None
        basis: str | None = None
        prob: float | None = None
        source: str | None = None
        if ch is not None:
            confirmed = clf_p[i, j] >= ACCEPT_CLASSIFIER or (
                r1 is not None and _grapheme(r1) == graphemes[ch] and r1p >= ACCEPT_READING
            )
            if confirmed:
                prob, source = float(evidence[i, j]), ch
        old = earlier[i] if earlier is not None else None
        if (
            source is None
            and old
            and (
                (t1 and _grapheme(t1) == _grapheme(old) and t1p >= AGREE_CLASSIFIER)
                or (r1 and _grapheme(r1) == _grapheme(old) and r1p >= ACCEPT_READING)
            )
        ):
            prob, source = max(t1p, r1p), old
        if source is not None:
            label = _printed_form(source, t1, t1p, r1, r1p, simplified_page)
            basis = "text" if label else None
            source = source if label else None
        if label is None and t1 and r1 and _grapheme(t1) == _grapheme(r1) and t1p >= AGREE_CLASSIFIER:
            # The reading names the printed form by its structure, unless it is a rare form only an
            # IDS table offers, where the classifier's is taken.
            label, basis, prob = (r1 if _basic(r1) else t1), "readers", t1p
        results.append(
            AlignedBox(
                box=box,
                box_score=det,
                detection_pass=passes[i],
                unicode=f"U+{ord(label):04X}" if label and len(label) == 1 else None,
                text_source=source,
                match_prob=prob,
                aligned=basis is not None,
                top1_char=t1,
                top1_prob=t1p,
                aligned_text=ch,
                basis=basis,
                reading=r1,
            )
        )
    return results


def fetch_hf_file_map(cache_path: Path) -> dict[tuple[str, str], str]:
    """Fetch (and cache) the mapping from `(category, book+page_N.png)` to HF rfilename."""
    if cache_path.exists():
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(HF_API_URL, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    by_key: dict[tuple[str, str], str] = {}
    for sibling in data.get("siblings") or []:
        rf = str(sibling.get("rfilename") or "")
        if not rf.endswith(".png"):
            continue
        parts = rf.split("/")
        if len(parts) >= 3:
            cat, book, fname = parts[-3], parts[-2], parts[-1]
            by_key[(cat, book + fname)] = rf
    return by_key


def _unit(
    a: AlignedBox,
    *,
    unit_id: str,
    document_id: str,
    page_id: str,
    line_id: str,
    seq: int,
    source_id: str,
    book_name: str,
    page_no: int,
) -> Unit:
    """The unit an aligned cut becomes."""
    meta: dict[str, Any] = {
        "ancientdoc_book": book_name,
        "ancientdoc_page": page_no,
        "frame_score" if a.detection_pass == 3 else "det_score": round(a.box_score, 4),
    }
    if a.detection_pass > 1:
        meta["detection_pass"] = a.detection_pass
    if a.top1_char:
        meta["clf_top1"] = a.top1_char
        meta["clf_top1_p"] = round(a.top1_prob, 4)
    if a.reading:
        meta["reading_top1"] = a.reading
    if a.aligned_text and a.aligned_text != a.text_source:
        meta["aligned_text"] = a.aligned_text
    if a.basis:
        meta["label_basis"] = a.basis
    if a.unicode is not None:
        classification = Classification.IDENTIFIED
        script = refs.script_of(chr(int(a.unicode.removeprefix("U+"), 16)))
        if script is Script.UNKNOWN:
            script = Script.HAN
    else:
        meta["low_confidence"] = True
        classification = Classification.UNIDENTIFIED
        script = Script.HAN
    return Unit(
        id=unit_id,
        document_id=document_id,
        page_id=page_id,
        line_id=line_id,
        seq=seq,
        box=a.box,
        kind=UnitKind.CHAR,
        granularity="char",
        text_source=a.text_source,
        unicode=a.unicode,
        classification=classification,
        script=script,
        method="detect-align",
        confidence=Confidence(
            detection=None if a.detection_pass == 3 else a.box_score,
            segmentation=a.box_score if a.detection_pass == 3 else None,
            text=a.match_prob,
            model="detector+classifier+han2ids+ancientdoc-ocr"
            if a.basis == "readers" or a.reading
            else "detector+classifier+ancientdoc-ocr",
        ),
        review=ReviewState.MACHINE,
        upstream={"source": source_id, "book": book_name, "page": str(page_no)},
        active=True,
        meta=meta,
    )


def import_ancientdoc(
    label_csv: Path,
    source_yaml: Path,
    image_dir: Path,
    output_dir: Path,
    *,
    category: str | None = None,
    detector_onnx: Path = Path("models/detector/artifacts/detector.onnx"),
    classifier_onnx: Path = Path("models/classifier/artifacts/classifier.onnx"),
    scale: float = 1.5,
    native_frame: Path | None = None,
    cache_root: Path | None = None,
    register_images: bool = True,
    file_map: dict[tuple[str, str], str] | None = None,
    detector: Any | None = None,
    classifier: Any | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """Download, detect, classify, align, and write a ByteDance/AncientDoc category corpus."""
    framing = None
    if native_frame is not None:
        # Unit ids include column and character indices. Adding a cut can shift both.
        if (output_dir / "units.parquet").exists():
            raise FileExistsError(
                "Native layout requires a fresh output directory. Use --relabel for existing cuts."
            )
        from glyph_cutter.cut import Logistic

        framing = Logistic(native_frame)
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = str(source.get("prefix") or source_id)
    target_category = category or source.get("category")
    works_meta: dict[str, dict[str, Any]] = dict(source.get("works") or {})

    rights = Rights(
        licence=Licence(source.get("licence") or "CC0-1.0"),
        attribution=str(source.get("attribution") or "ByteDance/AncientDoc (CC0 1.0)"),
        url=DATASET_URL,
    )

    with label_csv.open(encoding="utf-8-sig", newline="") as f:
        all_rows = list(csv.DictReader(f))
    rows = [r for r in all_rows if not target_category or r.get("type") == target_category]
    if limit is not None:
        rows = rows[:limit]

    fmap = file_map if file_map is not None else fetch_hf_file_map(label_csv.parent / "hf_files.json")
    det = detector if detector is not None else Detector(detector_onnx, score=DETECT, nms=0.2)
    clf = classifier if classifier is not None else Classifier(classifier_onnx)

    rows_by_book: dict[str, list[tuple[int, dict[str, str], str]]] = defaultdict(list)
    for row in rows:
        name = str(row.get("name") or "")
        cat = str(row.get("type") or "")
        rf = fmap.get((cat, name))
        if not rf:
            continue
        m = PAGE_RE.search(name)
        page_no = int(m.group(1)) if m else 0
        book_name = name[: m.start()] if m else name
        rows_by_book[book_name].append((page_no, row, rf))

    documents: list[Document] = []
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    labelled = 0
    unlabelled = 0

    for book_name in sorted(rows_by_book):
        wmeta = works_meta.get(book_name, {})
        short_id = str(wmeta.get("short_id") or book_name)
        doc_id = f"{source_id}:{short_id}"
        title = str(wmeta.get("title") or f"{book_name}（AncientDoc）")

        doc_refs: dict[str, str] = {source_id: book_name, "dataset": DATASET_URL}
        if wmeta.get("hollis"):
            doc_refs["hollis"] = str(wmeta["hollis"])
        if wmeta.get("url"):
            doc_refs["catalogue"] = str(wmeta["url"])
        dating = [Dating(**entry) for entry in (wmeta.get("dating") or [])]
        work_rights = (
            rights.model_copy(update={"attribution": str(wmeta["attribution"])}) if wmeta.get("attribution") else rights
        )

        documents.append(
            Document(
                id=doc_id,
                title=title,
                source_refs=doc_refs,
                holder=str(wmeta.get("holder") or source.get("holder") or "Harvard-Yenching Library / ByteDance AncientDoc"),
                shelfmark=str(wmeta["shelfmark"]) if wmeta.get("shelfmark") else None,
                production=str(wmeta.get("production") or source.get("production") or "printed/woodblock"),
                origin=str(source.get("origin") or "china"),
                genre=list(wmeta.get("genre") or source.get("genre") or ["literature"]),
                text_register=Register(source.get("register") or "kanbun"),
                dating=dating,
                image_kind="flat-reproduction",
                image_rights=work_rights,
                text_rights=work_rights,
                meta={"ancientdoc_category": target_category or "", "ancientdoc_book": book_name},
            )
        )

        book_dir = image_dir / short_id
        book_dir.mkdir(parents=True, exist_ok=True)

        book_rows = sorted(rows_by_book[book_name], key=lambda item: item[0])
        for seq, (page_no, row, rf) in enumerate(book_rows):
            img_path = book_dir / f"p{page_no:04d}.jpg"
            page_url = f"{DATASET_URL}/resolve/main/{urllib.parse.quote(rf)}"
            if not img_path.exists():
                tmp_png = book_dir / f"p{page_no:04d}.png.tmp"
                for attempt in range(3):
                    try:
                        with urllib.request.urlopen(page_url, timeout=30) as resp:
                            tmp_png.write_bytes(resp.read())
                        break
                    except OSError:
                        if attempt == 2:
                            raise
                with Image.open(tmp_png) as im_src:
                    im_src.convert("RGB").save(img_path, format="JPEG", quality=92)
                tmp_png.unlink(missing_ok=True)

            with Image.open(img_path) as im_raw:
                im = im_raw.convert("RGB")
                iw, ih = im.size

            if register_images:
                images.register(img_path, page_url, root=cache_root, width=iw, height=ih)

            page_id = f"{source_id}:{short_id}:p{page_no:04d}"
            pages.append(
                Page(
                    id=page_id,
                    document_id=doc_id,
                    seq=seq,
                    canvas=None,
                    image=page_url,
                    width=iw,
                    height=ih,
                    image_kind="flat-reproduction",
                    meta={"ancientdoc_book": book_name, "ancientdoc_page": page_no},
                )
            )

            first, added = page_boxes(det, im, scale)
            kept = first + added
            passes = {b.iiif_region(): 2 for b, _ in added}
            if framing is not None and kept:
                native = native_boxes(im, det, clf, framing)
                gaps = native_gaps(im, [b for b, _ in kept], native)
                passes.update({b.iiif_region(): 3 for b, _ in gaps})
                kept.extend(gaps)
            if not kept:
                continue

            cols = group_vertical_columns([(sc, b) for b, sc in kept])
            ordered_boxes = [(b, sc) for col in cols for sc, b in col]
            crops = [im.crop((b.x, b.y, b.x + b.w, b.y + b.h)) for b, _ in ordered_boxes]
            probs = clf.probabilities_many(crops)
            aligned = align_boxes_to_ocr(
                ordered_boxes,
                probs,
                clf.classes,
                str(row.get("OCR") or ""),
                detection_passes=[passes.get(b.iiif_region(), 1) for b, _ in ordered_boxes],
            )

            # Re-slice aligned results back into their original columns
            cursor = 0
            for col_idx, col in enumerate(cols):
                col_aligned = aligned[cursor : cursor + len(col)]
                cursor += len(col)
                if not col_aligned:
                    continue
                lx1 = min(a.box.x for a in col_aligned)
                ly1 = min(a.box.y for a in col_aligned)
                lx2 = max(a.box.x + a.box.w for a in col_aligned)
                ly2 = max(a.box.y + a.box.h for a in col_aligned)
                line_id = f"{unit_prefix}:{short_id}:p{page_no:04d}:l{col_idx:03d}"
                line_text = "".join(a.text_source or "" for a in col_aligned)
                line_units: list[Unit] = []

                for char_idx, a in enumerate(col_aligned):
                    unit = _unit(
                        a,
                        unit_id=f"{line_id}:{char_idx}",
                        document_id=doc_id,
                        page_id=page_id,
                        line_id=line_id,
                        seq=char_idx,
                        source_id=source_id,
                        book_name=book_name,
                        page_no=page_no,
                    )
                    labelled += unit.unicode is not None
                    unlabelled += unit.unicode is None
                    line_units.append(unit)

                lines.append(
                    Line(
                        id=line_id,
                        page_id=page_id,
                        seq=col_idx,
                        box=Box(x=lx1, y=ly1, w=lx2 - lx1, h=ly2 - ly1),
                        vertical=True,
                        role="main",
                        text_raw=line_text,
                        text=line_text,
                        match_method="ancientdoc-align",
                        meta={"ancientdoc_book": book_name, "ancientdoc_page": page_no},
                    )
                )
                units.extend(line_units)

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", documents, Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {
        "documents": len(documents),
        "pages": len(pages),
        "lines": len(lines),
        "units": len(units),
        "labelled": labelled,
        "unlabelled": unlabelled,
    }


def read_readings(path: Path) -> dict[str, Reading]:
    """Readings by unit id from a JSONL file of `{"id": ..., "reads": [[character, score], ...]}`, best
    first: another image model's reading of each cut (han2ids beams resolved to characters)."""
    out: dict[str, Reading] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                out[row["id"]] = [(str(c), float(s)) for c, s in row["reads"]]
    return out


def _filed(u: Unit) -> str | None:
    """The character the corpus export files a unit under: its label, else its source text."""
    return chr(int(u.unicode.removeprefix("U+"), 16)) if u.unicode else u.text_source


def _earlier_text(u: Unit) -> str | None:
    """The page-text character an earlier alignment placed on a unit, confirmed or not. A label the
    readers gave is not page text and is not offered again."""
    return u.text_source or u.meta.get("aligned_text")


def relabel_ancientdoc(
    work_dir: Path,
    label_csv: Path,
    source_yaml: Path,
    image_dir: Path,
    *,
    readings: dict[str, Reading] | None = None,
    classifier_onnx: Path = Path("models/classifier/artifacts/classifier.onnx"),
    classifier: Any | None = None,
) -> dict[str, int]:
    """Label an imported corpus again from its own cuts, keeping every unit id, box and line.

    Each page's cuts are classified again and aligned to its text with `align_boxes_to_ocr`, with
    `readings` (by unit id) as the second image reading. `units.parquet` and `lines.parquet` in
    `work_dir` are rewritten in place.
    """
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    category = source.get("category")
    with label_csv.open(encoding="utf-8-sig", newline="") as f:
        text_by_name = {
            r["name"]: str(r.get("OCR") or "") for r in csv.DictReader(f) if r.get("type") == category
        }
    clf = classifier if classifier is not None else Classifier(classifier_onnx)
    readings = readings or {}

    units = tables.read(work_dir / "units.parquet", Unit)
    lines = tables.read(work_dir / "lines.parquet", Line)
    by_page: dict[str, list[Unit]] = defaultdict(list)
    for u in units:
        by_page[u.page_id or ""].append(u)

    relabelled: dict[str, Unit] = {}
    stats = {"units": len(units), "text": 0, "readers": 0, "unlabelled": 0, "changed": 0}
    for page_units in by_page.values():
        page_units.sort(key=lambda u: (u.line_id or "", u.seq or 0))
        book_name = str(page_units[0].meta["ancientdoc_book"])
        page_no = int(page_units[0].meta["ancientdoc_page"])
        short_id = (page_units[0].document_id or "").split(":", 1)[1]
        with Image.open(image_dir / short_id / f"p{page_no:04d}.jpg") as im_raw:
            im = im_raw.convert("RGB")
        boxes = [
            (u.box, float(u.meta.get("frame_score", u.meta.get("det_score", u.confidence.detection or 0.0))))
            for u in page_units
        ]
        probs = clf.probabilities_many([im.crop((b.x, b.y, b.x + b.w, b.y + b.h)) for b, _ in boxes])
        aligned = align_boxes_to_ocr(
            boxes,
            probs,
            clf.classes,
            text_by_name.get(f"{book_name}page_{page_no}.png", ""),
            readings=[readings.get(u.id) for u in page_units],
            earlier=[_earlier_text(u) for u in page_units],
            detection_passes=[int(u.meta.get("detection_pass", 1)) for u in page_units],
        )
        for u, a in zip(page_units, aligned, strict=True):
            new = _unit(
                a,
                unit_id=u.id,
                document_id=u.document_id or "",
                page_id=u.page_id or "",
                line_id=u.line_id or "",
                seq=u.seq or 0,
                source_id=source_id,
                book_name=book_name,
                page_no=page_no,
            )
            relabelled[u.id] = new
            stats[a.basis or "unlabelled"] += 1
            stats["changed"] += _filed(new) != _filed(u)

    new_units = [relabelled[u.id] for u in units]
    texts: dict[str, str] = defaultdict(str)
    for u in sorted(new_units, key=lambda u: (u.line_id or "", u.seq or 0)):
        texts[u.line_id or ""] += u.text_source or ""
    new_lines = [ln.model_copy(update={"text_raw": texts[ln.id], "text": texts[ln.id]}) for ln in lines]
    tables.write(work_dir / "units.parquet", new_units, Unit)
    tables.write(work_dir / "lines.parquet", new_lines, Line)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a ByteDance/AncientDoc category corpus.")
    parser.add_argument("--label-csv", type=Path, default=Path("cache/ancientdoc/label.csv"))
    parser.add_argument("--source-yaml", type=Path, required=True)
    parser.add_argument("--image-dir", type=Path, default=Path("cache/ancientdoc/pages"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--category", type=str, default=None)
    parser.add_argument("--scale", type=float, default=1.5)
    parser.add_argument(
        "--native-frame",
        type=Path,
        metavar="FRAME_JSON",
        help="new imports only: fill clear column gaps with the native page cutter using its frame.json",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-register", action="store_true")
    parser.add_argument(
        "--relabel",
        action="store_true",
        help="label the corpus already in --output-dir again from its own cuts, keeping every unit id",
    )
    parser.add_argument(
        "--readings",
        type=Path,
        default=None,
        help='JSONL of {"id", "reads": [[character, score], ...]}: a second image reading per cut',
    )
    args = parser.parse_args(argv)
    if args.relabel and args.native_frame is not None:
        parser.error("--native-frame cannot be used with --relabel")
    if args.relabel:
        stats = relabel_ancientdoc(
            args.output_dir,
            args.label_csv,
            args.source_yaml,
            args.image_dir,
            readings=read_readings(args.readings) if args.readings else None,
        )
    else:
        stats = import_ancientdoc(
            label_csv=args.label_csv,
            source_yaml=args.source_yaml,
            image_dir=args.image_dir,
            output_dir=args.output_dir,
            category=args.category,
            scale=args.scale,
            native_frame=args.native_frame,
            register_images=not args.no_register,
            limit=args.limit,
        )
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
