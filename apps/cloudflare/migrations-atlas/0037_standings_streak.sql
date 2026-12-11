-- Materialized current daily streak (in days) per contributor for the streak ranking and streak badges.
ALTER TABLE standings ADD COLUMN streak INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS standings_streak ON standings(streak DESC, key) WHERE streak > 0;
