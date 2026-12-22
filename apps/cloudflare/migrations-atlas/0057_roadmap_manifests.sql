CREATE TABLE roadmap_submission_manifests (
  submission_id TEXT NOT NULL REFERENCES roadmap_submissions(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  manifest_url TEXT NOT NULL,
  canonical_url TEXT NOT NULL UNIQUE,
  PRIMARY KEY (submission_id, position)
) WITHOUT ROWID;

INSERT INTO roadmap_submission_manifests
SELECT id, 0, manifest_url, canonical_url FROM roadmap_submissions;
