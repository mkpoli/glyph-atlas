-- Covering partial index for per-book and per-page active manual crop counts.
CREATE INDEX IF NOT EXISTS page_crops_document
  ON page_crops(document_id, page_key)
  WHERE active = 1 AND document_id IS NOT NULL;
