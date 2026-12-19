-- The latest decision overrides the published cause alone. Review events and their counts stay separate.
CREATE TABLE crop_damage (
  id INTEGER PRIMARY KEY,
  crop INTEGER NOT NULL,
  actor INTEGER NOT NULL,
  request TEXT NOT NULL,
  previous INTEGER NOT NULL,
  marked INTEGER NOT NULL CHECK(marked IN (0,1)),
  at INTEGER NOT NULL,
  UNIQUE(actor,request)
);
CREATE INDEX crop_damage_latest ON crop_damage(crop,id DESC);
