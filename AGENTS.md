# Glyph Atlas Project Instructions

## Absolute ingestion policy: keep every cut (寧濫毋缺)

When adding a book or corpus to Glyph Atlas, keep every cut—including low-confidence, doubtful, unencoded/IDS-only, or unlabelled crops.

- Never discard or filter out cuts solely because an automated alignment, similarity score, posterior probability, or secondary verifier (`han2ids`, font matching, radical check) flags them as uncertain or wrong.
- Leaving a doubtful crop unlabelled (blank) is always preferable to omitting the crop.
- Glyph Atlas has a dedicated on-site review system for correcting errors and supports batch relabelling and recuts as models and infrastructure improve; an omitted cut can never be reviewed or corrected.
- Automated checks (`han2ids`, visual similarity, posterior scores) belong in metadata, confidence scores, or review flags—never as a gate that deletes crops from a book's dataset.

## Mandatory UI PR screenshot gate

Never report a PR with visible UI changes as ready without capturing, inspecting, and embedding 2x before/after screenshots in both light and dark themes:

- Capture matching 2x (`deviceScaleFactor: 2`) **before** (against `main` or live production baseline) and **after** PNGs in both light and dark modes using `apps/review/tools/browser.mjs` against real or realistic live-shaped API responses (start local previews via `devrun bunx vite preview --host 127.0.0.1 --port <free-port>`).
- Inspect every captured PNG directly (read the image) and fix any visual or data defects before pushing; do not leave screenshots as an unchecked gap.
- Upload the verified PNGs with `pr-shots <pr> before.png after.png`: it writes to the orphan `pr-assets` branch under `pr-<n>/` through the API and prints the links. Never check out, fetch, or push that branch with git. Embed the pictures in Before / After tables with commit-pinned `https://github.com/mkpoli/glyph-atlas/raw/<commit-sha>/pr-<n>/...` URLs, never `/raw/pr-assets/...`, which GitHub's image proxy caches across updates, and update the SHA in the PR description whenever pictures are uploaded again.
- Stop the `devrun` server cleanly (`devrun stop <port>`) once capture is done.

## Merging deploys the site

A merge into `main` that changes `apps/review/` or `apps/cloudflare/` goes live by itself within minutes. Apply the migration, R2 file or secret it needs before the merge, and check the live site after it. See "Deployment" in `docs/development.md`.

## Atlas v3 crop IDs (never link legacy text IDs)

In Atlas v3 (`docs/decisions/0005-storage-rebuild.md`, `0006-cutover-history-accounts.md`), every crop's canonical identity is its integer `crop_id = page_id * 2^24 + slot`, and its public URL is lower-case Crockford base32 (`/crop/<public_id>`, e.g. `/en/crop/c400020`):

- The string `entry["id"]` inside page bundles (`work/atlas-v3/out/pages/<page>-<rev>.json.gz`) and `mirror.sqlite.ids.text` (`ex:...`, `hk:...`, `hl-gap:...`) is an **internal publisher ingestion key**, never a public URL.
- The R2 alias redirect map (`v3/aliases/`) is a closed pre-cutover snapshot; any crop published after the cutover (`hl-gap:`, etc.) returns **404** under its text ID.
- Always compute public crop IDs and URLs via `glyph_atlas.crop_ids` (`public_id`, `crop_id`, `bundle_public_id`, `crop_url`) in Python or `publicId` in `apps/cloudflare/src/atlas3.ts` in TypeScript.

## Roadmap scope: no modern copyrighted publications

Never add modern copyrighted publications (such as contemporary commercial reference dictionaries, ISBN-bearing editions, or newly published books like 《字海》 2025/2026) to the Glyph Atlas Roadmap (`apps/review/src/lib/roadmap.js` or live Roadmap submissions/overrides).

- Scope the Glyph Atlas Roadmap to historical books, manuscripts, inscriptions, pre-modern/historical editions, and open-licensed corpora slated for glyph cutting.
- Route modern copyrighted reference works and contemporary scholarly publications to the private Philology Library (`philology-library`).
