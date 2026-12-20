"""Doubtful cuts for Quick review: pending crops whose box likely cuts the writing wrong.

A crop looks doubtful when its cropping differs from the reviewed crops that passed: ink runs across
the box edge on the page scan, the box sits off-centre or apart from its column, or the box is sized
unlike the rest of its book. Two logistic models are fitted on the reviewed collected crops of the
books scored: one on the box features and the scan's ink, one on box features alone for pages whose
scan could not be read. Features are normalised within each book, so a book's own scale and ink
density cancel.

`run` writes a marks file:

    {"method": "cut-doubt-v1", "books": [...],
     "suspects": {text id: {"p": probability, "reads_as": null, "label": label,
                            "box": {"x": x, "y": y, "w": w, "h": h}, "cut": cut}}, "reports": {...}}

`scripts/atlas3/quiz_marks.py --cuts` loads the marks as suspects of basis `cut`; a mark holds while
the crop keeps its label and box, and a crop cut again loses it (migration 0053). The command needs
numpy, Pillow and page scans fetched from the pages' IIIF services.
"""
from __future__ import annotations

import glob
import gzip
import io
import json
import math
import sqlite3
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

METHOD = "cut-doubt-v1"
FILE = "quiz-cuts.json"
#: The box's features from its page scan and its neighbours on the same page.
INK = ("fill", "lr", "tb", "edge", "cx", "cy", "side")
GEO = ("dx", "overlap", "near", "w", "h")
FULL = (*INK, *GEO)
#: The share of the reviewed bad cuts the mark keeps: the threshold is the score that catches this many
#: in cross-validation.
RECALL = 0.9
#: The widest page scan fetched, in pixels: a wider box feature reads the same at this scale.
WIDEST = 2400
HEADERS = {"User-Agent": "glyph-atlas-cut-suspects"}


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """The page's dark pixels by Otsu's threshold."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    p = hist / hist.sum()
    omega, mu = np.cumsum(p), np.cumsum(p * np.arange(256))
    between = (mu[-1] * omega - mu) ** 2 / np.maximum(omega * (1 - omega), 1e-12)
    return gray <= int(np.argmax(between))


def box_features(mask: np.ndarray, box: dict, sx: float = 1.0, sy: float = 1.0) -> dict | None:
    """A crop box's ink features on the page's ink mask: ink inside the box, ink crossing each edge,
    the ink's centre, and the ink just beside the box."""
    height, width = mask.shape
    x, y = round(box["x"] * sx), round(box["y"] * sy)
    w, h = max(2, round(box["w"] * sx)), max(2, round(box["h"] * sy))
    x0, y0, x1, y1 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    inside = mask[y0:y1, x0:x1]
    fill = float(inside.mean())

    def strip(a0: int, a1: int, b0: int, b1: int) -> np.ndarray:
        a0, a1, b0, b1 = max(0, a0), min(height, a1), max(0, b0), min(width, b1)
        return mask[a0:a1, b0:b1] if a1 > a0 and b1 > b0 else np.zeros((1, 1), bool)

    t = 2
    # Ink on both sides of each edge, as a fraction of that edge's length.
    left = float((strip(y0, y1, x0 - t, x0).any(1) & strip(y0, y1, x0, x0 + t).any(1)).mean())
    right = float((strip(y0, y1, x1 - t, x1).any(1) & strip(y0, y1, x1, x1 + t).any(1)).mean())
    top = float((strip(y0 - t, y0, x0, x1).any(0) & strip(y0, y0 + t, x0, x1).any(0)).mean())
    bottom = float((strip(y1 - t, y1, x0, x1).any(0) & strip(y1, y1 + t, x0, x1).any(0)).mean())
    ys, xs = np.nonzero(inside)
    if len(xs):
        cx = abs(float(xs.mean()) / (x1 - x0) - 0.5)
        cy = abs(float(ys.mean()) / (y1 - y0) - 0.5)
    else:
        cx = cy = 0.5
    # Ink beside the box (a quarter of its width out), against ink inside it.
    side = float((strip(y0, y1, x0 - w // 4, x0).sum() + strip(y0, y1, x1, x1 + w // 4).sum()) / max(1, inside.sum()))
    return {"fill": fill, "lr": max(left, right), "tb": max(top, bottom),
            "edge": left + right + top + bottom, "cx": cx, "cy": cy, "side": side}


def geometry(entries: Sequence[dict]) -> dict[int, dict]:
    """Geometric suspicion features of a page's crops, from its boxes alone: each crop against the
    other boxes on its page, {slot: feature dict}."""
    boxes = [(e["slot"], e["box"]) for e in entries if e.get("box") and not e.get("retired") and not e.get("withdrawn")]
    if len(boxes) < 3:
        return {}
    mw = float(np.median([b["w"] for _, b in boxes]))
    mh = float(np.median([b["h"] for _, b in boxes]))
    out: dict[int, dict] = {}
    for slot, b in boxes:
        cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        column, overlap = [], 0.0
        for other, o in boxes:
            if other == slot:
                continue
            ix = min(b["x"] + b["w"], o["x"] + o["w"]) - max(b["x"], o["x"])
            iy = min(b["y"] + b["h"], o["y"] + o["h"]) - max(b["y"], o["y"])
            if ix > 0 and iy > 0:
                overlap = max(overlap, ix * iy / min(b["w"] * b["h"], o["w"] * o["h"]))
            if ix > 0.5 * min(b["w"], o["w"]) or abs((o["x"] + o["w"] / 2) - cx) < 0.5 * mw:
                column.append(o)
        if len(column) < 2:
            # A box far off any column has no mates of its own; judge it against the column nearest
            # across the page, so its offset shows instead of reading as a box centred in nothing.
            others = [(other, o) for other, o in boxes if other != slot]
            if others:
                nearest = min(others, key=lambda pair: abs((pair[1]["x"] + pair[1]["w"] / 2) - cx))[1]
                ncx = nearest["x"] + nearest["w"] / 2
                column = [o for other, o in boxes if other != slot and abs((o["x"] + o["w"] / 2) - ncx) < 0.5 * mw]
        if column:
            ccx = float(np.median([o["x"] + o["w"] / 2 for o in column]))
            cw = float(np.median([o["w"] for o in column]))
            dx = abs(cx - ccx) / cw
            above = [cy - (o["y"] + o["h"] / 2) for o in column if o["y"] + o["h"] / 2 < cy]
            below = [(o["y"] + o["h"] / 2) - cy for o in column if o["y"] + o["h"] / 2 >= cy]
            pitch = float(np.median([o["h"] for o in column]))
            gaps = [g / pitch for g in (min(above) if above else None, min(below) if below else None) if g is not None]
            near = min(gaps) if gaps else 1.0
        else:
            dx, near = 0.0, 1.0
        out[slot] = {"dx": float(dx), "overlap": float(overlap), "near": float(near),
                     "w": float(abs(math.log(b["w"] / mw))), "h": float(abs(math.log(b["h"] / mh)))}
    return out


def page_features(entries: Sequence[dict], gray: np.ndarray | None, page: dict | None) -> dict[int, tuple[bool, dict]]:
    """Each boxed crop's features on a page: {slot: (scan read?, features)}. Geometry comes from the
    bundles' boxes; ink features need the page scan and the page's stated pixel size."""
    active = [e for e in entries if e.get("box") and not e.get("retired") and not e.get("withdrawn")]
    geo = geometry(entries)
    mask = scales = None
    if gray is not None and page and page.get("width") and page.get("height"):
        mask = ink_mask(gray)
        scales = (gray.shape[1] / page["width"], gray.shape[0] / page["height"])
    out = {}
    for e in active:
        f = dict(geo.get(e["slot"], {}))
        ink = box_features(mask, e["box"], *scales) if mask is not None and scales else None
        if ink:
            f.update(ink)
        out[e["slot"]] = (ink is not None, f)
    return out


def bundle(pages: Path, pid: int) -> dict | None:
    """The latest bundle of a page in the local copy's page bundles, or None."""
    files = glob.glob(str(Path(pages) / f"{pid}-*.json.gz"))
    if not files:
        return None
    latest = max(files, key=lambda p: int(Path(p).name.rsplit("-", 1)[1].split(".")[0]))
    return json.loads(gzip.decompress(Path(latest).read_bytes()))


def page_scan(pid: int, page: dict, scans: Path, widest: int = WIDEST) -> np.ndarray | None:
    """The page scan as grey pixels, fetched from its IIIF service once and cached under `scans`, or
    None when the page names no service or cannot be read."""
    service, width, height = page.get("service"), page.get("width"), page.get("height")
    if not service or not width or not height:
        return None
    path = Path(scans) / f"{pid}.jpg"
    if path.exists():
        try:
            return np.asarray(Image.open(path).convert("L"))
        except OSError:
            path.unlink(missing_ok=True)
    if not path.exists() or not path.stat().st_size:
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"{service.rstrip('/')}/full/{min(width, widest)},/0/default.jpg"
        try:
            request = urllib.request.Request(url, headers=HEADERS)
            data = urllib.request.urlopen(request, timeout=90).read()
            Image.open(io.BytesIO(data)).verify()
        except (OSError, ValueError):
            return None
        tmp = path.with_suffix(".jpg.part")
        tmp.write_bytes(data)
        tmp.replace(path)
    try:
        return np.asarray(Image.open(path).convert("L"))
    except OSError:
        return None


def book_ids(atlas: sqlite3.Connection, names: Sequence[str]) -> list[int]:
    """The integer ids of the named books, each a book key or an integer id."""
    found = set()
    for name in names:
        row = (atlas.execute("SELECT id FROM books WHERE id=?", (int(name),)).fetchone() if name.isdigit()
               else atlas.execute("SELECT id FROM books WHERE key=?", (name,)).fetchone())
        if row is None:
            raise ValueError(f"no book {name!r} in the local copy")
        found.add(row[0])
    return sorted(found)


def crops_meta(atlas: sqlite3.Connection, books: Sequence[int]) -> dict[int, tuple[int, str | None, int, int, int]]:
    """Each collected crop's book, label text, state, cut and quiz flag in the books."""
    marks = ",".join(map(str, books))
    out = {}
    for cid, book, text, state, cut, quiz in atlas.execute(
            f"""SELECT c.id, c.book, g.text, c.state, c.cut, c.quiz FROM crops c
                LEFT JOIN graphemes g ON g.id = c.char WHERE c.kind = 0 AND c.book IN ({marks})"""):
        out[cid] = (book, text, state, cut, quiz)
    return out


def labels(atlas: sqlite3.Connection, books: Sequence[int]) -> dict[int, bool]:
    """Each reviewed collected crop's verdict in the books: True a crop flagged for its cut, False one
    a reviewer confirmed (`checked`); crops not reviewed for the cut are left out."""
    marks = ",".join(map(str, books))
    row = atlas.execute("SELECT code FROM codes WHERE field='issue' AND key='crop'").fetchone()
    crop_issue = row[0] if row else None
    out = {cid: False for (cid,) in atlas.execute(
        f"SELECT id FROM crops WHERE kind=0 AND state=1 AND book IN ({marks})")}
    for cid, issue in atlas.execute(
            f"""SELECT c.id, (SELECT coalesce(e.kept_issue, e.issue) FROM events e WHERE e.crop=c.id
                              ORDER BY e.revision DESC, e.id DESC LIMIT 1)
                FROM crops c WHERE c.kind=0 AND c.state=2 AND c.book IN ({marks})"""):
        if crop_issue is not None and issue == crop_issue:
            out[cid] = True
    return out


def relative(rows: Sequence[tuple[int, int, bool, dict]]) -> dict[int, tuple[bool, dict]]:
    """Each crop's features against its own book's: (value - median) / spread, so a book's scale and
    ink density cancel. `rows` are (crop, book, scan read?, features); each feature is normalised over
    the crops of the book that hold it."""
    by: dict[int, list[tuple[int, bool, dict]]] = {}
    for cid, book, scan, f in rows:
        by.setdefault(book, []).append((cid, scan, f))
    out: dict[int, tuple[bool, dict]] = {}
    for items in by.values():
        stats = {}
        for key in FULL:
            xs = np.array([f[key] for _, _, f in items if key in f])
            if len(xs):
                med = float(np.median(xs))
                spread = float(np.median(np.abs(xs - med))) * 1.4826 or float(xs.std()) or 1.0
                stats[key] = (med, spread)
        for cid, scan, f in items:
            out[cid] = (scan, {k: (f[k] - stats[k][0]) / stats[k][1] for k in f if k in stats})
    return out


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def _fit(X: np.ndarray, y: np.ndarray, ridge: float = 1.0) -> tuple[np.ndarray, float]:
    """Logistic regression by Newton's method with balanced class weights: coefficient vector, intercept."""
    n, bad = len(y), float(y.sum())
    good = n - bad
    weight = np.where(y == 1, n / (2 * max(bad, 1.0)), n / (2 * max(good, 1.0)))
    beta, intercept = np.zeros(X.shape[1]), 0.0
    for _ in range(100):
        p = sigmoid(X @ beta + intercept)
        W = weight * p * (1 - p)
        gradient = X.T @ (weight * (p - y)) + ridge * beta
        hessian = (X * W[:, None]).T @ X + ridge * np.eye(X.shape[1])
        step = np.linalg.solve(hessian, gradient)
        shift = float(np.sum(weight * (p - y)) / max(float(np.sum(W)), 1e-9))
        beta -= step
        intercept -= shift
        if max(float(np.max(np.abs(step))), abs(shift)) < 1e-7:
            break
    return beta, float(intercept)


def roc_auc(y: np.ndarray, p: np.ndarray) -> float:
    pos, neg = p[y == 1], p[y == 0]
    return float(((pos[:, None] > neg[None, :]).sum() + 0.5 * (pos[:, None] == neg[None, :]).sum()) / (len(pos) * len(neg)))


def fit(rows: Sequence[tuple[dict, bool]], keys: Sequence[str], recall: float = RECALL, folds: int = 5) -> dict:
    """Fit a model on (features, bad cut?) rows, mark the score that keeps `recall` of the bad cuts in
    stratified cross-validation, and report the validation's figures."""
    X = np.array([[f.get(k, 0.0) for k in keys] for f, _ in rows], dtype=float)
    y = np.array([1 if bad else 0 for _, bad in rows], dtype=int)
    n, bad = len(y), int(y.sum())
    good = n - bad
    if not bad or not good:
        raise ValueError("need reviewed crops of both verdicts to fit a cut-doubt model")
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale[scale == 0] = 1.0
    Z = (X - mean) / scale
    k = min(folds, bad, good)
    if k < 2:
        raise ValueError("need at least two reviewed crops of each verdict to validate a cut-doubt model")
    fold = np.zeros(n, dtype=int)
    for cls in (0, 1):
        idx = np.flatnonzero(y == cls)
        for j, i in enumerate(idx):
            fold[i] = (j * k) // len(idx)
    prob = np.zeros(n)
    for f in range(k):
        train = fold != f
        beta, intercept = _fit(Z[train], y[train])
        prob[~train] = sigmoid(Z[~train] @ beta + intercept)
    mark = float(np.quantile(prob[y == 1], 1 - recall, method="lower"))
    beta, intercept = _fit(Z, y)
    marked = prob >= mark
    report = {"n": n, "bad": bad, "auc": round(roc_auc(y, prob), 3),
              "recall": round(float(marked[y == 1].mean()), 3), "marked": round(float(marked.mean()), 3),
              "precision": round(float(y[marked].mean()), 3)}
    return {"features": list(keys), "mean": mean.tolist(), "scale": scale.tolist(), "coef": beta.tolist(),
            "intercept": intercept, "mark": mark, "report": report}


def probability(model: dict, f: dict) -> float:
    x = (np.array([f.get(k, 0.0) for k in model["features"]]) - np.array(model["mean"])) / np.array(model["scale"])
    return float(sigmoid(x @ np.array(model["coef"]) + model["intercept"]))


def collect(atlas: sqlite3.Connection, books: Sequence[int], meta: dict, pages: Path, scans: Path, workers: int = 3,
            progress: Callable[[int, int], None] | None = None) -> dict[int, tuple[int, bool, dict, dict]]:
    """Read the books' page bundles and scans once: {crop: (book, scan read?, features, box)} for every
    collected crop with a box."""
    marks = ",".join(map(str, books))
    page_rows = atlas.execute(f"SELECT id, book FROM pages WHERE book IN ({marks})").fetchall()

    def read(item: tuple[int, int]) -> list:
        pid, book = item
        b = bundle(pages, pid)
        if not b:
            return []
        entries = b.get("crops") or []
        page = b.get("page") or {}
        gray = page_scan(pid, page, scans)
        feats = page_features(entries, gray, page if gray is not None else None)
        rows = []
        for e in entries:
            slot = e.get("slot")
            if slot not in feats or not e.get("box"):
                continue
            cid = (pid << 24) | slot
            if cid not in meta:
                continue
            scan, f = feats[slot]
            rows.append((cid, book, scan, f, {k: e["box"][k] for k in ("x", "y", "w", "h")}))
        return rows

    out: dict[int, tuple[int, bool, dict, dict]] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for n, rows in enumerate(pool.map(read, page_rows)):
            for cid, book, scan, f, box in rows:
                out[cid] = (book, scan, f, box)
            if progress:
                progress(n + 1, len(page_rows))
    return out


def text_ids(mirror: sqlite3.Connection, crops: Sequence[int], chunk: int = 900) -> dict[int, str]:
    """The text id of each crop id in the mirror."""
    found = {}
    for start in range(0, len(crops), chunk):
        part = crops[start:start + chunk]
        found.update({cid: text for cid, text in mirror.execute(
            f"SELECT id, text FROM ids WHERE id IN ({','.join('?' * len(part))})", part)})
    return found


def run(books: Sequence[str], atlas: Path, mirror: Path, pages: Path, scans: Path, workers: int = 3,
        recall: float = RECALL, progress: Callable[[int, int], None] | None = None) -> dict:
    """Fit the cut-doubt models on the reviewed crops of `books` and score their pending crops."""
    db = sqlite3.connect(f"file:{Path(atlas)}?mode=ro", uri=True)
    ids = book_ids(db, books)
    meta = crops_meta(db, ids)
    rows = collect(db, ids, meta, Path(pages), Path(scans), workers, progress)
    rel = relative([(cid, book, scan, f) for cid, (book, scan, f, _box) in rows.items()])
    known = {cid: bad for cid, bad in labels(db, ids).items() if cid in rel}

    def model(keys: Sequence[str], scans_only: bool = False) -> dict | None:
        part = [(f, bad) for cid, (scan, f) in rel.items()
                if (bad := known.get(cid)) is not None and (scan or not scans_only)]
        try:
            return fit(part, keys, recall)
        except ValueError:
            return None

    full, geo = model(FULL, scans_only=True), model(GEO)
    if full is None and geo is None:
        raise ValueError("these books lack reviewed crops of both verdicts (checked crops and crops flagged for their cut)")
    marks, scored = {}, 0
    for cid, (_book, label, state, cut, quiz) in meta.items():
        if state != 0 or not quiz or not label or cid not in rel:
            continue
        scan, f = rel[cid]
        use = full if scan and full is not None else geo
        p = probability(use, f)
        scored += 1
        if p >= use["mark"]:
            marks[cid] = {"p": round(p, 6), "reads_as": None, "label": label, "box": rows[cid][3], "cut": cut}
    ids_db = sqlite3.connect(f"file:{Path(mirror)}?mode=ro", uri=True)
    names = text_ids(ids_db, list(marks))
    suspects = {names[cid]: mark for cid, mark in marks.items() if cid in names}
    reviewed = {True: sum(known.values()), False: len(known) - sum(known.values())}
    return {"method": METHOD, "books": ids, "suspects": suspects,
            "reports": {"crops": len(rows), "reviewed": {"bad": reviewed[True], "good": reviewed[False]},
                        "scored": scored, "marked": len(suspects),
                        "full": full["report"] if full else None, "geometry": geo["report"] if geo else None}}
