-- Include credited Roadmap document submissions in materialized contributor standings.
ALTER TABLE standings ADD COLUMN documents INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS standings_documents ON standings(documents DESC, key) WHERE documents > 0;
