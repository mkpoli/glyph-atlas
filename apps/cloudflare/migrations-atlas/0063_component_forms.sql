-- Forms of a component that readers added to the IDS editor's lists (`src/componentForms.ts`), shown to
-- everyone. `added_by` is the account that added the form, null once that account is deleted.
CREATE TABLE IF NOT EXISTS component_forms (
  base TEXT NOT NULL CHECK (length(base) BETWEEN 1 AND 64),
  form TEXT NOT NULL CHECK (length(form) BETWEEN 1 AND 256),
  added_by TEXT,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (base, form)
) WITHOUT ROWID;

-- How many forms an account has added, and the rows a deleted account leaves.
CREATE INDEX IF NOT EXISTS component_form_added_by ON component_forms(added_by);
