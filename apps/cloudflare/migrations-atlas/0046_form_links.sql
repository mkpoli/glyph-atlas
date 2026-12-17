CREATE TABLE IF NOT EXISTS form_links (
  form_a TEXT NOT NULL,
  form_b TEXT NOT NULL,
  grapheme TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (form_a, form_b)
);
CREATE INDEX IF NOT EXISTS idx_form_links_grapheme ON form_links(grapheme);
CREATE INDEX IF NOT EXISTS idx_form_links_b ON form_links(form_b);
