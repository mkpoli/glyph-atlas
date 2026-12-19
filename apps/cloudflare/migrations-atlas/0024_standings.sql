-- Materialized contributor standings, refreshed by the hourly cron (`routes/ranking.ts`).
-- One row per signed-in/anonymous user (key = user id) or unlinked actor (key = 'actor:' || actor).
-- Splits the total by contribution kind so ranking reads and award checks use indexed rows
-- instead of rescanning the ledger on every cache miss.
CREATE TABLE standings (
  key TEXT PRIMARY KEY,
  user TEXT,
  actor TEXT NOT NULL,
  reviews INTEGER NOT NULL DEFAULT 0,
  written_forms INTEGER NOT NULL DEFAULT 0,
  form_decisions INTEGER NOT NULL DEFAULT 0,
  claims INTEGER NOT NULL DEFAULT 0,
  rulings INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
) WITHOUT ROWID;

CREATE INDEX standings_total ON standings(total DESC, key);
CREATE INDEX standings_reviews ON standings(reviews DESC, key) WHERE reviews > 0;
CREATE INDEX standings_written_forms ON standings(written_forms DESC, key) WHERE written_forms > 0;
CREATE INDEX standings_form_decisions ON standings(form_decisions DESC, key) WHERE form_decisions > 0;
CREATE INDEX standings_claims ON standings(claims DESC, key) WHERE claims > 0;
CREATE INDEX standings_rulings ON standings(rulings DESC, key) WHERE rulings > 0;
CREATE INDEX standings_user ON standings(user) WHERE user IS NOT NULL;
