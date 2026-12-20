-- Pairs given a label (e.g. `added` in the 篇海 collation), read as a covering index scan.
CREATE INDEX IF NOT EXISTS idx_collation_answers_work_label
  ON collation_answers(work, label, pair) WHERE label IS NOT NULL;
