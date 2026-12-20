-- Drop the unused `run_rank` index (only queried offline on local `atlas-runs.sqlite` by
-- scripts/atlas3/run_answers.py) and make `run_book` partial so unlabelled runs (`graphemes = ''`)
-- do not incur D1 index writes or storage.
-- cost: ~3.81M rows written ($3.81) + 5.50M rows read ($0.01) to rebuild partial `run_book` (drops 1.68M empty-grapheme entries and 1.51M `run_rank` entries)
DROP INDEX IF EXISTS run_rank;
DROP INDEX IF EXISTS run_book;
CREATE INDEX run_book ON runs(size, graphemes, book, first) WHERE graphemes <> '';
