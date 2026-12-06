-- Drop unused and subsumed indexes on `crops` to cut D1 write amplification
-- (collected INSERT 12 -> 8 rows, corpus INSERT 8 -> 7, first review UPDATE 11 -> 8)
-- with zero CREATE INDEX cost.
-- Deploy order: deploy the Worker (which stops naming crop_book and crop_listing) BEFORE applying this migration.

DROP INDEX IF EXISTS crop_pending;
DROP INDEX IF EXISTS crop_backlog;
DROP INDEX IF EXISTS crop_candidate;
DROP INDEX IF EXISTS crop_attention;
DROP INDEX IF EXISTS crop_book;
DROP INDEX IF EXISTS crop_listing;
