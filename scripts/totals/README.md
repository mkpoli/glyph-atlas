# Totals of all public projects

`snapshot.py` writes one JSON file per day with the number of books, pages, records and table rows of every public project. Each number has what it counts, its source, the time it was counted and the time it was read.

```sh
python3 scripts/totals/snapshot.py --out data/totals                  # now
python3 scripts/totals/snapshot.py --out data/totals --at 2026-11-28  # rebuilt for the start of a day in Japan
python3 scripts/totals/snapshot.py --compare data/totals/2026-11-28.json data/totals/2026-12-28.json
```

- `sources.json` says where each number is read: a public page, a file on the default branch, or the releases. No database is read.
- A path such as `entries.*` counts members; a path without `*` reads a number. A file that changed its shape gives `null` with a reason, and the run ends with an error.
- `--at` reads the files as they were on the main line at that time and marks each row `rebuilt`. Totals of sites come from `rebuilt` in `sources.json` or from dates in the records; otherwise they are `null`, unknown.
- `low` and `high` stand in for `value` when only the limits are known.
