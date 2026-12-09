-- Manual per-page reading-order overrides saved on `/pages/[id]`, credited in `actor_stats`.
CREATE TABLE IF NOT EXISTS page_order (
  page_key TEXT PRIMARY KEY,
  document_id TEXT,
  crop_ids TEXT NOT NULL,
  actor INTEGER NOT NULL,
  user TEXT,
  revision INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS page_order_document ON page_order(document_id) WHERE document_id IS NOT NULL;
