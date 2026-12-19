-- Indexes for filtering browse listings (`/atlas`) by script style group (`cursive`, `unassessed`,
-- `formal`) in shuffle order without scanning other styles or sorting with a temp B-tree.
-- The expression matches `groupOf(style)` in `atlas3Gallery.ts`: 0 = cursive (0..1), 1 = unassessed
-- (2..3), 2 = formal (4+ or NULL).

CREATE INDEX IF NOT EXISTS crop_listing_style ON crops(
  category,
  CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END,
  shuffle, id, quiz, state, production, char, style
) WHERE kind = 0;

CREATE INDEX IF NOT EXISTS crop_book_style ON crops(
  book,
  CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END,
  shuffle, id, kind, quiz, state, production, category, char, style
) WHERE kind < 2;

CREATE INDEX IF NOT EXISTS crop_deal_style ON crops(
  char, kind,
  CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END,
  shuffle, id, quiz, state, production, book, category, style
) WHERE kind < 2 AND char IS NOT NULL;
