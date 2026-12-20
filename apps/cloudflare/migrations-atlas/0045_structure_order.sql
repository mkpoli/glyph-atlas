CREATE TABLE IF NOT EXISTS structure_orders (
  grapheme TEXT PRIMARY KEY,
  order_json TEXT NOT NULL,
  updated_by TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);
