"""The review store: an append-only event log over one dataset directory, kept in SQLite.

The store lives beside the tables it reviews, at `<directory>/review.sqlite`. It holds the review
events, the current state of the lines and units those events produced, and the revision of every
target. The event log is the source of truth: an event and the state it implies are written in one
transaction, so a reader never sees one without the other, and a crash before it commits leaves
neither.

`apply` writes the state back to `lines.parquet` and `units.parquet` and the events to
`reviews.jsonl`. `replay` rebuilds the state from the tables and the log, compares it with what the
store holds and repairs the difference. Rebuilding leaves an event alone when its effect is already
present, so replaying a log over tables that `apply` wrote changes nothing.

An event carries one reviewer's decision: a field of a line or a unit, a whole unit drawn by a
reviewer, or a segmentation. Segmentation is one event with `field = "segmentation"` and
`new = {"split": [{"box": …, "unicode": …}, …]}` or `new = {"merge": [ids]}`; the inputs are retired
with `active` false and `split_into` or `merged_into` set, and the outputs take the reviewer ids
`{line_id}:m{n}`.

A client that sends `base_revision` older than the target's current revision gets `Conflict`; a
client that repeats an `idempotency_key` gets the earlier result instead of a second event.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import recorded_terms, refs, tables
from ..schema import (
    PAGE_SCOPE,
    Box,
    Classification,
    Confidence,
    Document,
    Line,
    LineRole,
    Page,
    Review,
    ReviewState,
    Script,
    Unit,
    UnitKind,
)
from . import crop_forms, ledger
from .request_cache import file_stamp

STORE_NAME = "review.sqlite"
LOG_NAME = "reviews.jsonl"
DAMAGE_LOG = "crop-damage.jsonl"
SCHEMA_VERSION = 1
#: The field that carries a split or a merge.
SEGMENTATION = "segmentation"
#: The field that carries a record a reviewer drew.
CREATE = "create"
#: A quiz crop the reviewer was shown and did not flag. It is recorded so the crop is not dealt
#: again, and it is no decision: nothing is confirmed, no pass may read it as a person's touch, and
#: the unit's revision does not move, so a reviewer's answer on it is never stale because of it.
SEEN = "seen"
#: A written form saved before forms were claims in the ledger. Such events stay in a journal as the
#: record of what was saved (`scripts/migrate_written_forms.py` turns them into form claims), and no
#: longer change a unit.
WRITTEN_FORM = "written_form"
#: A crop to be cut again from a box redrawn where it is published, recorded by the import that
#: brought the box back (`cloudflare_import`). `new` holds the box, the crop version the cut produces
#: and `published_revision`, the revision the published crop reached. It changes no record and moves
#: the revision past `published_revision`, so the new cut is published at a revision no open page
#: holds, and the next review made on it imports on top of it.
RECUT = "recut"
#: Events that are recorded and change no state: how long a line was open, free notes, crops seen
#: without a flag, the written forms of the journal, and recuts.
STATELESS = frozenset({"timing", "note", SEEN, WRITTEN_FORM, RECUT})
#: The fields whose events leave the target's revision where it is.
UNREVISED = frozenset({SEEN, WRITTEN_FORM})
#: The keys a split entry may carry. The identity and lifecycle fields belong to the server.
SPLIT_KEYS = frozenset(
    {
        "box",
        "text_source",
        "unicode",
        "kind",
        "granularity",
        "script",
        "classification",
        "voicing",
        "candidates",
        "confidence",
        "crop",
        "crop_sha256",
        "group_id",
        "antecedent_ids",
    }
)
MANUAL = "manual"
#: The method of a box a detector proposed with no text aligned to it (`review.propose_units`).
DETECT = "detect"

_EVENT_COLUMNS = (
    "id",
    "target_type",
    "target_id",
    "field",
    "old",
    "new",
    "role",
    "actor",
    "evidence",
    "at",
    "client_id",
    "idempotency_key",
    "result",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old TEXT,
    new TEXT,
    role TEXT NOT NULL,
    actor TEXT,
    evidence TEXT,
    at TEXT NOT NULL,
    client_id TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT,
    result TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS events_idempotency ON events (client_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_target ON events (target_id);
CREATE TABLE IF NOT EXISTS crop_damage (
    id INTEGER PRIMARY KEY, crop TEXT NOT NULL, actor TEXT NOT NULL, request TEXT NOT NULL,
    previous INTEGER NOT NULL, marked INTEGER NOT NULL CHECK(marked IN (0,1)),
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(actor,request)
);
CREATE INDEX IF NOT EXISTS crop_damage_latest ON crop_damage(crop,id DESC);
CREATE TABLE IF NOT EXISTS revisions (target_id TEXT PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS revision_bases (target_id TEXT PRIMARY KEY, base INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lines (
    id TEXT PRIMARY KEY,
    document_id TEXT,
    page_id TEXT,
    seq INTEGER,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lines_page ON lines (page_id);
CREATE TABLE IF NOT EXISTS units (
    id TEXT PRIMARY KEY,
    document_id TEXT,
    page_id TEXT,
    line_id TEXT,
    seq INTEGER,
    active INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS units_line ON units (line_id);
CREATE INDEX IF NOT EXISTS units_page ON units (page_id);
CREATE TABLE IF NOT EXISTS imported_records (
    table_name TEXT NOT NULL,
    id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (table_name, id)
);
"""


class StoreError(RuntimeError):
    """A review the store will not record."""


class NotFound(StoreError):
    """The target of a review is not in the dataset."""


class Conflict(StoreError):
    """The target moved under the client, or a retired record was reviewed.

    `detail` is the body the service answers with: the reason, the current revision and the current
    state of the target.
    """

    def __init__(self, reason: str, **detail: Any) -> None:
        self.reason = reason
        self.detail: dict[str, Any] = {"error": reason, **detail}
        super().__init__(f"{reason}: {detail.get('target_id', '')}".strip(": "))


class StaleTables(StoreError):
    """The store holds events but the tables under it were rewritten by another writer.

    Serving the store's copy would hide whatever the other writer did, and reloading would throw the
    events away, so the store refuses and names the way out: export the events to `reviews.jsonl`,
    delete the database, and let the next open build the state from the tables plus the log.
    """


class BadRequest(StoreError):
    """A review whose field or value does not fit the target."""


class ReviewRequest(BaseModel):
    """One decision a client asks the server to record. The server assigns the rest."""

    model_config = ConfigDict(extra="forbid")

    target_type: Literal["unit", "line", "page", "document", "group"] = "unit"
    target_id: str
    field: str
    new: Any = None
    base_revision: int | None = Field(default=None, description="the revision the client edited from")
    client_id: str | None = Field(default=None, description="who is reviewing; also the actor of the event")
    idempotency_key: str | None = Field(default=None, description="repeating it answers the earlier result")
    evidence: str | None = None


class CorrectionRequest(BaseModel):
    """One correction a client asks the server to record.

    `base_revision` is the page revision the client edited from, so a tab that has been open since
    before somebody else's correction is told rather than silently overwriting.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="stable id of the correction, as the publishing project uses one")
    target_id: str = Field(description="the page the corrected text is on")
    #: One-based transcription line, as the source's parser counts them. Left untyped on purpose:
    #: a line that is not a positive integer is a placement problem, and `review.corrections` owns
    #: that rule, so the answer is its message rather than FastAPI's schema error.
    line: Any = Field(description="one-based transcription line, as the source's parser counts them")
    original: str = Field(description="the text as published, which must appear exactly once")
    corrected: str = Field(description="what it should say")
    note: str = Field(description="why, in the reviewer's words; the source's schema requires one")
    kind: str = "transcription"
    ruby_field: Literal["rb", "rt", "left"] | None = None
    ruby_base: str | None = None
    entry: dict[str, Any] | None = None
    source_text_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    base_revision: int | None = None


class SourceUpdateRequest(BaseModel):
    """The pages whose corrections a reviewer wants validated for the publishing project."""

    model_config = ConfigDict(extra="forbid")

    page_ids: list[str] = Field(min_length=1, max_length=100)


class RetractRequest(BaseModel):
    """A correction taken back, with the page it was recorded on.

    `base_revision` is the page revision the client was looking at, so a tab that has been open since
    before another reviewer's correction cannot withdraw work it never saw.
    """

    model_config = ConfigDict(extra="forbid")

    page_id: str
    reason: str = ""
    base_revision: int | None = None


class LineRequest(BaseModel):
    """A line the detector missed, drawn by a reviewer."""

    model_config = ConfigDict(extra="forbid")

    page_id: str
    box: Box
    seq: int | None = None
    vertical: bool = True
    role: LineRole = LineRole.MAIN
    text_raw: str = ""
    text: str = ""
    match_method: str | None = None
    match_confidence: float | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    client_id: str | None = None
    idempotency_key: str | None = None


class UnitRequest(BaseModel):
    """A unit drawn on an existing line."""

    model_config = ConfigDict(extra="forbid")

    line_id: str
    box: Box
    seq: int | None = None
    text_source: str | None = None
    unicode: str | None = None
    kind: UnitKind = UnitKind.CHAR
    granularity: Literal["char", "sequence", "block"] = "char"
    classification: Classification = Classification.UNASSESSED
    script: Script = Script.UNKNOWN
    voicing: Literal["none", "dakuten", "handakuten"] | None = None
    client_id: str | None = None
    idempotency_key: str | None = None


class DrawRequest(BaseModel):
    """A character box a reviewer drew on a page photo, in page pixels."""

    model_config = ConfigDict(extra="forbid")

    box: Box
    client_id: str | None = None
    idempotency_key: str | None = None


class State:
    """The lines and units a change may touch, keyed by id."""

    def __init__(self, lines: Iterable[Line] = (), units: Iterable[Unit] = ()) -> None:
        self.lines: dict[str, Line] = {line.id: line for line in lines}
        self.units: dict[str, Unit] = {unit.id: unit for unit in units}

    def get(self, target_id: str) -> Line | Unit | None:
        return self.units.get(target_id) or self.lines.get(target_id)

    def put(self, record: Line | Unit) -> None:
        if isinstance(record, Unit):
            self.units[record.id] = record
        else:
            self.lines[record.id] = record


@dataclass
class Change:
    """The state one event produces, written into the `State` it was computed from."""

    event: Review
    updated: list[Line | Unit] = dc_field(default_factory=list)
    created: list[Line | Unit] = dc_field(default_factory=list)
    retired: list[Unit] = dc_field(default_factory=list)
    warnings: list[str] = dc_field(default_factory=list)
    skipped: bool = False

    def records(self) -> list[Line | Unit]:
        return [*self.updated, *self.created, *self.retired]


class Store:
    """The review state of one dataset directory.

    The store is created from the dataset tables on first use: `documents` names the dataset, and
    `lines` and `units` are copied into SQLite. Every later open reads the store, not the tables, so
    `apply` can write a reviewed state back to the tables without the store losing its own copy of
    the events. `replay` rebuilds the state from the tables plus the log. A `readonly` open uses the
    existing database without loading tables or migrating its schema.
    """

    def __init__(self, directory: Path, *, rebuilding: bool = False, exporting: bool = False,
                 readonly: bool = False) -> None:
        # A rebuild reads the tables and replays the events over them, so it does its own reload and
        # keeps the events it holds; an export has to reach the events that a changed table would
        # otherwise hide, because writing them to the log is the way out of that state. Every other
        # open guards against a table another writer changed.
        self.rebuilding = rebuilding
        self.exporting = exporting
        self.readonly = readonly
        self.directory = Path(directory)
        self.path = self.directory / STORE_NAME
        self.dataset = tables.Dataset(self.directory)
        self._lock = threading.RLock()
        self._pages: dict[str, Page] | None = None
        self._documents: list[Document] | None = None
        self._page_texts: dict[str, str] | None = None
        self._page_texts_stamp: tuple = ()
        self._imports_stamp: tuple = ()
        self._imports_generation: str | None = None
        # Reports read the stored state without loading tables or migrating the database.
        if readonly:
            return
        with self._lock, self._connection() as conn:
            self._schema(conn)
            stamp = self._source_stamp()
            if self._meta(conn, "loaded") is None:
                self._load(conn, stamp)
            elif not (rebuilding or exporting) and self._meta(conn, "source_stamp") != stamp:
                # The tables changed under the store, which happens when an alignment writes new
                # units into a directory that has been reviewed before. Review events are kept and
                # replayed over the new tables, so no decision is lost; what the store refuses is a
                # store holding events the log has never seen, because rebuilding would be the only
                # way to serve the new tables and that would throw those events away.
                latest_damage = conn.execute("SELECT coalesce(max(id),0) FROM crop_damage").fetchone()[0]
                if latest_damage > int(self._meta(conn, "exported_damage") or 0):
                    raise StaleTables(f"{self.directory}: run `atlas review apply` to save damage marks to {DAMAGE_LOG} "
                                      "before rebuilding the store")
                pending = self._unexported_events(conn)
                if pending:
                    raise StaleTables(
                        f"{self.directory}: the tables changed under a store holding {pending} review "
                        f"events that are not in {LOG_NAME}; run `atlas review apply` to write them, "
                        f"then delete {self.path.name} and reopen"
                    )
                conn.execute("DELETE FROM lines")
                conn.execute("DELETE FROM units")
                conn.execute("DELETE FROM revisions")
                self._load(conn, stamp)
                self._replay_events(conn)

    # -- reading the dataset ---------------------------------------------------------------------

    def pages(self) -> dict[str, Page]:
        """Every page by id, read from the tables once."""
        with self._lock:
            self._refresh_imports()
            if self._pages is None:
                self._pages = {page.id: page for page in self._table_records("pages")}
            return self._pages

    def documents(self) -> list[Document]:
        """Every document, in table order."""
        with self._lock:
            self._refresh_imports()
            if self._documents is None:
                self._documents = self._table_records("documents")
            return self._documents

    def document(self, document_id: str) -> Document | None:
        return next((document for document in self.documents() if document.id == document_id), None)

    def page(self, page_id: str) -> Page | None:
        return self.pages().get(page_id)

    def iter_units(self) -> Iterable[Unit]:
        """Every unit in the store, active or retired, in table order.

        A dashboard counts what is outstanding, and a retired unit is not outstanding work, so the
        caller gets both and decides; the standing derivation is what tells them apart.
        """
        with self._lock, self._connection() as conn:
            for row in conn.execute("SELECT data FROM units ORDER BY page_id, line_id, seq, id"):
                yield Unit.model_validate_json(row["data"])

    def exported_ids(self) -> set[str]:
        """The units whose present state was written back into the tables by an apply.

        `apply` marks what it writes, and a unit carrying that mark arrived reviewed rather than
        machine-produced. A dashboard needs the distinction: an applied review is a decision the
        record holds, and counting it as untouched machine output would understate the work done.
        """
        from ..schema import ReviewState

        written: set[str] = set()
        with self._lock, self._connection() as conn:
            for row in conn.execute("SELECT id, data FROM units"):
                unit = Unit.model_validate_json(row["data"])
                if unit.review in (ReviewState.MACHINE, ReviewState.REJECTED):
                    continue
                written.add(str(row["id"]))
        return written

    def page_text(self, page_id: str) -> str | None:
        """A page's transcription as the import wrote it, or None when the dataset holds none.

        The transcription is not part of the review projection and no event changes it: a correction
        is a layer that names what it replaces (see `review.corrections`), so this reads the table and
        the text stays exactly what was imported.
        """
        from ..schema import PageText

        path = self.dataset.tables.get("page_texts")
        with self._lock:
            files = sorted(path.glob("*.parquet")) if path and path.is_dir() else [path] if path else []
            stamp = tuple((file.name, file.stat().st_ino, file.stat().st_mtime_ns, file.stat().st_size)
                          for file in files)
            if self._page_texts is None or stamp != self._page_texts_stamp:
                self._page_texts = (
                    {row.page_id: row.text_raw for row in tables.read(path, PageText)} if path else {}
                )
                self._page_texts_stamp = stamp
            return self._page_texts.get(page_id)

    def line(self, line_id: str) -> Line | None:
        with self._lock, self._connection() as conn:
            return self._line_row(conn, line_id)

    def unit(self, unit_id: str) -> Unit | None:
        with self._lock, self._connection() as conn:
            return self._unit_row(conn, unit_id)

    def horizontal_lines(self) -> set[str]:
        """The ids of the lines written across the page: those whose `vertical` is false."""
        with self._lock, self._connection() as conn:
            return {row["id"] for row in conn.execute("SELECT id FROM lines WHERE json_extract(data, '$.vertical') = 0")}

    def lines_of_page(self, page_id: str) -> list[Line]:
        with self._lock, self._connection() as conn:
            return self._lines_of_page(conn, page_id)

    def text_lines_of_page(self, page_id: str) -> list[Line]:
        """The transcription lines of a page, without the line drawn boxes go on."""
        return [line for line in self.lines_of_page(page_id) if not line.page_scope]

    def units_of_page(self, page_id: str) -> list[Unit]:
        """The active units of a page, whatever line they are on."""
        with self._lock, self._connection() as conn:
            return self._units_of_page(conn, page_id)

    def unit_counts_by_page(self) -> dict[str, int]:
        """The number of active units of every page that has any."""
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT page_id, count(*) AS n FROM units WHERE active = 1 AND page_id IS NOT NULL "
                "GROUP BY page_id"
            )
            return {row["page_id"]: row["n"] for row in rows}

    def units_of_line(self, line_id: str, *, active: bool = True) -> list[Unit]:
        with self._lock, self._connection() as conn:
            return self._units_of_line(conn, line_id, active=active)

    def line_summaries(self, lines: Iterable[Line]) -> list[dict[str, Any]]:
        """Each line with the number of its active units and its own revision."""
        records = list(lines)
        if not records:
            return []
        marks = ",".join("?" * len(records))
        with self._lock, self._connection() as conn:
            counts = {
                row["line_id"]: row["n"]
                for row in conn.execute(
                    f"SELECT line_id, count(*) AS n FROM units WHERE active = 1 "
                    f"AND line_id IN ({marks}) GROUP BY line_id",
                    [record.id for record in records],
                )
            }
            revisions = self._revision_map(conn)
        return [
            {
                "line": line,
                "units": counts.get(line.id, 0),
                "revision": revisions.get(line.id, 0),
            }
            for line in records
        ]

    def review_epoch(self) -> str | None:
        """Invalidate browser undo state after a deliberate history reset."""
        with self._connection() as conn:
            return self._meta(conn, "reset_at")

    def events(self) -> list[Review]:
        """The event log, oldest first."""
        with self._lock, self._connection() as conn:
            return self._events(conn)

    def revisions(self, target_ids: Iterable[str]) -> dict[str, int]:
        """The revision of every target named; a target without events has revision 0."""
        wanted = list(dict.fromkeys(target_ids))
        if not wanted:
            return {}
        with self._lock, self._connection() as conn:
            return {target_id: self._revision(conn, target_id) for target_id in wanted}

    def revision(self, target_id: str) -> int:
        return self.revisions([target_id]).get(target_id, 0)

    def unit_snapshot(self, unit_id: str | None = None) -> list[tuple[Unit, int]]:
        """Read each unit and its revision from the same database snapshot."""
        with self._lock, self._connection() as conn:
            query = ("SELECT units.data, coalesce(revision_bases.base, 0) + coalesce(revisions.revision, 0) "
                     "AS revision FROM units "
                     "LEFT JOIN revisions ON revisions.target_id = units.id "
                     "LEFT JOIN revision_bases ON revision_bases.target_id = units.id ")
            # Keep the single-item lookup indexable; the nullable OR made SQLite
            # scan every unit for each crop and character-detail request.
            rows = conn.execute(query + ("WHERE units.id = ?" if unit_id is not None else "ORDER BY units.id"),
                                (unit_id,) if unit_id is not None else ())
            return [(Unit.model_validate_json(row["data"]), row["revision"]) for row in rows]

    def counts(self) -> dict[str, dict[str, int]]:
        """Per document: pages, lines, active units and active units a reviewer has touched."""
        lines, units, reviewed = self._group_counts()
        pages = Counter(page.document_id for page in self.pages().values())
        return {
            document.id: {
                "pages": pages.get(document.id, 0),
                "lines": lines.get(document.id, 0),
                "units": units.get(document.id, 0),
                "reviewed": reviewed.get(document.id, 0),
            }
            for document in self.documents()
        }

    def page_counts(self, page_id: str) -> dict[str, int]:
        """Lines, active units and reviewed units of one page."""
        with self._lock, self._connection() as conn:
            lines = sum(1 for line in self._lines_of_page(conn, page_id) if not line.page_scope)
            units = conn.execute(
                "SELECT count(*) FROM units WHERE page_id = ? AND active = 1", (page_id,)
            ).fetchone()[0]
            reviewed = conn.execute(
                "SELECT count(*) FROM units JOIN revisions ON revisions.target_id = units.id "
                "WHERE page_id = ? AND active = 1",
                (page_id,),
            ).fetchone()[0]
        return {"lines": lines, "units": units, "reviewed": reviewed}

    def queue(self, strategy: str, *, document: str | None = None, seed: int = 0) -> list[dict[str, Any]]:
        """The lines to review, with the counts a queue view shows.

        `unreviewed` keeps the lines no event has touched, `disagreement` the lines whose units the
        classifier left open or labelled against its own top candidate, and `random` shuffles every
        line with `seed`, so that a page of the queue is reproducible. `document` keeps one document.
        """
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT data FROM lines WHERE (? IS NULL OR document_id = ?) "
                "ORDER BY document_id, page_id, seq, id",
                (document, document),
            )
            lines = [Line.model_validate_json(row["data"]) for row in rows]
            revisions = self._revision_map(conn)
            # A revision carries the base a history reset left, so only an event row marks a target
            # somebody touched.
            events = {row["target_id"] for row in conn.execute("SELECT target_id FROM revisions")}
            items = []
            for line in lines:
                units = self._units_of_line(conn, line.id)
                touched = [unit for unit in units if unit.id in events]
                items.append(
                    {
                        "line": line,
                        "document_id": self._line_document(line),
                        "page_id": line.page_id,
                        "units": len(units),
                        "reviewed": len(touched),
                        "revision": revisions.get(line.id, 0),
                        "disagreements": sum(1 for unit in units if _disagrees(unit)),
                    }
                )
        if strategy == "unreviewed":
            items = [item for item in items if not item["reviewed"] and item["line"].id not in events]
        elif strategy == "disagreement":
            items = [item for item in items if item["disagreements"]]
            items.sort(key=lambda item: (-item["disagreements"], item["line"].id))
        elif strategy == "random":
            random.Random(seed).shuffle(items)
        else:
            raise BadRequest(f"unknown strategy {strategy!r}; expected unreviewed, disagreement or random")
        return items

    # -- writing ---------------------------------------------------------------------------------

    def import_generation(self) -> int:
        """Revision of appended source inputs, shared across live Store instances."""
        with self._connection() as conn:
            return int(self._meta(conn, "imports_generation") or "0")

    def import_dataset(self, directory: Path) -> dict[str, int]:
        """Append immutable extraction inputs without replacing any reviewed state.

        Repeating an identical import is harmless, including after its units have been reviewed.
        Any conflicting input or missing parent rejects the whole import. Original imported rows
        are retained separately so replay can reconstruct them before applying review events.
        """
        dataset = tables.Dataset(directory)
        names = ("documents", "pages", "lines", "units")
        incoming = {name: list(tables.read(dataset.tables[name], tables.TABLES[name]))
                    if dataset.tables[name] else [] for name in names}
        wanted = {name: {row.id for row in incoming[name]} for name in names}
        wanted["documents"].update(page.document_id for page in incoming["pages"])
        wanted["pages"].update(line.page_id for line in incoming["lines"])
        wanted["pages"].update(unit.page_id for unit in incoming["units"] if unit.page_id)
        wanted["lines"].update(unit.line_id for unit in incoming["units"] if unit.line_id)
        with self._lock, self._connection() as conn, self._transaction(conn):
            # Only incoming IDs and their parents are needed. Loading every prior import
            # here makes the cost of each page grow with the entire archive.
            baseline = {}
            for name in names:
                baseline[name] = {
                    row.id: row for batch in self.dataset.scan(name, keep=tables.In("id", wanted[name]))
                    for row in batch
                } if wanted[name] and self.dataset.tables[name] else {}
                ids = list(wanted[name])
                for start in range(0, len(ids), 500):
                    batch = ids[start:start + 500]
                    marks = ",".join("?" for _ in batch)
                    for saved in conn.execute(
                        f"SELECT id, data FROM imported_records WHERE table_name = ? AND id IN ({marks})",
                        [name, *batch],
                    ):
                        baseline[name][saved["id"]] = tables.TABLES[name].model_validate_json(saved["data"])
            additions = {name: {} for name in names}
            for name in names:
                for row in incoming[name]:
                    existing = baseline[name].get(row.id)
                    if existing is not None and existing != row:
                        raise BadRequest(f"Conflicting imported {name} record: {row.id}")
                    if existing is None:
                        if name in ("lines", "units") and conn.execute(
                            f"SELECT 1 FROM {name} WHERE id = ?", (row.id,),
                        ).fetchone():
                            raise BadRequest(f"Imported ID already belongs to a review: {row.id}")
                        baseline[name][row.id] = row
                        additions[name][row.id] = row
            for page in incoming["pages"]:
                if page.document_id not in baseline["documents"]:
                    raise BadRequest(f"Missing imported page document: {page.id}")
            for line in incoming["lines"]:
                if line.page_id not in baseline["pages"]:
                    raise BadRequest(f"Missing imported line page: {line.id}")
            for unit in incoming["units"]:
                page = baseline["pages"].get(unit.page_id)
                line = baseline["lines"].get(unit.line_id)
                if (page is None or line is None or line.page_id != unit.page_id
                        or unit.document_id not in (None, page.document_id)):
                    raise BadRequest(f"Inconsistent imported unit parents: {unit.id}")
            for name in names:
                for row in additions[name].values():
                    conn.execute("INSERT INTO imported_records VALUES (?, ?, ?)",
                                 (name, row.id, row.model_dump_json()))
            for line in additions["lines"].values():
                conn.execute("INSERT INTO lines VALUES (?, ?, ?, ?, ?)",
                             (line.id, baseline["pages"][line.page_id].document_id,
                              line.page_id, line.seq, _dump(line)))
            for unit in additions["units"].values():
                conn.execute("INSERT INTO units VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (unit.id, baseline["pages"][unit.page_id].document_id,
                              unit.page_id, unit.line_id, unit.seq, int(unit.active), _dump(unit)))
            counts = {name: len(rows) for name, rows in additions.items()}
            if any(counts.values()):
                self._set_meta(conn, "imports_generation",
                               str(int(self._meta(conn, "imports_generation") or "0") + 1))
        self._refresh_imports()
        return counts

    def record(self, request: ReviewRequest) -> dict[str, Any]:
        """Record one review and return the result a client sees.

        The duplicate check, the revision check and the write all run inside the one
        locked transaction below, the way `record_batch` already does its whole round.
        A `base_revision` that was still current when the call started but has since
        moved — a history reset's own bump, for one — is caught here rather than
        earlier: `BEGIN IMMEDIATE` blocks until any such reset's own transaction has
        committed, so the revision this reads is never stale by the time it is checked.
        """
        with self._lock, self._connection() as conn, self._transaction(conn):
            duplicate = self._by_key(conn, request.client_id, request.idempotency_key)
            if duplicate is not None:
                return self._result(conn, duplicate, duplicate=True)
            revision = self._revision(conn, request.target_id)
            if request.base_revision is not None and request.base_revision < revision:
                raise Conflict(
                    "stale-revision",
                    target_type=request.target_type,
                    target_id=request.target_id,
                    base_revision=request.base_revision,
                    revision=revision,
                    state=self._state_dump(conn, request.target_type, request.target_id),
                )
            self._check_target(conn, request)
            event = Review(
                id="",
                target_type=request.target_type,
                target_id=request.target_id,
                field=request.field,
                old=None,
                new=request.new,
                role="reviewer",
                actor=request.client_id,
                evidence=request.evidence,
                at=datetime.now(UTC),
            )
            state = self._state_for(conn, event)
            change = _change(state, event, guard=False)
            return self._commit_within(conn, change, state, request.client_id, request.idempotency_key)

    def record_batch(self, requests: list[ReviewRequest], *,
                     role: Literal["reviewer", "model"] = "reviewer") -> list[dict[str, Any]]:
        """Record an entire review round atomically, including its projected state.

        `role` is the server's own statement of who is answering, and it is deliberately not a field
        of `ReviewRequest`: a request body may not claim to be a model, and a machine caller reaches
        this argument only by calling the store in process. `model` marks what a pipeline produced —
        a machine split, for one — so the children it writes are `detect-align`/`machine` rather than
        a transcriber's work. Every other caller keeps the reviewer role and manual behaviour.
        """
        if role not in ("reviewer", "model"):
            raise BadRequest(f"unknown role {role!r}; the store records reviewer or model work")
        results = []
        with self._lock, self._connection() as conn, self._transaction(conn):
            for request in requests:
                duplicate = self._by_key(conn, request.client_id, request.idempotency_key)
                if duplicate is not None:
                    if (duplicate["target_id"] != request.target_id
                            or duplicate["field"] != request.field
                            or json.loads(duplicate["new"]) != request.new
                            or duplicate["evidence"] != request.evidence):
                        raise BadRequest("This submission ID already belongs to another answer.")
                    results.append(self._result(conn, duplicate, duplicate=True))
                    continue
                revision = self._revision(conn, request.target_id)
                if request.base_revision is not None and request.base_revision != revision:
                    raise Conflict("stale-revision", target_type=request.target_type,
                                   target_id=request.target_id, base_revision=request.base_revision,
                                   revision=revision,
                                   state=self._state_dump(conn, request.target_type, request.target_id))
                self._check_target(conn, request)
                event = Review(id="", target_type=request.target_type, target_id=request.target_id,
                               field=request.field, new=request.new, role=role,
                               actor=request.client_id, evidence=request.evidence, at=datetime.now(UTC))
                state = self._state_for(conn, event)
                change = _change(state, event, guard=False)
                seq = self._last_seq(conn) + 1
                event = change.event.model_copy(update={"id": f"rv{seq:08d}"})
                change.event = event
                conn.execute(
                    "INSERT INTO events (id, target_type, target_id, field, old, new, role, actor, "
                    "evidence, at, client_id, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (event.id, event.target_type, event.target_id, event.field, _json(event.old),
                     _json(event.new), event.role, event.actor, event.evidence, event.at.isoformat(),
                     request.client_id or "", request.idempotency_key),
                )
                self._persist(conn, state, change)
                self._advance(conn, event)
                result = self._build_result(conn, event, change, state)
                conn.execute("UPDATE events SET result = ? WHERE id = ?", (_json(result), event.id))
                self._set_meta(conn, "state_seq", str(seq))
                results.append(result)
        return results

    def submission_results(self, client_id: str, prefix: str) -> list[dict[str, Any]]:
        """Read persisted results for one client's submission, including after a restart."""
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE client_id = ? AND substr(idempotency_key, 1, ?) = ? "
                "ORDER BY seq", (client_id, len(prefix), prefix),
            )
            return [json.loads(row["result"]) for row in rows if row["result"]]

    def create_line(self, request: LineRequest) -> dict[str, Any]:
        """Record a line a detector missed and return it with its revision.

        The duplicate check, the id it picks from its siblings and the write all run
        inside the one locked transaction below, the way `record` is now wrapped too:
        `_lock` is only a per-process guard, so two writers in different processes — or
        a writer racing a history reset — could otherwise both read the same sibling
        rows and pick the same id, or write a fresh line back over a reset's own
        rewrite. `BEGIN IMMEDIATE` serialises them instead.
        """
        with self._lock, self._connection() as conn, self._transaction(conn):
            duplicate = self._by_key(conn, request.client_id, request.idempotency_key)
            if duplicate is not None:
                return self._result(conn, duplicate, duplicate=True)
            if request.page_id not in self.pages():
                raise NotFound(f"no page {request.page_id}")
            existing = self._lines_of_page(conn, request.page_id)
            seq = request.seq
            if seq is None:
                seq = max((line.seq for line in existing), default=-1) + 1
            line = Line(
                id=f"{request.page_id}:l{_next_number([record.id for record in existing], f'{request.page_id}:l')}",
                page_id=request.page_id,
                seq=seq,
                box=request.box,
                vertical=request.vertical,
                role=request.role,
                text_raw=request.text_raw,
                text=request.text,
                match_method=request.match_method or MANUAL,
                match_confidence=request.match_confidence,
                meta=request.meta,
            )
            event = _created("line", line, request.client_id)
            state = self._state_for(conn, event)
            change = _change(state, event, guard=False)
            return self._commit_within(conn, change, state, request.client_id, request.idempotency_key)

    def create_unit(self, request: UnitRequest) -> dict[str, Any]:
        """Record a unit drawn on an existing line and return it with its revision.

        See `create_line`: the duplicate check, the id it picks from its siblings and
        the write all run inside the one locked transaction below, for the same reason.
        """
        with self._lock, self._connection() as conn, self._transaction(conn):
            duplicate = self._by_key(conn, request.client_id, request.idempotency_key)
            if duplicate is not None:
                return self._result(conn, duplicate, duplicate=True)
            return self._new_unit(conn, request)

    def draw_unit(self, page_id: str, request: DrawRequest) -> dict[str, Any]:
        """Record a character box drawn on a page photo, on the page's own line.

        A drawn box belongs to the page rather than to a line of its text: an interlinear mark sits
        between the lines an alignment found, and a unit added to one of those would change what that
        line says. So every drawn box goes on one line per page, role `other` with `meta.scope`
        `page` and the whole page as its box, created by the first box drawn on the page. Creating
        that line is its own event, written in the same transaction as the unit.

        The answer is `{"line", "unit"}`: the result of the line's creation, or None when the page
        already had its line, and the result of the unit's.
        """
        with self._lock, self._connection() as conn, self._transaction(conn):
            duplicate = self._by_key(conn, request.client_id, request.idempotency_key)
            if duplicate is not None:
                return {"line": None, "unit": self._result(conn, duplicate, duplicate=True)}
            page = self.page(page_id)
            if page is None:
                raise NotFound(f"no page {page_id}")
            if not page.width or not page.height:
                raise BadRequest(f"page {page_id} records no image size, so a box has nothing to lie on")
            box = request.box
            if (box.w <= 0 or box.h <= 0 or box.x < 0 or box.y < 0
                    or box.x + box.w > page.width or box.y + box.h > page.height):
                raise BadRequest("The box must lie inside the page image.")
            key = f"{request.idempotency_key}:line" if request.idempotency_key else None
            line, created = self._page_line(conn, page, request.client_id, key)
            unit = self._new_unit(conn, UnitRequest(line_id=line.id, box=box, client_id=request.client_id,
                                                    idempotency_key=request.idempotency_key))
            return {"line": created, "unit": unit}

    def _page_line(self, conn: sqlite3.Connection, page: Page, client_id: str | None,
                   key: str | None, *, role: Literal["transcriber", "model"] = "transcriber"
                   ) -> tuple[Line, dict[str, Any] | None]:
        """The page's own line, created inside the caller's transaction when the page has none yet.

        Returns the line and the result of its creation, or None when it already existed.
        """
        lines = self._lines_of_page(conn, page.id)
        line = next((line for line in lines if line.page_scope), None)
        if line is not None:
            return line, None
        line = Line(
            id=f"{page.id}:l{_next_number([record.id for record in lines], f'{page.id}:l')}",
            page_id=page.id,
            seq=max((record.seq for record in lines), default=-1) + 1,
            box=Box(x=0, y=0, w=page.width, h=page.height),
            role=LineRole.OTHER,
            text_raw="",
            text="",
            match_method=MANUAL,
            meta={"scope": PAGE_SCOPE},
        )
        event = _created("line", line, client_id, role=role)
        state = self._state_for(conn, event)
        return line, self._commit_within(conn, _change(state, event, guard=False), state, client_id, key)

    def propose_units(self, page_id: str, proposals: Sequence[Any], proposer: str, *,
                      image_size: tuple[int, int], script: Script = Script.UNKNOWN) -> dict[str, Any]:
        """Record the boxes a detector proposed on a page photo as machine units on the page's own line.

        `proposals` carry `x`, `y`, `w`, `h` in pixels of the image the detector read, `kind` (`mark`
        `circle` or `character`), `score` and `features`; `image_size` is that image's (width, height), and the
        boxes are scaled to the pixels of the page record, as a drawn box is. Each becomes a unit with
        method `detect`, review `machine`, no character, kind `char` for a mark and `punctuation` for
        a circle, and `meta.proposer` naming the proposer's version; its id is
        `{line_id}:{run}:{n}`, with `run` a short hash of that version. `script` is the script the
        units are filed under before anyone reads them, when the source is written in one.

        The proposals of one version are recorded once per page: when any unit of the page, active
        or retired, already carries this version, nothing is written, so a proposal a reviewer
        removed does not come back. Proposals of an earlier version of the same proposer (the name up
        to its last hyphen: `interlinear-1` before `interlinear-2`) that nobody has touched (still
        `machine`, still active, still without a character) are retired first; another proposer's
        proposals, manual units and
        units a reviewer confirmed are never changed, and a proposal overlapping any active unit of
        the page by more than half its area is left out. Every write is an event of the review log,
        role `model`, so `atlas review apply` reproduces the units.

        Returns `{"page", "created", "retired", "skipped"}`: the page id, the units created, the
        earlier proposals retired, and `skipped` true when this version had already been recorded.
        """
        page = self.page(page_id)
        if page is None:
            raise NotFound(f"no page {page_id}")
        if not page.width or not page.height:
            raise BadRequest(f"page {page_id} records no image size, so a box has nothing to lie on")
        width, height = image_size
        sx, sy = page.width / width, page.height / height
        run = hashlib.sha256(proposer.encode()).hexdigest()[:8]
        client = f"proposer:{proposer}"
        with self._lock, self._connection() as conn, self._transaction(conn):
            rows = conn.execute("SELECT data FROM units WHERE page_id = ?", (page_id,))
            units = [Unit.model_validate_json(row["data"]) for row in rows]
            if any(unit.meta.get("proposer") == proposer for unit in units):
                return {"page": page_id, "created": [], "retired": [], "skipped": True}
            # The proposals a person removed: retired by an event that no model wrote.
            gone = [unit.id for unit in units if not unit.active and unit.method == DETECT]
            rejected = {row["target_id"] for row in conn.execute(
                f"SELECT target_id FROM events WHERE field = 'active' AND role != 'model' "
                f"AND target_id IN ({','.join('?' * len(gone))})", gone)} if gone else set()
            retired = []
            for unit in units:
                if (unit.active and unit.method == DETECT and unit.review == ReviewState.MACHINE
                        and not unit.unicode and unit.meta.get("proposer") not in (None, proposer)
                        and _family(unit.meta["proposer"]) == _family(proposer)):
                    event = Review(id="", target_type="unit", target_id=unit.id, field="active", new=False,
                                   role="model", actor=client, evidence=json.dumps({"superseded_by": proposer}),
                                   at=datetime.now(UTC))
                    state = self._state_for(conn, event)
                    self._commit_within(conn, _change(state, event, guard=False), state, client, None)
                    retired.append(unit.id)
            # A box stands against new proposals while it is active, and after a reviewer removed it:
            # a proposal someone rejected does not come back with the next version of the proposer.
            standing = [unit.box for unit in units if unit.box and unit.id not in retired
                        and (unit.active or (unit.method == DETECT and unit.id in rejected))]
            boxes = []
            for proposal in proposals:
                x0, y0 = max(0, round(proposal.x * sx)), max(0, round(proposal.y * sy))
                x1 = min(page.width, round((proposal.x + proposal.w) * sx))
                y1 = min(page.height, round((proposal.y + proposal.h) * sy))
                box = Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0)
                if box.w <= 0 or box.h <= 0 or any(_covered(box, other) > 0.5 for other in standing):
                    continue
                boxes.append((box, proposal))
            if not boxes:
                return {"page": page_id, "created": [], "retired": retired, "skipped": False}
            line, _ = self._page_line(conn, page, client, None, role="model")
            created = []
            for number, (box, proposal) in enumerate(boxes):
                circle = proposal.kind == "circle"
                unit = Unit(
                    id=f"{line.id}:{run}:{number}",
                    document_id=page.document_id,
                    page_id=page_id,
                    line_id=line.id,
                    box=box,
                    kind=UnitKind.PUNCTUATION if circle else UnitKind.CHAR,
                    classification=Classification.UNASSESSED,
                    script=script,
                    method=DETECT,
                    confidence=Confidence(detection=proposal.score, model=proposer),
                    review=ReviewState.MACHINE,
                    meta={"proposer": proposer, "proposal": proposal.kind, **dict(proposal.features)},
                )
                event = _created("unit", unit, client, role="model")
                state = self._state_for(conn, event)
                self._commit_within(conn, _change(state, event, guard=False), state, client, None)
                created.append(unit.id)
            return {"page": page_id, "created": created, "retired": retired, "skipped": False}

    def _new_unit(self, conn: sqlite3.Connection, request: UnitRequest) -> dict[str, Any]:
        """Create a unit on an existing line inside the caller's transaction."""
        line = self._line_row(conn, request.line_id)
        if line is None:
            raise NotFound(f"no line {request.line_id}")
        existing = self._units_of_line(conn, request.line_id, active=False)
        page = self.page(line.page_id)
        unit = Unit(
            id=f"{request.line_id}:m{_next_number([record.id for record in existing], f'{request.line_id}:m')}",
            document_id=page.document_id if page else None,
            page_id=line.page_id,
            line_id=request.line_id,
            seq=request.seq,
            box=request.box,
            text_source=request.text_source,
            unicode=request.unicode,
            kind=request.kind,
            granularity=request.granularity,
            classification=request.classification,
            script=request.script,
            voicing=request.voicing,
            method=MANUAL,
            review=ReviewState.TRANSCRIBER,
        )
        event = _created("unit", unit, request.client_id)
        state = self._state_for(conn, event)
        change = _change(state, event, guard=False)
        return self._commit_within(conn, change, state, request.client_id, request.idempotency_key)

    def export(self) -> dict[str, int]:
        """Write the state back to the dataset tables and the events to `reviews.jsonl`."""
        with self._lock, self._connection() as conn:
            lines = self._all_lines(conn)
            units = self._all_units(conn)
            events = self._events(conn)
            damage = [dict(row) for row in conn.execute("SELECT * FROM crop_damage ORDER BY id")]
        counts: dict[str, int] = {}
        if damage:
            target = self.directory / DAMAGE_LOG
            pending = target.with_suffix(".jsonl.tmp")
            with pending.open("w", encoding="utf-8") as handle:
                for decision in damage:
                    handle.write(json.dumps(decision, ensure_ascii=False) + "\n")
            pending.replace(target)
        for name, records, model in (("documents", self.documents(), Document),
                                     ("pages", list(self.pages().values()), Page),
                                     ("lines", lines, Line), ("units", units, Unit)):
            path = self.dataset.tables[name]
            if path is None and not records:
                counts[name] = 0
                continue
            target = path if path is not None else self.directory / f"{name}.parquet"
            written = tables.write(
                target,
                records,
                model,
                shard=target.is_dir(),
                command=f"atlas review apply {self.directory}",
            )
            if name in ("lines", "units"):
                counts[name] = written
        log = self.directory / LOG_NAME
        with log.open("w", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n")
        counts["reviews"] = len(events)
        with self._lock, self._connection() as conn:
            self._set_meta(conn, "exported_events", str(len(events)))
            if damage:
                self._set_meta(conn, "exported_damage", str(damage[-1]["id"]))
        return counts

    def rebuild(self) -> dict[str, int]:
        """Rebuild the state from the tables and the log, repair it and report what changed.

        Events the store does not have are taken from `reviews.jsonl` first; then every event is
        replayed over the tables in order. An event whose effect is already present is left alone, so
        a rebuilt store equals the tables it was built from. `repaired` counts the state rows the
        rebuild changed, `adopted` the events it took from the log, `skipped` the events that were
        already in effect.
        """
        with self._lock:
            imported = self._import_log()
            with self._connection() as conn:
                events = self._events(conn)
                before_lines = {line.id: line for line in self._all_lines(conn)}
                before_units = {unit.id: unit for unit in self._all_units(conn)}
                state = State(self._table_records("lines"), self._table_records("units"))
                skipped = 0
                for event in events:
                    if _change(state, event, guard=True).skipped:
                        skipped += 1
                repaired = _differences(before_lines, state.lines) + _differences(before_units, state.units)
                self._write_state(conn, state, events, self._last_seq(conn))
            return {
                "lines": len(state.lines),
                "units": len(state.units),
                "events": len(events),
                "repaired": repaired,
                "adopted": imported,
                "skipped": skipped,
            }

    # -- the assertion ledger ---------------------------------------------------------------------

    def claim_submission(self, *, key: str, request: Any) -> dict[str, Any] | None:
        """The response to a ledger submission saved before under `key`, with its slots as they are now."""
        with self._lock, self._connection() as conn:
            previous = ledger.previous(conn, key, ledger.canonical(request))
            if previous is None:
                return None
            current = [ledger.current_row(row) for row in ledger.rows_for(conn, _response_keys(conn, previous))]
        return {**previous, "current": current}

    def write_claims(self, **claim: Any) -> dict[str, Any]:
        """Record one claim in the ledger and resolve its slot (`ledger.write_claims`), in one transaction."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = ledger.write_claims(conn, **claim)
            current = [ledger.current_row(row) for row in ledger.rows_for(conn, _response_keys(conn, response))]
        return {**response, "current": current}

    def act_on_claim(self, **action: Any) -> dict[str, Any]:
        """Accept, reject, retract or adjudicate one claim and resolve its slot (`ledger.act`)."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = ledger.act(conn, **action)
            current = [ledger.current_row(row) for row in ledger.rows_for(conn, _response_keys(conn, response))]
        return {**response, "current": current}

    def claims(self, subject: str, crop_version: str | None) -> dict[str, Any]:
        """A subject's resolved slots that hold on `crop_version`, and its claims with their actions."""
        with self._lock, self._connection() as conn:
            return {"subject": subject, "resolver": ledger.RESOLVER, "current": ledger.current(conn, subject, crop_version),
                    "history": ledger.history(conn, subject)}

    def damage_for(self, crops: Iterable[str]) -> dict[str, dict]:
        """Latest explicit cause decisions for just the visible crops, including explicit clears."""
        ids = list(crops)
        if not ids:
            return {}
        with self._lock, self._connection() as conn:
            rows = conn.execute("""
                SELECT d.crop,d.id,d.marked FROM json_each(?) ids JOIN crop_damage d ON d.id=(
                    SELECT id FROM crop_damage WHERE crop=ids.value ORDER BY id DESC LIMIT 1)
            """, (json.dumps(ids),))
            return {row["crop"]: {"damage_revision": row["id"], "insect_damage": bool(row["marked"])}
                    for row in rows}

    def set_insect_damage(self, crop: str, actor: str, request: str, previous: int, marked: bool) -> None:
        """Serialize decisions separately from unit reviews and never replay an old mark over a new one."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            saved = conn.execute("SELECT crop,previous,marked FROM crop_damage WHERE actor=? AND request=?",
                                 (actor, request)).fetchone()
            if saved:
                if tuple(saved) != (crop, previous, marked):
                    raise Conflict("different-damage-decision", target_id=crop)
                return
            latest = conn.execute("SELECT coalesce(max(id),0) FROM crop_damage WHERE crop=?", (crop,)).fetchone()[0]
            if latest != previous:
                raise Conflict("stale-damage-decision", target_id=crop, damage_revision=latest)
            conn.execute("INSERT INTO crop_damage(crop,actor,request,previous,marked) VALUES(?,?,?,?,?)",
                         (crop, actor, request, previous, marked))

    def set_form(self, **form: Any) -> dict[str, Any]:
        """Set or clear one crop's form (`crop_forms.set_form`) in one transaction, and return its form and
        the value of the reviewer's own claim it took back (`replaced`)."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = crop_forms.set_form(conn, **form)
            current = crop_forms.forms_for(conn, {form["crop"]: form["crop_version"]})
        return {"id": response["subject"], "form": current.get(response["subject"]), "replaced": response.get("replaced")}

    def forms_for(self, versions: dict[str, str | None]) -> dict[str, dict]:
        """Each crop's form, for crops given with their current evidence versions (`crop_forms.forms_for`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.forms_for(conn, versions)

    def set_crop_structure(self, **built: Any) -> dict[str, Any]:
        """Say what structure a crop is built as, or take the claim back (`crop_forms.set_crop_structure`),
        and return the crop's structure and form now with what the save took back."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = crop_forms.set_crop_structure(conn, **built)
            crop, version = built["crop"], built["crop_version"]
            return {"id": crop, "structure": crop_forms.built_as(conn, crop, version),
                    "form": crop_forms.forms_for(conn, {crop: version}).get(crop),
                    "replaced": response.get("replaced"), "replaced_form": response.get("form")}

    def built_as(self, crop: str, version: str | None) -> dict[str, Any] | None:
        """The structure a crop is said to be built as (`crop_forms.built_as`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.built_as(conn, crop, version)

    def set_written_for(self, **written: Any) -> dict[str, Any]:
        """Say a form is written for a grapheme, or take the claim back (`crop_forms.set_written_for`), and
        return the grapheme claimed and the graphemes the form writes now."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            crop_forms.set_written_for(conn, **written)
            return {"id": written["form"], "grapheme": refs.grapheme(written["grapheme"]) or written["grapheme"], "written_for": crop_forms.written_for(conn, written["form"])}

    def written_for(self, form: str) -> list[dict[str, Any]]:
        """The graphemes a form is written for (`crop_forms.written_for`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.written_for(conn, form)

    def set_structure(self, **filed: Any) -> dict[str, Any]:
        """File a form under a structure, or take the claim back (`crop_forms.set_structure`), and return
        the structures the form stands under now with those of the claims taken back."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = crop_forms.set_structure(conn, **filed)
            return {"id": response["subject"], "structures": crop_forms.structures_of(conn, response["subject"]),
                    "replaced": response.get("replaced", [])}

    def set_fold(self, **fold: Any) -> dict[str, Any]:
        """Fold one structure into another, or take the fold back (`crop_forms.set_fold`), and return
        where the structure stands now."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            response = crop_forms.set_fold(conn, **fold)
            standing = crop_forms.folds_of(conn, [response["subject"]]).get(response["subject"])
            return {"structure": response["subject"], "replaced": response.get("replaced"),
                    "folds_into": {**standing["head"], "by": standing["by"]} if standing else None}

    def folds_of(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Where each structure stands after its folds (`crop_forms.folds_of`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.folds_of(conn, ids)

    def claimed_structures(self, names: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
        """The 構形 readers filed each written value under (`crop_forms.claimed_structures`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.claimed_structures(conn, names)

    def legacy_structure(self, label: str, canonical_id: str, extra: Iterable[str] = ()) -> dict[str, str] | None:
        """The older `custom-ids` row for this label, if the canonical structure has no row yet."""
        with self._lock, self._connection() as conn:
            found = crop_forms.legacy_structure(conn, label, canonical_id, extra)
            return {"id": found.id, "label": found.label} if found is not None else None

    def finer_form_crops(self, boxes: Mapping[str, str | None],
                         char_of: Mapping[str, str] | None = None) -> set[str]:
        """Crop ids in `boxes` carrying a distinct finer `ids`/`ivs` form (`crop_forms.finer_form_crops`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.finer_form_crops(conn, boxes, char_of)

    def carried_forms(self, boxes: Mapping[str, str | None]) -> list[dict[str, Any]]:
        """The described forms these crops are claimed to have (`crop_forms.carried_forms`)."""
        with self._lock, self._connection() as conn:
            return crop_forms.carried_forms(conn, boxes)

    def resolve_claims(self, version_of, subjects: Iterable[str] | None = None) -> int:
        """Resolve the slots of `subjects` again, or every slot; `version_of` names each crop's current version."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            if subjects is None:
                return ledger.rebuild(conn, version_of)
            keys = ledger.slots(conn, subjects)
            ledger.resolve(conn, keys, version_of)
            return len(keys)

    # -- the store's own storage -----------------------------------------------------------------

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        target = f"{self.path.resolve().as_uri()}?mode=ro" if self.readonly else self.path
        conn = sqlite3.connect(target, uri=self.readonly, isolation_level=None, timeout=30.0)
        conn.row_factory = sqlite3.Row
        if not self.readonly:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _transaction(self, conn: sqlite3.Connection) -> Iterator[None]:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    def _schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(_SCHEMA)
        ledger.schema(conn)

    def _meta(self, conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def _table_records(self, name: str) -> list[Any]:
        path = self.dataset.tables[name]
        records = list(tables.read(path, tables.TABLES[name])) if path else []
        known = {row.id for row in records}
        with self._connection() as conn:
            records.extend(tables.TABLES[name].model_validate_json(row["data"])
                           for row in conn.execute(
                               "SELECT id, data FROM imported_records WHERE table_name = ? ORDER BY id",
                               (name,),
                           ) if row["id"] not in known)
        return records

    def _refresh_imports(self) -> None:
        """Notice a background publisher without requiring a server restart."""
        with self._lock:
            files = (self.path, Path(str(self.path) + "-wal"))
            stamp = tuple(file_stamp(path) for path in files)
            if stamp == self._imports_stamp:
                return
            with self._connection() as conn:
                generation = self._meta(conn, "imports_generation")
            if generation != self._imports_generation:
                self._pages = None
                self._documents = None
                self._imports_generation = generation
            self._imports_stamp = stamp

    def _source_stamp(self) -> str:
        """A fingerprint of the tables the store copies: their file names, sizes and mtimes."""
        parts: list[str] = []
        for name in ("lines", "units"):
            path = self.dataset.tables[name]
            if path is None:
                parts.append(f"{name}:-")
                continue
            if path.is_dir():
                files = sorted(path.glob("*.parquet"))
                detail = ";".join(f"{file.name}:{file.stat().st_size}:{int(file.stat().st_mtime)}" for file in files)
            else:
                detail = f"{path.stat().st_size}:{int(path.stat().st_mtime)}"
            parts.append(f"{name}:{detail}")
        return "|".join(parts)

    def _event_count(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()
        return int(row["n"]) if row else 0

    def _unexported_events(self, conn: sqlite3.Connection) -> int:
        """Review events the store holds that `reviews.jsonl` does not.

        `apply` writes the state to the tables and the events to the log, and records how many events
        it exported. When that count matches what the store holds, every decision is already in the
        log and the store can be rebuilt from the tables without losing one; anything else means work
        the log has never seen, which is what the store refuses to throw away. File times are not used
        for this: the database is written when the store closes, so it is routinely newer than the
        log it agrees with.
        """
        count = self._event_count(conn)
        if not count:
            return 0
        exported = self._meta(conn, "exported_events")
        return 0 if exported is not None and int(exported) == count else count

    def _replay_events(self, conn: sqlite3.Connection) -> None:
        """Apply the events the store already holds to the state that was just loaded."""
        events = self._events(conn)
        if not events:
            return
        state = State(self._all_lines(conn), self._all_units(conn))
        for event in events:
            _change(state, event, guard=True)
        self._write_state(conn, state, events, self._last_seq(conn))

    def _load(self, conn: sqlite3.Connection, stamp: str) -> None:
        """Copy the dataset tables into the store, once."""
        lines = self._table_records("lines")
        units = self._table_records("units")
        with self._transaction(conn):
            for line in lines:
                self._insert_line(conn, line)
            for unit in units:
                self._insert_unit(conn, unit)
            log = self.directory / DAMAGE_LOG
            if log.is_file() and not conn.execute("SELECT 1 FROM crop_damage LIMIT 1").fetchone():
                with log.open(encoding="utf-8") as handle:
                    conn.executemany(
                        "INSERT INTO crop_damage(id,crop,actor,request,previous,marked,at) "
                        "VALUES(:id,:crop,:actor,:request,:previous,:marked,:at)",
                        (json.loads(line) for line in handle if line.strip()),
                    )
                latest = conn.execute("SELECT coalesce(max(id),0) FROM crop_damage").fetchone()[0]
                self._set_meta(conn, "exported_damage", str(latest))
            self._set_meta(conn, "loaded", "1")
            self._set_meta(conn, "source_stamp", stamp)
            self._set_meta(conn, "schema_version", str(SCHEMA_VERSION))
            self._set_meta(conn, "state_seq", self._meta(conn, "state_seq") or "0")
            self._set_meta(conn, "created_at", datetime.now(UTC).isoformat(timespec="seconds"))

    def _line_document(self, line: Line) -> str | None:
        page = self.pages().get(line.page_id)
        return page.document_id if page else None

    def _insert_line(self, conn: sqlite3.Connection, line: Line) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO lines (id, document_id, page_id, seq, data) VALUES (?, ?, ?, ?, ?)",
            (line.id, self._line_document(line), line.page_id, line.seq, _dump(line)),
        )

    def _insert_unit(self, conn: sqlite3.Connection, unit: Unit) -> None:
        page = self.pages().get(unit.page_id) if unit.page_id else None
        document_id = unit.document_id or (page.document_id if page else None)
        conn.execute(
            "INSERT OR REPLACE INTO units (id, document_id, page_id, line_id, seq, active, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (unit.id, document_id, unit.page_id, unit.line_id, unit.seq, int(unit.active), _dump(unit)),
        )

    def _line_row(self, conn: sqlite3.Connection, line_id: str) -> Line | None:
        row = conn.execute("SELECT data FROM lines WHERE id = ?", (line_id,)).fetchone()
        return Line.model_validate_json(row["data"]) if row else None

    def _unit_row(self, conn: sqlite3.Connection, unit_id: str) -> Unit | None:
        row = conn.execute("SELECT data FROM units WHERE id = ?", (unit_id,)).fetchone()
        return Unit.model_validate_json(row["data"]) if row else None

    def _lines_of_page(self, conn: sqlite3.Connection, page_id: str) -> list[Line]:
        rows = conn.execute(
            "SELECT data FROM lines WHERE page_id = ? ORDER BY (seq IS NULL), seq, id", (page_id,)
        )
        return [Line.model_validate_json(row["data"]) for row in rows]

    def _units_of_line(self, conn: sqlite3.Connection, line_id: str, *, active: bool = True) -> list[Unit]:
        clause = " AND active = 1" if active else ""
        rows = conn.execute(
            f"SELECT data FROM units WHERE line_id = ?{clause} ORDER BY (seq IS NULL), seq, id", (line_id,)
        )
        return [Unit.model_validate_json(row["data"]) for row in rows]

    def _units_of_page(self, conn: sqlite3.Connection, page_id: str) -> list[Unit]:
        rows = conn.execute("SELECT data FROM units WHERE page_id = ? AND active = 1", (page_id,))
        return [Unit.model_validate_json(row["data"]) for row in rows]

    def _all_lines(self, conn: sqlite3.Connection) -> list[Line]:
        return [Line.model_validate_json(row["data"]) for row in conn.execute("SELECT data FROM lines ORDER BY id")]

    def _all_units(self, conn: sqlite3.Connection) -> list[Unit]:
        return [Unit.model_validate_json(row["data"]) for row in conn.execute("SELECT data FROM units ORDER BY id")]

    def _revision_map(self, conn: sqlite3.Connection) -> dict[str, int]:
        """Every target's revision: its base from the last history reset plus its events since."""
        found = {row["target_id"]: row["base"] for row in conn.execute("SELECT * FROM revision_bases")}
        for row in conn.execute("SELECT * FROM revisions"):
            found[row["target_id"]] = found.get(row["target_id"], 0) + row["revision"]
        return found

    def _revision(self, conn: sqlite3.Connection, target_id: str) -> int:
        row = conn.execute(
            "SELECT coalesce((SELECT base FROM revision_bases WHERE target_id = ?), 0)"
            " + coalesce((SELECT revision FROM revisions WHERE target_id = ?), 0) AS revision",
            (target_id, target_id),
        ).fetchone()
        return row["revision"]

    def _group_counts(self) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
        with self._connection() as conn:
            lines = {
                row["document_id"]: row["n"]
                for row in conn.execute("SELECT document_id, count(*) AS n FROM lines GROUP BY document_id")
            }
            units = {
                row["document_id"]: row["n"]
                for row in conn.execute(
                    "SELECT document_id, count(*) AS n FROM units WHERE active = 1 GROUP BY document_id"
                )
            }
            reviewed = {
                row["document_id"]: row["n"]
                for row in conn.execute(
                    "SELECT units.document_id AS document_id, count(*) AS n FROM units "
                    "JOIN revisions ON revisions.target_id = units.id WHERE units.active = 1 "
                    "GROUP BY units.document_id"
                )
            }
        return lines, units, reviewed

    def _state_dump(self, conn: sqlite3.Connection, target_type: str, target_id: str) -> dict[str, Any] | None:
        record: Line | Unit | None = None
        if target_type == "unit":
            record = self._unit_row(conn, target_id)
        elif target_type == "line":
            record = self._line_row(conn, target_id)
        return record.model_dump(mode="json") if record else None

    def _check_target(self, conn: sqlite3.Connection, request: ReviewRequest) -> None:
        """Refuse a review of a page, a document or a group that the dataset does not have, and a recut,
        which only the import that brings a redrawn box back records."""
        if request.field == RECUT:
            raise BadRequest("a recut is recorded by the import that brings its box back")
        if request.target_type == "page" and request.target_id not in self.pages():
            raise NotFound(f"no page {request.target_id}")
        if request.target_type == "document" and self.document(request.target_id) is None:
            raise NotFound(f"no document {request.target_id}")
        if request.target_type == "group":
            path = self.dataset.tables["groups"]
            groups = tables.read(path, tables.TABLES["groups"]) if path else []
            if not any(group.id == request.target_id for group in groups):
                raise NotFound(f"no group {request.target_id}")

    def _state_for(self, conn: sqlite3.Connection, event: Review) -> State:
        """The records a change may touch, read from the store."""
        if event.field == CREATE:
            new = event.new if isinstance(event.new, dict) else {}
            if event.target_type == "unit":
                line_id = new.get("line_id")
                line = self._line_row(conn, line_id) if isinstance(line_id, str) else None
                return State([line] if line else [], self._units_of_line(conn, line_id) if line else [])
            page_id = new.get("page_id")
            return State(self._lines_of_page(conn, page_id) if isinstance(page_id, str) else [])
        if event.field == SEGMENTATION:
            unit = self._unit_row(conn, event.target_id)
            if unit is None:
                raise NotFound(f"no unit {event.target_id}")
            line = self._line_row(conn, unit.line_id) if unit.line_id else None
            siblings = self._units_of_line(conn, unit.line_id, active=False) if unit.line_id else [unit]
            # A machine split may not cover a unit of another line either, and a replay over the
            # whole dataset checks against the whole page, so the record checks the same neighbours.
            page = self._units_of_page(conn, unit.page_id) if unit.page_id else []
            by_id = {other.id: other for other in page}
            by_id.update((sibling.id, sibling) for sibling in siblings)
            return State([line] if line else [], list(by_id.values()))
        if event.target_type == "unit":
            unit = self._unit_row(conn, event.target_id)
            if unit is None:
                raise NotFound(f"no unit {event.target_id}")
            return State(units=[unit])
        if event.target_type == "line":
            line = self._line_row(conn, event.target_id)
            if line is None:
                raise NotFound(f"no line {event.target_id}")
            return State(lines=[line])
        return State()

    def _by_key(self, conn: sqlite3.Connection, client_id: str | None, key: str | None) -> sqlite3.Row | None:
        if not key:
            return None
        return conn.execute(
            "SELECT * FROM events WHERE client_id = ? AND idempotency_key = ?", (client_id or "", key)
        ).fetchone()

    def reviewer_judgements(self, *, before: int | None = None, actor: str | None = None,
                            limit: int = 100) -> list[tuple[int, Review]]:
        """Reviewer `review` events, newest first, as (seq, event): a page of the edit history.

        `before` is a `seq` from an earlier page, so a page stays put while new events arrive.
        """
        where, values = ["role = 'reviewer'", "field = 'review'"], []
        if before is not None:
            where.append("seq < ?")
            values.append(before)
        if actor is not None:
            where.append("actor = ?")
            values.append(actor)
        sql = f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY seq DESC LIMIT ?"
        with self._lock, self._connection() as conn:
            return [(int(row["seq"]), _review(row)) for row in conn.execute(sql, (*values, limit))]

    def events_by_id(self, ids: Iterable[str]) -> dict[str, Review]:
        """The events named, by id; at most one page of history asks at a time."""
        wanted = list(dict.fromkeys(ids))[:500]
        if not wanted:
            return {}
        marks = ",".join("?" * len(wanted))
        with self._lock, self._connection() as conn:
            return {row["id"]: _review(row) for row in conn.execute(f"SELECT * FROM events WHERE id IN ({marks})", wanted)}

    def _events(self, conn: sqlite3.Connection) -> list[Review]:
        return [_review(row) for row in conn.execute("SELECT * FROM events ORDER BY seq")]

    def _last_seq(self, conn: sqlite3.Connection) -> int:
        # The AUTOINCREMENT watermark survives a deliberate history reset. Event ids
        # must never recycle an earlier rv id when the event table has been emptied.
        row = conn.execute("SELECT MAX(COALESCE((SELECT MAX(seq) FROM events), 0), "
                           "COALESCE((SELECT seq FROM sqlite_sequence WHERE name='events'), 0)) AS seq").fetchone()
        return int(row["seq"])

    def _commit_within(
        self,
        conn: sqlite3.Connection,
        change: Change,
        state: State,
        client_id: str | None,
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        """Append the event and write the state it implies, inside the caller's own transaction.

        Both land in the one transaction the caller holds, the way `record_batch` writes an entire
        round: a reader — including a history reset's own locked read — sees the event with its
        state, or sees neither, never one without the other. The result is stored with the state, so
        a repeated `idempotency_key` needs no work beyond reading it back.
        """
        seq = self._last_seq(conn) + 1
        event = change.event.model_copy(update={"id": f"rv{seq:08d}"})
        conn.execute(
            "INSERT INTO events (id, target_type, target_id, field, old, new, role, actor, evidence, at, "
            "client_id, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event.id,
                event.target_type,
                event.target_id,
                event.field,
                _json(event.old),
                _json(event.new),
                event.role,
                event.actor,
                event.evidence,
                event.at.isoformat(),
                client_id or "",
                idempotency_key,
            ),
        )
        change.event = event
        self._persist(conn, state, change)
        self._advance(conn, event)
        result = self._build_result(conn, event, change, state)
        conn.execute("UPDATE events SET result = ? WHERE id = ?", (_json(result), event.id))
        self._set_meta(conn, "state_seq", str(seq))
        return result

    def _persist(self, conn: sqlite3.Connection, state: State, change: Change) -> None:
        for record in change.records():
            record = state.get(record.id) or record
            if isinstance(record, Unit):
                self._insert_unit(conn, record)
            else:
                self._insert_line(conn, record)

    def _advance(self, conn: sqlite3.Connection, event: Review) -> None:
        """Move the target's revision as `event` does (`advanced`)."""
        revision = self._revision(conn, event.target_id)
        step = advanced(revision, event) - revision
        if step:
            conn.execute(
                "INSERT INTO revisions (target_id, revision) VALUES (?, ?) "
                "ON CONFLICT(target_id) DO UPDATE SET revision = revision + excluded.revision",
                (event.target_id, step),
            )

    def _build_result(
        self, conn: sqlite3.Connection, event: Review, change: Change, state: State
    ) -> dict[str, Any]:
        target = state.get(event.target_id)
        return {
            "id": event.id,
            "target_type": event.target_type,
            "target_id": event.target_id,
            "field": event.field,
            "revision": self._revision(conn, event.target_id),
            "duplicate": False,
            "review": event.model_dump(mode="json"),
            "state": target.model_dump(mode="json") if target is not None else None,
            "created": [record.id for record in change.created],
            "retired": [record.id for record in change.retired],
            "warnings": list(change.warnings),
        }

    def _result(self, conn: sqlite3.Connection, row: sqlite3.Row, *, duplicate: bool) -> dict[str, Any]:
        """The earlier answer to a repeated `idempotency_key`, with the revision it has now."""
        stored = json.loads(row["result"]) if row["result"] else self._derived_result(conn, row)
        stored["duplicate"] = duplicate
        stored["revision"] = self._revision(conn, row["target_id"])
        return stored

    def _derived_result(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        """An answer rebuilt from the event, for an event a crash left without one."""
        event = _review(row)
        return {
            "id": event.id,
            "target_type": event.target_type,
            "target_id": event.target_id,
            "field": event.field,
            "revision": self._revision(conn, event.target_id),
            "duplicate": False,
            "review": event.model_dump(mode="json"),
            "state": self._state_dump(conn, event.target_type, event.target_id),
            "created": [],
            "retired": [],
            "warnings": [],
        }

    def _import_log(self) -> int:
        """Add the events `reviews.jsonl` has and the store does not; return how many."""
        log = self.directory / LOG_NAME
        if not log.exists():
            return 0
        known = {event.id for event in self.events()}
        missing: list[Review] = []
        for line in log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                event = Review.model_validate_json(line)
            except ValidationError as exc:
                raise BadRequest(f"{log}: {_problem(exc)}") from exc
            if event.id not in known:
                missing.append(event)
                known.add(event.id)
        if not missing:
            return 0
        with self._connection() as conn, self._transaction(conn):
            seq = self._last_seq(conn)
            for event in missing:
                seq += 1
                conn.execute(
                    "INSERT INTO events (seq, id, target_type, target_id, field, old, new, role, actor, "
                    "evidence, at, client_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '')",
                    (
                        seq,
                        event.id,
                        event.target_type,
                        event.target_id,
                        event.field,
                        _json(event.old),
                        _json(event.new),
                        event.role,
                        event.actor,
                        event.evidence,
                        event.at.isoformat(),
                    ),
                )
        return len(missing)

    def _write_state(
        self, conn: sqlite3.Connection, state: State, events: list[Review], state_seq: int
    ) -> None:
        """Replace the state and the revisions with what the log says they are."""
        # A seen crop was not changed, and a written form changes no decision, so neither event is a
        # revision: counting one here would give a rebuilt store other revisions than the live one
        # handed out. A recut moves past a revision of its own, which counts from the target's base.
        bases = {row["target_id"]: row["base"] for row in conn.execute("SELECT * FROM revision_bases")}
        revisions: dict[str, int] = {}
        for event in events:
            if event.field in UNREVISED:
                continue
            base = bases.get(event.target_id, 0)
            revisions[event.target_id] = advanced(base + revisions.get(event.target_id, 0), event) - base
        with self._transaction(conn):
            conn.execute("DELETE FROM lines")
            conn.execute("DELETE FROM units")
            conn.execute("DELETE FROM revisions")
            for line in state.lines.values():
                self._insert_line(conn, line)
            for unit in state.units.values():
                self._insert_unit(conn, unit)
            for target_id, revision in revisions.items():
                conn.execute(
                    "INSERT INTO revisions (target_id, revision) VALUES (?, ?)", (target_id, revision)
                )
            self._set_meta(conn, "state_seq", str(state_seq))
            self._set_meta(conn, "replayed_at", datetime.now(UTC).isoformat(timespec="seconds"))


def advanced(revision: int, event: Review) -> int:
    """The target's revision after `event`: one more, the same after an unrevised event, and after a
    recut one more than both the revision it had and the one its crop reached where it is published."""
    if event.field in UNREVISED:
        return revision
    if event.field == RECUT:
        return max(revision, int(event.new["published_revision"])) + 1
    return revision + 1


def _response_keys(conn: sqlite3.Connection, response: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """The slots a ledger write named, from the claims or actions it records."""
    ids = response.get("assertions") or [row[0] for row in conn.execute(
        "SELECT assertion FROM assertion_actions WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(response.get("actions", [])),))]
    return [tuple(row) for row in conn.execute(
        "SELECT DISTINCT subject,predicate,scope,slot FROM assertions WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))]


def apply(directory: Path) -> dict[str, int]:
    """Write the reviewed state back to the dataset tables and the events to `reviews.jsonl`.

    Returns the rows written per table and the number of events, `{"lines", "units", "reviews"}`.
    """
    return Store(Path(directory), exporting=True).export()


def replay(directory: Path) -> dict[str, int]:
    """Rebuild the store's state from the tables and the log, and repair what differs.

    Returns `{"lines", "units", "events", "repaired", "adopted", "skipped"}`: the sizes of the
    rebuilt state, the rows repaired, the events taken from `reviews.jsonl`, and the events that
    were already in effect.
    """
    return Store(Path(directory), rebuilding=True).rebuild()


# -- the change an event makes -------------------------------------------------------------------


def _change(state: State, event: Review, *, guard: bool) -> Change:
    """Compute the records one event produces and write them into `state`.

    With `guard` the change leaves an event alone whose effect the state already shows, which is how
    a log is replayed over tables that `apply` has already written. Without it every event is a
    decision the client has just made, and a target that cannot take it raises.
    """
    if event.field == CREATE:
        return _create_change(state, event, guard=guard)
    if event.field == SEGMENTATION:
        return _segment(state, event, guard=guard)
    if event.field in STATELESS or event.target_type not in ("unit", "line"):
        return Change(event=event)
    if guard and event.field in recorded_terms.FORMER_UNIT_FIELDS:
        # A recorded decision on a field units no longer have: it moved the revision and changes nothing.
        return Change(event=event)
    return _field_change(state, event, guard=guard)


def _field_change(state: State, event: Review, *, guard: bool) -> Change:
    record = state.get(event.target_id)
    if record is None:
        return _missing(event, guard)
    if isinstance(record, Unit) and not record.active:
        if guard:
            return Change(event=event, skipped=True)
        raise Conflict(
            "retired",
            target_type=event.target_type,
            target_id=event.target_id,
            state=record.model_dump(mode="json"),
        )
    if event.field not in type(record).model_fields:
        raise BadRequest(f"{event.target_type} {record.id} has no field {event.field!r}")
    before = getattr(record, event.field)
    data = record.model_dump(mode="json")
    data[event.field] = event.new
    try:
        after = type(record).model_validate(data)
    except ValidationError as exc:
        raise BadRequest(f"{event.field}: {_problem(exc)}") from exc
    if guard and getattr(after, event.field) == before:
        return Change(event=event, skipped=True)
    state.put(after)
    return Change(event=event.model_copy(update={"old": _plain(before)}), updated=[after])


def _create_change(state: State, event: Review, *, guard: bool) -> Change:
    model = Unit if event.target_type == "unit" else Line
    try:
        record = model.model_validate(recorded_terms.unit_record(event.new) if guard and model is Unit else event.new)
    except ValidationError as exc:
        raise BadRequest(f"{event.target_type}: {_problem(exc)}") from exc
    if state.get(record.id) is not None:
        if guard:
            return Change(event=event, skipped=True)
        raise BadRequest(f"{event.target_type} {record.id} exists already")
    state.put(record)
    return Change(event=event, created=[record])


def _segment(state: State, event: Review, *, guard: bool) -> Change:
    """Retire the inputs of a split or a merge and create the outputs, in one event."""
    new = event.new
    if not isinstance(new, dict) or len({"split", "merge"} & set(new)) != 1:
        raise BadRequest('segmentation needs {"split": [...]} or {"merge": [ids]}')
    if "split" in new:
        return _split(state, event, new["split"], guard=guard)
    return _merge(state, event, new["merge"], guard=guard)


def _split(state: State, event: Review, entries: Any, *, guard: bool) -> Change:
    unit = state.get(event.target_id)
    if unit is None:
        return _missing(event, guard)
    if not isinstance(unit, Unit):
        raise BadRequest(f"{event.target_id} is a line; only a unit can be split")
    if unit.line_id is None:
        raise BadRequest(f"unit {unit.id} has no line; it cannot be split")
    if not unit.active:
        if guard:
            return Change(event=event, skipped=True)
        raise Conflict(
            "retired",
            target_type="unit",
            target_id=unit.id,
            state=unit.model_dump(mode="json"),
        )
    if not isinstance(entries, list) or len(entries) < 2:
        raise BadRequest("a split needs at least two entries, each with a box")
    machine = event.role == "model"
    if machine:
        from .. import refs

        if unit.kind == UnitKind.LIGATURE or (unit.unicode and refs.ligature(unit.unicode)):
            raise BadRequest("An encoded ligature cannot be split automatically.")
    # A machine split is reproducible from the parent and the evidence it was made on, so the same
    # run over the same evidence mints the same children instead of a second generation of ids.
    run, evidence_sha = _run_key(unit.id, event.evidence) if machine else (None, None)
    number = _next_number(state.units, f"{unit.line_id}:m") - 1
    outputs = []
    boxes: list[tuple[Unit, Box]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or "box" not in entry:
            raise BadRequest("every split entry needs a box")
        if guard:
            entry = recorded_terms.unit_record(entry)
        unknown = set(entry) - SPLIT_KEYS
        if unknown:
            raise BadRequest(f"a split entry cannot set {', '.join(sorted(unknown))}")
        try:
            box = Box.model_validate(entry["box"])
        except ValidationError as exc:
            raise BadRequest(f"box: {_problem(exc)}") from exc
        if box.w <= 0 or box.h <= 0:
            raise BadRequest(f"box {box.x},{box.y},{box.w},{box.h}: w and h must be positive")
        if machine:
            # A machine split says what each child is; inheriting the parent's one character would
            # put the same identity on two boxes, which is the corruption a split exists to undo.
            if "unicode" not in entry:
                raise BadRequest("a machine split entry must state its own unicode")
            _inside_parent(box, unit.box)
        number += 1
        data = unit.model_dump(mode="json")
        data.update(entry)
        data.update(
            {
                "id": f"{unit.line_id}:{run}:{index}" if machine else f"{unit.line_id}:m{number}",
                "active": True,
                "split_into": [],
                "merged_into": None,
                "method": "detect-align" if machine else MANUAL,
                "review": (ReviewState.MACHINE if machine else ReviewState.TRANSCRIBER).value,
            }
        )
        if machine:
            data.update(_machine_child(data, entry, unit, event, evidence_sha))
        output = Unit.model_validate(data)
        boxes.append((output, box))
        outputs.append(output)
    if machine:
        try:
            _refuse_overlap([box for _, box in boxes], state, unit)
        except BadRequest:
            if guard:
                return Change(event=event, skipped=True)
            raise
    retired = unit.model_copy(update={"active": False, "split_into": [output.id for output in outputs]})
    state.put(retired)
    for output in outputs:
        state.put(output)
    line = state.lines.get(unit.line_id)
    warnings = _outside(outputs, line)
    updated = _renumber(state, unit.line_id, line.vertical if line else True)
    return Change(
        event=event.model_copy(update={"old": unit.model_dump(mode="json")}),
        updated=updated,
        created=[state.units[output.id] for output in outputs],
        retired=[retired],
        warnings=warnings,
    )


def _merge(state: State, event: Review, ids: Any, *, guard: bool) -> Change:
    if not isinstance(ids, list) or len(ids) < 2 or not all(isinstance(identifier, str) for identifier in ids):
        raise BadRequest("a merge needs the ids of at least two units")
    inputs: list[Unit] = []
    for identifier in ids:
        found = state.units.get(identifier)
        if found is None:
            return _missing(event, guard, f"no unit {identifier}")
        inputs.append(found)
    if event.target_id not in ids:
        raise BadRequest(f"the target {event.target_id} is not one of the merged units")
    lines = {unit.line_id for unit in inputs}
    if len(lines) != 1 or None in lines:
        raise BadRequest("a merge joins units of one line")
    line_id = next(iter(lines))
    if any(not unit.active for unit in inputs):
        if guard:
            return Change(event=event, skipped=True)
        retired = next(unit for unit in inputs if not unit.active)
        raise Conflict(
            "retired",
            target_type="unit",
            target_id=retired.id,
            state=retired.model_dump(mode="json"),
        )
    line = state.lines.get(line_id)
    vertical = line.vertical if line else True
    ordered = sorted(inputs, key=lambda unit: _order_key(unit, vertical))
    output_id = f"{line_id}:m{_next_number(state.units, f'{line_id}:m')}"
    boxes = [unit.box for unit in ordered]
    box = _union(boxes) if all(box is not None for box in boxes) else None
    unicodes = [unit.unicode for unit in ordered]
    texts = "".join(unit.text_source or "" for unit in ordered)
    data = ordered[0].model_dump(mode="json")
    data.update(
        {
            "id": output_id,
            "box": box.model_dump() if box else None,
            "text_source": texts or None,
            "unicode": " ".join(unicodes) if all(unicodes) else None,
            "kind": UnitKind.LIGATURE.value,
            "granularity": "char",
            "classification": Classification.UNASSESSED.value,
            "candidates": [],
            "voicing": None,
            "confidence": None,
            "antecedent_ids": [],
            "group_id": None,
            "active": True,
            "split_into": [],
            "merged_into": None,
            "method": MANUAL,
            "review": ReviewState.TRANSCRIBER.value,
        }
    )
    output = Unit.model_validate(data)
    state.put(output)
    retired = [unit.model_copy(update={"active": False, "merged_into": output_id}) for unit in ordered]
    for unit in retired:
        state.put(unit)
    warnings = _outside([output], line)
    updated = _renumber(state, line_id, vertical)
    return Change(
        event=event.model_copy(update={"old": [unit.model_dump(mode="json") for unit in ordered]}),
        updated=updated,
        created=[state.units[output.id]],
        retired=retired,
        warnings=warnings,
    )


def _missing(event: Review, guard: bool, message: str | None = None) -> Change:
    if guard:
        return Change(event=event, skipped=True)
    raise NotFound(message or f"no {event.target_type} {event.target_id}")


def _run_key(parent_id: str, evidence: str | None) -> tuple[str, str]:
    """The run digest of a machine split: short id fragment, and the evidence it was made on."""
    digest = hashlib.sha256((evidence or "").encode("utf-8")).hexdigest()
    run = hashlib.sha256(f"{parent_id}:{digest}".encode()).hexdigest()[:8]
    return run, digest


def _machine_child(data: dict[str, Any], entry: dict[str, Any], parent: Unit, event: Review,
                   evidence_sha: str | None) -> dict[str, Any]:
    """What a machine-split child carries that a reviewer's child does not.

    The child is a pipeline's proposal, not a transcriber's record: its own crop is cleared (the
    parent's crop is not the child's picture), the parent's scoring is dropped because it was never
    measured on this box, the repair note the parent may carry is cleared because the split is what
    answers it, and the link back to the run that produced it is written where a reader can find it.
    The transcription and the script are the child's own: stated by the entry, or else its character
    and the script of that one character. The event's own evidence is left exactly as the caller sent it.
    """
    from .. import refs
    from ..unit_scope import character_count, encoded_text

    text = encoded_text(data.get("unicode")) or entry.get("text_source") or ""
    single = character_count(text) == 1
    script = entry.get("script") or (refs.script_of(text) if single else Script.UNKNOWN).value
    meta = {key: value for key, value in (data.get("meta") or {}).items()
            if key not in ("alignment_repair", "feedback_repair", "feedback_split", "segmentation_scan")}
    meta["feedback_split"] = {"parent_id": parent.id, "evidence_sha256": evidence_sha,
                             "model": event.actor, "automated": True}
    try:
        stated = json.loads(event.evidence or "{}")
    except ValueError:
        stated = {}
    if isinstance(stated, dict) and stated.get("basis"):
        # The split followed what a reviewer typed; name that review so the child can be traced to it.
        meta["feedback_split"].update(basis=stated["basis"], source_event_id=stated.get("source_event_id"))
    return {"meta": meta, "crop": None, "crop_sha256": None, "candidates": [], "confidence": None,
            "group_id": None, "antecedent_ids": [], "voicing": None,
            "classification": Classification.UNASSESSED.value,
            "text_source": entry.get("text_source", text or None), "script": script,
            "kind": UnitKind.CHAR.value if single else UnitKind.SEQUENCE.value,
            "granularity": "char" if single else "sequence"}


def _inside_parent(box: Box, parent: Box | None) -> None:
    """A machine child stays inside the box it was split from; anything else is not that glyph."""
    if parent is None:
        raise BadRequest("A machine split needs the parent box.")
    if (box.x < parent.x or box.y < parent.y
            or box.x + box.w > parent.x + parent.w or box.y + box.h > parent.y + parent.h):
        raise BadRequest(f"box {box.x},{box.y},{box.w},{box.h} leaves the box of {parent.x},{parent.y},{parent.w},{parent.h}")


def _refuse_overlap(boxes: list[Box], state: State, parent: Unit) -> None:
    """Two boxes of one split, or a child and a neighbour, may not cover the same pixels.

    A placement the aligner rejected claims no pixels: it is not a neighbour.
    """
    for index, box in enumerate(boxes):
        for other in boxes[index + 1:]:
            if _overlaps(box, other):
                raise BadRequest("two boxes of one machine split overlap")
    for unit in state.units.values():
        if (unit.id == parent.id or not unit.active or unit.page_id != parent.page_id or unit.box is None
                or unit.review == ReviewState.REJECTED):
            continue
        for box in boxes:
            if _overlaps(box, unit.box):
                raise BadRequest(f"box {box.x},{box.y},{box.w},{box.h} covers {unit.id}")


def _overlaps(first: Box, second: Box) -> bool:
    """Whether two boxes share pixels; touching edges do not count."""
    return (first.x < second.x + second.w and second.x < first.x + first.w
            and first.y < second.y + second.h and second.y < first.y + first.h)


def _renumber(state: State, line_id: str, vertical: bool) -> list[Unit]:
    """Number the active units of a line from the top (or the left), 0-based."""
    active = sorted(
        (unit for unit in state.units.values() if unit.line_id == line_id and unit.active),
        key=lambda unit: _order_key(unit, vertical),
    )
    changed = []
    for index, unit in enumerate(active):
        if unit.seq != index:
            unit = unit.model_copy(update={"seq": index})
            state.units[unit.id] = unit
            changed.append(unit)
    return changed


def _outside(outputs: list[Unit], line: Line | None) -> list[str]:
    """Flag an output whose box leaves the box of its line; the split is accepted either way."""
    if line is None or line.box is None:
        return []
    warnings = []
    for unit in outputs:
        box = unit.box
        if box is None:
            continue
        if (
            box.x < line.box.x
            or box.y < line.box.y
            or box.x + box.w > line.box.x + line.box.w
            or box.y + box.h > line.box.y + line.box.h
        ):
            warnings.append(f"unit {unit.id} box {box.x},{box.y},{box.w},{box.h} leaves line {line.id}")
    return warnings


def _order_key(unit: Unit, vertical: bool) -> tuple[int, int, int, str]:
    """Reading order within a line: down the page for vertical text, across it otherwise."""
    if unit.box is None:
        return (1, unit.seq if unit.seq is not None else 1 << 30, 0, unit.id)
    return (
        0,
        unit.box.y if vertical else unit.box.x,
        unit.box.x if vertical else unit.box.y,
        unit.id,
    )


def _union(boxes: list[Box]) -> Box:
    left = min(box.x for box in boxes)
    top = min(box.y for box in boxes)
    right = max(box.x + box.w for box in boxes)
    bottom = max(box.y + box.h for box in boxes)
    return Box(x=left, y=top, w=right - left, h=bottom - top)


def _covered(box: Box, other: Box) -> float:
    """The share of `box` that `other` covers."""
    w = min(box.x + box.w, other.x + other.w) - max(box.x, other.x)
    h = min(box.y + box.h, other.y + other.h) - max(box.y, other.y)
    return max(0, w) * max(0, h) / (box.w * box.h)


def _next_number(ids: Iterable[str], prefix: str) -> int:
    """One past the highest number an id with this prefix carries."""
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    numbers = [int(found.group(1)) for identifier in ids if (found := pattern.match(identifier))]
    return max(numbers, default=0) + 1


def _disagrees(unit: Unit) -> bool:
    """Whether the classifier left the unit open or ranked another code point first."""
    if unit.classification in (Classification.AMBIGUOUS, Classification.UNIDENTIFIED):
        return True
    if not unit.candidates:
        return False
    best = max(unit.candidates, key=lambda candidate: candidate.p)
    return best.unicode != (unit.unicode or "")


def _differences(before: dict[str, Any], after: dict[str, Any]) -> int:
    """How many records the rebuild added, dropped or changed."""
    changed = sum(1 for ident, record in after.items() if ident not in before or before[ident] != record)
    return changed + sum(1 for ident in before if ident not in after)


def _created(target_type: Literal["unit", "line"], record: Line | Unit, client_id: str | None, *,
             role: Literal["transcriber", "model"] = "transcriber") -> Review:
    """The event that brings a record a reviewer drew, or a detector proposed, into the log."""
    return Review(
        id="",
        target_type=target_type,
        target_id=record.id,
        field=CREATE,
        old=None,
        new=record.model_dump(mode="json"),
        role=role,
        actor=client_id,
        at=datetime.now(UTC),
    )


def _review(row: sqlite3.Row) -> Review:
    """A row of the event table as a record of the log."""
    return Review(
        id=row["id"],
        target_type=row["target_type"],
        target_id=row["target_id"],
        field=row["field"],
        old=json.loads(row["old"]) if row["old"] is not None else None,
        new=json.loads(row["new"]) if row["new"] is not None else None,
        role=row["role"],
        actor=row["actor"],
        evidence=row["evidence"],
        at=datetime.fromisoformat(row["at"]),
    )


def _dump(record: Line | Unit) -> str:
    return record.model_dump_json()


def _json(value: Any) -> str:
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True)


def _plain(value: Any) -> Any:
    """A value as JSON can hold it: models and enums written out."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if hasattr(value, "value"):
        return value.value
    return value


def _problem(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}" for problem in exc.errors()[:3]
    )


def _family(proposer: str) -> str:
    """A proposer's name without its version: `interlinear` of `interlinear-1`."""
    return proposer.rsplit("-", 1)[0]
