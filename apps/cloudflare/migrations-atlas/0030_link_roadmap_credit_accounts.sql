-- Associate backfilled 玄晖allen roadmap submissions with their Glyph Atlas account.
UPDATE roadmap_submissions
SET submitted_by = '8116c221-a74a-439d-9e02-b043c9c83ca6',
    updated_at = '2026-12-06T05:05:00.000Z'
WHERE id IN ('backfill-1434', 'backfill-1445', 'backfill-1468', 'backfill-1470')
  AND credit_name = '玄晖allen'
  AND submitted_by IS NULL;
