CREATE TABLE IF NOT EXISTS roadmap_overrides (
  id TEXT PRIMARY KEY,
  target_type TEXT NOT NULL CHECK (target_type IN ('work', 'edition')),
  work_title TEXT NOT NULL,
  edition_match TEXT NOT NULL DEFAULT '',
  op TEXT NOT NULL CHECK (op IN ('patch', 'delete', 'merge_work')),
  patch_json TEXT NOT NULL DEFAULT '{}',
  reason TEXT NOT NULL DEFAULT '',
  updated_by TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_roadmap_overrides_updated ON roadmap_overrides(updated_at ASC);
