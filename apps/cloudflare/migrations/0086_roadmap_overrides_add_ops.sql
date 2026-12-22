CREATE TABLE roadmap_overrides_new (
  id TEXT PRIMARY KEY,
  target_type TEXT NOT NULL CHECK (target_type IN ('work', 'edition')),
  work_title TEXT NOT NULL,
  edition_match TEXT NOT NULL DEFAULT '',
  op TEXT NOT NULL CHECK (op IN ('patch', 'delete', 'merge_work', 'add_work', 'add_edition')),
  patch_json TEXT NOT NULL DEFAULT '{}',
  reason TEXT NOT NULL DEFAULT '',
  updated_by TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);

INSERT INTO roadmap_overrides_new (id, target_type, work_title, edition_match, op, patch_json, reason, updated_by, updated_at)
SELECT id, target_type, work_title, edition_match, op, patch_json, reason, updated_by, updated_at
FROM roadmap_overrides;

DROP TABLE roadmap_overrides;
ALTER TABLE roadmap_overrides_new RENAME TO roadmap_overrides;

CREATE INDEX IF NOT EXISTS idx_roadmap_overrides_updated ON roadmap_overrides(updated_at ASC);
