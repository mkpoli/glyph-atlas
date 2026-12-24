// Per-crop contributor change log for individual crop pages and the inspector.
// Combines review/undo events (`events` (crop, revision)) with human ledger claims (`assertion_crop`)
// and claim rulings (`action_assertion`), resolving each actor's account name and avatar.
import { people } from './accounts';

export type CropChange = {
  id: string;
  at: string;
  type: 'review' | 'undo' | 'claim' | 'action';
  kind: string;
  state?: string | null;
  issue?: string | null;
  style?: string | null;
  label?: string | null;
  note?: string | null;
  merged_from?: string[];
  user: string | null;
  name: string | null;
  image: string | null;
  anonymous: boolean;
};

type EventRow = {
  id: number;
  revision: number;
  actor_user: string | null;
  at: number;
  kind: string | null;
  state: string | null;
  issue: string | null;
  style: string | null;
  label: string | null;
  note: string | null;
  reverses: number | null;
  merged_from?: string | null;
};

type AssertionRow = {
  id: string;
  predicate: string;
  actor_user: string | null;
  at: string;
};

type ActionRow = {
  id: string;
  assertion: string;
  action: string;
  actor_user: string | null;
  at: string;
};

export const CROP_CHANGES_LIMIT = 20;

export const cropEventsQuery = () => `SELECT e.id,e.revision,act.user AS actor_user,e.at,kc.key AS kind,sc.key AS state,ic.key AS issue,
    stc.key AS style,g.text AS label,e.note,e.reverses,
    CASE WHEN json_valid(sub.request) AND json_extract(sub.request,'$.target')='@merge'
      THEN json_extract(sub.request,'$.sources') END AS merged_from
  FROM events e
  LEFT JOIN submissions sub ON sub.id=e.submission
  LEFT JOIN actors act ON act.id=e.actor
  LEFT JOIN codes kc ON kc.field='kind' AND kc.code=e.kind
  LEFT JOIN codes sc ON sc.field='state' AND sc.code=e.state
  LEFT JOIN codes ic ON ic.field='issue' AND ic.code=e.issue
  LEFT JOIN codes stc ON stc.field='style' AND stc.code=e.style
  LEFT JOIN graphemes g ON g.id=e.label
  WHERE e.crop=? AND coalesce(kc.key,'')<>'mark'
  ORDER BY e.revision DESC
  LIMIT ?`;

export const cropAssertionsQuery = () => `SELECT a.id,a.predicate,act.user AS actor_user,a.asserted_at AS at
  FROM assertions a
  LEFT JOIN actors act ON act.key=a.asserted_by
  WHERE a.crop=? AND a.submission IS NOT NULL AND a.legacy IS NULL AND a.predicate<>'represented_by'
  ORDER BY a.asserted_at DESC,a.id DESC
  LIMIT ?`;

function toIso(at: number | string): string {
  if (typeof at === 'string') return at;
  return new Date(at).toISOString();
}

export async function cropChangesFromRows(
  env: Env,
  events: EventRow[],
  assertions: AssertionRow[],
  limit = CROP_CHANGES_LIMIT,
): Promise<CropChange[]> {
  if (!events.length && !assertions.length) return [];

  let actions: ActionRow[] = [];
  if (assertions.length) {
    const ids = assertions.map(a => a.id);
    const marks = Array(ids.length).fill('?').join(',');
    actions = (await env.ATLAS.prepare(
      `SELECT x.id,x.assertion,x.action,act.user AS actor_user,x.at
       FROM assertion_actions x
       LEFT JOIN actors act ON act.key=x.actor
       WHERE x.assertion IN (${marks})
       ORDER BY x.at DESC,x.id DESC LIMIT ?`,
    ).bind(...ids, limit).all<ActionRow>()).results;
  }

  const userIds = [
    ...events.map(e => e.actor_user),
    ...assertions.map(a => a.actor_user),
    ...actions.map(x => x.actor_user),
  ];
  const byUser = await people(env, userIds);

  const changes: CropChange[] = [];
  for (const ev of events) {
    const person = ev.actor_user ? byUser.get(ev.actor_user) : undefined;
    const named = Boolean(ev.actor_user && person) && !person?.anonymous;
    const isUndo = ev.reverses !== null || ev.kind === 'undo';
    let mergedFrom: string[] | undefined;
    if (!isUndo && ev.merged_from) {
      try {
        const parsed = JSON.parse(ev.merged_from);
        if (Array.isArray(parsed) && parsed.length) mergedFrom = parsed.map(String);
      } catch { /* ignore malformed */ }
    }
    changes.push({
      id: `ev:${ev.id}`,
      at: toIso(ev.at),
      type: isUndo ? 'undo' : 'review',
      kind: ev.kind ?? 'review',
      state: ev.state ?? null,
      issue: ev.issue ?? null,
      style: ev.style ?? null,
      label: ev.label ?? null,
      note: ev.note ?? null,
      ...(mergedFrom?.length ? { merged_from: mergedFrom } : {}),
      user: ev.actor_user ?? null,
      name: ev.actor_user ? (person?.name ?? null) : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  for (const a of assertions) {
    const person = a.actor_user ? byUser.get(a.actor_user) : undefined;
    const named = Boolean(a.actor_user && person) && !person?.anonymous;
    changes.push({
      id: `as:${a.id}`,
      at: toIso(a.at),
      type: 'claim',
      kind: a.predicate,
      user: a.actor_user ?? null,
      name: a.actor_user ? (person?.name ?? null) : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  for (const x of actions) {
    const person = x.actor_user ? byUser.get(x.actor_user) : undefined;
    const named = Boolean(x.actor_user && person) && !person?.anonymous;
    changes.push({
      id: `ax:${x.id}`,
      at: toIso(x.at),
      type: 'action',
      kind: x.action,
      user: x.actor_user ?? null,
      name: x.actor_user ? (person?.name ?? null) : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  changes.sort((a, b) => (b.at > a.at ? 1 : b.at < a.at ? -1 : b.id > a.id ? 1 : -1));
  return changes.slice(0, limit);
}

export async function cropChanges(env: Env, cropId: number, limit = CROP_CHANGES_LIMIT): Promise<CropChange[]> {
  const [evRes, asRes] = await env.ATLAS.batch([
    env.ATLAS.prepare(cropEventsQuery()).bind(cropId, limit),
    env.ATLAS.prepare(cropAssertionsQuery()).bind(cropId, limit),
  ]);
  return cropChangesFromRows(env, evRes.results as EventRow[], asRes.results as AssertionRow[], limit);
}
