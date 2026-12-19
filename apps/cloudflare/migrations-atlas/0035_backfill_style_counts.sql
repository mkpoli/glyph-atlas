-- Backfill historical script style annotations (events.kind = 9 / STYLE_KIND) into actor_stats.
-- Each non-null style assignment adds 1 and each clear ('unassessed', style IS NULL) subtracts 1,
-- clamped at 0 per actor so prior style decisions are summed into contributor standings.
INSERT INTO actor_stats(actor, reviews, rounds, at)
SELECT actor,
       max(0, sum(CASE WHEN style IS NOT NULL THEN 1 ELSE -1 END)) AS reviews,
       0 AS rounds,
       max(at) AS at
FROM events
WHERE kind = 9
GROUP BY actor
HAVING max(0, sum(CASE WHEN style IS NOT NULL THEN 1 ELSE -1 END)) > 0
ON CONFLICT(actor) DO UPDATE SET
  reviews = coalesce(actor_stats.reviews, 0) + excluded.reviews,
  at = max(coalesce(actor_stats.at, 0), excluded.at);
