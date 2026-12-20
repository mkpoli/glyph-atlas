-- Answers to a collation of two printings, one per user and pair (`src/collation.ts`): the label the
-- user gave the pair, whether the two heads differ in style (體異), and which side, if either, is
-- miscarved. A later answer replaces the earlier one. `updated_at` is when the user answered, in
-- milliseconds, so an answer sent late never replaces a newer one.
CREATE TABLE IF NOT EXISTS collation_answers (
  work TEXT NOT NULL,
  pair TEXT NOT NULL,
  user_id TEXT NOT NULL,
  label TEXT CHECK (label IS NULL OR length(label) <= 16),
  style INTEGER NOT NULL DEFAULT 0 CHECK (style IN (0, 1)),
  wrong TEXT CHECK (wrong IS NULL OR wrong IN ('c', 'z')),
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (work, pair, user_id)
) WITHOUT ROWID;

-- A user's own answers, read when the page opens.
CREATE INDEX IF NOT EXISTS idx_collation_answers_user ON collation_answers(user_id, work);
