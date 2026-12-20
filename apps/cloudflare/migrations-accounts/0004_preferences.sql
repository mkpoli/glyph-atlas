-- Per-user gamification, ranking visibility, notification, and timezone preferences.
-- A missing row means defaults; deleting the user cascades its preferences row.
CREATE TABLE IF NOT EXISTS user_preferences (
  user TEXT PRIMARY KEY REFERENCES "user"(id) ON DELETE CASCADE,
  gamification_ui INTEGER NOT NULL DEFAULT 1,
  public_ranking INTEGER NOT NULL DEFAULT 1,
  public_badges INTEGER NOT NULL DEFAULT 0,
  notify_awards INTEGER NOT NULL DEFAULT 1,
  notify_work INTEGER NOT NULL DEFAULT 1,
  notify_toasts INTEGER NOT NULL DEFAULT 0,
  email_digest INTEGER NOT NULL DEFAULT 0,
  timezone TEXT NOT NULL DEFAULT 'UTC',
  seen_at TEXT,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;
