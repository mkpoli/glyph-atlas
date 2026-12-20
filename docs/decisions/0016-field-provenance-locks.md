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
   issue (`form_glyphs.issue`, or `form_clusters.issue` other than `mixed`).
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
6. **Explicit offline override (`--force-override-human`).**
   Available only on offline batch tools (`publish.py`, `relabel.py`, `styles.py`, `crop_facts.py`),
   never on review endpoints. Overridden locks are deleted and logged as `override` rows in
   `field_lock_audit`.
7. **Backward-compatible downstream surfaces.**
   `GET /api/v1/glyphs/{id}` exposes optional `field_provenance` (`status` and `version` per field,
   never actor or submission IDs). Parquet and TSV exports append eight optional trailing columns
   (`{bbox,grapheme,form,style}_{status,version}`) and bump manifest `schema_version` to `2`.
