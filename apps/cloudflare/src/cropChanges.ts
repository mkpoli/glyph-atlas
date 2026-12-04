// Per-crop contributor change log for individual crop pages and the inspector.
// Combines review/undo events (`event_crop`) with human ledger claims (`assertion_crop`)
// and claim rulings (`action_assertion`), resolving each actor's account name and avatar.
import { actorPeople, IN_LIST, people } from './accounts';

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
  user: string | null;
  name: string | null;
  image: string | null;
  anonymous: boolean;
};

type EventRow = {
  id: number;
  revision: number;
  actor: number;
  at: number;
  kind: string | null;
  state: string | null;
  issue: string | null;
  style: string | null;
  label: string | null;
  note: string | null;
  reverses: number | null;
};

type AssertionRow = {
  id: string;
  predicate: string;
  actor_key: string;
  at: string;
};

type ActionRow = {
  id: string;
  assertion: string;
  action: string;
  actor_key: string;
  at: string;
};

const DEFAULT_LIMIT = 20;

export const cropEventsQuery = () => `SELECT e.id,e.revision,e.actor,e.at,kc.key AS kind,sc.key AS state,ic.key AS issue,
    stc.key AS style,g.text AS label,e.note,e.reverses
  FROM events e
  LEFT JOIN codes kc ON kc.field='kind' AND kc.code=e.kind
  LEFT JOIN codes sc ON sc.field='state' AND sc.code=e.state
  LEFT JOIN codes ic ON ic.field='issue' AND ic.code=e.issue
  LEFT JOIN codes stc ON stc.field='style' AND stc.code=e.style
  LEFT JOIN graphemes g ON g.id=e.label
  WHERE e.crop=? AND coalesce(kc.key,'')<>'mark'
  ORDER BY e.revision DESC
  LIMIT ?`;

export const cropAssertionsQuery = () => `SELECT a.id,a.predicate,a.asserted_by AS actor_key,a.asserted_at AS at
  FROM assertions a
  WHERE a.crop=? AND a.submission IS NOT NULL AND a.legacy IS NULL AND a.predicate<>'represented_by'
  ORDER BY a.asserted_at DESC,a.id DESC
  LIMIT ?`;

async function actorKeysToPeople(env: Env, keys: Iterable<string>) {
  const unique = [...new Set([...keys].filter(Boolean))];
  const out = new Map<string, { user: string | null; name: string | null; image: string | null; anonymous: boolean }>();
  if (!unique.length) return out;
  const parts: string[][] = [];
  for (let i = 0; i < unique.length; i += IN_LIST) parts.push(unique.slice(i, i + IN_LIST));
  const actorRows = (await env.ATLAS.batch<{ key: string; user: string | null }>(
    parts.map(part => env.ATLAS.prepare(
      `SELECT key,user FROM actors WHERE key IN (${Array(part.length).fill('?').join(',')})`,
    ).bind(...part)),
  )).flatMap(r => r.results);
  const named = await people(env, actorRows.map(r => r.user));
  for (const row of actorRows) {
    const person = row.user ? named.get(row.user) : undefined;
    out.set(row.key, person ? { user: row.user, ...person } : { user: null, name: null, image: null, anonymous: true });
  }
  return out;
}

function toIso(at: number | string): string {
  if (typeof at === 'string') return at;
  return new Date(at).toISOString();
}

export async function cropChanges(env: Env, cropId: number, limit = DEFAULT_LIMIT): Promise<CropChange[]> {
  const [evRes, asRes] = await env.ATLAS.batch([
    env.ATLAS.prepare(cropEventsQuery()).bind(cropId, limit),
    env.ATLAS.prepare(cropAssertionsQuery()).bind(cropId, limit),
  ]);
  const events = evRes.results as EventRow[];
  const assertions = asRes.results as AssertionRow[];

  let actions: ActionRow[] = [];
  if (assertions.length) {
    const ids = assertions.map(a => a.id);
    const marks = Array(ids.length).fill('?').join(',');
    actions = (await env.ATLAS.prepare(
      `SELECT x.id,x.assertion,x.action,x.actor AS actor_key,x.at
       FROM assertion_actions x WHERE x.assertion IN (${marks})
       ORDER BY x.at DESC,x.id DESC LIMIT ?`,
    ).bind(...ids, limit).all<ActionRow>()).results;
  }

  const [byActorId, byActorKey] = await Promise.all([
    actorPeople(env, events.map(e => e.actor)),
    actorKeysToPeople(env, [...assertions.map(a => a.actor_key), ...actions.map(x => x.actor_key)]),
  ]);

  const changes: CropChange[] = [];
  for (const ev of events) {
    const person = byActorId.get(ev.actor);
    const named = Boolean(person?.user) && !person?.anonymous;
    const isUndo = ev.reverses !== null || ev.kind === 'undo';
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
      user: person?.user ?? null,
      name: person?.user ? person.name : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  for (const a of assertions) {
    const person = byActorKey.get(a.actor_key);
    const named = Boolean(person?.user) && !person?.anonymous;
    changes.push({
      id: `as:${a.id}`,
      at: toIso(a.at),
      type: 'claim',
      kind: a.predicate,
      user: person?.user ?? null,
      name: person?.user ? person.name : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  for (const x of actions) {
    const person = byActorKey.get(x.actor_key);
    const named = Boolean(person?.user) && !person?.anonymous;
    changes.push({
      id: `ax:${x.id}`,
      at: toIso(x.at),
      type: 'action',
      kind: x.action,
      user: person?.user ?? null,
      name: person?.user ? person.name : null,
      image: named ? (person?.image ?? null) : null,
      anonymous: !named,
    });
  }

  changes.sort((a, b) => (b.at > a.at ? 1 : b.at < a.at ? -1 : b.id > a.id ? 1 : -1));
  return changes.slice(0, limit);
}
