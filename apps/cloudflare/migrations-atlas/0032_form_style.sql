-- The script style a forms decision names, a value of `data/vocab/style.yaml` (`regular` 楷書,
-- `running` 行書, `cursive` 草書, and the rest of the vocabulary). The forms tool first records the
-- written form of a glyph (which character it is) and then the style it is written in; the two are
-- separate facets of the glyph. A decision that names no style leaves the style as it was, and its
-- `style` stays null. A cluster or glyph row holds the latest style it was given, as it holds the
-- latest form.
ALTER TABLE form_decisions ADD COLUMN style TEXT;
ALTER TABLE form_clusters ADD COLUMN style TEXT;
ALTER TABLE form_glyphs ADD COLUMN style TEXT;
