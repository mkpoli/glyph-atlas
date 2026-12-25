# 0016 — Field-level provenance and human-override locks

## Context

Glyph Atlas holds over 5M character crops whose bounding boxes (`bbox`), character labels
(`grapheme`), glyph shapes (`form`), and calligraphy styles (`style`) are produced by separate
automated stages (`cutter`, `ocr`, `form`, `style`) and refined independently by human reviewers.
Reprocessing unverified crops with newer models must preserve human judgments and flagged crops
without blocking independent fields on the same crop from upgrading.

## Decision

1. **Normalized provenance dictionary (`model_versions`, `pipeline_runs`) and four nullable integer
   columns on `crops` (`bbox_run`, `grapheme_run`, `form_run`, `style_run`).**
   A `NULL` run pointer resolves to `legacy` at read time without rewriting existing crop rows.
2. **Sparse `crop_field_locks` table (`WITHOUT ROWID`, keyed by `(crop, field)`).**
   Presence of a row means `human_verified`; absence means `machine_predicted`. Each lock records
   the anchored `cut`, `revision`, canonical JSON `verified_value`, `actor`, `submission`, and `at`.
3. **Standing negative verdicts remain outside `crop_field_locks` but block automated writes.**
   The shared SQL predicates (`field_writable_sql` / `fieldWritableSql` and `cut_writable_sql` /
   `cutWritableSql`) require both no human lock and no standing flagged state or effective form
   issue (`form_glyphs.issue`, or `form_clusters.issue` other than `mixed`). An empty label, form or style
   is always open: a flag or a withdrawn claim on it leaves no value to protect.
4. **Independent field updates vs. pixel-invalidating cuts.**
   Updating `grapheme`, `form`, or `style` checks only that field's lock plus negative verdicts.
   Automated recuts and retirements require *no* field lock on the crop (`cut_writable_sql`).
   When a human redraw settles into a new `cut`, the publisher carries the `bbox` lock to the new
   `cut` (`carry` audit row) and deletes any `grapheme`/`form`/`style` locks anchored to older cuts
   (`invalidate` audit rows in `field_lock_audit`).
5. **Human write paths maintain locks atomically; undo/retract/inherit replay history.**
   Review saves, style choices, claim picks, and form decisions upsert locks in the same D1 batch.
   Undos, admin rejections, claim retractions, and `inherit` decisions recompute surviving locks
   from standing human history (`reconcileFieldLocks`). Reviewers may explicitly release a lock via
   `POST /atlas/characters/:id/locks/release`, which appends a `release` row to `field_lock_audit`.
6. **A publication may replace a person's value on the crops it names.**
   A catalogue's `replaces(id, field)` names each crop and field (`bbox`, `grapheme` or `style`) where
   `publish.py` may write over a lock or a flag; `bbox` covers a re-cut and never a removal. A box or label a
   person holds that is not named leaves the crop out whole, asked of D1 before anything is written, so the
   page's record and D1 agree; so does a held crop that has changed on the site since the local copy. A flag
   itself stands through a relabel, until a person settles it or the crop gets a new box. The dry run counts and lists the values replaced. Each goes to `field_lock_audit` as an
   `override` row, and to the run's `replaced.json`, from which `undo.py` puts values and locks back.
   `--force-override-human` on the offline tools names every crop at once; review endpoints have neither.
7. **Backward-compatible downstream surfaces.**
   `GET /api/v1/glyphs/{id}` exposes optional `field_provenance` (`status` and `version` per field,
   never actor or submission IDs). Parquet and TSV exports append eight optional trailing columns
   (`{bbox,grapheme,form,style}_{status,version}`) and bump manifest `schema_version` to `2`.
