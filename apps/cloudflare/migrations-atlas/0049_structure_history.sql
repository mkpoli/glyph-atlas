CREATE TABLE IF NOT EXISTS structure_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  grapheme TEXT NOT NULL,
  version INTEGER NOT NULL,
  action TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  snapshot_json TEXT NOT NULL,
  actor TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_structure_history_grapheme_version
  ON structure_history(grapheme, version);
CREATE INDEX IF NOT EXISTS idx_structure_history_grapheme_created
  ON structure_history(grapheme, id DESC);
