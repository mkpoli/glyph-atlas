"""Review-preserving recut of unreviewed early crops using `glyph-cutter` v0.3.

Deactivates outside-page and giant blank garbage crops and tightens loose or
extreme-aspect-ratio unreviewed boxes via `Store.record_batch(..., role="model")`.
Every human-reviewed unit (`review != "machine"` or any `events.role == "reviewer"`
history) is strictly locked and never modified.

Usage:
    # Dry-run (default, read-only):
    uv run python scripts/recut_early_crops.py work/eap140 work/kyodokenkyu-pilot

    # Back up review.sqlite and apply model events:
    uv run python scripts/recut_early_crops.py work/eap140 --apply
"""

from __future__ import annotations

import argparse
import inspect
import json
import shutil
import sqlite3
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

import numpy as np
from glyph_cutter import cut, models, segment
from glyph_cutter.classify import Classifier
from glyph_cutter.detect import Detector
from glyph_cutter.schema import Box as CutterBox
from glyph_cutter.schema import Detection, PageLayout
from PIL import Image

from glyph_atlas import images, layout_profile
from glyph_atlas.review.store import STORE_NAME, ReviewRequest, Store
from glyph_atlas.schema import ReviewState, Unit

CLIENT_ID = "glyph-cutter-recut"
KEY_PREFIX = "recut-v03"


@dataclass
class DatasetStats:
    dataset: str
    pages_scanned: int = 0
    pages_missing_image: int = 0
    locked_reviewed: int = 0
    unreviewed_active: int = 0
    deactivated_outside: int = 0
    deactivated_blank: int = 0
    boxes_updated: int = 0
    unchanged: int = 0
    reviewed_active_before: int = 0
    reviewed_active_after: int = 0
    elapsed_s: float = 0.0
    backup_path: str | None = None


def _to_cutter_box(unit: Unit) -> CutterBox:
    b = unit.box
    return CutterBox(float(b.x), float(b.y), float(b.w), float(b.h))


def _aspect_ratio(box: CutterBox) -> float:
    if box.w <= 0 or box.h <= 0:
        return 999.0
    return max(box.w / box.h, box.h / box.w)


def _ink_stats(gray: np.ndarray, box: CutterBox) -> tuple[float, float]:
    """Return `(ink_density, ink_mass)` inside `box` using an adaptive local threshold."""
    h, w = gray.shape[:2]
    x1 = max(0, min(w, round(box.x)))
    y1 = max(0, min(h, round(box.y)))
    x2 = max(0, min(w, round(box.x2)))
    y2 = max(0, min(h, round(box.y2)))
    if x2 <= x1 or y2 <= y1:
        return 0.0, 0.0
    patch = gray[y1:y2, x1:x2]
    bg = float(np.percentile(patch, 85))
    thresh = max(30.0, bg - 35.0)
    ink = patch < thresh
    mass = float(ink.sum())
    return mass / float(patch.size), mass


def _clamp_int_box(box: CutterBox, width: int, height: int) -> tuple[int, int, int, int] | None:
    x1 = max(0, min(width - 1, round(box.x)))
    y1 = max(0, min(height - 1, round(box.y)))
    x2 = max(x1 + 1, min(width, round(box.x2)))
    y2 = max(y1 + 1, min(height, round(box.y2)))
    nw, nh = x2 - x1, y2 - y1
    if nw <= 0 or nh <= 0:
        return None
    return x1, y1, nw, nh


def _cut_page_with_style(dets, image: Image.Image, classifier, framing) -> tuple[list, str]:
    detect_style = getattr(segment, "detect_style", None)
    style = detect_style(dets) if callable(detect_style) else "auto"
    sig = inspect.signature(segment.cut_page)
    if "style" in sig.parameters:
        pieces = segment.cut_page(dets, image, classifier, framing, style=style)
    else:
        pieces = segment.cut_page(dets, image, classifier, framing)
    return pieces, style


def reviewer_event_targets(db_path: Path) -> set[str]:
    """Return every `target_id` with human review history (`events.role='reviewer'` or `cloudflare_imports`)."""
    if not db_path.exists():
        return set()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT DISTINCT target_id FROM events WHERE role = 'reviewer'").fetchall()
        targets = {r[0] for r in rows}
        has_cf = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'cloudflare_imports'"
        ).fetchone()
        if has_cf:
            cf_rows = conn.execute("SELECT DISTINCT target_id FROM cloudflare_imports").fetchall()
            targets.update(r[0] for r in cf_rows)
        return targets
    finally:
        conn.close()


def live_review_targets(reviews_json: Path | None) -> set[str]:
    """Return every `event.target_id` present in a live `/atlas/reviews.json` export."""
    if reviews_json is None or not reviews_json.exists():
        return set()
    data = json.loads(reviews_json.read_text(encoding="utf-8"))
    targets: set[str] = set()
    for row in data.get("reviews", []):
        ev = row.get("event") or {}
        tid = ev.get("target_id")
        if tid:
            targets.add(str(tid))
    return targets


def count_reviewed_active(db_path: Path) -> int:
    """Count active units whose `review` state is not `machine` directly from `review.sqlite`."""
    if not db_path.exists():
        return 0
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM units "
            "WHERE json_extract(data, '$.active') = 1 "
            "AND json_extract(data, '$.review') != 'machine'"
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def locked_unit_ids(units: list[Unit], reviewer_targets: set[str]) -> set[str]:
    """Units that must never be modified: human-reviewed state or reviewer event history."""
    return {
        u.id
        for u in units
        if u.review != ReviewState.MACHINE or u.id in reviewer_targets
    }


def plan_page_recuts(
    *,
    image: Image.Image,
    page_layout: PageLayout,
    pieces: list,
    style: str,
    units: list[Unit],
    locked_ids: set[str],
) -> tuple[list[ReviewRequest], dict[str, int]]:
    """Build `ReviewRequest` objects for unreviewed active units on one page.

    Returns `(requests, counts)` where `counts` tracks `locked_reviewed`,
    `unreviewed_active`, `deactivated_outside`, `deactivated_blank`,
    `boxes_updated`, and `unchanged`.
    """
    counts = {
        "locked_reviewed": 0,
        "unreviewed_active": 0,
        "deactivated_outside": 0,
        "deactivated_blank": 0,
        "boxes_updated": 0,
        "unchanged": 0,
    }
    active_units = [u for u in units if u.active and u.box is not None]
    if not active_units:
        return [], counts

    locked_active = [u for u in active_units if u.id in locked_ids]
    unreviewed_active = [u for u in active_units if u.id not in locked_ids]
    counts["locked_reviewed"] = len(locked_active)
    counts["unreviewed_active"] = len(unreviewed_active)
    if not unreviewed_active:
        return [], counts

    on_page_pieces = [
        p.box
        for p in pieces
        if p.box.area > 0 and layout_profile.classify_zone(page_layout, p.box) != "outside"
    ]
    piece_areas = [b.area for b in on_page_pieces if b.area > 0]
    if piece_areas:
        med_area = float(median(piece_areas))
    else:
        med_area = float(median(u.box.w * u.box.h for u in active_units))

    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    width, height = image.size

    # Track current boxes of all active units (so updated boxes never collide with neighbors).
    unit_boxes: dict[str, CutterBox] = {u.id: _to_cutter_box(u) for u in active_units}
    claimed_piece_indices: set[int] = set()
    requests: list[ReviewRequest] = []

    for u in unreviewed_active:
        ub = unit_boxes[u.id]
        zone = layout_profile.classify_zone(page_layout, ub)
        if zone == "outside":
            requests.append(
                ReviewRequest(
                    target_type="unit",
                    target_id=u.id,
                    field="active",
                    new=False,
                    client_id=CLIENT_ID,
                    idempotency_key=f"{KEY_PREFIX}:{u.id}:active",
                    evidence="glyph-cutter:v0.3:outside-page",
                )
            )
            counts["deactivated_outside"] += 1
            continue

        ink_dens_old, ink_mass_old = _ink_stats(gray, ub)
        if med_area > 0 and ub.area >= 6.0 * med_area and ink_dens_old < 0.08:
            requests.append(
                ReviewRequest(
                    target_type="unit",
                    target_id=u.id,
                    field="active",
                    new=False,
                    client_id=CLIENT_ID,
                    idempotency_key=f"{KEY_PREFIX}:{u.id}:active",
                    evidence="glyph-cutter:v0.3:blank-oversized",
                )
            )
            counts["deactivated_blank"] += 1
            continue

        # Find best overlapping on-page recut piece (by IoU, or by containment for clipped slivers).
        best_idx = -1
        best_iou = 0.0
        for idx, pb in enumerate(on_page_pieces):
            if idx in claimed_piece_indices:
                continue
            ov = ub.iou(pb)
            if ov > best_iou:
                best_iou = ov
                best_idx = idx

        ar_old = _aspect_ratio(ub)
        is_sliver = (med_area > 0 and ub.area < 0.35 * med_area) or ar_old > 2.2
        if best_idx < 0 and is_sliver:
            best_cov = 0.0
            for idx, pb in enumerate(on_page_pieces):
                if idx in claimed_piece_indices:
                    continue
                cov = ub.intersection(pb) / ub.area if ub.area > 0 else 0.0
                if cov > best_cov:
                    best_cov = cov
                    best_idx = idx
            best_iou = ub.iou(on_page_pieces[best_idx]) if best_idx >= 0 else 0.0

        if best_idx < 0 or best_iou >= 0.85:
            counts["unchanged"] += 1
            continue

        pb = on_page_pieces[best_idx]
        inter = ub.intersection(pb)
        pb_in_ub = inter / pb.area if pb.area > 0 else 0.0
        ub_in_pb = inter / ub.area if ub.area > 0 else 0.0
        sliver_match = (
            is_sliver
            and ub_in_pb >= 0.70
            and (med_area <= 0 or 0.25 * med_area <= pb.area <= 4.0 * med_area)
            and _aspect_ratio(pb) <= 2.5
        )
        if (
            best_iou < 0.35
            and not (best_iou >= 0.25 and max(pb_in_ub, ub_in_pb) >= 0.85)
            and not sliver_match
        ):
            counts["unchanged"] += 1
            continue
        # Avoid colliding with any other active unit (especially locked reviewed units).
        collides = any(
            other_id != u.id and pb.iou(other_box) >= 0.50
            for other_id, other_box in unit_boxes.items()
        )
        if collides:
            counts["unchanged"] += 1
            continue

        ink_dens_new, ink_mass_new = _ink_stats(gray, pb)
        ar_new = _aspect_ratio(pb)
        improves_ar = ar_old > 2.2 and ar_new < ar_old * 0.85
        improves_density = (
            ink_mass_old > 0
            and ink_dens_new > ink_dens_old * 1.10
            and ink_mass_new >= 0.75 * ink_mass_old
        )
        strips_loose_margin = (
            ink_mass_old > 0
            and ub.area >= 1.35 * pb.area
            and ink_mass_new >= 0.85 * ink_mass_old
        )
        recovers_clipped = (
            ink_mass_old > 0
            and ub_in_pb >= 0.70
            and ink_mass_new >= 1.20 * ink_mass_old
            and ink_dens_new >= 0.65 * ink_dens_old
        )
        recovers_sliver = (
            sliver_match
            and ink_dens_new >= 0.08
            and ink_mass_new >= max(1.35 * ink_mass_old, 20.0)
        )
        if not (improves_ar or improves_density or strips_loose_margin or recovers_clipped or recovers_sliver):
            counts["unchanged"] += 1
            continue

        clamped = _clamp_int_box(pb, width, height)
        if clamped is None or clamped == (u.box.x, u.box.y, u.box.w, u.box.h):
            counts["unchanged"] += 1
            continue

        nx, ny, nw, nh = clamped
        key_prefix = "recut-v04" if recovers_sliver and best_iou < 0.25 else KEY_PREFIX
        evidence = (
            f"glyph-cutter:v0.4:recover-sliver:{style}"
            if recovers_sliver and best_iou < 0.25
            else f"glyph-cutter:v0.3:recut-box:{style}"
        )
        requests.append(
            ReviewRequest(
                target_type="unit",
                target_id=u.id,
                field="box",
                new={"x": nx, "y": ny, "w": nw, "h": nh},
                client_id=CLIENT_ID,
                idempotency_key=f"{key_prefix}:{u.id}:box",
                evidence=evidence,
            )
        )
        claimed_piece_indices.add(best_idx)
        unit_boxes[u.id] = CutterBox(float(nx), float(ny), float(nw), float(nh))
        counts["boxes_updated"] += 1

    return requests, counts


def _active_unreviewed_page_ids(db_path: Path) -> list[str]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT DISTINCT page_id FROM units "
            "WHERE json_extract(data, '$.active') = 1 "
            "AND json_extract(data, '$.review') = 'machine' "
            "ORDER BY page_id"
        ).fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()


def _backup_sqlite(db_path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = db_path.with_name(f"{db_path.name}.bak-pre-recut-{stamp}")
    shutil.copy2(db_path, backup)
    return backup


def process_dataset(
    dataset: Path,
    *,
    image_root: Path,
    detector: Detector,
    classifier: Classifier,
    framing: cut.Logistic,
    apply: bool = False,
    limit_pages: int | None = None,
    extra_locked: set[str] | None = None,
    document_ids: set[str] | None = None,
) -> DatasetStats:
    t0 = time.monotonic()
    db_path = dataset / STORE_NAME
    stats = DatasetStats(dataset=str(dataset))
    stats.reviewed_active_before = count_reviewed_active(db_path)

    page_ids = _active_unreviewed_page_ids(db_path)
    if document_ids:
        page_ids = [
            pid
            for pid in page_ids
            if any(pid == d or pid.startswith(f"{d}:") for d in document_ids)
        ]
    if limit_pages is not None:
        page_ids = page_ids[:limit_pages]
    if not page_ids:
        stats.reviewed_active_after = stats.reviewed_active_before
        stats.elapsed_s = round(time.monotonic() - t0, 2)
        return stats

    rev_targets = reviewer_event_targets(db_path)
    if extra_locked:
        rev_targets |= extra_locked
    resolve = images.resolver(root=image_root)

    if apply:
        stats.backup_path = str(_backup_sqlite(db_path))
        store = Store(dataset)
    else:
        store = Store(dataset, readonly=True)

    pages = store.pages()

    # Group pages by document so book-level consensus_page_boxes can protect against lighting outliers.
    by_doc: dict[str, list[str]] = defaultdict(list)
    for pid in page_ids:
        page = pages.get(pid)
        doc_id = page.document_id if page is not None else pid.rsplit(":", 1)[0]
        by_doc[doc_id].append(pid)

    for doc_id, doc_pids in by_doc.items():
        resolved_paths: dict[str, Path] = {}
        raw_layouts: dict[str, PageLayout] = {}
        for pid in doc_pids:
            page = pages.get(pid)
            if page is None:
                stats.pages_missing_image += 1
                continue
            hit = resolve(page.image, page.sha256)
            if hit is None:
                stats.pages_missing_image += 1
                continue
            img_path = hit[0]
            resolved_paths[pid] = img_path
            with Image.open(img_path) as im:
                rgb = im.convert("RGB")
                lay, _ = layout_profile.analyze_for_source(rgb, pid)
                raw_layouts[pid] = lay

        layouts = layout_profile.consensus_page_boxes(raw_layouts) if len(raw_layouts) >= 5 else raw_layouts

        for pid, img_path in resolved_paths.items():
            units = store.units_of_page(pid)
            locked = locked_unit_ids(units, rev_targets)
            with Image.open(img_path) as im:
                rgb = im.convert("RGB")
                found = detector.boxes_sized(rgb)
                dets = [Detection(box=b, score=float(s)) for b, s in found]
                dets = [
                    d
                    for d in dets
                    if d.box.area > 0 and layout_profile.classify_zone(layouts[pid], d.box) != "outside"
                ]
                pieces, style = _cut_page_with_style(dets, rgb, classifier, framing)
                requests, counts = plan_page_recuts(
                    image=rgb,
                    page_layout=layouts[pid],
                    pieces=pieces,
                    style=style,
                    units=units,
                    locked_ids=locked,
                )

            stats.pages_scanned += 1
            stats.locked_reviewed += counts["locked_reviewed"]
            stats.unreviewed_active += counts["unreviewed_active"]
            stats.deactivated_outside += counts["deactivated_outside"]
            stats.deactivated_blank += counts["deactivated_blank"]
            stats.boxes_updated += counts["boxes_updated"]
            stats.unchanged += counts["unchanged"]

            if apply and requests:
                store.record_batch(requests, role="model")

    stats.reviewed_active_after = count_reviewed_active(db_path)
    if stats.reviewed_active_after != stats.reviewed_active_before:
        raise RuntimeError(
            f"{dataset}: reviewed active count changed "
            f"({stats.reviewed_active_before} -> {stats.reviewed_active_after})"
        )
    stats.elapsed_s = round(time.monotonic() - t0, 2)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="+", type=Path, help="Dataset directories containing review.sqlite")
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    parser.add_argument("--apply", action="store_true", help="Back up review.sqlite and record model events")
    parser.add_argument("--limit-pages", type=int, default=None)
    parser.add_argument(
        "--document-id",
        action="append",
        dest="document_ids",
        default=None,
        help="Optional document ID prefix filter (repeatable)",
    )
    parser.add_argument(
        "--reviews-json",
        type=Path,
        default=Path("work/form-reviews/reviews.json"),
        help="Optional live `/atlas/reviews.json` export whose target_ids are also locked (skipped if missing)",
    )
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    extra_locked = live_review_targets(args.reviews_json)
    doc_filter = set(args.document_ids) if args.document_ids else None
    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if args.device == "cuda" else ["CPUExecutionProvider"]
    model_dir = models.ensure()
    detector = Detector(model_dir / "detector.onnx", score=0.02, nms=0.2, providers=providers)
    classifier = Classifier(model_dir / "classifier.onnx", providers=providers)
    framing = cut.Logistic(model_dir / "frame.json")

    mode = "APPLY" if args.apply else "DRY-RUN"
    all_stats: list[DatasetStats] = []
    for ds in args.datasets:
        st = process_dataset(
            ds,
            image_root=args.image_root,
            detector=detector,
            classifier=classifier,
            framing=framing,
            apply=args.apply,
            limit_pages=args.limit_pages,
            extra_locked=extra_locked,
            document_ids=doc_filter,
        )
        all_stats.append(st)
        print(
            f"[{mode}] {st.dataset}: pages={st.pages_scanned} (missing={st.pages_missing_image}) "
            f"reviewed_locked={st.reviewed_active_before}->{st.reviewed_active_after} "
            f"unreviewed={st.unreviewed_active} "
            f"deactivated_outside={st.deactivated_outside} deactivated_blank={st.deactivated_blank} "
            f"boxes_updated={st.boxes_updated} unchanged={st.unchanged} ({st.elapsed_s}s)"
        )

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps([asdict(s) for s in all_stats], indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
