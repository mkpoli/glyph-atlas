# Development

Conventions for contributing to the repository.

## Conventions

- Python 3.12, `uv`, `ruff`, `pytest`. Run `uv sync --all-extras --group dev`, then
  `uv run ruff check src tests scripts` and `uv run pytest -q` before opening a pull request.
- One logical change per branch and per pull request, branch `feat/<slug>` from `main`, title
  `feat(honkoku-lines): import Honkoku-Lines`. CI runs the Worker's type check and tests on pull requests
  that touch its sources.
- Every record goes through the models in `src/glyph_atlas/schema.py` and every table through
  `tables.write`. Update `docs/schema.md` in the same pull request as a schema change.
- Ids of imported records are deterministic from the upstream identity (see `docs/schema.md`), so a
  second import produces byte-identical tables.
- Network access happens only in commands, never in tests. Tests use small synthetic fixtures built
  in `tmp_path`; a local HTTP server fixture stands in for remote hosts.
- Downloads go under `cache/`, intermediate tables under `work/<source>/`, releases under `out/`.
  None of these directories is committed. Data files in `data/` are small tables with a header line
  naming their source and licence.
- Requests to institutional servers carry the User-Agent
  `glyph-atlas (+https://github.com/mkpoli/glyph-atlas)` and wait at least 3 seconds
  between requests to the same host; CODH and Hugging Face get 1 second. Retries back off
  exponentially and give up after five attempts.
- Upstream inputs are pinned: a zip by size and checksum, a Hugging Face file by revision, a git
  clone by commit; the pin is written into the source file under `data/sources/` on first import.
- Counts that the upstream publishes are acceptance criteria: an importer that returns a different
  count is a bug until the difference is explained in the pull request.
- The pull request description carries the command that was run and the counts it printed.
- Prose in docs and comments states facts about the subject. No hype adjectives, no "not A but B"
  constructions, no notes about the process that produced the text.

## Deployment

Merging deploys. Cloudflare Workers Builds has one trigger, "Deploy main": a push to `main` that changes a
file under `apps/review/` or `apps/cloudflare/` builds the site and runs `wrangler deploy`. The new
version is live about 90 seconds after the build starts. The build shows on neither the pull request nor
the commit; see it with `bunx wrangler deployments list` in `apps/cloudflare`. A newer push skips the
builds still waiting, so a series of merges goes live in stages.

- Anything a Worker change needs goes in before the merge: a D1 migration, a file in R2, a secret.
- A change to `scripts/`, `src/`, `data/` or `docs/` alone deploys nothing.
- The way back is `bunx wrangler rollback <version id>` in `apps/cloudflare`, followed by a pull request
  that reverts the change, since the next merge deploys `main` again. A rollback leaves D1 and R2 as they are.
- The similarity timer (`scripts/systemd/glyph-atlas-similar.*`) runs the code of a checkout of its own at
  `~/.local/share/glyph-atlas-sync`, which has to exist before the unit is installed
  (`git worktree add --detach ~/.local/share/glyph-atlas-sync <commit>`). It stays at that commit until
  `git checkout --detach <commit>` in it.
- `publish-atlas-index.yml` and `publish-datasets.yml` publish from `main` every Sunday, at 02:00 and
  04:00 UTC.

## Hardware

One workstation: 16 CPU cores, 47 GB RAM, one GPU with 16 GB VRAM (Blackwell generation, needs a
PyTorch build with CUDA 12.8 or later), 148 GB free disk. Training runs state their memory budget;
image caches are large (CODH pages about 7 GB; the Honkoku-Lines bundled line crops are 103 GB and
are never fetched whole: pilot pages come from the holders' IIIF servers as full pages), so a command
that fetches images takes `--limit`, `--document` or `--pages` options and never assumes the whole
corpus is local. Tiles and crops are generated on demand; checkpoints and caches stay outside git.
