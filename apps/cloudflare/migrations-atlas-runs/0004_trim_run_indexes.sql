-- Drop the unused `run_rank` index (only queried offline on local `atlas-runs.sqlite` by
-- scripts/atlas3/run_answers.py) and make `run_book` partial so unlabelled runs (`graphemes = ''`)
-- do not incur D1 index writes or storage.
DROP INDEX IF EXISTS run_rank;
DROP INDEX IF EXISTS run_book;
CREATE INDEX run_book ON runs(size, graphemes, book, first) WHERE graphemes <> '';
