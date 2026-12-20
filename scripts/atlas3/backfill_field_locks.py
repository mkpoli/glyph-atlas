"""Reconstruct field-level human locks from the reviews already recorded on the site.

    python3 scripts/atlas3/backfill_field_locks.py [<atlas.sqlite>]
    python3 scripts/atlas3/backfill_field_locks.py [<atlas.sqlite>] --apply
    python3 scripts/atlas3/backfill_field_locks.py [<atlas.sqlite>] --sql locks.sql

The first form is a dry run and writes nothing. `--apply` writes the proposed locks into the given
SQLite copy; `--sql` writes D1 INSERT statements for a database with migration 0054 applied. A
re-run never replaces a lock that is already present.

Evidence comes from standing human review events, human redrawn boxes, form decisions, and claims.
Events reversed by an undo are left out. Negative verdicts are not locks: the automated guard reads
the flagged state and effective form issues. An actor whose role cannot be established is treated
as non-human and listed in the report; `--human-actor NAME` includes one explicitly.

Locks are anchored to the crop's current cut, except a pending redraw, which names the cut it will
settle into. A bbox redraw is accepted only when the current published box (or the pending review
box) agrees with the human box. Grapheme, form and style evidence is accepted only when it still
names the crop's current effective value.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from glyph_atlas.field_locks import (
    AUDIT_TABLE,
    FIELD_NAMES,
    LOCK_TABLE,
    Field,
    FieldLock,
    LockAction,
    encode_lock_value,
    insert_lock,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ATLAS3_DIR", ROOT / "work" / "atlas-v3"))
DEFAULT_DATABASE = HERE / "out" / "atlas.sqlite"

FIELD_ORDER = (Field.BBOX, Field.GRAPHEME, Field.FORM, Field.STYLE)
PAGE = 1 << 24

# Event kinds (codes 0001 and 0003): match, wrong, unsure, seen, hard, undo, flag, cut, published,
# style. Only the kinds that can carry a field judgement are read.
MATCH, WRONG, UNSURE, FLAG, STYLE = 0, 1, 2, 6, 9

# Actor keys with an established machine role. Anything else without an account/legacy/reviewer
# identity is ambiguous and reported rather than turned into a human lock.
MACHINE_KEYS = frozenset({"publish", "system", "model", "models", "import", "imports", "auto",
                          "dict-gloss", "dict-gloss-llm"})
MACHINE_PREFIXES = ("source:", "model:", "models:", "run:", "import:", "import/", "deploy-check-",
                    "ocr-", "cutter-", "glyph-style", "dict-")
UUID = re.compile(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$", re.IGNORECASE)


def actor_kind(key: str | None, via: str | None = None, **_: Any) -> str:
    """`human`, `machine` or `ambiguous` for an actor key as the site records it."""
    if not key:
        return "ambiguous"
    if via == "publish" or key in MACHINE_KEYS or key.startswith(MACHINE_PREFIXES):
        return "machine"
    if via in ("account", "legacy") or key.startswith("reviewer-") or UUID.fullmatch(key):
        return "human"
    return "ambiguous"


def iso_ms(value: str | float | None) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def grapheme_text(value: str) -> str:
    """A claim's code point sequence (`U+60A4`) as the characters the crop row names."""
    if not value.startswith("U+"):
        return value
    try:
        return "".join(chr(int(part.removeprefix("U+"), 16)) for part in value.split()
                       if part.startswith("U+"))
    except ValueError:
        return value


def box_dict(box: tuple[int, int, int, int]) -> dict[str, int]:
    x, y, w, h = box
    return {"x": x, "y": y, "w": w, "h": h}


def box_tuple(value: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(value, dict):
        return None
    try:
        box = tuple(round(float(value[key])) for key in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if box[2] <= 0 or box[3] <= 0:
        return None
    return box  # type: ignore[return-value]


def sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def table_exists(db: sqlite3.Connection, table: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


@dataclass(frozen=True)
class Evidence:
    value: str
    cut: int
    revision: int
    actor: str
    submission: str | None
    at: int
    source: str


@dataclass
class Report:
    database: Path
    pages: Path | None
    crops: int
    has_schema: bool
    existing: dict[Field, int] = field(default_factory=dict)
    legacy: dict[Field, int] = field(default_factory=dict)
    proposed: list[FieldLock] = field(default_factory=list)
    proposed_by_field: dict[Field, int] = field(default_factory=dict)
    already_locked: int = 0
    applied: int = 0
    sql_written: Path | None = None
    skipped: Counter[str] = field(default_factory=Counter)
    ambiguous: Counter[str] = field(default_factory=Counter)
    evidence: Counter[str] = field(default_factory=Counter)

    def proposed_for(self, field: Field) -> int:
        return self.proposed_by_field.get(field, 0)


@dataclass(frozen=True)
class RawGrapheme:
    gid: int
    cut: int
    actor: str
    submission: str | None
    at: int


@dataclass(frozen=True)
class RawStyle:
    code: int
    cut: int
    actor: str
    submission: str | None
    at: int


@dataclass(frozen=True)
class RawBox:
    box: tuple[int, int, int, int]
    cut: int
    actor: str
    submission: str | None
    at: int
    event: int


@dataclass(frozen=True)
class CropInfo:
    cut: int
    revision: int
    char: int | None
    char_text: str | None
    style_code: int | None
    style_key: str | None


class PageBoxes:
    """Read a crop's current box from the local page bundle, when the bundle is available."""

    def __init__(self, db: sqlite3.Connection, directory: Path | None):
        self.directory = directory
        self.revs = {row[0]: row[1] for row in db.execute("SELECT id,rev FROM pages")}
        self.cache: dict[tuple[int, int], dict[int, Any]] = {}

    def box(self, crop: int) -> tuple[int, int, int, int] | None:
        if self.directory is None:
            return None
        page, slot = divmod(crop, PAGE)
        rev = self.revs.get(page)
        if rev is None:
            return None
        key = (page, rev)
        if key not in self.cache:
            path = self.directory / f"{page}-{rev}.json.gz"
            if not path.is_file():
                self.cache[key] = {}
                return None
            try:
                body = json.loads(gzip.decompress(path.read_bytes()))
            except (OSError, ValueError):
                self.cache[key] = {}
                return None
            self.cache[key] = {entry.get("slot"): entry for entry in body.get("crops", [])
                               if entry.get("slot") is not None}
        entry = self.cache[key].get(slot)
        if not entry or entry.get("retired"):
            return None
        found = box_tuple(entry.get("box")) or box_tuple(entry.get("crop_box"))
        return found


def classify_actor(key: str | None, via: str | None, explicit_human: set[str],
                   ambiguous: Counter[str]) -> str:
    kind = actor_kind(key, via)
    if kind == "ambiguous" and key in explicit_human:
        return "human"
    if kind == "ambiguous":
        ambiguous[key or "(missing actor)"] += 1
    return kind


def load_crops(db: sqlite3.Connection, ids: set[int]) -> dict[int, CropInfo]:
    found: dict[int, CropInfo] = {}
    ordered = sorted(ids)
    for start in range(0, len(ordered), 400):
        chunk = ordered[start:start + 400]
        marks = ",".join("?" * len(chunk))
        rows = db.execute(
            f"""SELECT c.id,c.cut,c.revision,c.char,g.text,k.key
                FROM crops c LEFT JOIN graphemes g ON g.id=c.char
                LEFT JOIN codes k ON k.field='style' AND k.code=c.style
                WHERE c.id IN ({marks})""",
            chunk,
        ).fetchall()
        for r in rows:
            found[r[0]] = CropInfo(cut=r[1], revision=r[2], char=r[3], char_text=r[4],
                                   style_code=None, style_key=r[5])
    return found


def backfill(
    db: sqlite3.Connection,
    *,
    database: Path = DEFAULT_DATABASE,
    pages: Path | None = None,
    explicit_human: set[str] | frozenset[str] = frozenset(),
) -> Report:
    """Read the evidence and return the locks it supports, without writing anything."""
    explicit = set(explicit_human)
    db.row_factory = sqlite3.Row
    crops_total = int(db.execute("SELECT count(*) FROM crops").fetchone()[0])
    has_schema = table_exists(db, LOCK_TABLE) and {
        "bbox_run", "grapheme_run", "form_run", "style_run",
    } <= columns(db, "crops")
    report = Report(database=database, pages=pages, crops=crops_total, has_schema=has_schema)

    existing_keys: set[tuple[int, int]] = set()
    if table_exists(db, LOCK_TABLE):
        existing_counts: Counter[int] = Counter()
        for r in db.execute(
                f"SELECT l.crop,l.field FROM {LOCK_TABLE} l JOIN crops c ON c.id=l.crop"):
            existing_keys.add((int(r[0]), int(r[1])))
            existing_counts[int(r[1])] += 1
        for field in FIELD_ORDER:
            report.existing[field] = existing_counts[int(field)]
    else:
        for field in FIELD_ORDER:
            report.existing[field] = 0
    for field in FIELD_ORDER:
        if has_schema:
            col = f"{FIELD_NAMES[field]}_run"
            report.legacy[field] = int(db.execute(
                f"SELECT count(*) FROM crops WHERE {col} IS NULL").fetchone()[0])
        else:
            report.legacy[field] = crops_total

    graphemes = {r[0]: r[1] for r in db.execute("SELECT id,text FROM graphemes")}
    style_codes = {r[0]: r[1] for r in db.execute(
        "SELECT code,key FROM codes WHERE field='style'")}

    candidates: dict[tuple[int, Field], list[Evidence]] = defaultdict(list)

    def add(crop: int, field: Field, evidence: Evidence) -> None:
        candidates[(crop, field)].append(evidence)
        report.evidence[f"{FIELD_NAMES[field]}:{evidence.source}"] += 1

    # --- Standing human review events and redrawn boxes ------------------------------------------
    actors = {row["id"]: (row["key"], row["via"], row["user"])
              for row in db.execute("SELECT id,key,via,user FROM actors")}
    actors_by_key = {key: via for key, via, _ in actors.values() if key}

    def classify_key(key: str | None, *, weight: int = 1) -> str:
        kind = actor_kind(key, actors_by_key.get(key))
        if kind == "ambiguous" and key in explicit:
            return "human"
        if kind == "ambiguous" and weight:
            report.ambiguous[key or "(missing actor)"] += weight
        return kind

    review_grapheme: dict[int, RawGrapheme | None] = {}
    review_style: dict[int, RawStyle | None] = {}
    review_bbox: dict[int, RawBox] = {}
    grapheme_clear: dict[int, int] = {}
    style_clear: dict[int, int] = {}
    human_events = 0
    event_rows = db.execute(
        """SELECT e.id,e.crop,e.revision,e.cut,e.kind,e.label,e.named,e.style,e.x,e.y,e.w,e.h,
                  e.actor,e.submission,e.at,a.key AS actor_key,a.via AS actor_via,a.user AS actor_user,
                  s.key AS submission_key
           FROM events e LEFT JOIN actors a ON a.id=e.actor
           LEFT JOIN submissions s ON s.id=e.submission
           WHERE e.actor<>0 AND e.kind IN (0,1,2,6,9)
             AND NOT EXISTS (SELECT 1 FROM events u WHERE u.reverses=e.id)
           ORDER BY e.crop,e.revision,e.id"""
    ).fetchall()
    for r in event_rows:
        kind = int(r["kind"])
        actor_key, actor_via = r["actor_key"], r["actor_via"]
        if actor_key is None:
            ident = actors.get(r["actor"])
            if ident is None:
                actor_key = f"actor:{r['actor']}"
            else:
                actor_key, actor_via, _actor_user = ident
        if classify_actor(actor_key, actor_via, explicit, report.ambiguous) != "human":
            continue
        human_events += 1
        crop = int(r["crop"])
        submission = r["submission_key"] or (str(r["submission"]) if r["submission"] else None)
        if kind in (MATCH, WRONG, UNSURE, FLAG):
            gid = r["named"] if kind == WRONG else (r["label"] if r["label"] is not None else r["named"])
            if kind in (MATCH, WRONG) and gid is not None and not (kind == WRONG and r["named"] is None):
                review_grapheme[crop] = RawGrapheme(int(gid), int(r["cut"]), actor_key,
                                                   submission, int(r["at"]))
            else:
                review_grapheme[crop] = None
                grapheme_clear[crop] = max(grapheme_clear.get(crop, -1), int(r["at"]))
        elif kind == STYLE:
            if r["style"] is not None:
                review_style[crop] = RawStyle(int(r["style"]), int(r["cut"]), actor_key,
                                             submission, int(r["at"]))
            else:
                review_style[crop] = None
                style_clear[crop] = max(style_clear.get(crop, -1), int(r["at"]))
        box = box_tuple({"x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]})
        if box is not None:
            review_bbox[crop] = RawBox(box, int(r["cut"]), actor_key, submission,
                                       int(r["at"]), int(r["id"]))
    report.evidence["review_events"] = human_events

    # --- Human form decisions against the effective forms row ------------------------------------
    fg_cols = columns(db, "form_glyphs")
    fc_cols = columns(db, "form_clusters")
    fd_cols = columns(db, "form_decisions")
    glyph_style_col = "g.style" if "style" in fg_cols else "NULL"
    cluster_style_col = "fc.style" if "style" in fc_cols else "NULL"
    decision_style_col = "d.style" if "style" in fd_cols else "NULL"
    cluster_decision_style_col = "cf.style" if "style" in fd_cols else "NULL"
    fd_cluster_style_col = "fd.style" if "style" in fd_cols else "NULL"
    decision_counts = db.execute(
        "SELECT actor,count(*) AS n FROM form_decisions GROUP BY actor").fetchall()
    human_form_actors: set[str] = set()
    for r in decision_counts:
        kind = classify_key(r["actor"], weight=int(r["n"]))
        if kind == "human":
            human_form_actors.add(r["actor"])
    glyph_rows = db.execute(
        f"""SELECT g.crop AS crop,g.form AS form,g.issue AS issue,g.character AS character,
                   g.decision AS decision,g.carried AS carried,{glyph_style_col} AS glyph_style,
                   d.actor AS decision_actor,d.at AS decision_at,d.id AS decision_id,
                   {decision_style_col} AS decision_style,
                   c.cut AS cut,c.revision AS revision,c.char AS char_id,
                   gr.text AS char_text,c.style AS crop_style_code,k.key AS style_key,
                   fc.form AS cluster_form,fc.issue AS cluster_issue,fc.character AS cluster_character,
                   {cluster_style_col} AS cluster_style,fc.decision AS cluster_decision,
                   cf.actor AS cluster_actor,cf.at AS cluster_at,cf.id AS cluster_decision_id,
                   {cluster_decision_style_col} AS cluster_decision_style
            FROM form_glyphs g
            JOIN crops c ON c.id=g.crop
            LEFT JOIN form_decisions d ON d.id=g.decision
            LEFT JOIN graphemes gr ON gr.id=c.char
            LEFT JOIN codes k ON k.field='style' AND k.code=c.style
            LEFT JOIN form_clusters fc ON fc.id=COALESCE(g.cluster,c.cluster)
            LEFT JOIN form_decisions cf ON cf.id=fc.decision"""
    ).fetchall()
    for r in glyph_rows:
        crop = int(r["crop"])
        decision_actor = r["decision_actor"]
        decision_kind = (classify_key(decision_actor, weight=0) if decision_actor is not None
                         else "ambiguous")
        decision_at = iso_ms(r["decision_at"])
        if decision_kind == "human":
            report.evidence["form_glyph_rows"] += 1
            if r["form"] is not None and r["issue"] is None:
                add(crop, Field.FORM, Evidence(
                    encode_lock_value(r["form"]), int(r["cut"]), int(r["revision"]),
                    decision_actor, f"form:{r['decision_id']}", decision_at, "form_decision"))
            if r["character"] is not None and r["character"] == r["char_text"]:
                add(crop, Field.GRAPHEME, Evidence(
                    encode_lock_value(r["char_text"]), int(r["cut"]), int(r["revision"]),
                    decision_actor, f"form:{r['decision_id']}", decision_at, "form_decision"))
            if r["glyph_style"] is not None and r["decision_style"] is not None:
                if r["style_key"] == r["glyph_style"]:
                    add(crop, Field.STYLE, Evidence(
                        encode_lock_value(r["glyph_style"]), int(r["cut"]), int(r["revision"]),
                        decision_actor, f"form:{r['decision_id']}", decision_at, "form_decision"))
                else:
                    report.skipped["style:form_decision_not_effective"] += 1
        if r["glyph_style"] is None and r["cluster_style"] is not None and r["cluster_decision_style"] is not None:
            cluster_actor = r["cluster_actor"]
            if cluster_actor is not None:
                cluster_kind = classify_key(cluster_actor, weight=0)
                if cluster_kind == "human":
                    if r["style_key"] == r["cluster_style"]:
                        add(crop, Field.STYLE, Evidence(
                            encode_lock_value(r["cluster_style"]), int(r["cut"]),
                            int(r["revision"]), cluster_actor,
                            f"form:{r['cluster_decision_id']}", iso_ms(r["cluster_at"]),
                            "form_decision"))
                    else:
                        report.skipped["style:form_decision_not_effective"] += 1
    if human_form_actors:
        actors_sql = ",".join("?" * len(human_form_actors))
        cluster_rows = db.execute(
            f"""SELECT c.id AS crop,c.cut AS cut,c.revision AS revision,
                       gr.text AS char_text,k.key AS style_key,
                       fc.form AS form,fc.issue AS issue,fc.character AS character,
                       {cluster_style_col} AS cluster_style,fc.decision AS decision,
                       fd.actor AS actor,fd.at AS decision_at,fd.id AS decision_id,
                       {fd_cluster_style_col} AS decision_style
                FROM form_clusters fc JOIN form_decisions fd ON fd.id=fc.decision
                JOIN crops c ON c.cluster=fc.id
                LEFT JOIN graphemes gr ON gr.id=c.char
                LEFT JOIN codes k ON k.field='style' AND k.code=c.style
                WHERE fc.decision IS NOT NULL AND fd.actor IN ({actors_sql})
                  AND NOT EXISTS (SELECT 1 FROM form_glyphs g WHERE g.crop=c.id)""",
            sorted(human_form_actors),
        ).fetchall()
        for r in cluster_rows:
            crop = int(r["crop"])
            at = iso_ms(r["decision_at"])
            report.evidence["form_cluster_rows"] += 1
            if r["form"] is not None and r["issue"] is None:
                add(crop, Field.FORM, Evidence(
                    encode_lock_value(r["form"]), int(r["cut"]), int(r["revision"]),
                    r["actor"], f"form:{r['decision_id']}", at, "form_decision"))
            if r["character"] is not None and r["character"] == r["char_text"]:
                add(crop, Field.GRAPHEME, Evidence(
                    encode_lock_value(r["char_text"]), int(r["cut"]), int(r["revision"]),
                    r["actor"], f"form:{r['decision_id']}", at, "form_decision"))
            if r["cluster_style"] is not None and r["decision_style"] is not None:
                if r["style_key"] == r["cluster_style"]:
                    add(crop, Field.STYLE, Evidence(
                        encode_lock_value(r["cluster_style"]), int(r["cut"]), int(r["revision"]),
                        r["actor"], f"form:{r['decision_id']}", at, "form_decision"))
                else:
                    report.skipped["style:form_decision_not_effective"] += 1
    else:
        report.evidence["form_cluster_rows"] = 0

    # --- Human claims in the assertion ledger ----------------------------------------------------
    form_text_cache: dict[str, str | None] = {}

    def form_text(form_id: str) -> str | None:
        if form_id not in form_text_cache:
            try:
                row = db.execute(
                    "SELECT r.value FROM forms f JOIN representations r ON r.id=f.anchor WHERE f.id=?",
                    (form_id,)).fetchone()
                form_text_cache[form_id] = row[0] if row else None
            except sqlite3.OperationalError:
                form_text_cache[form_id] = None
        return form_text_cache[form_id]

    claim_rows = db.execute(
        """SELECT cc.subject AS subject,cc.predicate AS predicate,cc.crop AS crop,cc.cut AS cut,
                  cc.status AS status,cc.object AS object,cc.supporting AS supporting,cc.claims AS claims,cc.at AS at,
                  c.cut AS crop_cut,c.revision AS revision,gr.text AS char_text,
                  (rv.x IS NOT NULL) AS has_pending_box,
                  CASE WHEN fg.crop IS NOT NULL THEN 1 ELSE 0 END AS has_row,
                  fg.form AS glyph_form,fc.form AS cluster_form
           FROM current_claims cc JOIN crops c ON c.id=cc.crop
           LEFT JOIN reviews rv ON rv.crop=c.id
           LEFT JOIN graphemes gr ON gr.id=c.char
           LEFT JOIN form_glyphs fg ON fg.crop=c.id
           LEFT JOIN form_clusters fc ON fc.id=COALESCE(fg.cluster,c.cluster)
           WHERE cc.predicate IN ('has_form','has_grapheme') AND cc.crop IS NOT NULL"""
    ).fetchall()
    for r in claim_rows:
        if r["status"] == "rejected":
            continue
        try:
            claims = json.loads(r["claims"])
        except (TypeError, ValueError):
            claims = []
        try:
            supporting_ids = set(json.loads(r["supporting"] or "[]"))
        except (TypeError, ValueError):
            supporting_ids = set()
        standing = [c for c in claims if isinstance(c, dict) and c.get("standing")]
        if not standing:
            continue
        if supporting_ids:
            matching = [c for c in standing if c.get("claim") in supporting_ids
                        or any(isinstance(m, dict) and m.get("assertion") in supporting_ids
                               for m in (c.get("members") or []))]
        else:
            matching = [c for c in standing if not c.get("members")
                        or any(isinstance(m, dict) and m.get("object") == r["object"]
                               for m in (c.get("members") or []))]
        human_claims = []
        for claim in matching:
            actor = claim.get("asserted_by")
            kind = actor_kind(actor, actors_by_key.get(actor))
            if kind == "ambiguous" and actor in explicit:
                kind = "human"
            if kind == "human":
                human_claims.append(claim)
            elif kind == "ambiguous":
                report.ambiguous[actor or "(missing actor)"] += 1
        if not human_claims:
            continue
        claim = max(human_claims, key=lambda c: iso_ms(c.get("at") or r["at"]))
        actor = claim.get("asserted_by")
        at = iso_ms(claim.get("at") or r["at"])
        submission = claim.get("claim")
        crop = int(r["crop"])
        cut = int(r["cut"])
        effective_cut = int(r["crop_cut"]) + (1 if r["has_pending_box"] else 0)
        if cut != effective_cut:
            report.skipped[f"{'grapheme' if r['predicate'] == 'has_grapheme' else 'form'}:claim_cut_changed"] += 1
            continue
        if r["predicate"] == "has_grapheme":
            value = grapheme_text(str(r["object"]))
            if value != r["char_text"]:
                report.skipped["grapheme:claim_value_changed"] += 1
                continue
            add(crop, Field.GRAPHEME, Evidence(
                encode_lock_value(value), effective_cut, int(r["revision"]), actor,
                submission, at, "claim"))
        else:
            text = form_text(str(r["object"]))
            if text is None:
                report.skipped["form:claim_form_unmapped"] += 1
                continue
            effective = r["glyph_form"] if r["has_row"] else r["cluster_form"]
            if effective is not None and effective != text:
                report.skipped["form:claim_value_changed"] += 1
                continue
            add(crop, Field.FORM, Evidence(
                encode_lock_value(text), effective_cut, int(r["revision"]), actor,
                submission, at, "claim"))

    # --- Validate the compact review evidence against current rows and boxes ----------------------
    pending_boxes = {int(r["crop"]): box_tuple({"x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]})
                     for r in db.execute("SELECT crop,x,y,w,h FROM reviews WHERE x IS NOT NULL")
                     if box_tuple({"x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]}) is not None}
    review_crops = set(review_grapheme) | set(review_style) | set(review_bbox) | set(pending_boxes)
    crop_info = load_crops(db, review_crops)
    page_boxes = PageBoxes(db, pages)
    for crop in sorted(review_crops):
        info = crop_info.get(crop)
        if info is None:
            report.skipped["review:crop_missing"] += 1
            continue
        graph = review_grapheme.get(crop)
        if graph is not None:
            text = graphemes.get(graph.gid)
            if text is None:
                report.skipped["grapheme:unmapped"] += 1
            elif info.char_text != text:
                report.skipped["grapheme:value_changed"] += 1
            elif graph.cut != info.cut:
                report.skipped["grapheme:cut_changed"] += 1
            else:
                add(crop, Field.GRAPHEME, Evidence(
                    encode_lock_value(text), info.cut, info.revision, graph.actor,
                    graph.submission, graph.at, "review"))
        raw_style = review_style.get(crop)
        if raw_style is not None:
            key = style_codes.get(raw_style.code)
            if key is None:
                report.skipped["style:unmapped"] += 1
            elif info.style_key != key:
                report.skipped["style:value_changed"] += 1
            elif raw_style.cut != info.cut:
                report.skipped["style:cut_changed"] += 1
            else:
                add(crop, Field.STYLE, Evidence(
                    encode_lock_value(key), info.cut, info.revision, raw_style.actor,
                    raw_style.submission, raw_style.at, "review"))
        raw_box = review_bbox.get(crop)
        pending = pending_boxes.get(crop)
        if pending is not None:
            if raw_box is None:
                report.skipped["bbox:pending_without_human_event"] += 1
            elif raw_box.box != pending:
                report.skipped["bbox:pending_event_mismatch"] += 1
            else:
                add(crop, Field.BBOX, Evidence(
                    encode_lock_value(box_dict(pending)), info.cut + 1, info.revision,
                    raw_box.actor, raw_box.submission, raw_box.at, "redraw"))
        elif raw_box is not None:
            if raw_box.cut == info.cut:
                add(crop, Field.BBOX, Evidence(
                    encode_lock_value(box_dict(raw_box.box)), info.cut, info.revision,
                    raw_box.actor, raw_box.submission, raw_box.at, "redraw"))
            else:
                found = page_boxes.box(crop)
                if found is None:
                    report.skipped["bbox:bundle_missing"] += 1
                elif found == raw_box.box:
                    add(crop, Field.BBOX, Evidence(
                        encode_lock_value(box_dict(found)), info.cut, info.revision,
                        raw_box.actor, raw_box.submission, raw_box.at, "redraw"))
                else:
                    report.skipped["bbox:value_changed"] += 1

    # --- Resolve each field independently --------------------------------------------------------
    locks: list[FieldLock] = []
    for (crop, field), evidence_list in sorted(candidates.items()):
        clear = grapheme_clear.get(crop, -1) if field == Field.GRAPHEME else (
            style_clear.get(crop, -1) if field == Field.STYLE else -1)
        evidence_list = [e for e in evidence_list if e.at > clear]
        if not evidence_list:
            continue
        values = {e.value for e in evidence_list}
        if len(values) != 1:
            report.skipped[f"{FIELD_NAMES[field]}:conflict"] += 1
            continue
        chosen = max(evidence_list, key=lambda e: (e.at, e.source))
        locks.append(FieldLock(
            crop=crop, field=field, cut=chosen.cut, revision=chosen.revision,
            value=chosen.value, actor=chosen.actor, submission=chosen.submission, at=chosen.at))

    for lock in sorted(locks, key=lambda item: (item.crop, int(item.field))):
        if (lock.crop, int(lock.field)) in existing_keys:
            report.already_locked += 1
            continue
        report.proposed.append(lock)
        report.proposed_by_field[lock.field] = report.proposed_for(lock.field) + 1
    return report


def require_schema(db: sqlite3.Connection) -> None:
    needed = {"model_versions", "pipeline_runs", LOCK_TABLE, "field_lock_audit"}
    missing = sorted(name for name in needed if not table_exists(db, name))
    runs = {"bbox_run", "grapheme_run", "form_run", "style_run"}
    missing_columns = sorted(runs - columns(db, "crops"))
    if missing or missing_columns:
        raise SystemExit(
            "The database lacks migration 0054 ("
            + ", ".join(missing + [f"crops.{name}" for name in missing_columns])
            + "); apply apps/cloudflare/migrations-atlas/0054_field_provenance.sql first."
        )


def apply_locks(db: sqlite3.Connection, locks: list[FieldLock]) -> int:
    require_schema(db)
    written = 0
    with db:
        for lock in locks:
            live = db.execute(
                "SELECT c.cut + (r.x IS NOT NULL) AS eff_cut, c.revision "
                "FROM crops c LEFT JOIN reviews r ON r.crop=c.id WHERE c.id=?",
                (lock.crop,),
            ).fetchone()
            if live is None or int(live[0]) != lock.cut or int(live[1]) != lock.revision:
                continue
            if insert_lock(db, lock):
                db.execute(
                    f"INSERT INTO {AUDIT_TABLE}"
                    "(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (lock.crop, int(lock.field), str(LockAction.BACKFILL), None, lock.cut,
                     None, lock.value, lock.actor, lock.submission, "backfill", lock.at),
                )
                written += 1
    return written


SQL_BATCH_ROWS = 250


def write_sql(path: Path, locks: list[FieldLock], *, batch_rows: int = SQL_BATCH_ROWS) -> None:
    lines = ["-- Field locks reconstructed by scripts/atlas3/backfill_field_locks.py.",
             "-- Apply apps/cloudflare/migrations-atlas/0054_field_provenance.sql first.", ""]
    ordered = sorted(locks, key=lambda item: (item.crop, int(item.field)))
    for start in range(0, len(ordered), batch_rows):
        tuples = []
        for lock in ordered[start:start + batch_rows]:
            values = (
                lock.crop, int(lock.field), lock.cut, lock.revision,
                sql_literal(lock.value), sql_literal(lock.actor), sql_literal(lock.submission), lock.at,
            )
            tuples.append("(" + ",".join(str(value) for value in values) + ")")
        vals = ",\n  ".join(tuples)
        cte = (
            "WITH v(crop,field,cut,revision,verified_value,actor,submission,at) AS (VALUES\n  "
            + vals + "\n)\n"
        )
        guard = (
            "FROM v "
            "JOIN crops c ON c.id=v.crop "
            "LEFT JOIN reviews r ON r.crop=c.id "
            "WHERE c.revision=v.revision AND (c.cut+(r.x IS NOT NULL))=v.cut"
        )
        lines.append(
            cte
            + f"INSERT INTO {AUDIT_TABLE}"
            "(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
            "SELECT v.crop,v.field,'backfill',NULL,v.cut,NULL,v.verified_value,v.actor,v.submission,'backfill',v.at "
            + guard
            + f" AND NOT EXISTS (SELECT 1 FROM {LOCK_TABLE} l WHERE l.crop=v.crop AND l.field=v.field);"
        )
        lines.append(
            cte
            + f"INSERT OR IGNORE INTO {LOCK_TABLE}"
            "(crop,field,cut,revision,verified_value,actor,submission,at) "
            "SELECT v.crop,v.field,v.cut,v.revision,v.verified_value,v.actor,v.submission,v.at "
            + guard + ";"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def summary(report: Report, *, dry_run: bool) -> str:
    lines = [
        "Field locks backfill",
        f"  database: {report.database}",
        f"  pages: {report.pages if report.pages is not None else '(not available)'}",
        f"  mode: {'dry run, nothing written' if dry_run else 'applied'}",
        f"  crops: {report.crops:,}",
        "",
        (f"  {'field':10} {'existing':>10} {'proposed':>10} {'human_verified':>15} "
         f"{'machine_predicted':>18} {'legacy':>12}"),
    ]
    for which in FIELD_ORDER:
        existing = report.existing.get(which, 0)
        proposed = report.proposed_for(which)
        human = existing + proposed
        lines.append(
            f"  {FIELD_NAMES[which]:10} {existing:>10,} {proposed:>10,} {human:>15,} "
            f"{report.crops - human:>18,} {report.legacy.get(which, 0):>12,}"
        )
    if not report.has_schema:
        lines.append("  provenance: migration 0054 is not applied; every field reads as legacy")
    evidence = ", ".join(f"{name}={count:,}" for name, count in sorted(report.evidence.items()) if count)
    if evidence:
        lines.append(f"  evidence: {evidence}")
    if report.already_locked:
        lines.append(f"  already present: {report.already_locked:,} locks left untouched")
    if report.skipped:
        lines.append("  skipped/conflicts:")
        for reason, count in sorted(report.skipped.items()):
            lines.append(f"    {reason}: {count:,}")
    if report.ambiguous:
        names = ", ".join(f"{name}={count:,}" for name, count in sorted(report.ambiguous.items()))
        lines.append(f"  ambiguous actor evidence ignored: {names}")
    if report.applied:
        lines.append(f"  applied: {report.applied:,} lock rows")
    if report.sql_written is not None:
        lines.append(f"  SQL: {report.sql_written} ({len(report.proposed):,} statements)")
    if dry_run:
        lines.append("  result: dry run; no rows written")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("atlas", nargs="?", type=Path, default=DEFAULT_DATABASE,
                        help=f"the local atlas SQLite copy (default: {DEFAULT_DATABASE})")
    parser.add_argument("--pages", type=Path, default=None,
                        help="page bundle directory; default is the 'pages' beside the database")
    parser.add_argument("--apply", action="store_true",
                        help="write the proposed locks into the database (default is a dry run)")
    parser.add_argument("--sql", type=Path, metavar="FILE",
                        help="write D1 INSERT statements for the proposed locks to FILE")
    parser.add_argument("--human-actor", action="append", default=[], metavar="KEY",
                        help="treat this ambiguous actor key as human (can be repeated)")
    args = parser.parse_args(argv)

    if not args.atlas.is_file():
        parser.error(f"database not found: {args.atlas}")
    pages = args.pages
    if pages is None:
        beside = args.atlas.parent / "pages"
        if beside.is_dir():
            pages = beside
    if pages is not None and not pages.is_dir():
        parser.error(f"page bundle directory not found: {pages}")
    dry_run = not args.apply and args.sql is None

    if args.apply:
        db = sqlite3.connect(args.atlas)
    else:
        db = sqlite3.connect(f"file:{args.atlas}?mode=ro", uri=True)
    try:
        report = backfill(db, database=args.atlas, pages=pages,
                          explicit_human=set(args.human_actor))
        if args.apply:
            report.applied = apply_locks(db, report.proposed)
        if args.sql is not None:
            write_sql(args.sql, report.proposed)
            report.sql_written = args.sql
    finally:
        db.close()
    print(summary(report, dry_run=dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
