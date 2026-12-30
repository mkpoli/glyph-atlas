-- Unified dynamic Roadmap catalog: every work and edition lives in D1 with a primary key.
-- Eliminates the static STAGES vs live roadmap_submissions split and fragile override replay.
CREATE TABLE IF NOT EXISTS roadmap_works (
  id TEXT PRIMARY KEY,
  stage TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL,
  by TEXT NOT NULL DEFAULT '',
  volumes TEXT NOT NULL DEFAULT '',
  desc TEXT NOT NULL DEFAULT '',
  lang TEXT NOT NULL DEFAULT '',
  credit TEXT NOT NULL DEFAULT '',
  aliases_json TEXT NOT NULL DEFAULT '[]',
  sources_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_roadmap_works_stage ON roadmap_works(stage, sort_order, id);
CREATE INDEX IF NOT EXISTS idx_roadmap_works_title ON roadmap_works(title);

CREATE TABLE IF NOT EXISTS roadmap_editions (
  id TEXT PRIMARY KEY,
  work_id TEXT NOT NULL REFERENCES roadmap_works(id) ON DELETE CASCADE,
  sort_order INTEGER NOT NULL DEFAULT 0,
  edition TEXT NOT NULL,
  year TEXT NOT NULL DEFAULT '',
  stone TEXT NOT NULL DEFAULT '',
  holder TEXT NOT NULL DEFAULT '',
  href TEXT NOT NULL DEFAULT '',
  iiif TEXT NOT NULL DEFAULT '',
  volume_manifests_json TEXT NOT NULL DEFAULT '[]',
  source TEXT NOT NULL DEFAULT '',
  book TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'underway', 'published')),
  page_count INTEGER,
  pages TEXT NOT NULL DEFAULT '',
  volumes TEXT NOT NULL DEFAULT '',
  total_volumes INTEGER,
  part TEXT NOT NULL DEFAULT '',
  brief TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  links_json TEXT NOT NULL DEFAULT '[]',
  credit TEXT NOT NULL DEFAULT '',
  credit_user TEXT,
  sources_json TEXT NOT NULL DEFAULT '[]',
  aliases_json TEXT NOT NULL DEFAULT '[]',
  submission_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_roadmap_editions_work ON roadmap_editions(work_id, sort_order, id);
CREATE INDEX IF NOT EXISTS idx_roadmap_editions_submission ON roadmap_editions(submission_id) WHERE submission_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_roadmap_editions_href ON roadmap_editions(href) WHERE href <> '';
