-- Listings of the unknown layers read the state claims by predicate: unresolved and unreadable
-- states have no object, so the ledger's object index leaves them out.
CREATE INDEX IF NOT EXISTS current_claim_state ON current_claims(predicate, crop) WHERE object IS NULL;
