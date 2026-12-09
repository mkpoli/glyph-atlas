-- User-drawn manual crops added on live `/pages/[id]` views, counted in `actor_stats`.
CREATE TABLE IF NOT EXISTS page_crops (
  id TEXT PRIMARY KEY,
  page_key TEXT NOT NULL,
  document_id TEXT,
  x INTEGER NOT NULL,
  y INTEGER NOT NULL,
  w INTEGER NOT NULL,
  h INTEGER NOT NULL,
  character TEXT,
  actor INTEGER NOT NULL,
  user TEXT,
  idempotency_key TEXT UNIQUE,
  active INTEGER NOT NULL DEFAULT 1,
  revision INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS page_crops_page ON page_crops(page_key, active, created_at);
CREATE INDEX IF NOT EXISTS page_crops_actor ON page_crops(actor) WHERE active = 1;
CREATE INDEX IF NOT EXISTS page_crops_user ON page_crops(user) WHERE active = 1 AND user IS NOT NULL;
