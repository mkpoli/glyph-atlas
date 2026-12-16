# Public API (v1)

Glyph Atlas provides a read-only public JSON API under `/api/v1/` for character hover cards and individual glyph lookups. All `/api/v1/` responses include `Access-Control-Allow-Origin: *`, expose `ETag` and `Retry-After`, allow `If-None-Match` in CORS preflight, support `GET`, `HEAD`, and `OPTIONS`, and require no authentication.

For bulk downloads, training data, or offline indexing, use the versioned dataset releases at `/atlas/datasets/` instead of polling the API.

## Endpoints

### `GET /api/v1/characters/{key}`

Returns compact metadata and up to 6 balanced glyph samples (`regular`, `running`, `cursive`, topped up from remaining non-withheld collection crops and then corpus glyphs) for a character.

`{key}` accepts a literal character (`漢`), a code point (`U+6F22`), or a hyphen/space-separated sequence (`U+304B-U+309A`). Query strings are ignored for caching. `count` reports total collection crops (including withheld crops), `corpus_count` reports total corpus glyphs, and `samples` excludes withheld collection crops.

```json
{
  "schema_version": 1,
  "publication": "12:45",
  "char": "漢",
  "code_point": "U+6F22",
  "name": "CJK UNIFIED IDEOGRAPH-6F22",
  "script": "han",
  "readings": ["カン"],
  "grapheme": {
    "char": "漢",
    "code_point": "U+6F22",
    "members": [{ "char": "漢", "code_point": "U+6F22" }]
  },
  "count": 42,
  "corpus_count": 18,
  "url": "https://glyphatlas.org/character/U+6F22",
  "samples": [
    {
      "id": "1abc23",
      "image": "https://glyphatlas.org/atlas/media/<sha256>.webp",
      "size": [64, 72],
      "style": "regular",
      "state": "confirmed",
      "year": 1750,
      "origin": "local",
      "url": "https://glyphatlas.org/crop/1abc23",
      "source": {
        "title": "…",
        "holder": "…",
        "licence": "…",
        "attribution": "…",
        "rights": "https://…"
      }
    }
  ]
}
```

### `GET /api/v1/glyphs/{id}`

Returns effective metadata (including live form decisions and review overrides), image URL, and source attribution for one crop by its public Crockford base-32 ID. Direct glyph lookups can return withheld crops (`withheld: true`).

```json
{
  "schema_version": 1,
  "publication": "12:45",
  "id": "1abc23",
  "label": "漢",
  "origin": "local",
  "style": "regular",
  "state": "confirmed",
  "year": 1750,
  "withheld": false,
  "image": "https://glyphatlas.org/atlas/media/<sha256>.webp",
  "size": [64, 72],
  "url": "https://glyphatlas.org/crop/1abc23",
  "source": {
    "title": "…",
    "holder": "…",
    "licence": "…",
    "attribution": "…",
    "rights": "https://…"
  }
}
```

### Media and Bulk Datasets

- **Crop images:** `https://glyphatlas.org/atlas/media/<sha256>.webp` — immutable (`Cache-Control: public, max-age=31536000, immutable`), embeddable directly in `<img>`.
- **Bulk datasets:** `https://glyphatlas.org/atlas/datasets/index.json` lists versioned Parquet / tar.gz / tsv.gz releases for offline use.

## Caching and Rate Limits

- **Caching and freshness:** `200` responses are cached for 1 hour in browsers (`max-age=3600`) and 24 hours at the edge (`s-maxage=86400`), keyed by publication revision. Live review and form corrections propagate within the edge TTL (up to 24 hours) or on the next publication. `ETag` is a content hash of the serialized JSON body; `If-None-Match` returns `304` when unchanged. `404` responses for missing characters and glyphs are cached for 10 minutes; unknown `/api/v1/*` paths are uncached (`no-store`).
- **Per-address API limit:** Approximately 60 requests/minute per IPv4 address or IPv6 `/64` per Cloudflare edge location (`API_ANON`). Exceeding it returns `429` with `Retry-After` and CORS headers.
- **Shared miss budget:** Uncached builds are limited to approximately 120 requests/minute per edge location (`API_BUILDS`), which is an approximate per-location safeguard rather than a strict global spending ceiling. Cached responses continue to be served when this limit is active.
- **Site-wide request limiter:** Requests to `/api/v1/*` also count toward the site-wide IP limiter (900 requests/minute per location). Sustained traffic above that threshold triggers escalating lockouts (1 minute, 10 minutes, 1 hour, up to 24 hours).
- **Service pause:** Setting the `API_PAUSED=1` Worker secret returns `503` with `Retry-After: 300` for `GET`/`HEAD` requests to `/api/v1/*` without affecting the main site (`OPTIONS` preflight and `405` method checks still run before the pause check).

## Attribution and Licensing

Image licences vary by holding institution (some sources carry non-commercial or attribution requirements; see `docs/licensing.md`). Display the per-sample `source.attribution`, `source.licence`, and `source.rights` fields alongside embedded images.
