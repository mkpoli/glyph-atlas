-- Active-learning style review queue. Full per-crop prediction distributions stay in R2
-- (`v3/styles/<build>/<run>/<page>.json.gz`); D1 holds only the run header and a capped sparse
-- candidate queue ordered offline by uncertainty and disagreement (`style_queue_rank`).
CREATE TABLE IF NOT EXISTS style_runs(
  id TEXT PRIMARY KEY,
  build TEXT NOT NULL,
  manifest TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('staging','ready')),
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS style_queue(
  run TEXT NOT NULL,
  crop INTEGER NOT NULL,
  cut INTEGER NOT NULL,
  revision INTEGER NOT NULL,
  input_style INTEGER,
  rank INTEGER NOT NULL,
  reason TEXT NOT NULL,
  predicted TEXT,
  predicted_alt TEXT,
  confidence REAL,
  margin REAL,
  PRIMARY KEY(run, crop)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS style_queue_rank
  ON style_queue(run, rank, crop);
