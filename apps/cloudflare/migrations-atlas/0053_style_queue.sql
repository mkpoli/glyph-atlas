-- Active-learning style review queue. Full per-crop prediction distributions stay in R2
-- (`v3/styles/<build>/<run>/<page>.json.gz`); D1 holds only the run header and a single-B-tree
-- sparse candidate queue ordered offline by uncertainty and disagreement.
-- No secondary index: `PRIMARY KEY(run, rank, crop) WITHOUT ROWID` serves keyset pagination
-- directly, cutting D1 writes in half and avoiding index amplification. Reviewed crops are
-- suppressed automatically via live `crops.revision` / `crops.style` checks (no queue deletes).
CREATE TABLE IF NOT EXISTS style_runs(
  id TEXT PRIMARY KEY,
  build TEXT NOT NULL,
  manifest TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('staging','ready')),
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS style_queue(
  run TEXT NOT NULL,
  rank INTEGER NOT NULL,
  crop INTEGER NOT NULL,
  cut INTEGER NOT NULL,
  revision INTEGER NOT NULL,
  input_style INTEGER,
  reason TEXT NOT NULL,
  predicted TEXT,
  predicted_alt TEXT,
  confidence REAL,
  margin REAL,
  PRIMARY KEY(run, rank, crop)
) WITHOUT ROWID;
