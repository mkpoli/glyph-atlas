-- The crop a component form was seen on when it was added (`src/componentForms.ts`), null for a form added
-- without one.
ALTER TABLE component_forms ADD COLUMN crop INTEGER;
