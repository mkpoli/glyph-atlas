# Multi-project Changelog Pipeline

Collects every change of the public projects, extracts sanitized suggester credits, translates entries via an LLM lane, and publishes JSON shards to R2 (`changelog/`) served by `/api/changelog`.

A change is a merged pull request (`pr`) or a commit on the default branch that belongs to none: grouped by day and scope before the first pull request (`pre-pr`), one entry each after it (`direct`). Days are counted in Japan time.

## Workflow

1. **Collect**
   ```sh
   # Single project
   python3 scripts/changelog/collect.py --project glyph-atlas --out data/changelog

   # All projects in scripts/changelog/projects.json
   python3 scripts/changelog/collect.py --all-projects --out data/changelog \
     --decisions <private>/decisions.json --withheld-out <private>/withheld.json
   ```
   A project with `split_from` in `projects.json` leaves out the commits it took along from that repository.
   Everything is read from GitHub; a repository that is not public stops the run.

   Changes about costs, permissions or security are only counted (`totals.withheld`). A word list finds them, and `--withheld-out` lists them for reading. `--decisions` holds `entries`, an entry ID with `true` (withhold) or `false` (show), which goes before the word list, and `names`, a name with the name the person wishes or `null` for not named. Text with home folders, chat account IDs or mail addresses is always withheld. Keep both files outside the repository and the published folder.

2. **Translate into core modern languages (`zh-Hant`, `zh-Hans`, `ja`, `ko`, `vi`)**
   ```sh
   python3 scripts/changelog/translate.py --project glyph-atlas --all-langs --lane codex --data-dir data/changelog
   ```
   Translations are cached by entry ID and content hash in `data/changelog/<project>/catalogue/<lang>.json`.

3. **Upload shards to R2**
   ```sh
   # Preview files and sizes
   python3 scripts/changelog/publish.py --data-dir data/changelog

   # Upload to the glyph-atlas R2 bucket
   python3 scripts/changelog/publish.py --data-dir data/changelog --upload
   ```
   The manifest goes up last, with a digest of the shards: the site keeps its answers under it, so a new upload shows at once.

## Manual overrides

Edit `scripts/changelog/overrides.json` to pin or adjust credits, titles, summaries, visibility, or add pre-git entries:

```json
{
  "entries": {
    "glyph-atlas#2186": {
      "add_credits": [{ "name": "Example", "kind": "community" }]
    }
  },
  "extra_entries": []
}
```

## Consuming from sibling sites

`/api/changelog` is CORS-open (`Access-Control-Allow-Origin: *`). Any sibling project can render its own `/changelog` page by fetching:

```text
https://glyphatlas.org/api/changelog?project=unencoded-db&lang=zh-Hant&limit=50&offset=0
```

Supported query parameters: `project` (slug or `all`), `lang`, `kind` (`feat`, `fix`, `data`, `perf`, `docs`, `internal`), `source` (`pr`, `pre-pr`, `direct`), `include_internal` (`1`), `credit`, `q`, `limit` (1–200), `offset`.
