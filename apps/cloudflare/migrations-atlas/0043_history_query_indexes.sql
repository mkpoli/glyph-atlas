-- Partial indexes and materialized passed-round count for `/atlas/history`.
-- `events` is dominated by non-history kinds (e.g. style/seen events), and only a small fraction
-- of `submissions` have `seen` rows (passed rounds). Without these indexes, `historyQuery` scans
-- tens of thousands of ineligible rows on every page request.

ALTER TABLE submissions ADD COLUMN passed INTEGER NOT NULL DEFAULT 0;

UPDATE submissions
SET passed = (SELECT count(*) FROM seen WHERE seen.submission = submissions.id)
WHERE id IN (SELECT DISTINCT submission FROM seen);

CREATE TRIGGER IF NOT EXISTS seen_after_insert AFTER INSERT ON seen
BEGIN
  UPDATE submissions SET passed = passed + 1 WHERE id = NEW.submission;
END;

CREATE TRIGGER IF NOT EXISTS seen_after_delete AFTER DELETE ON seen
BEGIN
  UPDATE submissions SET passed = MAX(0, passed - 1) WHERE id = OLD.submission;
END;

CREATE INDEX IF NOT EXISTS event_listed_history
  ON events(at, id) WHERE kind IN (0, 1, 2, 5);

CREATE INDEX IF NOT EXISTS event_listed_actor_history
  ON events(actor, at, id) WHERE kind IN (0, 1, 2, 5);

CREATE INDEX IF NOT EXISTS submission_passed_history
  ON submissions(at, id) WHERE undone = 0 AND passed > 0;

CREATE INDEX IF NOT EXISTS submission_passed_actor
  ON submissions(actor, at, id) WHERE undone = 0 AND passed > 0;
