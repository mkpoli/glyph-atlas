-- Per-user streak freeze inventory, frozen calendar dates, and best streak.
-- A missing row defaults to 2 available freezes; deleting the user cascades its row.
CREATE TABLE IF NOT EXISTS streak_freezes (
  user TEXT PRIMARY KEY REFERENCES "user"(id) ON DELETE CASCADE,
  available INTEGER NOT NULL DEFAULT 2,
  best_streak INTEGER NOT NULL DEFAULT 0,
  frozen_dates TEXT NOT NULL DEFAULT '[]',
  last_refill_at TEXT,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;
