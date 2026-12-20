-- Site-initiated crop merges: when a reviewer merges split crops into one surviving crop,
-- each absorbed crop is removed from `crops` immediately (so all listings, counts, and queues
-- stay consistent) and recorded here with a JSON snapshot for exact undo and publication retirement.
CREATE TABLE crop_merges(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  absorbed INTEGER NOT NULL,
  target INTEGER NOT NULL,
  submission INTEGER NOT NULL,
  actor INTEGER NOT NULL,
  at INTEGER NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0,
  snapshot TEXT NOT NULL
);
CREATE UNIQUE INDEX crop_merges_active ON crop_merges(absorbed) WHERE undone = 0;
CREATE INDEX crop_merges_active_id ON crop_merges(id) WHERE undone = 0;
CREATE INDEX crop_merges_target ON crop_merges(target, undone);
CREATE INDEX crop_merges_submission ON crop_merges(submission);
INSERT OR IGNORE INTO codes(field, code, key) VALUES ('kind', 10, 'merge');
