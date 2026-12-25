"""Field-level human locks and automated provenance for crops.

The four independently owned fields are bbox, grapheme, form and style. An automated writer may
fill an empty field whatever is said about the crop, and may replace a value only while the field has no
row in :data:`LOCK_TABLE` and the crop has no standing issue, or where the job names the crop; the SQL
guards here make that condition explicit for the publisher and other batch writers. A
human judgement writes a lock row. ``NULL`` provenance run references resolve to the ``legacy``
tag without rewriting the crop row.

The functions here operate on the local SQLite copy (or a fixture). The Worker has the matching
guards in ``apps/cloudflare/src/fieldLocks.ts``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum, StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any


class Field(IntEnum):
    BBOX = 0
    GRAPHEME = 1
    FORM = 2
    STYLE = 3


FIELD_NAMES: dict[Field, str] = {
    Field.BBOX: "bbox",
    Field.GRAPHEME: "grapheme",
    Field.FORM: "form",
    Field.STYLE: "style",
}
FIELD_STAGES: dict[Field, str] = {
    Field.BBOX: "cutter",
    Field.GRAPHEME: "ocr",
    Field.FORM: "form",
    Field.STYLE: "style",
}
STAGES: tuple[str, ...] = tuple(FIELD_STAGES.values())


class VerificationStatus(StrEnum):
    MACHINE_PREDICTED = "machine_predicted"
    HUMAN_VERIFIED = "human_verified"


class LockAction(StrEnum):
    LOCK = "lock"
    RELEASE = "release"
    INVALIDATE = "invalidate"
    CARRY = "carry"
    OVERRIDE = "override"
    BACKFILL = "backfill"


MACHINE_PREDICTED = VerificationStatus.MACHINE_PREDICTED
HUMAN_VERIFIED = VerificationStatus.HUMAN_VERIFIED
#: A run reference of ``NULL`` resolves to this tag.
LEGACY = "legacy"

LOCK_TABLE = "crop_field_locks"
AUDIT_TABLE = "field_lock_audit"


def _code(field: Field | int) -> int:
    try:
        return int(Field(field))
    except ValueError as error:
        raise ValueError(f"unknown field {field!r}") from error


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def encode_lock_value(value: Any) -> str | None:
    """The canonical JSON stored in a lock or audit row; ``None`` means no value."""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def decode_lock_value(value: str | None) -> Any:
    return None if value is None else json.loads(value)


def negative_verdict_sql(crop: str = "c") -> str:
    """Standing negative or issue verdicts that stop every automated write to a crop.

    The crop's flagged state is the materialised current review verdict. A forms-tool issue is
    read from the effective glyph row, or from the cluster for a glyph with no row of its own;
    the cluster's ``mixed`` issue is not a reported glyph. This matches how the Worker resolves
    the forms display.
    """
    return (
        f"({crop}.state=(SELECT code FROM codes WHERE field='state' AND key='flagged')"
        f" OR EXISTS (SELECT 1 FROM crops _fv"
        f" LEFT JOIN form_glyphs _fg ON _fg.crop=_fv.id"
        f" LEFT JOIN form_clusters _fc ON _fc.id=COALESCE(_fg.cluster,_fv.cluster)"
        f" WHERE _fv.id={crop}.id AND ("
        f"(_fg.crop IS NOT NULL AND _fg.issue IS NOT NULL)"
        f" OR (_fg.crop IS NULL AND _fc.issue IS NOT NULL AND _fc.issue<>'mixed'))))"
    )


def field_locked_sql(crop: str = "c", field: Field | int = Field.STYLE) -> str:
    """Whether the crop's field has a human lock, whatever cut it is anchored to.

    A redraw moves its bbox lock and removes the locks tied to older pixels; a lock whose anchor
    has not been reconciled still blocks an automated overwrite.
    """
    return (
        f"EXISTS (SELECT 1 FROM {LOCK_TABLE} _fl"
        f" WHERE _fl.crop={crop}.id AND _fl.field={_code(field)})"
    )


def field_empty_sql(crop: str = "c", field: Field | int = Field.STYLE) -> str:
    """Whether a field holds no value and no person's lock names one. A crop always has a box."""
    code = _code(field)
    blank = {
        Field.BBOX: "0",
        Field.GRAPHEME: f"{crop}.char IS NULL",
        Field.FORM: f"{crop}.form IS NULL",
        Field.STYLE: f"({crop}.style IS NULL OR {crop}.style IS (SELECT code FROM codes WHERE field='style' AND key='unassessed'))",
    }[Field(code)]
    return (
        f"({blank} AND NOT EXISTS (SELECT 1 FROM {LOCK_TABLE} _fe"
        f" WHERE _fe.crop={crop}.id AND _fe.field={code} AND _fe.verified_value IS NOT NULL))"
    )


def field_writable_sql(crop: str = "c", field: Field | int = Field.STYLE) -> str:
    """Condition for an automated value update to one field: an empty field is always open, since a flag
    or a withdrawn claim on it leaves no value to protect."""
    return (f"({field_empty_sql(crop, field)}"
            f" OR (NOT {field_locked_sql(crop, field)} AND NOT {negative_verdict_sql(crop)}))")


def cut_writable_sql(crop: str = "c") -> str:
    """Condition for an automated box or cut change.

    Changing the pixels invalidates every verification made on the old image, so no field may be
    locked. A pending bbox lock names the cut the redraw will settle into and still holds the crop
    here.
    """
    return (
        f"(NOT EXISTS (SELECT 1 FROM {LOCK_TABLE} _fl WHERE _fl.crop={crop}.id)"
        f" AND NOT {negative_verdict_sql(crop)})"
    )


@dataclass(frozen=True)
class FieldLock:
    crop: int
    field: Field
    cut: int
    revision: int
    value: str | None
    actor: str
    submission: str | None
    at: int


@dataclass(frozen=True)
class FieldState:
    field: Field
    status: VerificationStatus
    run_id: int | None
    version: str
    lock: FieldLock | None


@dataclass(frozen=True)
class RedrawResult:
    bbox: FieldLock
    invalidated: tuple[FieldLock, ...]
    created: bool


def field_states(conn: sqlite3.Connection, crop: int) -> dict[Field, FieldState]:
    """A crop's four field statuses and provenance versions for the read side."""
    row = conn.execute(
        """SELECT c.id, c.cut, c.revision,
                  c.bbox_run, vb.version AS bbox_version,
                  c.grapheme_run, vg.version AS grapheme_version,
                  c.form_run, vf.version AS form_version,
                  c.style_run, vs.version AS style_version,
                  l.field AS lock_field, l.cut AS lock_cut, l.revision AS lock_revision,
                  l.verified_value AS lock_value, l.actor AS lock_actor,
                  l.submission AS lock_submission, l.at AS lock_at
           FROM crops c
           LEFT JOIN pipeline_runs rb ON rb.id=c.bbox_run
           LEFT JOIN model_versions vb ON vb.id=rb.model_version
           LEFT JOIN pipeline_runs rg ON rg.id=c.grapheme_run
           LEFT JOIN model_versions vg ON vg.id=rg.model_version
           LEFT JOIN pipeline_runs rf ON rf.id=c.form_run
           LEFT JOIN model_versions vf ON vf.id=rf.model_version
           LEFT JOIN pipeline_runs rs ON rs.id=c.style_run
           LEFT JOIN model_versions vs ON vs.id=rs.model_version
           LEFT JOIN crop_field_locks l ON l.crop=c.id
           WHERE c.id=?""",
        (crop,),
    ).fetchall()
    if not row:
        raise LookupError(f"no crop {crop}")
    locks: dict[Field, FieldLock] = {}
    for r in row:
        if r[11] is not None:
            field = Field(r[11])
            locks[field] = FieldLock(
                crop=crop,
                field=field,
                cut=r[12],
                revision=r[13],
                value=r[14],
                actor=r[15],
                submission=r[16],
                at=r[17],
            )
    first = row[0]
    result: dict[Field, FieldState] = {}
    for field, column, run_index, version_index in (
        (Field.BBOX, "bbox", 3, 4),
        (Field.GRAPHEME, "grapheme", 5, 6),
        (Field.FORM, "form", 7, 8),
        (Field.STYLE, "style", 9, 10),
    ):
        run_id = first[run_index]
        lock = locks.get(field)
        result[field] = FieldState(
            field=field,
            status=HUMAN_VERIFIED if lock is not None else MACHINE_PREDICTED,
            run_id=run_id,
            version=first[version_index] or LEGACY,
            lock=lock,
        )
    return result


def register_pipeline_run(
    conn: sqlite3.Connection,
    *,
    stage: str,
    version: str,
    recipe_hash: str = "",
    code_commit: str = "",
    artifact_sha256: str = "",
    source: str | None = None,
    started_at: int | None = None,
) -> int:
    """Get or create the provenance stamp for a stage version and recipe.

    A repeated execution with the same model, recipe and commit reuses the row. The caller commits.
    """
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}")
    if not version:
        raise ValueError("version must not be empty")
    at = _now_ms() if started_at is None else started_at
    conn.execute(
        "INSERT OR IGNORE INTO model_versions(stage,version,artifact_sha256,created_at) VALUES(?,?,?,?)",
        (stage, version, artifact_sha256, at),
    )
    (model_version,) = conn.execute(
        "SELECT id FROM model_versions WHERE stage=? AND version=? AND artifact_sha256=?",
        (stage, version, artifact_sha256),
    ).fetchone()
    conn.execute(
        """INSERT OR IGNORE INTO pipeline_runs(model_version,recipe_hash,code_commit,source,started_at)
           VALUES(?,?,?,?,?)""",
        (model_version, recipe_hash, code_commit, source, at),
    )
    (run_id,) = conn.execute(
        "SELECT id FROM pipeline_runs WHERE model_version=? AND recipe_hash=? AND code_commit=?",
        (model_version, recipe_hash, code_commit),
    ).fetchone()
    return run_id


def insert_lock(conn: sqlite3.Connection, lock: FieldLock) -> bool:
    """Insert a lock unless the crop's field already has one. Returns whether a row was added."""
    cursor = conn.execute(
        f"""INSERT OR IGNORE INTO {LOCK_TABLE}
            (crop,field,cut,revision,verified_value,actor,submission,at)
            VALUES(?,?,?,?,?,?,?,?)""",
        (lock.crop, _code(lock.field), lock.cut, lock.revision, lock.value, lock.actor,
         lock.submission, lock.at),
    )
    return cursor.rowcount == 1


def upsert_lock(conn: sqlite3.Connection, lock: FieldLock) -> None:
    """Write a human judgement, replacing any lock on the same crop and field."""
    conn.execute(
        f"""INSERT INTO {LOCK_TABLE}(crop,field,cut,revision,verified_value,actor,submission,at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(crop,field) DO UPDATE SET
              cut=excluded.cut, revision=excluded.revision, verified_value=excluded.verified_value,
              actor=excluded.actor, submission=excluded.submission, at=excluded.at""",
        (lock.crop, _code(lock.field), lock.cut, lock.revision, lock.value, lock.actor,
         lock.submission, lock.at),
    )


def _get_lock(conn: sqlite3.Connection, crop: int, field: Field | int) -> FieldLock | None:
    code = _code(field)
    row = conn.execute(
        f"""SELECT crop,field,cut,revision,verified_value,actor,submission,at
            FROM {LOCK_TABLE} WHERE crop=? AND field=?""",
        (crop, code),
    ).fetchone()
    if row is None:
        return None
    return FieldLock(crop=row[0], field=Field(row[1]), cut=row[2], revision=row[3], value=row[4],
                     actor=row[5], submission=row[6], at=row[7])


def append_audit(
    conn: sqlite3.Connection,
    *,
    crop: int,
    field: Field | int,
    action: LockAction | str,
    old_cut: int | None,
    new_cut: int | None,
    old_value: str | None,
    new_value: str | None,
    actor: str | None,
    submission: str | None,
    reason: str | None,
    at: int,
) -> int:
    cursor = conn.execute(
        f"""INSERT INTO {AUDIT_TABLE}
            (crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (crop, _code(field), str(action), old_cut, new_cut, old_value, new_value, actor,
         submission, reason, at),
    )
    return int(cursor.lastrowid)


def release_lock(
    conn: sqlite3.Connection,
    crop: int,
    field: Field | int,
    *,
    actor: str,
    submission: str | None = None,
    reason: str | None = None,
    at: int | None = None,
) -> FieldLock | None:
    """Remove a human lock and record the release. The caller commits."""
    lock = _get_lock(conn, crop, field)
    if lock is None:
        return None
    now = _now_ms() if at is None else at
    conn.execute(f"DELETE FROM {LOCK_TABLE} WHERE crop=? AND field=?", (crop, _code(field)))
    append_audit(
        conn,
        crop=crop,
        field=field,
        action=LockAction.RELEASE,
        old_cut=lock.cut,
        new_cut=lock.cut,
        old_value=lock.value,
        new_value=None,
        actor=actor,
        submission=submission,
        reason=reason,
        at=now,
    )
    return lock


def settle_redraw_locks(
    conn: sqlite3.Connection,
    crop: int,
    *,
    old_cut: int,
    new_cut: int,
    revision: int,
    box: Mapping[str, Any],
    actor: str,
    submission: str | None = None,
    at: int | None = None,
    reason: str | None = None,
) -> RedrawResult:
    """Move a redrawn box into a new cut without leaving stale locks behind.

    The bbox lock follows the crop to ``new_cut`` and names the human box. Locks on grapheme, form
    and style refer to the pixels of the old cut and are deleted, each with an audit row. The caller
    updates the crop's cut and revision in the same transaction; this function only manages locks
    and audit rows.
    """
    now = _now_ms() if at is None else at
    locks = [
        FieldLock(crop=row[0], field=Field(row[1]), cut=row[2], revision=row[3], value=row[4],
                  actor=row[5], submission=row[6], at=row[7])
        for row in conn.execute(
            f"""SELECT crop,field,cut,revision,verified_value,actor,submission,at
                FROM {LOCK_TABLE} WHERE crop=? ORDER BY field""",
            (crop,),
        )
    ]
    box_value = encode_lock_value(dict(box))
    previous = next((lock for lock in locks if lock.field == Field.BBOX), None)
    if previous is None:
        bbox = FieldLock(
            crop=crop,
            field=Field.BBOX,
            cut=new_cut,
            revision=revision,
            value=box_value,
            actor=actor,
            submission=submission,
            at=now,
        )
        insert_lock(conn, bbox)
        append_audit(
            conn,
            crop=crop,
            field=Field.BBOX,
            action=LockAction.LOCK,
            old_cut=None,
            new_cut=new_cut,
            old_value=None,
            new_value=box_value,
            actor=actor,
            submission=submission,
            reason=reason or f"redraw box settled into cut {new_cut}",
            at=now,
        )
        created = True
    else:
        conn.execute(
            f"UPDATE {LOCK_TABLE} SET cut=?, revision=?, verified_value=? WHERE crop=? AND field=?",
            (new_cut, revision, box_value, crop, Field.BBOX),
        )
        bbox = FieldLock(
            crop=previous.crop,
            field=Field.BBOX,
            cut=new_cut,
            revision=revision,
            value=box_value,
            actor=previous.actor,
            submission=previous.submission,
            at=previous.at,
        )
        append_audit(
            conn,
            crop=crop,
            field=Field.BBOX,
            action=LockAction.CARRY,
            old_cut=previous.cut,
            new_cut=new_cut,
            old_value=previous.value,
            new_value=box_value,
            actor=actor,
            submission=submission,
            reason=reason or f"redraw box carried from cut {old_cut} to cut {new_cut}",
            at=now,
        )
        created = False
    invalidated = tuple(lock for lock in locks if lock.field != Field.BBOX and lock.cut != new_cut)
    for lock in invalidated:
        conn.execute(f"DELETE FROM {LOCK_TABLE} WHERE crop=? AND field=?", (crop, lock.field))
        append_audit(
            conn,
            crop=crop,
            field=lock.field,
            action=LockAction.INVALIDATE,
            old_cut=lock.cut,
            new_cut=new_cut,
            old_value=lock.value,
            new_value=None,
            actor=actor,
            submission=submission,
            reason=reason or f"redraw replaced cut {old_cut} with {new_cut}",
            at=now,
        )
    return RedrawResult(bbox=bbox, invalidated=invalidated, created=created)


STAGE_RUN_COLUMNS: dict[str, str] = {
    "cutter": "bbox_run",
    "ocr": "grapheme_run",
    "form": "form_run",
    "style": "style_run",
}


@dataclass(frozen=True)
class ProvenanceStamp:
    """Version and reproducibility metadata for one automated pipeline stage."""

    stage: str
    version: str
    artifact_sha256: str = ""
    recipe_hash: str = ""
    code_commit: str = ""
    source: str | None = None

    def __post_init__(self) -> None:
        if self.stage not in STAGES:
            raise ValueError(f"unknown stage {self.stage!r}")
        if not self.version:
            raise ValueError("version must not be empty")


@lru_cache(maxsize=4)
def git_commit(repo: Path | None = None) -> str:
    """Short git commit SHA of the checkout, with ``-dirty`` if tracked files are modified."""
    cwd = str(repo) if repo is not None else str(Path(__file__).resolve().parents[2])
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short=10", "HEAD"],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if not sha:
            return ""
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return f"{sha}-dirty" if dirty else sha
    except (OSError, subprocess.SubprocessError):
        return ""


def file_sha256(path: Path | str | None) -> str:
    """SHA-256 hex digest of an artifact file, or empty string when absent."""
    if path is None:
        return ""
    target = Path(path)
    if not target.is_file():
        return ""
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def recipe_hash(params: Mapping[str, Any] | None) -> str:
    """Short deterministic SHA-256 prefix over canonical JSON of pipeline parameters."""
    if not params:
        return ""
    cleaned = {
        str(k): (str(v) if isinstance(v, Path) else v)
        for k, v in params.items()
        if v is not None
    }
    if not cleaned:
        return ""
    payload = json.dumps(cleaned, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def default_stage_version(
    stage: str,
    *,
    tool: str,
    version: str | None = None,
    model_path: Path | str | None = None,
    code_commit: str | None = None,
    date: str | None = None,
    recipe: Mapping[str, Any] | None = None,
    source: str | None = None,
) -> ProvenanceStamp:
    """Build a provenance stamp, deriving ``<tool>@<YYYY-MM-DD>-<hash>`` when ``version`` is omitted."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}")
    commit = git_commit() if code_commit is None else code_commit
    sha = file_sha256(model_path) if model_path is not None else ""
    if version:
        resolved_version = version
    else:
        day = date or datetime.now(UTC).strftime("%Y-%m-%d")
        if sha:
            resolved_version = f"{tool}@{day}-{sha[:8]}"
        elif commit:
            resolved_version = f"{tool}@{day}-{commit}"
        else:
            resolved_version = f"{tool}@{day}"
    return ProvenanceStamp(
        stage=stage,
        version=resolved_version,
        artifact_sha256=sha,
        recipe_hash=recipe_hash(recipe),
        code_commit=commit,
        source=source,
    )


def write_catalogue_provenance(
    conn: sqlite3.Connection,
    stamps: Sequence[ProvenanceStamp] | Mapping[str, str | ProvenanceStamp],
    *,
    preserve_existing: bool = False,
) -> None:
    """Write stage provenance stamps into a catalogue SQLite's ``provenance`` table."""
    items: list[ProvenanceStamp] = []
    if isinstance(stamps, Mapping):
        for stage, value in sorted(stamps.items()):
            if isinstance(value, ProvenanceStamp):
                items.append(value)
            elif value:
                items.append(ProvenanceStamp(stage=stage, version=str(value)))
    else:
        items = list(stamps)
    if not items:
        return
    conn.execute(
        """CREATE TABLE IF NOT EXISTS provenance(
             stage TEXT PRIMARY KEY,
             version TEXT NOT NULL,
             artifact_sha256 TEXT NOT NULL DEFAULT '',
             recipe_hash TEXT NOT NULL DEFAULT '',
             code_commit TEXT NOT NULL DEFAULT '',
             source TEXT
           )"""
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(provenance)")}
    for col, ddl in (
        ("artifact_sha256", "TEXT NOT NULL DEFAULT ''"),
        ("recipe_hash", "TEXT NOT NULL DEFAULT ''"),
        ("code_commit", "TEXT NOT NULL DEFAULT ''"),
        ("source", "TEXT"),
    ):
        if col not in cols:
            conn.execute(f"ALTER TABLE provenance ADD COLUMN {col} {ddl}")
    verb = "INSERT OR IGNORE" if preserve_existing else "INSERT OR REPLACE"
    for item in items:
        conn.execute(
            f"""{verb} INTO provenance
               (stage, version, artifact_sha256, recipe_hash, code_commit, source)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (item.stage, item.version, item.artifact_sha256, item.recipe_hash,
             item.code_commit, item.source),
        )


def read_catalogue_provenance(conn: sqlite3.Connection) -> dict[str, ProvenanceStamp]:
    """Read stage provenance stamps from a catalogue SQLite, supporting both 2-col and 6-col schemas."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='provenance'"
    ).fetchone()
    if exists is None:
        return {}
    cols = {row[1] for row in conn.execute("PRAGMA table_info(provenance)")}
    has_ext = {"artifact_sha256", "recipe_hash", "code_commit", "source"} <= cols
    if has_ext:
        rows = conn.execute(
            "SELECT stage, version, artifact_sha256, recipe_hash, code_commit, source FROM provenance"
        ).fetchall()
    else:
        rows = [(r[0], r[1], "", "", "", None) for r in conn.execute("SELECT stage, version FROM provenance").fetchall()]
    stamps: dict[str, ProvenanceStamp] = {}
    for stage, version, sha, rhash, commit, source in rows:
        if stage in STAGES and version:
            stamps[stage] = ProvenanceStamp(
                stage=stage,
                version=version,
                artifact_sha256=sha or "",
                recipe_hash=rhash or "",
                code_commit=commit or "",
                source=source,
            )
    return stamps


def _sql_str(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''") + "'"


def stamp_upsert_sql(stamp: ProvenanceStamp, *, started_at: int | None = None) -> list[str]:
    """Idempotent D1/SQLite statements that register ``model_versions`` and ``pipeline_runs`` for ``stamp``."""
    at = _now_ms() if started_at is None else started_at
    return [
        (
            "INSERT OR IGNORE INTO model_versions(stage,version,artifact_sha256,created_at) "
            f"VALUES({_sql_str(stamp.stage)},{_sql_str(stamp.version)},{_sql_str(stamp.artifact_sha256)},{at});"
        ),
        (
            "INSERT OR IGNORE INTO pipeline_runs(model_version,recipe_hash,code_commit,source,started_at) "
            f"SELECT id,{_sql_str(stamp.recipe_hash)},{_sql_str(stamp.code_commit)},{_sql_str(stamp.source)},{at} "
            f"FROM model_versions WHERE stage={_sql_str(stamp.stage)} "
            f"AND version={_sql_str(stamp.version)} AND artifact_sha256={_sql_str(stamp.artifact_sha256)};"
        ),
    ]


def run_id_subquery(stamp: ProvenanceStamp) -> str:
    """Scalar SQL subquery resolving ``stamp`` to its local/remote ``pipeline_runs.id``."""
    return (
        "(SELECT r.id FROM pipeline_runs r JOIN model_versions m ON m.id=r.model_version "
        f"WHERE m.stage={_sql_str(stamp.stage)} AND m.version={_sql_str(stamp.version)} "
        f"AND m.artifact_sha256={_sql_str(stamp.artifact_sha256)} "
        f"AND r.recipe_hash={_sql_str(stamp.recipe_hash)} "
        f"AND r.code_commit={_sql_str(stamp.code_commit)})"
    )
