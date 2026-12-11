# Multi-project Changelog Pipeline

Collects every merged PR and pre-PR git commit group across the Glyph Atlas / Philology project family, extracts sanitized suggester credits, translates entries via an LLM lane, and publishes JSON shards to R2 (`changelog/`) served by `/api/changelog`.

## Workflow

1. **Collect PRs and pre-PR commits**
   ```sh
   # Single project
   python3 scripts/changelog/collect.py --project glyph-atlas --local-repo . --out data/changelog

   # All projects in scripts/changelog/projects.json
   python3 scripts/changelog/collect.py --all-projects --projects-root ~/projects/Philology --out data/changelog
   ```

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

Supported query parameters: `project` (slug or `all`), `lang`, `kind` (`feat`, `fix`, `data`, `perf`, `docs`, `internal`), `source` (`pr`, `pre-pr`), `include_internal` (`1`), `credit`, `q`, `limit` (1–200), `offset`.
