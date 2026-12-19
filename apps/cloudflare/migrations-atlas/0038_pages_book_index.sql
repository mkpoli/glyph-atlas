-- Covering index for book-scoped page lookups (`routes/books.ts`, `bookExport.ts`).
-- Without this index, `WHERE book=?` scans all ~16k rows of `pages` (~47M rows read/day in D1).
CREATE INDEX IF NOT EXISTS pages_book ON pages(book, id, key, rev);
