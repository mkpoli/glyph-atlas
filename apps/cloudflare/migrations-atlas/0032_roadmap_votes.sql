-- Priority votes on roadmap works and editions (one toggleable vote per user per item_key).
CREATE TABLE IF NOT EXISTS roadmap_votes (
  item_key TEXT NOT NULL,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (item_key, user_id)
);

CREATE INDEX IF NOT EXISTS idx_roadmap_votes_user ON roadmap_votes(user_id, item_key);
