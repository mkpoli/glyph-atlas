-- Drop four indexes on `events` that no query needs, so an event a publication writes costs 3 rows
-- instead of 7, and a verdict's event 7 instead of 11.
-- `event_crop` repeats the table's own UNIQUE(crop, revision). The history reads the partial
-- `event_listed_history` and `event_listed_actor_history` (0043) in place of `event_history` and
-- `event_actor_history`, and no query reads `event_actor`.
-- cost: no CREATE INDEX; dropping writes no table rows.
DROP INDEX IF EXISTS event_crop;
DROP INDEX IF EXISTS event_actor;
DROP INDEX IF EXISTS event_history;
DROP INDEX IF EXISTS event_actor_history;
