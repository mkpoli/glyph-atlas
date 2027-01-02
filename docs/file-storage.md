# File storage

The site's files (image packs, page bundles, shards, fonts, datasets, uploaded pictures) are in two
buckets, both named `glyph-atlas`: Cloudflare R2 and Backblaze B2 (US West, private). Which one takes a
file depends on its name:

- **A lasting name** never takes other contents: `packs/`, `v3/pages/`, `v3/pub/`, `v3/review-evidence/`,
  `fonts/`, `avatars/`, dataset releases, model and runtime files, `similar/<revision>/`. New ones go to B2;
  earlier ones are in R2 until they are moved.
- **A replaced name** is written again in place: pointers, indexes, image key shards, `ids/`, `changelog/`,
  `stemma/`. These stay in R2 until the move, so no name is ever newer in one store than in the other.

| | Reads | Writes |
| --- | --- | --- |
| Site (`apps/cloudflare/src/storage.ts`) | R2, then B2 for a lasting name R2 lacks | lasting names to B2, or to R2 while B2 fails |
| Publishing | both | lasting names to B2 (remote `b2`), replaced names to R2 (`r2`) |

`LASTING` in `storage.ts` and `LASTING_PREFIXES` in `scripts/atlas3/publish.py` hold the rule.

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

## Publishing remotes

A lasting name sent again with other contents (a pack held too short, a dataset release repeated under its
version) goes to both stores, since the site reads R2's copy first.

Listing and deleting go through `atlasfiles`, an rclone `union` over `r2` and
`b2`, in the site's order, so a file in both is listed as the copy the site reads. Uploads name their
store directly, since a union takes a name it cannot look up for a new one:

```sh
rclone config create atlasfiles union upstreams="r2: b2:" \
  action_policy=epall create_policy=ff search_policy=ff
```

## Moving the earlier packs

The `copy-packs` workflow (`scripts/copy_packs.py`) copies packs from R2 to B2, a given amount at a time,
compares the checksums both stores report and reads a sample back in full. It deletes nothing; the site
goes on reading R2 first. Reading everything back is avoided, since B2 charges for downloads past three
times the amount stored and refuses reads past its daily cap.

```sh
gh workflow run copy-packs.yml -f gigabytes=10 -f dry_run=true   # the plan and the amounts only
gh workflow run copy-packs.yml -f gigabytes=10
```

Each run first makes a plan (`scripts/atlas3/copy_plan.py`). It reads every file of the site, the corpus
records, this repository's text and the lists other sites hand over, and counts the pictures none of them
names:

| Pack | In B2 |
| --- | --- |
| Holds only such pictures | left out |
| Such pictures, and bytes the image map names no more, make up 20% or more | its other pictures go into new packs |
| Any other, records and packs the image map does not know included | copied whole |

`scripts/atlas3/copy-plan/waiting-packs.txt.gz` names packs of books not yet published, which are always copied
whole. `dropped-packs.txt.gz` names packs the image map does not know that are left out. The run ends with an
error when its plan leaves out anything on a list, or a picture on a page file either store received since.

`glyph-atlas/pack-moves/` in B2 says where each picture of a new pack came from. The image map still names the
old packs in R2, so they must stay until it names the new ones. Before any of them is removed, the plan has to be
checked against the page revisions in the database: it goes by the newest bundle of each page in the bucket, and a
publication that stopped half-way leaves a newer bundle there than the one the site serves. The lists of other
sites name what they show today, and a reader's open page or a cached answer can still ask for a picture such a
site dropped in the last 48 hours: take lists that are two days old and today's together before a removal.

`-f everything=true` copies every pack whole.
