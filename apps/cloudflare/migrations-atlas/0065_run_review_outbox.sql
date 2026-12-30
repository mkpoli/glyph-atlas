-- Disabled until site.run_pack_outbox is explicitly enabled. A transaction that rolls
-- back a review also rolls back its notification. The consumer re-reads effective
-- heads, written forms and neighbours, then acknowledges only the processed sequence.
CREATE TABLE run_review_outbox(seq INTEGER PRIMARY KEY AUTOINCREMENT, crop INTEGER, grapheme INTEGER,
  CHECK ((crop IS NULL) <> (grapheme IS NULL)));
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
CREATE TRIGGER run_claim_change AFTER UPDATE OF object,status,cut,crop,predicate,scope,slot ON current_claims
WHEN (OLD.predicate='has_grapheme' OR NEW.predicate='has_grapheme')
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN
  INSERT INTO run_review_outbox(crop)
    SELECT OLD.crop WHERE OLD.crop IS NOT NULL AND OLD.predicate='has_grapheme'
    UNION SELECT NEW.crop WHERE NEW.crop IS NOT NULL AND NEW.predicate='has_grapheme';
END;

-- Decided forms move corpus characters without creating reviews. A family head
-- change queues one grapheme, avoiding a fan-out over all its member crops.
CREATE TRIGGER run_follow AFTER UPDATE OF bumps ON crops
WHEN NEW.bumps <> OLD.bumps AND NEW.char IS NOT OLD.char
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(NEW.id); END;
CREATE TRIGGER run_head AFTER UPDATE OF head ON graphemes
WHEN NEW.head IS NOT OLD.head AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(grapheme) VALUES(NEW.id); END;
-- Merge and undo restore whole rows, sometimes without a surviving review.
CREATE TRIGGER run_merge AFTER INSERT ON events
WHEN (NEW.kind=10 OR (NEW.kind=5 AND (SELECT kind FROM events WHERE id=NEW.reverses)=10))
 AND (SELECT value FROM site WHERE key='run_pack_outbox')='1'
BEGIN INSERT INTO run_review_outbox(crop) VALUES(NEW.crop); END;
