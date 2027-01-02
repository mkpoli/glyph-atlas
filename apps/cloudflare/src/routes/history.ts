// The review history: who reviewed which crop, newest first, from `events` and `submissions` in ATLAS,
// with each reviewer's name from ACCOUNTS (accounts.ts) and each crop's book dates. Crops are public
// ids in the answer; times are ISO strings, as the journal kept them before.
import { edgeCopy, unstored } from '../edgeCopy';
import { publicId } from '../atlas3';
import { actorPeople, IN_LIST, people } from '../accounts';
import { catalogueVersion } from '../atlas3Stamps';
import { Problem } from '../busy';
import { bookDating } from '../dating';
import { graphemeKey, keyText } from '../ledger';
import { hiddenFromRanking } from '../preferences';
import { standingPlaceQueries, type StandingRow } from './ranking';

type Json = Record<string, any>;
export const HISTORY_KINDS = ['reviews', 'claims', 'form_decisions', 'rulings', 'written_forms', 'documents', 'collations'] as const;
export type HistoryKind = typeof HISTORY_KINDS[number];
export function parseHistoryKind(raw: string | null | undefined): HistoryKind {
  if (!raw || raw === 'reviews') return 'reviews';
  if ((HISTORY_KINDS as readonly string[]).includes(raw)) return raw as HistoryKind;
  throw new Problem(400, 'Unknown history kind.');
}
export type KindCursor = { at: string; id: string | number };
export const encodeKindCursor = (c: KindCursor) => btoa(JSON.stringify(['k', c.at, c.id]));
export function decodeKindCursor(value: string): KindCursor {
  try {
    const d = JSON.parse(atob(value));
    if (!Array.isArray(d) || d.length !== 3 || d[0] !== 'k' || typeof d[1] !== 'string'
      || (typeof d[2] !== 'string' && !Number.isSafeInteger(d[2]))) throw 0;
    return { at: d[1], id: d[2] };
  } catch { throw new Problem(422, 'Invalid cursor.'); }
}
export type HistoryTools = {
  text: (value: unknown, max: number, name: string, required?: boolean) => string | null;
  integer: (q: URLSearchParams, key: string, fallback: number, max?: number) => number;
};

// A round's label, as `submission_label` indexes it.
const ROUND_LABEL = `iif(json_valid(request), json_extract(request, '$.input.label'), NULL)`;
// Events the history lists: verdicts (0=match, 1=wrong, 2=unsure) and undos (5) of verdicts.
// A mark (seen, hard), the undo that clears one, style confirmations, and admin flags are omitted.
// Literal kind codes match the partial indexes `event_listed_history` and `event_listed_actor_history`.
const LISTED = `(kind IN (0,1,2,5) AND (kind IN (0,1,2) OR EXISTS(SELECT 1 FROM events p WHERE p.id=events.reverses AND p.kind IN (0,1,2))))`;
// D1 takes at most five terms in a compound SELECT and each id is two arms (its reviews, its passed
// rounds), so a user holding more ids than that is read two ids to a statement, in one batch, each
// statement bounded by the LIMIT, and the statements' pages merged here.
const HISTORY_IDS = 2;

/** Where a page ends: a row's time, whether it is an event (0), a passed round (1), or a manual crop (2),
 *  and its id. At one time a round comes before its own events, written with it, as the old journal's ids ordered them. */
export type Cursor = { at: number; src: 0 | 1 | 2; id: number };
export const encodeCursor = (c: Cursor) => btoa(JSON.stringify([c.at, c.src, c.id]));
export function decodeCursor(value: string): Cursor {
  try {
    const d = JSON.parse(atob(value));
    // A page loaded before the cutover holds the old cursor, its last row's time and text id: the list
    // goes on from before that time.
    if (Array.isArray(d) && d.length === 2 && typeof d[0] === 'string' && typeof d[1] === 'string' && Number.isSafeInteger(Date.parse(d[0])))
      return { at: Date.parse(d[0]), src: 0, id: 0 };
    if (!Array.isArray(d) || d.length !== 3 || !d.every(Number.isSafeInteger) || (d[1] !== 0 && d[1] !== 1 && d[1] !== 2)) throw 0;
    return { at: d[0], src: d[1], id: d[2] };
  } catch { throw new Problem(422, 'Invalid cursor.') }
}

/**
 * One page of the history, newest first, keyset-paged on (at, src, id). Given `actors`, the rows are
 * those written under any of those ids: one arm per id and kind of row, each read along its index
 * (`event_listed_actor_history`, `submission_actor`), merged by the compound ORDER BY so the read stops at the
 * LIMIT. Given `shown`, events read `event_shown` and rounds `submission_label`. Parameters are
 * numbered so each value is bound once for every arm; the LIMIT is the parameter after `values`.
 */
export function historyQuery(actors: number[] | null, label: { text: string; shown: number | null } | null,
  cursor: Cursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const events = [LISTED];
  const rounds = ['undone=0', 'passed>0'];
  if (label) {
    // A label no grapheme has was shown in no event.
    events.push(label.shown === null ? '0' : `shown=${bind(label.shown)}`);
    rounds.push(`${ROUND_LABEL}=${bind(label.text)}`);
  }
  if (cursor) {
    const at = bind(cursor.at);
    // Ordered by (at DESC, src DESC, id DESC): src=2 (manual) > src=1 (round) > src=0 (event).
    events.push(cursor.src === 0 ? `(at,id)<(${at},${bind(cursor.id)})` : `at<=${at}`);
    rounds.push(cursor.src === 0 ? `at<${at}` : cursor.src === 1 ? `(at,id)<(${at},${bind(cursor.id)})` : `at<=${at}`);
  }
  const actorParams = actors === null ? null : actors.map(bind);
  const limitParam = `?${values.length + 1}`;
  // Bound each arm individually in its index order `(at DESC, id DESC)` so SQLite never sorts
  // full branches with a temp B-tree to satisfy the outer `(at DESC, src DESC, id DESC)` order.
  const event = (filter: string[]) => `SELECT * FROM (SELECT 0 AS src,id,at,actor,crop,kind,issue,kept_issue,shown,named,text,reverses,submission,NULL AS passed,NULL AS label
    FROM events WHERE ${filter.join(' AND ')} ORDER BY at DESC,id DESC LIMIT ${limitParam})`;
  const roundFrom = actors !== null && !label ? 'submissions INDEXED BY submission_passed_actor' : 'submissions';
  const round = (filter: string[]) => `SELECT * FROM (SELECT 1 AS src,id,at,actor,NULL AS crop,NULL AS kind,NULL AS issue,NULL AS kept_issue,NULL AS shown,NULL AS named,
    NULL AS text,NULL AS reverses,id AS submission,passed,
    ${ROUND_LABEL} AS label FROM ${roundFrom} WHERE ${filter.join(' AND ')} ORDER BY at DESC,id DESC LIMIT ${limitParam})`;
  const arms = actorParams === null ? [event(events), round(rounds)]
    : actorParams.flatMap(a => [event([...events, `actor=${a}`]), round([...rounds, `actor=${a}`])]);
  // Each row's request is read for its kind (round, batch or one crop) and id, its kind, issue and
  // labels by key, and its crop's book and kind by the ids they carry.
  const sql = `SELECT h.*,s.key,json_type(s.request,'$.target') AS target_type,json_extract(s.request,'$.target') AS target,
    json_extract(s.request,'$.input.id') AS request_id,kc.key AS kind_key,ic.key AS issue_key,kept.key AS kept_key,gs.text AS shown_text,
    gn.text AS named_text,pg.book,c.kind AS crop_kind
    FROM (${arms.join(' UNION ALL ')} ORDER BY at DESC,src DESC,id DESC LIMIT ${limitParam}) h
    LEFT JOIN submissions s ON s.id=h.submission LEFT JOIN codes kc ON kc.field='kind' AND kc.code=h.kind
    LEFT JOIN codes ic ON ic.field='issue' AND ic.code=h.issue LEFT JOIN codes kept ON kept.field='issue' AND kept.code=h.kept_issue LEFT JOIN graphemes gs ON gs.id=h.shown
    LEFT JOIN graphemes gn ON gn.id=h.named LEFT JOIN pages pg ON pg.id=h.crop>>24 LEFT JOIN crops c ON c.id=h.crop ORDER BY h.at DESC,h.src DESC,h.id DESC`;
  return { sql, values };
}

// A review keeps the words it was saved with. One saved while crops carried a reading names the
// wrong-character issue `reading`.
export const recordedIssue = (issue: unknown) => issue === 'reading' ? 'character' : issue ?? null;

export type HistoryRow = { src: 0 | 1 | 2; id: number; at: number; actor: number; crop: number | null; kind: number | null;
  issue: number | null; text: string | null; reverses: number | null; passed: number | null; label: string | null;
  key: string | null; target_type: string | null; target: string | null; request_id: string | null;
  kind_key: string | null; issue_key: string | null; kept_key: string | null; shown_text: string | null; named_text: string | null; book: number | null;
  crop_kind: number | null; page_key?: string | null; crop_id?: string | null; document_id?: string | null };
export type Reviewer = { user: string | null; name: string | null; image: string | null };

/** Keyset-paged manual crops (`page_crops`) ordered by `(created_at DESC, rowid DESC)`. */
export function manualHistoryQuery(
  actors: number[] | null,
  label: { text: string; shown: number | null } | null,
  cursor: Cursor | null,
): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where = ['active=1'];
  if (actors !== null) {
    if (actors.length === 1) where.push(`actor=${bind(actors[0])}`);
    else where.push(`actor IN (${actors.map(bind).join(',')})`);
  }
  if (label) where.push(`character=${bind(label.text)}`);
  if (cursor) {
    const at = bind(cursor.at);
    where.push(cursor.src === 2 ? `(created_at,rowid)<(${at},${bind(cursor.id)})` : `created_at<${at}`);
  }
  const sql = `SELECT 2 AS src,rowid AS id,created_at AS at,actor,NULL AS crop,NULL AS kind,NULL AS issue,NULL AS kept_issue,
    NULL AS shown,NULL AS named,NULL AS text,NULL AS reverses,NULL AS submission,NULL AS passed,character AS label,
    NULL AS key,NULL AS target_type,id AS target,NULL AS request_id,NULL AS kind_key,NULL AS issue_key,NULL AS kept_key,
    character AS shown_text,character AS named_text,NULL AS book,NULL AS crop_kind,page_key,id AS crop_id,document_id
    FROM page_crops WHERE ${where.join(' AND ')} ORDER BY created_at DESC,rowid DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

/** A history row as the page shows it. A round's or batch's id is the request's own, as its undo
 *  names it. A passed round is listed by its submission's number, since its key begins with the actor
 *  key, and an old reviewer id is all it takes to claim one. `actor` tells reviewers apart by number. */
export function historyItem(row: HistoryRow, reviewer: Reviewer, me: string | null = null): Json {
  const who = { ...reviewer, mine: Boolean(me && reviewer.user === me) };
  const at = new Date(row.at).toISOString();
  if (row.src === 2) return { id: row.crop_id ?? `mc:${row.id}`, at, target: row.crop_id ?? null, page: row.page_key ?? null,
    ...(row.document_id ? { document_id: row.document_id } : {}),
    label: row.label, kind: 'manual', reviewer: who, actor: row.actor,
    verdict: null, issue: null, character: row.label, text: null, round: null, batch: null, undoes: null };
  if (row.src === 1) return { id: `r${row.id}`, at, target: null, label: row.label, kind: 'passed', reviewer: who, actor: row.actor,
    passed: Number(row.passed), verdict: null, issue: null, character: null, text: null, round: row.request_id, batch: null, undoes: null };
  const kind = row.kind_key, undo = kind === 'undo';
  // A round's request has no target, a batch's names '@batch', a single review's names its crop.
  const round = !undo && row.target_type === 'null', batch = !undo && row.target === '@batch';
  return {
    id: String(row.id), at, target: publicId(row.crop!), ...(row.crop_kind === 1 ? { origin: 'corpus' } : {}),
    label: row.shown_text, kind: undo ? 'undo' : 'review',
    reviewer: who, actor: row.actor,
    verdict: undo ? null : kind ?? null,
    issue: undo ? null : recordedIssue(row.issue_key),
    // The issue the crop stays reported for beside the one this review names.
    ...(!undo && row.kept_key ? { also: recordedIssue(row.kept_key) } : {}),
    character: undo ? null : row.named_text,
    text: undo ? null : row.text,
    round: round ? row.request_id : null,
    batch: batch ? row.request_id : null,
    undoes: undo && row.reverses !== null ? String(row.reverses) : null,
  };
}

type ClaimRow = {
  id: string; at: string; actor_key: string; submission: string | null; subject: string;
  crop: number | null; predicate: string; scope: string; object: string | null; value: string | null; tier: string;
};
type FormDecisionRow = {
  seq: number; id: string; at: string; actor_key: string; kind: string; family: string;
  form: string | null; cluster: string | null; note: string; issue: string | null; character: string | null; written_family: string | null;
};
type RulingRow = {
  id: string; at: string; actor_key: string; action: string; reason: string; assertion: string;
  subject: string | null; crop: number | null; predicate: string | null; object: string | null; value: string | null;
};
type WrittenFormRow = {
  id: string; at: string; actor_key: string; crop: number; label: string; form: string | null;
};
type DocumentRow = {
  id: string; at: string; user_id: string | null; title: string; edition: string | null;
  holder: string | null; status: string; source_key: string | null;
};

/** Keyset-paged ledger claims ordered by `(asserted_at DESC, id DESC)`. */
export function claimsHistoryQuery(actorKey: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where = [
    `a.submission IS NOT NULL`,
    `a.legacy IS NULL`,
    `a.predicate <> 'represented_by'`,
    `NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion = a.id AND x.action = 'retract')`,
  ];
  if (actorKey !== null) where.push(`a.asserted_by = ${bind(actorKey)}`);
  if (cursor) where.push(`(a.asserted_at, a.id) < (${bind(cursor.at)}, ${bind(String(cursor.id))})`);
  const sql = `SELECT a.id, a.asserted_at AS at, a.asserted_by AS actor_key, a.submission, a.subject, a.crop,
    a.predicate, a.scope, a.object, a.value, a.tier
    FROM assertions a
    WHERE ${where.join(' AND ')}
    ORDER BY a.asserted_at DESC, a.id DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

/** Keyset-paged form decisions ordered by `(at DESC, seq DESC)`. */
export function formDecisionsHistoryQuery(actorKey: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where: string[] = [];
  if (actorKey !== null) where.push(`actor = ${bind(actorKey)}`);
  if (cursor) {
    const seq = Number(cursor.id);
    if (!Number.isSafeInteger(seq)) throw new Problem(422, 'Invalid cursor.');
    where.push(`(at, seq) < (${bind(cursor.at)}, ${bind(seq)})`);
  }
  const clause = where.length ? `WHERE ${where.join(' AND ')} ` : '';
  const sql = `SELECT seq, id, at, actor AS actor_key, kind, family, form, cluster, note, issue, character, written_family
    FROM form_decisions ${clause}ORDER BY at DESC, seq DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

/** Keyset-paged ledger rulings ordered by `(at DESC, id DESC)`. */
export function rulingsHistoryQuery(actorKey: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where = [`x.action IN ('accept', 'reject', 'adjudicate')`];
  if (actorKey !== null) where.push(`x.actor = ${bind(actorKey)}`);
  if (cursor) where.push(`(x.at, x.id) < (${bind(cursor.at)}, ${bind(String(cursor.id))})`);
  const idx = actorKey !== null ? 'action_ruling_actor_recent' : 'action_ruling_recent';
  const sql = `SELECT x.id, x.at, x.actor AS actor_key, x.action, x.reason, x.assertion,
    a.subject, a.crop, a.predicate, a.object, a.value
    FROM assertion_actions x INDEXED BY ${idx} LEFT JOIN assertions a ON a.id = x.assertion
    WHERE ${where.join(' AND ')}
    ORDER BY x.at DESC, x.id DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

/** Keyset-paged archived written forms ordered by `(at DESC, id DESC)`. */
export function writtenFormsHistoryQuery(actorKey: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where: string[] = [];
  if (actorKey !== null) where.push(`actor = ${bind(actorKey)}`);
  if (cursor) where.push(`(at, id) < (${bind(cursor.at)}, ${bind(String(cursor.id))})`);
  const clause = where.length ? `WHERE ${where.join(' AND ')} ` : '';
  const sql = `SELECT id, at, actor AS actor_key, crop, label, form
    FROM written_forms ${clause}ORDER BY at DESC, id DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

/** Keyset-paged credited roadmap documents ordered by `(created_at DESC, id DESC)`. */
export function documentsHistoryQuery(userId: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where = [`status <> 'rejected'`];
  if (userId !== null) where.push(`submitted_by = ${bind(userId)}`);
  if (cursor) where.push(`(created_at, id) < (${bind(cursor.at)}, ${bind(String(cursor.id))})`);
  const sql = `SELECT id, created_at AS at, submitted_by AS user_id, title, edition, holder, status, source_key
    FROM roadmap_submissions
    WHERE ${where.join(' AND ')}
    ORDER BY created_at DESC, id DESC LIMIT ?${values.length + 1}`;
  return { sql, values };
}

type CollationHistoryRow = { work: string; pair: string; user_id: string; label: string; style: number; wrong: string | null; updated_at: number };

/** Keyset-paged active collation answers ordered by `(updated_at DESC, work ASC, pair ASC, user_id ASC)`. */
export function collationsHistoryQuery(userId: string | null, cursor: KindCursor | null): { sql: string; values: (string | number)[] } {
  const values: (string | number)[] = [];
  const bind = (value: string | number) => `?${values.push(value)}`;
  const where = [`label IS NOT NULL`, `label <> 'skip'`];
  if (userId !== null) where.push(`user_id = ${bind(userId)}`);
  if (cursor) {
    const atMs = Number(cursor.at);
    const parts = String(cursor.id).split('\t');
    if (Number.isSafeInteger(atMs) && parts.length === 3) {
      const [cWork, cPair, cUser] = parts;
      if (userId !== null) {
        where.push(`(updated_at < ${bind(atMs)} OR (updated_at = ${bind(atMs)} AND (work, pair) > (${bind(cWork)}, ${bind(cPair)})))`);
      } else {
        where.push(`(updated_at < ${bind(atMs)} OR (updated_at = ${bind(atMs)} AND (work, pair, user_id) > (${bind(cWork)}, ${bind(cPair)}, ${bind(cUser)})))`);
      }
    }
  }
  const order = userId !== null
    ? 'ORDER BY updated_at DESC, work ASC, pair ASC'
    : 'ORDER BY updated_at DESC, work ASC, pair ASC, user_id ASC';
  const sql = `SELECT work, pair, user_id, label, style, wrong, updated_at
    FROM collation_answers
    WHERE ${where.join(' AND ')}
    ${order} LIMIT ?${values.length + 1}`;
  return { sql, values };
}

async function resolveActorKeys(env: Env, keys: Iterable<string | null | undefined>, me: string | null): Promise<Map<string, Reviewer & { mine: boolean }>> {
  const unique = [...new Set([...keys].filter((k): k is string => Boolean(k)))];
  const out = new Map<string, Reviewer & { mine: boolean }>();
  if (!unique.length) return out;
  const keyToUser = new Map<string, string | null>();
  for (let i = 0; i < unique.length; i += IN_LIST) {
    const chunk = unique.slice(i, i + IN_LIST);
    const rows = await env.ATLAS.prepare(`SELECT key, user FROM actors WHERE key IN (${chunk.map(() => '?').join(',')})`)
      .bind(...chunk).all<{ key: string; user: string | null }>();
    for (const row of rows.results) keyToUser.set(row.key, row.user);
  }
  const profiles = await people(env, keyToUser.values());
  for (const key of unique) {
    const user = keyToUser.get(key) ?? null;
    const person = user ? profiles.get(user) : null;
    out.set(key, {
      user,
      name: user ? (person?.name ?? null) : null,
      image: user ? (person?.image ?? null) : null,
      mine: Boolean(me && user === me),
    });
  }
  return out;
}

export const historyCropLabelsQuery = () => `SELECT c.id, g.text FROM json_each(?) j
  JOIN crops c ON c.id = j.value LEFT JOIN graphemes g ON g.id = c.char`;
export const historyFormLabelsQuery = () => `SELECT f.id, r.value FROM json_each(?) j
  JOIN forms f ON f.id = j.value JOIN representations r ON r.id = f.anchor`;
export const historyStructureLabelsQuery = () => `SELECT s.id, s.label FROM json_each(?) j
  JOIN structures s ON s.id = j.value`;
export const historyWordLabelsQuery = () => `SELECT w.id, w.reading FROM json_each(?) j
  JOIN words w ON w.id = j.value`;
export const historyBookTitlesQuery = () => `SELECT b.key, b.title FROM json_each(?) j
  JOIN books b ON b.key = j.value`;

type EntityMaps = {
  crops: Map<number, string>;
  forms: Map<string, string>;
  structures: Map<string, string>;
  words: Map<string, string>;
};

const isInternalId = (value: string) => /^(?:fm|st|rp|c|crop|ar|ex|gap|hl-gap|doc|book|page):/.test(value);

function runChar(value: string | null | undefined): string | null {
  if (!value || !value.startsWith('{')) return null;
  try {
    const parsed = JSON.parse(value);
    if (Array.isArray(parsed?.run) && Number.isSafeInteger(parsed.at)) {
      const ch = parsed.run[parsed.at];
      if (typeof ch === 'string' && ch) return ch;
    }
  } catch {}
  return null;
}

async function resolveClaimEntities(
  env: Env,
  rows: ReadonlyArray<{ crop: number | null; subject: string | null; predicate: string | null; object: string | null }>,
): Promise<EntityMaps> {
  const cropIds = [...new Set(rows.map(r => r.crop).filter((c): c is number => c !== null))];
  const formIds = [...new Set(rows.flatMap(r => [r.subject, r.object]).filter((s): s is string => typeof s === 'string' && s.startsWith('fm:')))];
  const structureIds = [...new Set(rows.flatMap(r => [r.subject, r.object]).filter((s): s is string => typeof s === 'string' && s.startsWith('st:')))];
  const wordIds = [...new Set(rows.filter(r => r.predicate === 'writes_word' && typeof r.object === 'string').map(r => r.object!))];

  const crops = new Map<number, string>();
  const forms = new Map<string, string>();
  const structures = new Map<string, string>();
  const words = new Map<string, string>();

  const stmts: D1PreparedStatement[] = [];
  const tags: Array<'crops' | 'forms' | 'structures' | 'words'> = [];
  if (cropIds.length) { stmts.push(env.ATLAS.prepare(historyCropLabelsQuery()).bind(JSON.stringify(cropIds))); tags.push('crops'); }
  if (formIds.length) { stmts.push(env.ATLAS.prepare(historyFormLabelsQuery()).bind(JSON.stringify(formIds))); tags.push('forms'); }
  if (structureIds.length) { stmts.push(env.ATLAS.prepare(historyStructureLabelsQuery()).bind(JSON.stringify(structureIds))); tags.push('structures'); }
  if (wordIds.length) { stmts.push(env.ATLAS.prepare(historyWordLabelsQuery()).bind(JSON.stringify(wordIds))); tags.push('words'); }

  if (stmts.length) {
    const results = await env.ATLAS.batch<any>(stmts);
    for (let i = 0; i < tags.length; i++) {
      const rowsOut = results[i]?.results ?? [];
      if (tags[i] === 'crops') {
        for (const r of rowsOut) if (r.text) crops.set(r.id, r.text);
      } else if (tags[i] === 'forms') {
        for (const r of rowsOut) if (r.value) forms.set(r.id, r.value);
      } else if (tags[i] === 'structures') {
        for (const r of rowsOut) if (r.label) structures.set(r.id, r.label);
      } else if (tags[i] === 'words') {
        for (const r of rowsOut) if (r.reading) words.set(r.id, r.reading);
      }
    }
  }
  return { crops, forms, structures, words };
}

function displayEntity(raw: string | null | undefined, maps: EntityMaps, predicate?: string | null): string | null {
  if (!raw) return null;
  if (graphemeKey(raw as unknown)) return keyText(raw);
  if (raw.startsWith('grapheme:')) {
    const rest = raw.slice(9);
    return graphemeKey(rest as unknown) ? keyText(rest) : rest;
  }
  if (raw.startsWith('fm:')) return maps.forms.get(raw) ?? null;
  if (raw.startsWith('st:')) return maps.structures.get(raw) ?? null;
  if (predicate === 'writes_word') return maps.words.get(raw) ?? null;
  if (maps.words.has(raw)) return maps.words.get(raw)!;
  if (isInternalId(raw)) return null;
  return raw;
}

function resolveClaimLabels(
  row: { crop: number | null; subject: string | null; predicate: string | null; object: string | null; value: string | null },
  maps: EntityMaps,
): { label: string | null; subject_label: string | null; object_label: string | null } {
  const object_label = displayEntity(row.object, maps, row.predicate);
  const subject_label = row.crop !== null ? (maps.crops.get(row.crop) ?? null) : displayEntity(row.subject, maps);
  let label: string | null;
  if (row.predicate === 'has_grapheme') {
    label = object_label ?? subject_label;
  } else if (row.predicate === 'bears_ruby' || row.predicate === 'bears_left_ruby' || row.predicate === 'read_as') {
    label = subject_label ?? runChar(row.value);
  } else if (
    row.predicate === 'has_form' || row.predicate === 'built_as' || row.predicate === 'writes_word'
    || row.predicate === 'has_structure' || row.predicate === 'written_for' || row.predicate === 'folds_into'
  ) {
    label = subject_label ?? object_label;
  } else {
    label = object_label ?? subject_label;
  }
  return { label, subject_label, object_label };
}

async function runPerActor<T extends { at: string; id: string | number }>(
  env: Env,
  actorKeys: string[] | null,
  limit: number,
  build: (actorKey: string | null) => { sql: string; values: (string | number)[] },
  sortId: (row: T) => string | number = row => row.id,
): Promise<T[]> {
  const targets = actorKeys === null ? [null] : actorKeys;
  if (!targets.length) return [];
  const results = await env.ATLAS.batch<T>(targets.map(key => {
    const { sql, values } = build(key);
    return env.ATLAS.prepare(sql).bind(...values, limit + 1);
  }));
  const rows = results.flatMap(r => r.results);
  if (results.length > 1) {
    rows.sort((a, b) => {
      if (b.at !== a.at) return b.at > a.at ? 1 : -1;
      const ai = sortId(a), bi = sortId(b);
      if (typeof ai === 'number' && typeof bi === 'number') return bi - ai;
      return String(bi) > String(ai) ? 1 : String(bi) < String(ai) ? -1 : 0;
    });
  }
  return rows;
}

async function kindHistory(env: Env, kind: Exclude<HistoryKind, 'reviews'>, user: string | null, beforeRaw: string | null, limit: number, me: string | null) {
  const before = beforeRaw ? decodeKindCursor(beforeRaw) : null;
  if (kind === 'documents') {
    const { sql, values } = documentsHistoryQuery(user, before);
    const rows = (await env.ATLAS.prepare(sql).bind(...values, limit + 1).all<DocumentRow>()).results;
    const page = rows.slice(0, limit);
    const profiles = await people(env, page.map(r => r.user_id));
    const items = page.map(row => {
      const person = row.user_id ? profiles.get(row.user_id) : null;
      const reviewer = {
        user: row.user_id,
        name: row.user_id ? (person?.name ?? null) : null,
        image: row.user_id ? (person?.image ?? null) : null,
        mine: Boolean(me && row.user_id === me),
      };
      return {
        id: row.id, at: row.at, kind: 'document',
        title: row.title, edition: row.edition, holder: row.holder, status: row.status, source_key: row.source_key,
        label: null, target: null, reviewer, actor: row.user_id, dating: {},
      };
    });
    const last = rows.length > limit ? rows[limit - 1] : null;
    return { items, next: last ? encodeKindCursor({ at: last.at, id: last.id }) : null };
  }

  if (kind === 'collations') {
    const { sql, values } = collationsHistoryQuery(user, before);
    const rows = (await env.ATLAS.prepare(sql).bind(...values, limit + 1).all<CollationHistoryRow>()).results;
    const page = rows.slice(0, limit);
    const profiles = await people(env, page.map(r => r.user_id));
    const items = page.map(row => {
      const person = profiles.get(row.user_id) ?? null;
      const reviewer = {
        user: row.user_id,
        name: person?.name ?? null,
        image: person?.image ?? null,
        mine: Boolean(me && row.user_id === me),
      };
      return {
        id: `${row.work}\t${row.pair}\t${row.user_id}`,
        at: new Date(row.updated_at).toISOString(),
        kind: 'collation',
        work: row.work,
        pair: row.pair,
        collation_label: row.label,
        style: Boolean(row.style),
        wrong: row.wrong,
        label: null,
        target: null,
        reviewer,
        actor: row.user_id,
        dating: {},
      };
    });
    const last = rows.length > limit ? rows[limit - 1] : null;
    return {
      items,
      next: last ? encodeKindCursor({ at: String(last.updated_at), id: `${last.work}\t${last.pair}\t${last.user_id}` }) : null,
    };
  }

  const actorKeys = user
    ? (await env.ATLAS.prepare('SELECT key FROM actors WHERE user=? ORDER BY key').bind(user).all<{ key: string }>()).results.map(a => a.key)
    : null;
  if (actorKeys && !actorKeys.length) return { items: [], next: null };

  if (kind === 'claims') {
    const rows = await runPerActor<ClaimRow>(env, actorKeys, limit, key => claimsHistoryQuery(key, before));
    const page = rows.slice(0, limit);
    const [who, entities] = await Promise.all([
      resolveActorKeys(env, page.map(r => r.actor_key), me),
      resolveClaimEntities(env, page),
    ]);
    const items = page.map(row => ({
      id: row.id, at: row.at, kind: 'claim',
      target: row.crop !== null ? publicId(row.crop) : null,
      subject: row.subject, predicate: row.predicate, scope: row.scope || null,
      object: row.object, value: row.value, tier: row.tier,
      ...resolveClaimLabels(row, entities),
      reviewer: who.get(row.actor_key) ?? { user: null, name: null, image: null, mine: false },
      actor: row.actor_key, dating: {},
    }));
    const last = rows.length > limit ? rows[limit - 1] : null;
    return { items, next: last ? encodeKindCursor({ at: last.at, id: last.id }) : null };
  }

  if (kind === 'form_decisions') {
    const rows = await runPerActor<FormDecisionRow>(env, actorKeys, limit, key => formDecisionsHistoryQuery(key, before), r => r.seq);
    const page = rows.slice(0, limit);
    const who = await resolveActorKeys(env, page.map(r => r.actor_key), me);
    const items = page.map(row => {
      const familyLabel = graphemeKey(row.family) ? keyText(row.family) : row.family;
      return {
        id: row.id, at: row.at, kind: 'form_decision',
        decision: row.kind, family: row.family, form: row.form, character: row.character,
        issue: row.issue, note: row.note || null,
        label: row.character ?? familyLabel ?? null, target: null,
        reviewer: who.get(row.actor_key) ?? { user: null, name: null, image: null, mine: false },
        actor: row.actor_key, dating: {},
      };
    });
    const last = rows.length > limit ? rows[limit - 1] : null;
    return { items, next: last ? encodeKindCursor({ at: last.at, id: last.seq }) : null };
  }

  if (kind === 'rulings') {
    const rows = await runPerActor<RulingRow>(env, actorKeys, limit, key => rulingsHistoryQuery(key, before));
    const page = rows.slice(0, limit);
    const [who, entities] = await Promise.all([
      resolveActorKeys(env, page.map(r => r.actor_key), me),
      resolveClaimEntities(env, page),
    ]);
    const items = page.map(row => ({
      id: row.id, at: row.at, kind: 'ruling',
      action: row.action, reason: row.reason || null, assertion: row.assertion,
      target: row.crop !== null ? publicId(row.crop) : null,
      subject: row.subject, predicate: row.predicate, object: row.object, value: row.value,
      ...resolveClaimLabels(row, entities),
      reviewer: who.get(row.actor_key) ?? { user: null, name: null, image: null, mine: false },
      actor: row.actor_key, dating: {},
    }));
    const last = rows.length > limit ? rows[limit - 1] : null;
    return { items, next: last ? encodeKindCursor({ at: last.at, id: last.id }) : null };
  }

  const rows = await runPerActor<WrittenFormRow>(env, actorKeys, limit, key => writtenFormsHistoryQuery(key, before));
  const page = rows.slice(0, limit);
  const who = await resolveActorKeys(env, page.map(r => r.actor_key), me);
  const items = page.map(row => ({
    id: row.id, at: row.at, kind: 'written_form',
    target: publicId(row.crop), label: row.label, form: row.form,
    reviewer: who.get(row.actor_key) ?? { user: null, name: null, image: null, mine: false },
    actor: row.actor_key, dating: {},
  }));
  const last = rows.length > limit ? rows[limit - 1] : null;
  return { items, next: last ? encodeKindCursor({ at: last.at, id: last.id }) : null };
}

/** Primary-key point lookup for one contributor's materialized per-kind counts. */
export const contributorStandingQuery = () =>
  'SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,collations,streak,total FROM standings WHERE key=?';

/** Profile, overall rank (unless opted out of public ranking), and per-kind counts for one user. */
export async function contributorSummary(env: Env, userId: string, me: string | null): Promise<Json | null> {
  const [row, profiles, hidden] = await Promise.all([
    env.ATLAS.prepare(contributorStandingQuery()).bind(userId).first<StandingRow>(),
    people(env, [userId]),
    hiddenFromRanking(env, [userId]),
  ]);
  const person = profiles.get(userId);
  if (!row && !person) return null;
  let place: number | null = null;
  let tied = false;
  const canShowPlace = Boolean(row && row.total > 0 && (!hidden.has(userId) || userId === me));
  if (canShowPlace && row) {
    const queries = standingPlaceQueries('all');
    const [ahead, tiedResult] = await env.ATLAS.batch<{ n: number }>([
      env.ATLAS.prepare(queries.ahead).bind(row.total),
      env.ATLAS.prepare(queries.tied).bind(row.total, row.key),
    ]);
    place = (ahead.results[0]?.n ?? 0) + 1;
    tied = Boolean(tiedResult.results[0]?.n);
  }
  return {
    user: userId,
    name: person?.name ?? null,
    image: person?.anonymous ? null : (person?.image ?? null),
    anonymous: Boolean(person?.anonymous),
    mine: Boolean(me && userId === me),
    place,
    ...(tied ? { tied: true } : {}),
    total: row?.total ?? 0,
    counts: {
      reviews: row?.reviews ?? 0,
      written_forms: row?.written_forms ?? 0,
      form_decisions: row?.form_decisions ?? 0,
      claims: row?.claims ?? 0,
      rulings: row?.rulings ?? 0,
      documents: row?.documents ?? 0,
      collations: row?.collations ?? 0,
    },
  };
}

export async function history(env: Env, q: URLSearchParams, me: string | null, tools: HistoryTools) {
  const kind = parseHistoryKind(q.get('kind'));
  const limit = Math.max(1, tools.integer(q, 'limit', 40, 100));
  if (q.get('mine') === 'true' && !me) return { items: [], next: null };
  const user = q.get('mine') === 'true' ? me : q.get('user') ? tools.text(q.get('user'), 64, 'user', true) : null;
  const wantSummary = q.get('summary') === '1' && Boolean(user) && !q.get('before');
  const summaryPromise = wantSummary ? contributorSummary(env, user!, me) : Promise.resolve(undefined);
  if (kind !== 'reviews') {
    const [page, contributor] = await Promise.all([kindHistory(env, kind, user, q.get('before'), limit, me), summaryPromise]);
    return wantSummary ? { ...page, contributor } : page;
  }
  const text = q.get('label') ? tools.text(q.get('label'), 32, 'label', true)! : null;
  const before = q.get('before') ? decodeCursor(q.get('before')!) : null;
  const [actors, shown] = await Promise.all([
    user ? env.ATLAS.prepare('SELECT id FROM actors WHERE user=? ORDER BY key').bind(user).all<{ id: number }>().then(r => r.results.map(a => a.id)) : null,
    text === null ? null : env.ATLAS.prepare('SELECT id FROM graphemes WHERE text=?').bind(text).first<{ id: number }>(),
  ]);
  const label = text === null ? null : { text, shown: shown?.id ?? null };
  const groups = actors === null ? [null] : Array.from({ length: Math.ceil(actors.length / HISTORY_IDS) }, (_, i) => actors.slice(i * HISTORY_IDS, (i + 1) * HISTORY_IDS));
  if (!groups.length) {
    const contributor = await summaryPromise;
    return wantSummary ? { items: [], next: null, contributor } : { items: [], next: null };
  }
  const [pages, manualRows] = await Promise.all([
    env.ATLAS.batch<HistoryRow>(groups.map(group => {
      const { sql, values } = historyQuery(group, label, before);
      return env.ATLAS.prepare(sql).bind(...values, limit + 1);
    })),
    (async () => {
      try {
        const mq = manualHistoryQuery(actors, label, before);
        const res = await env.ATLAS.prepare(mq.sql).bind(...mq.values, limit + 1).all<HistoryRow>();
        return res.results ?? [];
      } catch (error) {
        if (/no such table:\s*page_crops/i.test(String(error))) return [] as HistoryRow[];
        throw error;
      }
    })(),
  ]);
  const rows = [...pages.flatMap(page => page.results), ...manualRows];
  if (pages.length > 1 || manualRows.length > 0) rows.sort((a, b) => b.at - a.at || b.src - a.src || b.id - a.id);
  const page = rows.slice(0, limit);
  const manualDocIds = [...new Set(page.filter(row => row.src === 2 && row.document_id).map(row => row.document_id!))];
  const [peopleMap, dating, bookTitles, contributor] = await Promise.all([
    actorPeople(env, page.map(row => row.actor)),
    bookDating(env, page.map(row => row.book)),
    manualDocIds.length
      ? env.ATLAS.prepare(historyBookTitlesQuery()).bind(JSON.stringify(manualDocIds)).all<{ key: string; title: string | null }>()
          .then(res => new Map(res.results.filter(r => r.title).map(r => [r.key, r.title!])))
          .catch(() => new Map<string, string>())
      : Promise.resolve(new Map<string, string>()),
    summaryPromise,
  ]);
  const items = page.map(row => {
    const person = peopleMap.get(row.actor);
    // A reviewer id nobody holds is shown with no name: the id is all it takes to claim it.
    const reviewer = { user: person?.user ?? null, name: person?.user ? person.name ?? null : null, image: person?.image ?? null };
    const bookTitle = row.src === 2 && row.document_id ? (bookTitles.get(row.document_id) ?? null) : null;
    return {
      ...historyItem(row, reviewer, me),
      ...(bookTitle ? { book_title: bookTitle } : {}),
      dating: (row.book !== null && dating.get(row.book)) || {},
    };
  });
  // The cursor is the last row returned; the next page starts strictly after it.
  const last = rows.length > limit ? rows[limit - 1] : null;
  const result = { items, next: last ? encodeCursor({ at: last.at, src: last.src, id: last.id }) : null };
  return wantSummary ? { ...result, contributor } : result;
}

const HISTORY_EDGE_SECONDS = 60, HISTORY_BROWSER = `public, max-age=${HISTORY_EDGE_SECONDS}`;

/**
 * Edge-cached `/atlas/history` handler for anonymous public reads.
 * Signed-in requests, `mine=true`, and recent writers (`CATALOGUE_LAG=0`) bypass the cache so
 * viewer-specific flags (`mine`) and freshly saved reviews stay immediate.
 */
export async function historyRoute(
  env: Env,
  url: URL,
  me: string | null,
  tools: HistoryTools,
  ctx?: ExecutionContext,
): Promise<Response> {
  const q = url.searchParams;
  const headers = { 'content-type': 'application/json', 'x-content-type-options': 'nosniff' };
  const canCache = !me && q.get('mine') !== 'true' && Number(env.CATALOGUE_LAG) > 0 && typeof caches !== 'undefined';
  if (!canCache) {
    return new Response(JSON.stringify(await history(env, q, me, tools)), { headers });
  }
  const version = await catalogueVersion(env);
  const canonical = new URLSearchParams();
  for (const key of ['kind', 'user', 'label', 'before', 'limit', 'summary']) {
    const val = q.get(key);
    if (val !== null && val !== '') canonical.set(key, val);
  }
  canonical.set('v', version);
  const cacheKey = new Request(`${url.origin}/_history?${canonical.toString()}`);
  const cached = await caches.default.match(cacheKey).catch(() => null);
  if (cached) return unstored(cached, HISTORY_BROWSER);
  const body = await history(env, q, null, tools);
  const response = new Response(JSON.stringify(body), {
    headers: { ...headers, 'cache-control': `public, max-age=${HISTORY_EDGE_SECONDS}` },
  });
  const put = caches.default.put(cacheKey, edgeCopy(response)).catch(() => {});
  if (ctx) ctx.waitUntil(put);
  else await put;
  return unstored(response, HISTORY_BROWSER);
}
