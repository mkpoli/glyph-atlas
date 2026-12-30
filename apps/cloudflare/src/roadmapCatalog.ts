// Unified dynamic Roadmap catalog: every work and edition is stored in D1 (`roadmap_works` and
// `roadmap_editions`) with a stable primary key so reads and edits treat every item identically.
import { MAX_IDS, people } from './accounts';
import { validatePublicHttpsUrl } from './iiifManifest';
import {
  isModernCopyrightedPublication,
  listRoadmapCreditAccounts,
  ROADMAP_STAGES,
  RoadmapSubmissionError,
  type RoadmapCreditAccount,
  type RoadmapStage,
  type RoadmapSubmissionItem,
} from './roadmapSubmissions';

export const MAX_ROADMAP_WORKS = 5000;
export const MAX_ROADMAP_EDITIONS = 10000;

const VALID_STAGES = new Set<string>(ROADMAP_STAGES);
const VALID_STATUSES = new Set(['planned', 'underway', 'published']);
const YEAR_PATTERN = /^-?\d{1,4}(?:\/-?\d{1,4})?\??$/;

type WorkRow = {
  id: string;
  stage: string;
  sort_order: number;
  title: string;
  by: string;
  volumes: string;
  desc: string;
  lang: string;
  credit: string;
  aliases_json: string;
  sources_json: string;
  created_at: string;
  updated_at: string;
};

type EditionRow = {
  id: string;
  work_id: string;
  sort_order: number;
  edition: string;
  year: string;
  stone: string;
  holder: string;
  href: string;
  iiif: string;
  volume_manifests_json: string;
  source: string;
  book: string;
  status: string;
  page_count: number | null;
  pages: string;
  volumes: string;
  total_volumes: number | null;
  part: string;
  brief: string;
  note: string;
  links_json: string;
  credit: string;
  credit_user: string | null;
  sources_json: string;
  aliases_json: string;
  submission_id: string | null;
  created_at: string;
  updated_at: string;
};

export type CatalogEdition = {
  id: string;
  work_id: string;
  sort_order: number;
  edition: string;
  year?: string;
  stone?: string;
  holder?: string;
  href?: string;
  iiif?: string;
  volume_manifests?: string[];
  links?: { label: string; href: string }[];
  source?: string;
  book?: string;
  status: 'planned' | 'underway' | 'published';
  pageCount?: number;
  pages?: string;
  volumes?: string;
  totalVolumes?: number;
  part?: string;
  brief?: string;
  note?: string;
  credit?: string;
  creditImage?: string;
  creditAccount?: RoadmapCreditAccount;
  sources?: string[];
  aliases?: string[];
  submissionId?: string;
  submittedAt?: string;
  createdAt?: string;
};

export type CatalogWork = {
  id: string;
  stage: RoadmapStage;
  sort_order: number;
  title: string;
  by?: string;
  volumes?: string;
  desc?: string;
  lang?: string;
  credit?: string;
  creditImage?: string;
  creditAccount?: RoadmapCreditAccount;
  aliases?: string[];
  sources?: string[];
  editions: CatalogEdition[];
};

export type CatalogStage = {
  key: RoadmapStage;
  works: CatalogWork[];
};

export type RoadmapCatalogResponse = {
  dynamic: boolean;
  stages: CatalogStage[];
  accounts: Record<string, RoadmapCreditAccount>;
};

function cleanText(value: unknown, maxLen: number): string {
  if (typeof value !== 'string') return '';
  return value.trim().slice(0, maxLen);
}

function parseStage(value: unknown, fallback?: RoadmapStage): RoadmapStage {
  const s = cleanText(value, 64);
  if (VALID_STAGES.has(s)) return s as RoadmapStage;
  if (!s && fallback) return fallback;
  throw new RoadmapSubmissionError(400, `Unknown roadmap stage: ${s || '(empty)'}`);
}

function parseStatus(value: unknown, fallback: 'planned' | 'underway' | 'published' = 'planned'): 'planned' | 'underway' | 'published' {
  const s = cleanText(value, 32);
  if (!s) return fallback;
  if (!VALID_STATUSES.has(s)) throw new RoadmapSubmissionError(400, `Unknown edition status: ${s}`);
  return s as 'planned' | 'underway' | 'published';
}

function parseYear(value: unknown): string {
  if (value == null || value === '') return '';
  const s = String(value).trim();
  if (!s) return '';
  if (!YEAR_PATTERN.test(s)) {
    throw new RoadmapSubmissionError(400, 'Year must be a year or range like 1196, 1644/1911, or 1647?.');
  }
  return s;
}

function parseUrl(value: unknown, field: string, allowMxc = false): string {
  const s = cleanText(value, 1000);
  if (!s) return '';
  if (allowMxc && /^mxc:\/\/[a-z0-9._-]+\/[a-zA-Z0-9._-]+$/i.test(s)) return s;
  try {
    validatePublicHttpsUrl(s);
  } catch (err) {
    throw new RoadmapSubmissionError(400, `${field}: ${err instanceof Error ? err.message : String(err)}`);
  }
  return s;
}

function parseUrlArray(value: unknown, field: string, allowMxc = false): string[] {
  const raw = parseStringArray(value, 200, 1000);
  return raw.map(u => parseUrl(u, field, allowMxc));
}

function parseLinks(value: unknown): { label: string; href: string }[] {
  if (value == null) return [];
  if (!Array.isArray(value)) throw new RoadmapSubmissionError(400, 'links must be an array.');
  const out: { label: string; href: string }[] = [];
  for (const item of value) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      throw new RoadmapSubmissionError(400, 'Each link must be an object with label and href.');
    }
    const rec = item as Record<string, unknown>;
    const label = cleanText(rec.label, 200);
    const href = parseUrl(rec.href, 'links[].href', false);
    if (!label || !href) {
      throw new RoadmapSubmissionError(400, 'Each link requires a non-empty label and valid HTTPS href.');
    }
    out.push({ label, href });
    if (out.length >= 20) break;
  }
  return out;
}

async function fetchPeopleChunked(env: Env, userIds: string[]) {
  const out = new Map<string, { name: string | null; image: string | null; anonymous: boolean }>();
  for (let i = 0; i < userIds.length; i += MAX_IDS) {
    const chunk = userIds.slice(i, i + MAX_IDS);
    const map = await people(env, chunk);
    for (const [k, v] of map) out.set(k, v);
  }
  return out;
}

function assertHistoricalScope(fields: Array<string | null | undefined>, stage?: string | null): void {
  if (isModernCopyrightedPublication(fields, stage)) {
    throw new RoadmapSubmissionError(
      400,
      'Modern copyrighted publications are not eligible for the Glyph Atlas Roadmap; route them to the Philology Library instead.',
    );
  }
}

function parseStringArray(value: unknown, maxItems = 50, maxLen = 300): string[] {
  if (value == null) return [];
  const arr = Array.isArray(value) ? value : [value];
  const out: string[] = [];
  const seen = new Set<string>();
  for (const item of arr) {
    const s = cleanText(item, maxLen);
    if (!s || seen.has(s)) continue;
    seen.add(s);
    out.push(s);
    if (out.length >= maxItems) break;
  }
  return out;
}

function parseJsonStringArray(raw: string | null | undefined): string[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string' && x.length > 0) : [];
  } catch {
    return [];
  }
}

function parseOptionalInt(value: unknown): number | null {
  if (value == null || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0 || !Number.isInteger(n)) {
    throw new RoadmapSubmissionError(400, 'page_count must be a non-negative integer.');
  }
  return n;
}

function formatWork(row: WorkRow, editions: CatalogEdition[], accounts: Record<string, RoadmapCreditAccount>): CatalogWork {
  const work: CatalogWork = {
    id: row.id,
    stage: (VALID_STAGES.has(row.stage) ? row.stage : 'dictionaries') as RoadmapStage,
    sort_order: row.sort_order,
    title: row.title,
    editions,
  };
  if (row.by) work.by = row.by;
  if (row.volumes) work.volumes = row.volumes;
  if (row.desc) work.desc = row.desc;
  if (row.lang) work.lang = row.lang;
  if (row.credit) {
    const acc = accounts[row.credit];
    work.credit = acc?.name || row.credit;
    if (acc?.image) work.creditImage = acc.image;
    if (acc) work.creditAccount = acc;
  }
  const aliases = parseJsonStringArray(row.aliases_json);
  if (aliases.length) work.aliases = aliases;
  const sources = parseJsonStringArray(row.sources_json);
  if (sources.length) work.sources = sources;
  return work;
}

function formatEdition(
  row: EditionRow,
  accounts: Record<string, RoadmapCreditAccount>,
  usersById: Map<string, { name: string | null; image: string | null; anonymous: boolean }>,
): CatalogEdition {
  const ed: CatalogEdition = {
    id: row.id,
    work_id: row.work_id,
    sort_order: row.sort_order,
    edition: row.edition,
    status: (VALID_STATUSES.has(row.status) ? row.status : 'planned') as 'planned' | 'underway' | 'published',
  };
  if (row.year) ed.year = row.year;
  if (row.stone) ed.stone = row.stone;
  if (row.holder) ed.holder = row.holder;
  if (row.href) ed.href = row.href;
  if (row.iiif) ed.iiif = row.iiif;
  const manifests = parseJsonStringArray(row.volume_manifests_json);
  if (manifests.length) ed.volume_manifests = manifests;
  if (row.links_json && row.links_json !== '[]') {
    try {
      const parsed = JSON.parse(row.links_json);
      if (Array.isArray(parsed) && parsed.length) ed.links = parsed;
    } catch {}
  }
  if (row.source) ed.source = row.source;
  if (row.book) ed.book = row.book;
  if (row.page_count != null) ed.pageCount = row.page_count;
  if (row.pages) ed.pages = row.pages;
  if (row.volumes) ed.volumes = row.volumes;
  if (row.total_volumes != null) ed.totalVolumes = row.total_volumes;
  if (row.part) ed.part = row.part;
  if (row.brief) ed.brief = row.brief;
  if (row.note) ed.note = row.note;
  if (row.credit) ed.credit = row.credit;
  if (row.credit_user) {
    const person = usersById.get(row.credit_user);
    if (person && !person.anonymous && person.name) {
      ed.credit = person.name;
      if (person.image) ed.creditImage = person.image;
      ed.creditAccount = { user: row.credit_user, name: person.name, image: person.image ?? null };
    }
  }
  if (!ed.creditAccount && ed.credit && accounts[ed.credit]) {
    const acc = accounts[ed.credit];
    ed.credit = acc.name || ed.credit;
    if (acc.image) ed.creditImage = acc.image;
    ed.creditAccount = acc;
  }
  const sources = parseJsonStringArray(row.sources_json);
  if (sources.length) ed.sources = sources;
  const aliases = parseJsonStringArray(row.aliases_json);
  if (aliases.length) ed.aliases = aliases;
  if (row.submission_id) {
    ed.submissionId = row.submission_id;
    if (row.created_at) ed.submittedAt = row.created_at;
  }
  if (row.created_at) ed.createdAt = row.created_at;
  return ed;
}

/** Check whether the unified dynamic catalog tables exist and have been seeded. */
export async function hasDynamicCatalog(env: Env): Promise<boolean> {
  try {
    const row = await env.ATLAS.prepare(`SELECT id FROM roadmap_works LIMIT 1`).first<{ id: string }>();
    return Boolean(row?.id);
  } catch (err) {
    if (String(err).includes('no such table')) return false;
    throw err;
  }
}

/** List the complete dynamic Roadmap catalog in two bounded indexed queries. */
export async function listRoadmapCatalog(env: Env): Promise<RoadmapCatalogResponse> {
  const accounts = await listRoadmapCreditAccounts(env);
  let workRows: WorkRow[] = [];
  let editionRows: EditionRow[] = [];
  try {
    const [worksRes, editionsRes] = await Promise.all([
      env.ATLAS.prepare(
        `SELECT id,stage,sort_order,title,by,volumes,desc,lang,credit,aliases_json,sources_json,created_at,updated_at
           FROM roadmap_works
          ORDER BY stage, sort_order, id
          LIMIT ?`,
      ).bind(MAX_ROADMAP_WORKS).all<WorkRow>(),
      env.ATLAS.prepare(
        `SELECT id,work_id,sort_order,edition,year,stone,holder,href,iiif,volume_manifests_json,source,book,status,
                page_count,pages,volumes,total_volumes,part,brief,note,links_json,credit,credit_user,sources_json,aliases_json,submission_id,created_at,updated_at
           FROM roadmap_editions
          ORDER BY work_id, sort_order, id
          LIMIT ?`,
      ).bind(MAX_ROADMAP_EDITIONS).all<EditionRow>(),
    ]);
    workRows = worksRes.results;
    editionRows = editionsRes.results;
  } catch (err) {
    if (String(err).includes('no such table')) {
      return { dynamic: false, stages: [], accounts };
    }
    throw err;
  }

  if (!workRows.length) {
    return { dynamic: false, stages: [], accounts };
  }

  const userIds = [...new Set(editionRows.map(e => e.credit_user).filter((u): u is string => Boolean(u)))];
  const usersById = userIds.length ? await fetchPeopleChunked(env, userIds) : new Map();

  const editionsByWork = new Map<string, CatalogEdition[]>();
  for (const row of editionRows) {
    const ed = formatEdition(row, accounts, usersById);
    const list = editionsByWork.get(row.work_id);
    if (list) list.push(ed);
    else editionsByWork.set(row.work_id, [ed]);
  }

  const stageMap = new Map<RoadmapStage, CatalogStage>(
    ROADMAP_STAGES.map(key => [key, { key, works: [] }]),
  );
  for (const row of workRows) {
    const stageKey = (VALID_STAGES.has(row.stage) ? row.stage : 'dictionaries') as RoadmapStage;
    const work = formatWork(row, editionsByWork.get(row.id) ?? [], accounts);
    stageMap.get(stageKey)!.works.push(work);
  }

  return {
    dynamic: true,
    stages: ROADMAP_STAGES.map(key => stageMap.get(key)!),
    accounts,
  };
}

/** Create a new work in `roadmap_works`. */
export async function createRoadmapWork(env: Env, input: Record<string, unknown>): Promise<CatalogWork> {
  const title = cleanText(input.title, 300);
  if (!title) throw new RoadmapSubmissionError(400, 'Work title is required.');
  const stage = parseStage(input.stage, 'dictionaries');
  const by = cleanText(input.by, 200);
  const desc = cleanText(input.desc, 1000);
  assertHistoricalScope([title, by, desc], stage);
  const id = `w:${crypto.randomUUID()}`;
  const now = new Date().toISOString();
  const maxOrderRow = await env.ATLAS.prepare(
    `SELECT sort_order FROM roadmap_works WHERE stage=? ORDER BY sort_order DESC, id DESC LIMIT 1`,
  ).bind(stage).first<{ sort_order: number }>();
  const sortOrder = typeof input.sort_order === 'number' && Number.isInteger(input.sort_order)
    ? input.sort_order
    : (maxOrderRow?.sort_order ?? -1) + 1;

  const row: WorkRow = {
    id,
    stage,
    sort_order: sortOrder,
    title,
    by,
    volumes: cleanText(input.volumes, 100),
    desc,
    lang: cleanText(input.lang, 32),
    credit: cleanText(input.credit, 100),
    aliases_json: JSON.stringify(parseStringArray(input.aliases)),
    sources_json: JSON.stringify(parseStringArray(input.sources)),
    created_at: now,
    updated_at: now,
  };

  await env.ATLAS.prepare(
    `INSERT INTO roadmap_works (id,stage,sort_order,title,by,volumes,desc,lang,credit,aliases_json,sources_json,created_at,updated_at)
     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`,
  ).bind(
    row.id, row.stage, row.sort_order, row.title, row.by, row.volumes, row.desc,
    row.lang, row.credit, row.aliases_json, row.sources_json, row.created_at, row.updated_at,
  ).run();

  const accounts = await listRoadmapCreditAccounts(env);
  return formatWork(row, [], accounts);
}

/** Update any fields on an existing work by id. */
export async function updateRoadmapWork(env: Env, workId: string, input: Record<string, unknown>): Promise<CatalogWork> {
  const existing = await env.ATLAS.prepare(
    `SELECT id,stage,sort_order,title,by,volumes,desc,lang,credit,aliases_json,sources_json,created_at,updated_at
       FROM roadmap_works WHERE id=?`,
  ).bind(workId).first<WorkRow>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap work not found.');

  const next: WorkRow = { ...existing, updated_at: new Date().toISOString() };
  let changed = false;

  if (Object.hasOwn(input, 'title')) {
    const t = cleanText(input.title, 300);
    if (!t) throw new RoadmapSubmissionError(400, 'Work title cannot be empty.');
    next.title = t; changed = true;
  }
  if (Object.hasOwn(input, 'stage')) { next.stage = parseStage(input.stage); changed = true; }
  if (Object.hasOwn(input, 'sort_order') && typeof input.sort_order === 'number' && Number.isInteger(input.sort_order)) {
    next.sort_order = input.sort_order; changed = true;
  }
  if (Object.hasOwn(input, 'by')) { next.by = cleanText(input.by, 200); changed = true; }
  if (Object.hasOwn(input, 'volumes')) { next.volumes = cleanText(input.volumes, 100); changed = true; }
  if (Object.hasOwn(input, 'desc')) { next.desc = cleanText(input.desc, 1000); changed = true; }
  if (Object.hasOwn(input, 'lang')) { next.lang = cleanText(input.lang, 32); changed = true; }
  if (Object.hasOwn(input, 'credit')) { next.credit = cleanText(input.credit, 100); changed = true; }
  if (Object.hasOwn(input, 'aliases')) { next.aliases_json = JSON.stringify(parseStringArray(input.aliases)); changed = true; }
  if (Object.hasOwn(input, 'sources')) { next.sources_json = JSON.stringify(parseStringArray(input.sources)); changed = true; }

  if (!changed) throw new RoadmapSubmissionError(400, 'Provide at least one field to update.');

  await env.ATLAS.prepare(
    `UPDATE roadmap_works
        SET stage=?, sort_order=?, title=?, by=?, volumes=?, desc=?, lang=?, credit=?, aliases_json=?, sources_json=?, updated_at=?
      WHERE id=?`,
  ).bind(
    next.stage, next.sort_order, next.title, next.by, next.volumes, next.desc,
    next.lang, next.credit, next.aliases_json, next.sources_json, next.updated_at, workId,
  ).run();

  const [accounts, edRes] = await Promise.all([
    listRoadmapCreditAccounts(env),
    env.ATLAS.prepare(
      `SELECT id,work_id,sort_order,edition,year,stone,holder,href,iiif,volume_manifests_json,source,book,status,
              page_count,pages,volumes,total_volumes,part,brief,note,links_json,credit,credit_user,sources_json,aliases_json,submission_id,created_at,updated_at
         FROM roadmap_editions WHERE work_id=? ORDER BY sort_order, id`,
    ).bind(workId).all<EditionRow>(),
  ]);
  const userIds = [...new Set(edRes.results.map(e => e.credit_user).filter((u): u is string => Boolean(u)))];
  const usersById = userIds.length ? await fetchPeopleChunked(env, userIds) : new Map();
  return formatWork(next, edRes.results.map(r => formatEdition(r, accounts, usersById)), accounts);
}

/** Delete a work (and cascade its editions). */
export async function deleteRoadmapWork(env: Env, workId: string): Promise<{ deleted: true; id: string }> {
  const existing = await env.ATLAS.prepare(`SELECT id FROM roadmap_works WHERE id=?`).bind(workId).first<{ id: string }>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap work not found.');
  await env.ATLAS.batch([
    env.ATLAS.prepare(`DELETE FROM roadmap_editions WHERE work_id=?`).bind(workId),
    env.ATLAS.prepare(`DELETE FROM roadmap_works WHERE id=?`).bind(workId),
  ]);
  return { deleted: true, id: workId };
}

/** Merge one work's editions, aliases, and sources into another work and remove the source work. */
export async function mergeRoadmapWorks(env: Env, fromWorkId: string, targetWorkId: string): Promise<{ merged: true; from_id: string; target_id: string }> {
  if (!targetWorkId || fromWorkId === targetWorkId) {
    throw new RoadmapSubmissionError(400, 'target_work_id must be a different work id.');
  }
  const [fromWork, targetWork] = await Promise.all([
    env.ATLAS.prepare(`SELECT id,title,aliases_json,sources_json FROM roadmap_works WHERE id=?`).bind(fromWorkId).first<Pick<WorkRow, 'id' | 'title' | 'aliases_json' | 'sources_json'>>(),
    env.ATLAS.prepare(`SELECT id,title,aliases_json,sources_json FROM roadmap_works WHERE id=?`).bind(targetWorkId).first<Pick<WorkRow, 'id' | 'title' | 'aliases_json' | 'sources_json'>>(),
  ]);
  if (!fromWork) throw new RoadmapSubmissionError(404, 'Source roadmap work not found.');
  if (!targetWork) throw new RoadmapSubmissionError(404, 'Target roadmap work not found.');

  const mergedAliases = [...new Set([
    ...parseJsonStringArray(targetWork.aliases_json),
    ...parseJsonStringArray(fromWork.aliases_json),
    ...(fromWork.title !== targetWork.title ? [fromWork.title] : []),
  ])];
  const mergedSources = [...new Set([
    ...parseJsonStringArray(targetWork.sources_json),
    ...parseJsonStringArray(fromWork.sources_json),
  ])];
  const now = new Date().toISOString();
  const [maxDestRow, fromEditionsRes] = await Promise.all([
    env.ATLAS.prepare(
      `SELECT sort_order FROM roadmap_editions WHERE work_id=? ORDER BY sort_order DESC, id DESC LIMIT 1`,
    ).bind(targetWorkId).first<{ sort_order: number }>(),
    env.ATLAS.prepare(
      `SELECT id FROM roadmap_editions WHERE work_id=? ORDER BY sort_order, id`,
    ).bind(fromWorkId).all<{ id: string }>(),
  ]);
  let nextOrder = (maxDestRow?.sort_order ?? -1) + 1;
  const moveStmts = fromEditionsRes.results.map(ed =>
    env.ATLAS.prepare(`UPDATE roadmap_editions SET work_id=?, sort_order=?, updated_at=? WHERE id=?`).bind(
      targetWorkId, nextOrder++, now, ed.id,
    ),
  );

  await env.ATLAS.batch([
    ...moveStmts,
    env.ATLAS.prepare(`UPDATE roadmap_works SET aliases_json=?, sources_json=?, updated_at=? WHERE id=?`).bind(
      JSON.stringify(mergedAliases), JSON.stringify(mergedSources), now, targetWorkId,
    ),
    env.ATLAS.prepare(`DELETE FROM roadmap_works WHERE id=?`).bind(fromWorkId),
  ]);

  return { merged: true, from_id: fromWorkId, target_id: targetWorkId };
}

/** Create a new edition on an existing work (by `work_id`). */
export async function createRoadmapEdition(env: Env, input: Record<string, unknown>): Promise<CatalogEdition> {
  const workId = cleanText(input.work_id, 128);
  if (!workId) throw new RoadmapSubmissionError(400, 'work_id is required.');
  const workRow = await env.ATLAS.prepare(`SELECT id,stage FROM roadmap_works WHERE id=?`).bind(workId).first<{ id: string; stage: string }>();
  if (!workRow) throw new RoadmapSubmissionError(404, 'Target roadmap work not found.');

  const edition = cleanText(input.edition, 300);
  if (!edition) throw new RoadmapSubmissionError(400, 'Edition label is required.');
  const holder = cleanText(input.holder, 200);
  const brief = cleanText(input.brief, 1000);
  const note = cleanText(input.note, 1000);
  assertHistoricalScope([edition, holder, brief, note], workRow.stage);

  const maxOrderRow = await env.ATLAS.prepare(
    `SELECT sort_order FROM roadmap_editions WHERE work_id=? ORDER BY sort_order DESC, id DESC LIMIT 1`,
  ).bind(workId).first<{ sort_order: number }>();
  const sortOrder = typeof input.sort_order === 'number' && Number.isInteger(input.sort_order)
    ? input.sort_order
    : (maxOrderRow?.sort_order ?? -1) + 1;

  const now = new Date().toISOString();
  const row: EditionRow = {
    id: `e:${crypto.randomUUID()}`,
    work_id: workId,
    sort_order: sortOrder,
    edition,
    year: parseYear(input.year),
    stone: parseYear(input.stone),
    holder,
    href: parseUrl(input.href, 'href', true),
    iiif: parseUrl(input.iiif, 'iiif', true),
    volume_manifests_json: JSON.stringify(parseUrlArray(input.volume_manifests ?? input.volumeManifests, 'volume_manifests', true)),
    source: cleanText(input.source, 200),
    book: cleanText(input.book, 200),
    status: parseStatus(input.status, 'planned'),
    page_count: parseOptionalInt(input.page_count ?? input.pageCount),
    pages: cleanText(input.pages, 100),
    volumes: cleanText(input.volumes, 100),
    total_volumes: parseOptionalInt(input.total_volumes ?? input.totalVolumes),
    part: cleanText(input.part, 200),
    brief,
    note,
    links_json: JSON.stringify(parseLinks(input.links)),
    credit: cleanText(input.credit, 100),
    credit_user: cleanText(input.credit_user, 128) || null,
    sources_json: JSON.stringify(parseStringArray(input.sources)),
    aliases_json: JSON.stringify(parseStringArray(input.aliases)),
    submission_id: cleanText(input.submission_id, 128) || null,
    created_at: cleanText(input.created_at, 64) || now,
    updated_at: now,
  };

  await env.ATLAS.prepare(
    `INSERT INTO roadmap_editions (
       id,work_id,sort_order,edition,year,stone,holder,href,iiif,volume_manifests_json,source,book,status,
       page_count,pages,volumes,total_volumes,part,brief,note,links_json,credit,credit_user,sources_json,aliases_json,submission_id,created_at,updated_at
     ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
  ).bind(
    row.id, row.work_id, row.sort_order, row.edition, row.year, row.stone, row.holder,
    row.href, row.iiif, row.volume_manifests_json, row.source, row.book, row.status,
    row.page_count, row.pages, row.volumes, row.total_volumes, row.part, row.brief, row.note, row.links_json, row.credit, row.credit_user,
    row.sources_json, row.aliases_json, row.submission_id, row.created_at, row.updated_at,
  ).run();

  const accounts = await listRoadmapCreditAccounts(env);
  const usersById = row.credit_user ? await people(env, [row.credit_user]) : new Map();
  return formatEdition(row, accounts, usersById);
}

/** Update any field on an existing edition by primary-key id. */
export async function updateRoadmapEdition(env: Env, editionId: string, input: Record<string, unknown>): Promise<CatalogEdition> {
  const existing = await env.ATLAS.prepare(
    `SELECT id,work_id,sort_order,edition,year,stone,holder,href,iiif,volume_manifests_json,source,book,status,
            page_count,pages,volumes,total_volumes,part,brief,note,links_json,credit,credit_user,sources_json,aliases_json,submission_id,created_at,updated_at
       FROM roadmap_editions WHERE id=?`,
  ).bind(editionId).first<EditionRow>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap edition not found.');

  const next: EditionRow = { ...existing, updated_at: new Date().toISOString() };
  let changed = false;

  if (Object.hasOwn(input, 'work_id')) {
    const wid = cleanText(input.work_id, 128);
    if (!wid) throw new RoadmapSubmissionError(400, 'work_id cannot be empty.');
    const target = await env.ATLAS.prepare(`SELECT id FROM roadmap_works WHERE id=?`).bind(wid).first<{ id: string }>();
    if (!target) throw new RoadmapSubmissionError(404, 'Target roadmap work not found.');
    next.work_id = wid; changed = true;
  }
  if (Object.hasOwn(input, 'sort_order') && typeof input.sort_order === 'number' && Number.isInteger(input.sort_order)) {
    next.sort_order = input.sort_order; changed = true;
  }
  if (Object.hasOwn(input, 'edition')) {
    const e = cleanText(input.edition, 300);
    if (!e) throw new RoadmapSubmissionError(400, 'Edition label cannot be empty.');
    next.edition = e; changed = true;
  }
  if (Object.hasOwn(input, 'year')) { next.year = parseYear(input.year); changed = true; }
  if (Object.hasOwn(input, 'stone')) { next.stone = parseYear(input.stone); changed = true; }
  if (Object.hasOwn(input, 'holder')) { next.holder = cleanText(input.holder, 200); changed = true; }
  if (Object.hasOwn(input, 'href')) { next.href = parseUrl(input.href, 'href', true); changed = true; }
  if (Object.hasOwn(input, 'iiif')) { next.iiif = parseUrl(input.iiif, 'iiif', true); changed = true; }
  if (Object.hasOwn(input, 'volume_manifests') || Object.hasOwn(input, 'volumeManifests')) {
    next.volume_manifests_json = JSON.stringify(parseUrlArray(input.volume_manifests ?? input.volumeManifests, 'volume_manifests', true));
    changed = true;
  }
  if (Object.hasOwn(input, 'source')) { next.source = cleanText(input.source, 200); changed = true; }
  if (Object.hasOwn(input, 'book')) { next.book = cleanText(input.book, 200); changed = true; }
  if (Object.hasOwn(input, 'status')) { next.status = parseStatus(input.status); changed = true; }
  if (Object.hasOwn(input, 'page_count') || Object.hasOwn(input, 'pageCount')) {
    next.page_count = parseOptionalInt(input.page_count ?? input.pageCount);
    changed = true;
  }
  if (Object.hasOwn(input, 'pages')) { next.pages = cleanText(input.pages, 100); changed = true; }
  if (Object.hasOwn(input, 'volumes')) { next.volumes = cleanText(input.volumes, 100); changed = true; }
  if (Object.hasOwn(input, 'total_volumes') || Object.hasOwn(input, 'totalVolumes')) {
    next.total_volumes = parseOptionalInt(input.total_volumes ?? input.totalVolumes);
    changed = true;
  }
  if (Object.hasOwn(input, 'part')) { next.part = cleanText(input.part, 200); changed = true; }
  if (Object.hasOwn(input, 'brief')) { next.brief = cleanText(input.brief, 1000); changed = true; }
  if (Object.hasOwn(input, 'note')) { next.note = cleanText(input.note, 1000); changed = true; }
  if (Object.hasOwn(input, 'links')) {
    next.links_json = JSON.stringify(parseLinks(input.links));
    changed = true;
  }
  if (Object.hasOwn(input, 'credit')) { next.credit = cleanText(input.credit, 100); changed = true; }
  if (Object.hasOwn(input, 'sources')) { next.sources_json = JSON.stringify(parseStringArray(input.sources)); changed = true; }
  if (Object.hasOwn(input, 'aliases')) { next.aliases_json = JSON.stringify(parseStringArray(input.aliases)); changed = true; }

  if (!changed) throw new RoadmapSubmissionError(400, 'Provide at least one field to update.');

  await env.ATLAS.prepare(
    `UPDATE roadmap_editions
        SET work_id=?, sort_order=?, edition=?, year=?, stone=?, holder=?, href=?, iiif=?, volume_manifests_json=?,
            source=?, book=?, status=?, page_count=?, pages=?, volumes=?, total_volumes=?, part=?, brief=?, note=?, links_json=?, credit=?,
            sources_json=?, aliases_json=?, updated_at=?
      WHERE id=?`,
  ).bind(
    next.work_id, next.sort_order, next.edition, next.year, next.stone, next.holder, next.href, next.iiif,
    next.volume_manifests_json, next.source, next.book, next.status, next.page_count, next.pages,
    next.volumes, next.total_volumes, next.part, next.brief, next.note, next.links_json, next.credit, next.sources_json, next.aliases_json, next.updated_at, editionId,
  ).run();

  const accounts = await listRoadmapCreditAccounts(env);
  const usersById = next.credit_user ? await people(env, [next.credit_user]) : new Map();
  return formatEdition(next, accounts, usersById);
}

/** Delete an edition by primary-key id. */
export async function deleteRoadmapEdition(env: Env, editionId: string): Promise<{ deleted: true; id: string }> {
  const existing = await env.ATLAS.prepare(`SELECT id FROM roadmap_editions WHERE id=?`).bind(editionId).first<{ id: string }>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap edition not found.');
  await env.ATLAS.prepare(`DELETE FROM roadmap_editions WHERE id=?`).bind(editionId).run();
  return { deleted: true, id: editionId };
}

/** Sync a newly created IIIF submission into `roadmap_works` / `roadmap_editions` if the dynamic catalog is active. */
export async function syncSubmissionCreateToCatalog(env: Env, item: RoadmapSubmissionItem): Promise<void> {
  if (!(await hasDynamicCatalog(env))) return;
  const existing = await env.ATLAS.prepare(
    `SELECT id FROM roadmap_editions WHERE submission_id=? LIMIT 1`,
  ).bind(item.id).first<{ id: string }>();
  if (existing) return;

  let work = await env.ATLAS.prepare(
    `SELECT id FROM roadmap_works WHERE title=? LIMIT 1`,
  ).bind(item.title).first<{ id: string }>();
  if (!work) {
    const created = await createRoadmapWork(env, {
      stage: item.stage,
      title: item.title,
      credit: item.credit.name ?? '',
    });
    work = { id: created.id };
  }

  const href = item.source_url || item.manifest_url;
  const iiif = item.manifest_url && item.manifest_url !== href ? item.manifest_url : '';
  await createRoadmapEdition(env, {
    work_id: work.id,
    edition: item.edition || item.title,
    year: item.year ?? '',
    holder: item.holder ?? '',
    href,
    iiif,
    volume_manifests: item.volume_manifests,
    source: item.source_key ?? '',
    status: item.status === 'published' || item.status === 'underway' ? item.status : 'planned',
    page_count: item.page_count,
    brief: item.note ?? '',
    credit: item.credit.name ?? '',
    credit_user: item.credit.user,
    submission_id: item.id,
    created_at: item.created_at,
  });
}

/** Sync a submission PATCH into its linked `roadmap_editions` row (only fields actually changed in `rawPatch`). */
export async function syncSubmissionUpdateToCatalog(
  env: Env,
  item: RoadmapSubmissionItem,
  rawPatch?: Record<string, unknown>,
): Promise<void> {
  if (!(await hasDynamicCatalog(env))) return;
  const ed = await env.ATLAS.prepare(
    `SELECT id,work_id FROM roadmap_editions WHERE submission_id=? LIMIT 1`,
  ).bind(item.id).first<{ id: string; work_id: string }>();
  if (!ed) return;

  const has = (k: string) => !rawPatch || Object.hasOwn(rawPatch, k);
  const patch: Record<string, unknown> = {};
  if (has('title') || has('stage')) {
    let targetWork = await env.ATLAS.prepare(
      `SELECT id FROM roadmap_works WHERE title=? LIMIT 1`,
    ).bind(item.title).first<{ id: string }>();
    if (!targetWork) {
      const created = await createRoadmapWork(env, {
        stage: item.stage,
        title: item.title,
        credit: item.credit.name ?? '',
      });
      targetWork = { id: created.id };
    }
    if (targetWork.id !== ed.work_id) patch.work_id = targetWork.id;
  }
  if (has('edition') || has('title')) patch.edition = item.edition || item.title;
  if (has('year')) patch.year = item.year ?? '';
  if (has('holder')) patch.holder = item.holder ?? '';
  if (has('source_url') || has('manifest_url') || has('url')) {
    patch.href = item.source_url || item.manifest_url;
    patch.iiif = item.manifest_url && item.manifest_url !== patch.href ? item.manifest_url : '';
  }
  if (has('volume_manifests')) patch.volume_manifests = item.volume_manifests;
  if (has('note')) patch.note = item.note ?? '';
  if (has('page_count')) patch.page_count = item.page_count;
  if (has('status')) patch.status = item.status === 'published' || item.status === 'underway' ? item.status : 'planned';
  if (has('credit_name') || has('credit')) patch.credit = item.credit.name ?? '';
  if (Object.keys(patch).length > 0) {
    await updateRoadmapEdition(env, ed.id, patch);
  }
}

/** Sync a submission DELETE into its linked `roadmap_editions` row (if any). */
export async function syncSubmissionDeleteToCatalog(env: Env, submissionId: string): Promise<void> {
  if (!(await hasDynamicCatalog(env))) return;
  await env.ATLAS.prepare(`DELETE FROM roadmap_editions WHERE submission_id=?`).bind(submissionId).run();
}

/**
 * Compatibility bridge for `POST /api/roadmap/overrides` (used by fish-bot):
 * when the unified dynamic catalog is populated, apply the override directly to
 * `roadmap_works` / `roadmap_editions` instead of only appending to a replay log.
 */
export async function applyOverrideDirectlyToCatalog(
  env: Env,
  input: { target_type: string; work_title: string; edition_match: string; op: string; patch: Record<string, unknown> },
): Promise<boolean> {
  if (!(await hasDynamicCatalog(env))) return false;
  const { target_type, work_title, edition_match, op, patch } = input;

  if (op === 'add_work') {
    const existing = await env.ATLAS.prepare(`SELECT id FROM roadmap_works WHERE title=? LIMIT 1`).bind(work_title).first<{ id: string }>();
    if (!existing) {
      await createRoadmapWork(env, { title: work_title, ...patch });
    }
    return true;
  }

  const work = await env.ATLAS.prepare(
    `SELECT id,title FROM roadmap_works WHERE title=? LIMIT 1`,
  ).bind(work_title).first<{ id: string; title: string }>();
  if (!work) return false;

  if (target_type === 'work') {
    if (op === 'delete') {
      await deleteRoadmapWork(env, work.id);
      return true;
    }
    if (op === 'merge_work') {
      const targetTitle = cleanText(patch.merge_into ?? patch.target_work, 300);
      if (!targetTitle) return false;
      const target = await env.ATLAS.prepare(`SELECT id FROM roadmap_works WHERE title=? LIMIT 1`).bind(targetTitle).first<{ id: string }>();
      if (!target) return false;
      await mergeRoadmapWorks(env, work.id, target.id);
      return true;
    }
    if (op === 'patch') {
      await updateRoadmapWork(env, work.id, patch);
      return true;
    }
    return false;
  }

  if (op === 'add_edition') {
    await createRoadmapEdition(env, { work_id: work.id, ...patch });
    return true;
  }

  const editions = (await env.ATLAS.prepare(
    `SELECT id,edition,href,source,part,pages FROM roadmap_editions WHERE work_id=? ORDER BY sort_order, id`,
  ).bind(work.id).all<{ id: string; edition: string; href: string; source: string; part: string; pages: string }>()).results;

  const isWhole = (e: { part: string; pages: string }) => !e.part && !e.pages;
  const exact = editions.filter(e => e.edition === edition_match || e.source === edition_match || e.href === edition_match);
  const wholeExact = exact.filter(isWhole);
  const sub = editions.filter(e => e.edition.includes(edition_match) || e.href.includes(edition_match));
  const wholeSub = sub.filter(isWhole);
  const candidates = wholeExact.length ? wholeExact : exact.length ? exact : wholeSub.length ? wholeSub : sub;
  const target = candidates[0];
  if (!target) return false;

  if (op === 'delete') {
    await deleteRoadmapEdition(env, target.id);
  } else if (op === 'patch') {
    await updateRoadmapEdition(env, target.id, patch);
  }
  return true;
}
