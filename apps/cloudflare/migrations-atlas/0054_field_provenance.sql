-- Field-level provenance and human locks. A crop's four independently owned fields are bbox (0),
-- grapheme (1), form (2) and style (3). Automated writers record the pipeline run that last wrote
-- each field on the crop row; a human judgement adds a row to `crop_field_locks`. No lock means
-- machine_predicted, a lock means human_verified. A `NULL` run is the legacy provenance, and is
-- resolved to the stage's `legacy` tag by readers instead of rewriting every crop row.
--
-- Human negative verdicts and crop/form issues are not locks. The automated guard reads the live
-- flagged state and effective form issue as well as the lock table.

CREATE TABLE model_versions (
  id INTEGER PRIMARY KEY,
  stage TEXT NOT NULL CHECK (stage IN ('cutter', 'ocr', 'form', 'style')),
  version TEXT NOT NULL CHECK (version <> ''),
  artifact_sha256 TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  UNIQUE (stage, version, artifact_sha256)
);

-- One provenance stamp for a model version and its recipe/config. Repeated executions of the same
-- recipe share the row; a changed recipe or code commit is a new stamp. Field run ids point here.
CREATE TABLE pipeline_runs (
  id INTEGER PRIMARY KEY,
  model_version INTEGER NOT NULL,
  recipe_hash TEXT NOT NULL DEFAULT '',
  code_commit TEXT NOT NULL DEFAULT '',
  source TEXT,
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  UNIQUE (model_version, recipe_hash, code_commit)
);

ALTER TABLE crops ADD COLUMN bbox_run INTEGER;
ALTER TABLE crops ADD COLUMN grapheme_run INTEGER;
ALTER TABLE crops ADD COLUMN form_run INTEGER;
ALTER TABLE crops ADD COLUMN style_run INTEGER;

-- A human judgement binding one field to its value and cut. `cut` anchors the image the judgement
-- saw: a pending redraw names the cut it will settle into. `revision` is the crop revision the lock
-- was written at. `verified_value` is the canonical JSON value the human verified.
CREATE TABLE crop_field_locks (
  crop INTEGER NOT NULL,
  field INTEGER NOT NULL CHECK (field IN (0, 1, 2, 3)),
  cut INTEGER NOT NULL,
  revision INTEGER NOT NULL,
  verified_value TEXT,
  actor TEXT NOT NULL,
  submission TEXT,
  at INTEGER NOT NULL,
  PRIMARY KEY (crop, field)
) WITHOUT ROWID;

-- Lock changes that do not have an ordinary review/form submission of their own: a redraw settling
-- into a new cut, a lock released or overridden by a batch, and the backfill. An audit row is
-- append-only; invalidated locks are deleted rather than kept in a stale state.
CREATE TABLE field_lock_audit (
  id INTEGER PRIMARY KEY,
  crop INTEGER NOT NULL,
  field INTEGER NOT NULL CHECK (field IN (0, 1, 2, 3)),
  action TEXT NOT NULL CHECK (action IN ('lock', 'release', 'invalidate', 'carry', 'override', 'backfill')),
  old_cut INTEGER,
  new_cut INTEGER,
  old_value TEXT,
  new_value TEXT,
  actor TEXT,
  submission TEXT,
  reason TEXT,
  at INTEGER NOT NULL
);
-- Partial index covering only explicit lock releases (0 rows at backfill; lets undo replay seek by crop).
CREATE INDEX field_lock_audit_release ON field_lock_audit(crop, field, at) WHERE action = 'release';
