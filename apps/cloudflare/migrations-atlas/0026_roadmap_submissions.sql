-- User-submitted Roadmap documents via IIIF manifests (and backfilled document credits).
-- Lives in ATLAS so standings, awards, and books can join contributor credits directly.
CREATE TABLE IF NOT EXISTS roadmap_submissions (
  id TEXT PRIMARY KEY,
  manifest_url TEXT NOT NULL,
  canonical_url TEXT NOT NULL UNIQUE,
  source_url TEXT,
  title TEXT NOT NULL,
  edition TEXT,
  holder TEXT,
  rights TEXT,
  page_count INTEGER,
  stage TEXT NOT NULL DEFAULT 'dictionaries',
  status TEXT NOT NULL DEFAULT 'planned',
  note TEXT,
  submitted_by TEXT,
  credit_name TEXT,
  source_key TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS roadmap_submissions_created ON roadmap_submissions(created_at DESC, id);
CREATE INDEX IF NOT EXISTS roadmap_submissions_user ON roadmap_submissions(submitted_by, created_at DESC) WHERE submitted_by IS NOT NULL;
CREATE INDEX IF NOT EXISTS roadmap_submissions_status ON roadmap_submissions(status, created_at DESC);
