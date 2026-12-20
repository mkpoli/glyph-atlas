-- Reject stray single-volume duplicate submission for 増廣龍龕手鑑 WA7-110 (冊[8], PID 2544310; issue #2233).
-- Keeping the row as rejected preserves its canonical_url uniqueness guard while removing it from listings and counts.
UPDATE roadmap_submissions
SET status = 'rejected',
    updated_at = '2026-12-14T12:00:00.000Z'
WHERE id = '04c67341-ada7-4b9b-9a33-da51c9333ae3'
  AND canonical_url = 'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json'
  AND status <> 'rejected';
