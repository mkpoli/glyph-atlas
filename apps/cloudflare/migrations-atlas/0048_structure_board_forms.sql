CREATE TABLE IF NOT EXISTS structure_board_forms (
  grapheme TEXT NOT NULL,
  form TEXT NOT NULL,
  added_by TEXT NOT NULL DEFAULT '',
  added_at TEXT NOT NULL,
  PRIMARY KEY (grapheme, form)
);
