CREATE TABLE IF NOT EXISTS form_dissociations (
  form TEXT PRIMARY KEY,
  dissociated_by TEXT NOT NULL DEFAULT '',
  dissociated_at TEXT NOT NULL
);
