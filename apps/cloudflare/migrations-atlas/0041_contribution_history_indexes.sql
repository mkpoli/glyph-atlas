-- Keyset-paged indexes for per-kind contribution history (`/atlas/history?kind=...`),
-- serving both global and per-actor/per-user queries in descending time order without a temp B-tree.

CREATE INDEX IF NOT EXISTS assertion_claim_recent
  ON assertions(asserted_at DESC, id DESC)
  WHERE submission IS NOT NULL AND legacy IS NULL AND predicate <> 'represented_by';

CREATE INDEX IF NOT EXISTS assertion_claim_actor_recent
  ON assertions(asserted_by, asserted_at DESC, id DESC)
  WHERE submission IS NOT NULL AND legacy IS NULL AND predicate <> 'represented_by';

CREATE INDEX IF NOT EXISTS form_decision_recent
  ON form_decisions(at DESC, seq DESC);

CREATE INDEX IF NOT EXISTS form_decision_actor_recent
  ON form_decisions(actor, at DESC, seq DESC);

CREATE INDEX IF NOT EXISTS action_ruling_recent
  ON assertion_actions(at DESC, id DESC)
  WHERE action IN ('accept', 'reject', 'adjudicate');

CREATE INDEX IF NOT EXISTS action_ruling_actor_recent
  ON assertion_actions(actor, at DESC, id DESC)
  WHERE action IN ('accept', 'reject', 'adjudicate');

CREATE INDEX IF NOT EXISTS written_forms_recent
  ON written_forms(at DESC, id DESC);

CREATE INDEX IF NOT EXISTS written_forms_actor_recent
  ON written_forms(actor, at DESC, id DESC);

CREATE INDEX IF NOT EXISTS roadmap_submissions_active_recent
  ON roadmap_submissions(created_at DESC, id DESC)
  WHERE status <> 'rejected';

CREATE INDEX IF NOT EXISTS roadmap_submissions_user_active_recent
  ON roadmap_submissions(submitted_by, created_at DESC, id DESC)
  WHERE submitted_by IS NOT NULL AND status <> 'rejected';
