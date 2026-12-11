-- Partial indexes walked backwards by `ORDER BY created_at DESC, rowid DESC` without a temp B-tree.
CREATE INDEX IF NOT EXISTS page_crops_recent
  ON page_crops(created_at)
  WHERE active = 1;

CREATE INDEX IF NOT EXISTS page_crops_actor_recent
  ON page_crops(actor, created_at)
  WHERE active = 1;
