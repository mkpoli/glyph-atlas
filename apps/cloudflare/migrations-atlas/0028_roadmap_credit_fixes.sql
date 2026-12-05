-- Fix proposer attribution for 解観左券 (issue #1618): proposed by ammonia, not 玄晖allen.
UPDATE roadmap_submissions
SET credit_name = 'ammonia',
    updated_at = '2026-12-06T00:30:00.000Z'
WHERE id = 'backfill-1603'
  AND credit_name = '玄晖allen';
