"""Unit tests for review-preserving early crop recutting (`scripts/recut_early_crops.py`)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from glyph_atlas import tables
from glyph_atlas.review.store import ReviewRequest, Store
from glyph_atlas.schema import Box, Document, Line, Page, ReviewState, Unit

gc_schema = pytest.importorskip("glyph_cutter.schema")
CutterBox = gc_schema.Box
PageLayout = gc_schema.PageLayout

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "recut_early_crops.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("recut_early_crops", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_unit(
    uid: str,
    box: tuple[int, int, int, int],
    *,
    review: ReviewState = ReviewState.MACHINE,
    active: bool = True,
    page_id: str = "doc:1",
    line_id: str = "doc:1:l0",
) -> Unit:
    x, y, w, h = box
    return Unit(
        id=uid,
        line_id=line_id,
        page_id=page_id,
        seq=0,
        box=Box(x=x, y=y, w=w, h=h),
        review=review,
        active=active,
    )


def _make_page_image() -> Image.Image:
    # 500x500 paper page (x=60..440, y=40..460) with dark scanner border outside.
    img = Image.new("RGB", (500, 500), (20, 20, 20))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 40, 440, 460], fill=(242, 238, 228))
    # Draw crisp dark glyph ink at (120..160, 120..160) inside a loose unit box (100..210, 110..170).
    draw.rectangle([120, 120, 160, 160], fill=(25, 25, 25))
    # Draw another glyph at (220..260, 120..160) for a locked reviewed neighbor.
    draw.rectangle([220, 120, 260, 160], fill=(25, 25, 25))
    return img


def _make_layout() -> PageLayout:
    return PageLayout(
        page_size=(500, 500),
        page_box=CutterBox(60.0, 40.0, 380.0, 420.0),
        inner_areas=(CutterBox(80.0, 60.0, 340.0, 380.0),),
        has_border=False,
    )


def test_plan_page_recuts_preserves_reviewed_and_fixes_unreviewed():
    mod = _load_module()
    img = _make_page_image()
    lay = _make_layout()

    units = [
        # 1. Reviewed outside-page unit -> MUST be locked and untouched.
        _make_unit("u:rev-outside", (5, 5, 35, 35), review=ReviewState.REVIEWED),
        # 2. Unreviewed outside-page ruler/scanner junk -> deactivate.
        _make_unit("u:unrev-outside", (5, 200, 40, 40), review=ReviewState.MACHINE),
        # 3. Unreviewed giant blank box (area = 200*220 = 44,000 >> 6 * 1,600) -> deactivate.
        _make_unit("u:unrev-blank", (100, 220, 200, 220), review=ReviewState.MACHINE),
        # 4. Unreviewed loose box around ink (100..200, 110..170) -> tighten to piece (118..162, 118..162).
        _make_unit("u:unrev-loose", (100, 110, 100, 60), review=ReviewState.MACHINE),
        # 5. Reviewed neighbor -> locked, untouched.
        _make_unit("u:rev-neighbor", (215, 115, 50, 50), review=ReviewState.ADJUDICATED),
    ]
    pieces = [
        SimpleNamespace(box=CutterBox(118.0, 118.0, 44.0, 44.0)),
        SimpleNamespace(box=CutterBox(218.0, 118.0, 44.0, 44.0)),
    ]

    locked = mod.locked_unit_ids(units, reviewer_targets=set())
    assert locked == {"u:rev-outside", "u:rev-neighbor"}

    reqs, counts = mod.plan_page_recuts(
        image=img,
        page_layout=lay,
        pieces=pieces,
        style="kai",
        units=units,
        locked_ids=locked,
    )

    by_id = {r.target_id: r for r in reqs}
    assert "u:rev-outside" not in by_id
    assert "u:rev-neighbor" not in by_id
    assert by_id["u:unrev-outside"].field == "active"
    assert by_id["u:unrev-outside"].new is False
    assert by_id["u:unrev-outside"].evidence == "glyph-cutter:v0.3:outside-page"

    assert by_id["u:unrev-blank"].field == "active"
    assert by_id["u:unrev-blank"].new is False
    assert by_id["u:unrev-blank"].evidence == "glyph-cutter:v0.3:blank-oversized"

    assert by_id["u:unrev-loose"].field == "box"
    assert by_id["u:unrev-loose"].new == {"x": 118, "y": 118, "w": 44, "h": 44}
    assert by_id["u:unrev-loose"].evidence == "glyph-cutter:v0.3:recut-box:kai"

    assert counts == {
        "locked_reviewed": 2,
        "unreviewed_active": 3,
        "deactivated_outside": 1,
        "deactivated_blank": 1,
        "boxes_updated": 1,
        "unchanged": 0,
    }


def test_store_apply_is_idempotent_and_preserves_reviewer_history(tmp_path: Path):
    mod = _load_module()
    ds = tmp_path / "ds"
    ds.mkdir()

    doc = Document(id="doc", source="test", title="Test")
    page = Page(id="doc:1", document_id="doc", seq=0, image="https://example.invalid/1.jpg", width=500, height=500)
    line = Line(id="doc:1:l0", page_id="doc:1", seq=0, box=Box(x=0, y=0, w=500, h=500), text_raw="一二", text="一二")
    u_rev = _make_unit("u:rev", (5, 5, 35, 35), review=ReviewState.REVIEWED)
    u_touched = _make_unit("u:touched", (5, 80, 35, 35), review=ReviewState.MACHINE)
    u_junk = _make_unit("u:junk", (5, 200, 40, 40), review=ReviewState.MACHINE)
    u_loose = _make_unit("u:loose", (100, 110, 100, 60), review=ReviewState.MACHINE)

    tables.write(ds / "documents.parquet", [doc], Document)
    tables.write(ds / "pages.parquet", [page], Page)
    tables.write(ds / "lines.parquet", [line], Line)
    tables.write(ds / "units.parquet", [u_rev, u_touched, u_junk, u_loose], Unit)

    store = Store(ds)
    # Record a reviewer event on `u:touched` (leaving review='machine') to verify event-based locking.
    store.record_batch(
        [ReviewRequest(target_type="unit", target_id="u:touched", field="unicode", new="一", client_id="human")],
        role="reviewer",
    )

    rev_targets = mod.reviewer_event_targets(ds / "review.sqlite")
    assert "u:touched" in rev_targets

    units = store.units_of_page("doc:1")
    locked = mod.locked_unit_ids(units, rev_targets)
    assert locked == {"u:rev", "u:touched"}

    reqs, _ = mod.plan_page_recuts(
        image=_make_page_image(),
        page_layout=_make_layout(),
        pieces=[SimpleNamespace(box=CutterBox(118.0, 118.0, 44.0, 44.0))],
        style="kai",
        units=units,
        locked_ids=locked,
    )
    assert {r.target_id for r in reqs} == {"u:junk", "u:loose"}

    # Apply once and verify state + model role + unchanged reviewed count.
    before = mod.count_reviewed_active(ds / "review.sqlite")
    first = store.record_batch(reqs, role="model")
    assert len(first) == 2
    assert mod.count_reviewed_active(ds / "review.sqlite") == before == 1

    updated = {u.id: u for u in store.units_of_page("doc:1")}
    assert updated["u:rev"].active is True
    assert updated["u:rev"].review == ReviewState.REVIEWED
    assert updated["u:touched"].active is True
    assert "u:junk" not in updated
    assert updated["u:loose"].box == Box(x=118, y=118, w=44, h=44)
    assert updated["u:loose"].review == ReviewState.MACHINE

    # Re-applying identical requests is idempotent (duplicate=True, no error).
    second = store.record_batch(reqs, role="model")
    assert all(r.get("duplicate") is True for r in second)


def test_live_review_targets_locks_exported_ids(tmp_path: Path):
    mod = _load_module()
    export = tmp_path / "reviews.json"
    export.write_text(
        '{"reviews": [{"event": {"target_id": "u:live-1", "new": "reviewed"}}, {"event": {"target_id": "u:live-2"}}]}',
        encoding="utf-8",
    )
    assert mod.live_review_targets(export) == {"u:live-1", "u:live-2"}
    assert mod.live_review_targets(tmp_path / "missing.json") == set()
    assert mod.live_review_targets(None) == set()


def test_plan_page_recuts_recovers_tiny_sliver_box():
    mod = _load_module()
    img = _make_page_image()
    lay = _make_layout()

    # Tiny 7x14 sliver inside the 44x44 ink glyph (IoU = 98 / 1936 = 0.05 << 0.25).
    units = [
        _make_unit("u:sliver", (130, 130, 7, 14), review=ReviewState.MACHINE),
        _make_unit("u:rev-sliver", (230, 130, 7, 14), review=ReviewState.REVIEWED),
    ]
    pieces = [
        SimpleNamespace(box=CutterBox(118.0, 118.0, 44.0, 44.0)),
        SimpleNamespace(box=CutterBox(218.0, 118.0, 44.0, 44.0)),
    ]
    locked = mod.locked_unit_ids(units, set())
    reqs, counts = mod.plan_page_recuts(
        image=img,
        page_layout=lay,
        pieces=pieces,
        style="cursive",
        units=units,
        locked_ids=locked,
    )
    assert len(reqs) == 1
    assert reqs[0].target_id == "u:sliver"
    assert reqs[0].field == "box"
    assert reqs[0].new == {"x": 118, "y": 118, "w": 44, "h": 44}
    assert reqs[0].evidence == "glyph-cutter:v0.4:recover-sliver:cursive"
    assert reqs[0].idempotency_key == "recut-v04:u:sliver:box"
    assert counts["boxes_updated"] == 1
    assert counts["locked_reviewed"] == 1
