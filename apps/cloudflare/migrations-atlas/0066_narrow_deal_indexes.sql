-- Narrow `crop_deal` and `crop_deal_style` from `kind < 2` to `kind = 0` so corpus crops (`kind = 1`)
-- do not maintain two deal-order index entries per row (7 -> 5 rows written per corpus crop).
-- `kind = 1` character queries read from `crop_char` (or `crop_char_book` when scoped to books).
-- cost: ~4.17M rows likely ($4.17 full, $0.00 now), ~8.33M rows worst ($8.33 full, $0.00 now); saves 19.69M likely / 39.38M worst across 9.84M corpus crops

DROP INDEX IF EXISTS crop_deal;
CREATE INDEX crop_deal ON crops(char, kind, priority, shuffle, id, quiz, state, production)
  WHERE kind = 0 AND char IS NOT NULL;

DROP INDEX IF EXISTS crop_deal_style;
CREATE INDEX crop_deal_style ON crops(
  char, kind,
  CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END,
  shuffle, id, quiz, state, production, book, category, style
) WHERE kind = 0 AND char IS NOT NULL;
