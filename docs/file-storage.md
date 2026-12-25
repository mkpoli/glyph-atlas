# File storage

The site's files (image packs, page bundles, shards, fonts, datasets, uploaded pictures) are in two
buckets, both named `glyph-atlas`: Cloudflare R2 and Backblaze B2 (US West, private). New files go to B2;
earlier ones are in R2 until they are moved.

| | Reads | Writes |
| --- | --- | --- |
| Site (`apps/cloudflare/src/storage.ts`) | R2, then B2 for what R2 lacks | B2, or R2 while B2 fails |
| Publishing | both | a new name to B2; a name R2 holds is replaced in R2 |

A name must never be newer in B2 than in R2, since the site takes R2's answer first.

## Site keys

`B2_KEY_ID` and `B2_APPLICATION_KEY` are Worker secrets, a key limited to the bucket. While either is
missing the site uses R2 alone. Set them before anything is published to B2:

```sh
cd apps/cloudflare
bunx wrangler secret put B2_KEY_ID
bunx wrangler secret put B2_APPLICATION_KEY
```

The bucket keeps only the last version of a file. The account's daily caps (**Caps & Alerts**) must be
above the free allowance first: past a cap, B2 refuses requests.

## Publishing remote

rclone's `union` remote gives the publishing side of the table, over the remotes `b2` and `r2`:

```sh
rclone config create atlas-storage union upstreams="b2: r2:" \
  action_policy=epall create_policy=ff search_policy=ff
```
