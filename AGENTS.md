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
- Push the verified PNGs to the orphan `pr-assets` branch under `pr-<n>/` (off the feature branch) and embed them in Before / After tables using `https://github.com/mkpoli/glyph-atlas/raw/pr-assets/pr-<n>/...` in the PR description.
- Stop the `devrun` server cleanly (`devrun stop <port>`) once capture is done.

## Roadmap scope: no modern copyrighted publications

Never add modern copyrighted publications (such as contemporary commercial reference dictionaries, ISBN-bearing editions, or newly published books like 《字海》 2025/2026) to the Glyph Atlas Roadmap (`apps/review/src/lib/roadmap.js` or live Roadmap submissions/overrides).

- Scope the Glyph Atlas Roadmap to historical books, manuscripts, inscriptions, pre-modern/historical editions, and open-licensed corpora slated for glyph cutting.
- Route modern copyrighted reference works and contemporary scholarly publications to the private Philology Library (`philology-library`).
