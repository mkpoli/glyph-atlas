-- Materialized collation counts in standings and indexed history/streak lookups on collation_answers.
ALTER TABLE standings ADD COLUMN collations INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS standings_collations ON standings(collations DESC, key) WHERE collations > 0;

-- Global collation history (newest first, excluding cleared and skipped rows).
CREATE INDEX IF NOT EXISTS idx_collation_answers_history
  ON collation_answers(updated_at DESC, work, pair, user_id)
  WHERE label IS NOT NULL AND label <> 'skip';

-- Per-user collation history, standings count aggregation, and daily streak windows.
CREATE INDEX IF NOT EXISTS idx_collation_answers_user_history
  ON collation_answers(user_id, updated_at DESC, work, pair)
  WHERE label IS NOT NULL AND label <> 'skip';
