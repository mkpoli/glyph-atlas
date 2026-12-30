-- Disabled until site.run_pack_outbox is explicitly enabled. A transaction that rolls
-- back a review also rolls back its notification. The consumer re-reads effective
-- heads, written forms and neighbours, then acknowledges only the processed sequence.
CREATE TABLE run_review_outbox(seq INTEGER PRIMARY KEY AUTOINCREMENT, crop INTEGER NOT NULL);
CREATE TRIGGER run_review_insert AFTER INSERT ON reviews
WHEN (NEW.char IS NOT NEW.base_char OR NEW.x IS NOT NULL)
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(NEW.crop); END;
CREATE TRIGGER run_review_change AFTER UPDATE OF char,x ON reviews
WHEN (NEW.char IS NOT OLD.char OR (NEW.x IS NULL) <> (OLD.x IS NULL))
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(NEW.crop); END;
CREATE TRIGGER run_review_remove AFTER DELETE ON reviews
WHEN (OLD.char IS NOT OLD.base_char OR OLD.x IS NOT NULL)
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(OLD.crop); END;
CREATE TRIGGER run_claim_insert AFTER INSERT ON current_claims
WHEN NEW.predicate='has_grapheme' AND NEW.crop IS NOT NULL
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(NEW.crop); END;
CREATE TRIGGER run_claim_remove AFTER DELETE ON current_claims
WHEN OLD.predicate='has_grapheme' AND OLD.crop IS NOT NULL
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(OLD.crop); END;
CREATE TRIGGER run_claim_change AFTER UPDATE OF object,status,cut,crop,predicate ON current_claims
WHEN (OLD.predicate='has_grapheme' OR NEW.predicate='has_grapheme')
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN
  INSERT INTO run_review_outbox(crop)
    SELECT OLD.crop WHERE OLD.crop IS NOT NULL AND OLD.predicate='has_grapheme'
    UNION SELECT NEW.crop WHERE NEW.crop IS NOT NULL AND NEW.predicate='has_grapheme';
END;
