-- Earned contributor awards/badges, granted by the hourly cron (`awards.ts`).
-- Earned badges stay through ordinary scholarly revisions (`INSERT OR IGNORE`).
-- `retro = 1` marks milestones recognized from historical totals at launch.
CREATE TABLE awards (
  user TEXT NOT NULL,
  badge TEXT NOT NULL,
  at TEXT NOT NULL,
  retro INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user, badge)
) WITHOUT ROWID;

CREATE INDEX awards_user_at ON awards(user, at DESC, badge);
