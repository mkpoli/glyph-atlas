// User-submitted Roadmap documents via IIIF manifests (and backfilled document credits).
// Keeps a clean JSON API so both the /roadmap UI and chat bots (e.g. fish-bot) can preview
// and submit IIIF manifests with account-linked contributor credit and indexed duplicate checks.
import { MAX_IDS, people } from './accounts';
import { findIdentity, IDENTITIES } from './identities';
import {
  canonicalizeManifestUrl,
  fetchIiifManifest,
  IiifError,
  validatePublicHttpsUrl,
  type ParsedIiifManifest,
} from './iiifManifest';

export const ROADMAP_STAGES = [
  'dictionaries',
  'glossaries',
  'vulgarForms',
  'corpora',
  'calligraphy',
  'collections',
  'anthologies',
  'criticism',
  'miscellanies',
  'medicine',
  'agriculture',
  'astronomy',
  'mathematics',
  'engineering',
  'technical',
  'classics',
  'histories',
  'annals',
  'otherHistories',
  'geography',
  'gazetteers',
  'institutions',
] as const;

export type RoadmapCreditAccount = {
  user: string | null;
  name: string;
  image: string | null;
};

/** Map every catalogued contributor name to its live account display name, or the canonical name without an account. */
export async function listRoadmapCreditAccounts(env: Env): Promise<Record<string, RoadmapCreditAccount>> {
  const byUser = await people(env, IDENTITIES.map(i => i.account_id).filter(Boolean));
  const out: Record<string, RoadmapCreditAccount> = {};
  for (const identity of IDENTITIES) {
    const person = byUser.get(identity.account_id);
    const account = person && !person.anonymous && person.name
      ? { user: identity.account_id, name: person.name, image: person.image ?? null }
      : { user: null, name: identity.canonical, image: null };
    for (const name of identity.names) out[name] = account;
  }
  return out;
}

export type RoadmapStage = typeof ROADMAP_STAGES[number];
export type RoadmapStatus = 'planned' | 'underway' | 'published' | 'rejected';

export class RoadmapSubmissionError extends Error {
  readonly status: number;
  readonly extra: Record<string, unknown>;
  constructor(status: number, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.extra = extra;
  }
}

export type DuplicateInfo =
  | { kind: 'submission'; id: string; title: string; status: string; manifest_url: string }
  | { kind: 'book'; key: string };

export type RoadmapSubmissionItem = {
  id: string;
  manifest_url: string;
  volume_manifests: string[];
  canonical_url: string;
  source_url: string | null;
  title: string;
  edition: string | null;
  year: string | null;
  holder: string | null;
  rights: string | null;
  page_count: number | null;
  stage: RoadmapStage;
  status: RoadmapStatus;
  note: string | null;
  source_key: string | null;
  created_at: string;
  credit: {
    user: string | null;
    name: string | null;
    image: string | null;
    anonymous: boolean;
  };
};

type SubmissionRow = {
  id: string;
  manifest_url: string;
  canonical_url: string;
  source_url: string | null;
  title: string;
  edition: string | null;
  year: string | null;
  holder: string | null;
  rights: string | null;
  page_count: number | null;
  stage: string;
  status: string;
  note: string | null;
  submitted_by: string | null;
  credit_name: string | null;
  source_key: string | null;
  created_at: string;
};

const MAX_LIST = 200;
/** The Roadmap page shows every submission; this only bounds one request. */
export const MAX_ROADMAP_LIST = 5000;

/** Constant-time comparison of two UTF-8 strings (avoids early exit on byte mismatch). */
function timingSafeEqualString(a: string, b: string): boolean {
  const enc = new TextEncoder();
  const ab = enc.encode(a);
  const bb = enc.encode(b);
  if (ab.byteLength !== bb.byteLength) return false;
  let diff = 0;
  for (let i = 0; i < ab.byteLength; i++) diff |= ab[i] ^ bb[i];
  return diff === 0;
}

/** Verify `Authorization: Bearer <env.ROADMAP_BOT_TOKEN>` in constant time for chat-bot submissions. */
export function isRoadmapBot(request: Request, env: Env & { ROADMAP_BOT_TOKEN?: string }): boolean {
  const expected = typeof env.ROADMAP_BOT_TOKEN === 'string' ? env.ROADMAP_BOT_TOKEN.trim() : '';
  if (!expected) return false;
  const authHeader = request.headers.get('authorization') ?? '';
  const match = authHeader.match(/^Bearer\s+(.+)$/i);
  if (!match?.[1]) return false;
  return timingSafeEqualString(match[1].trim(), expected);
}

/** Match a known alias or exact non-anonymous display name in ACCOUNTS when unambiguous (exactly 1 user). */
async function matchUserByDisplayName(env: Env, creditName: string): Promise<string | null> {
  const mapped = findIdentity(creditName)?.account_id;
  if (mapped) return mapped;
  const res = await env.ACCOUNTS.prepare(
    `SELECT id FROM "user" WHERE name=? AND name NOT LIKE 'anon-%' LIMIT 2`,
  ).bind(creditName).all<{ id: string }>();
  return res.results.length === 1 ? res.results[0].id : null;
}

/** A library record can spell 類 as the compatibility ideograph U+F9D0, which a search for U+985E misses. Each one is
 *  stored as its unified ideograph; the twelve unified ideographs of the compatibility block (﨑 U+FA11) stay, and so
 *  does a web address in the text, with or without its scheme: another spelling is another address. Neither pattern
 *  has the `u` flag, with which Bun misses a match beside U+F9D0. */
const WEB_ADDRESS = /((?:[a-z][a-z0-9+.-]*:\/\/|(?:(?:[a-z0-9-]+\.)+[a-z]{2,}|\d{1,3}(?:\.\d{1,3}){3})(?=[\/:?#]))[^\s，。；：、！？（）「」『』《》〈〉【】]+)/i;
const unifiedIdeographs = (value: string) => value.split(WEB_ADDRESS).map((part, i) => i % 2 ? part
  : part.replace(/[\uF900-\uFAFF]|\uD87E[\uDC00-\uDE1F]/g, c => c.normalize('NFC'))).join('');

function cleanOptionalText(raw: unknown, maxLen: number): string | null {
  if (raw == null) return null;
  const s = String(raw).trim();
  if (!s) return null;
  // Unifying halves a character at most, so twice the length holds all that can be kept.
  return unifiedIdeographs(s.slice(0, maxLen * 2)).slice(0, maxLen);
}

/** Other titles of a work: a list that replaces the one before it; an empty list clears it. */
function parseAliases(raw: unknown, workTitle?: string | null): string[] {
  if (!Array.isArray(raw) || raw.length > 20 || raw.some(alias => typeof alias !== 'string' || alias.trim().length > 300)) {
    throw new RoadmapSubmissionError(400, 'aliases must be a list of at most 20 titles, each up to 300 characters.');
  }
  const titles = raw.map(alias => cleanOptionalText(alias, 300)).filter((alias): alias is string => alias !== null && alias !== workTitle);
  return [...new Set(titles)];
}

/** An edition date: `1501`, a span `1573/1620`, or either with a trailing `?` when uncertain. */
function parseYear(raw: unknown): string | null {
  const value = String(raw ?? '').trim();
  if (!value) return null;
  const match = /^(\d{1,4})(?:\/(\d{1,4}))?\??$/.exec(value);
  const start = Number(match?.[1]);
  const end = Number(match?.[2] ?? match?.[1]);
  if (!match || start < 1 || end < start || end > 2100) {
    throw new RoadmapSubmissionError(400, 'Year must be a year (1501), a span (1573/1620), or either with a trailing ? when uncertain.');
  }
  return value;
}

function parsePart(raw: unknown): string {
  if (raw != null && typeof raw !== 'string') throw new RoadmapSubmissionError(400, 'part must be the name of one part of the book.');
  return cleanOptionalText(raw, 100) ?? '';
}

/** The images of a scan that hold the part taken in, counted from 1: `3-8`, or `3-8,12`. */
function parseScanPages(raw: unknown): string {
  if (raw != null && typeof raw !== 'string' && typeof raw !== 'number') {
    throw new RoadmapSubmissionError(400, 'pages must be text such as 3-8 or 3-8,12.');
  }
  const value = String(raw ?? '').trim();
  if (!value) return '';
  const ranges = value.split(',').map(range => /^(\d{1,5})(?:\s*[-–]\s*(\d{1,5}))?$/.exec(range.trim()));
  let last = 0;
  const out = ranges.map(match => {
    const start = Number(match?.[1]);
    const end = Number(match?.[2] ?? match?.[1]);
    if (!match || start <= last || end < start) {
      throw new RoadmapSubmissionError(400, 'pages must be image numbers of the scan in ascending order, such as 3-8 or 3-8,12.');
    }
    last = end;
    return start === end ? String(start) : `${start}-${end}`;
  });
  if (out.length > 20) throw new RoadmapSubmissionError(400, 'pages takes at most 20 ranges.');
  return out.join(',');
}

function parseStage(raw: unknown): RoadmapStage {
  if (raw == null || raw === '') return 'dictionaries';
  const s = String(raw).trim();
  if ((ROADMAP_STAGES as readonly string[]).includes(s)) return s as RoadmapStage;
  throw new RoadmapSubmissionError(400, `Unknown roadmap stage: ${s}`);
}

/** Derive candidate `books.key` values for indexed duplicate checks against published corpora. */
export function candidateBookKeys(manifest: Pick<ParsedIiifManifest, 'manifest_url' | 'source_url'>): string[] {
  const keys: string[] = [];
  const urls = [manifest.manifest_url, manifest.source_url].filter((u): u is string => Boolean(u));
  for (const u of urls) {
    const ndl = u.match(/dl\.ndl\.go\.jp\/(?:api\/iiif\/|pid\/)(\d+)/i);
    if (ndl) keys.push(`ndl:${ndl[1]}`, `ndl-${ndl[1]}`);
    const kokusho = u.match(/kokusho\.nijl\.ac\.jp\/biblio\/(\d+)/i);
    if (kokusho) keys.push(`kokusho:${kokusho[1]}`, `kokusho-${kokusho[1]}`);
  }
  return [...new Set(keys)];
}

// Known multi-volume sets whose sibling volume manifests map to a single primary canonical_url.
const MULTI_VOLUME_CANONICAL_ALIASES: Record<string, string> = {
  // #2233: 増廣龍龕手鑑八卷 (NDL WA7-110, 冊[1]–[8]: PIDs 2544303–2544310)
  'https://dl.ndl.go.jp/api/iiif/2544304/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544305/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544306/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544307/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544308/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544309/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
  'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json': 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
};

/** Check whether a manifest already exists in `roadmap_submissions` or published `books`. */
export async function findDuplicate(env: Env, manifest: Pick<ParsedIiifManifest, 'manifest_url' | 'canonical_url' | 'source_url'>): Promise<DuplicateInfo | null> {
  const primaryAlias = MULTI_VOLUME_CANONICAL_ALIASES[manifest.canonical_url];
  const candidateUrls = primaryAlias && primaryAlias !== manifest.canonical_url
    ? [primaryAlias, manifest.canonical_url]
    : [manifest.canonical_url];
  for (const url of candidateUrls) {
    const existing = await env.ATLAS.prepare(
      `SELECT id,title,status,manifest_url FROM roadmap_submissions WHERE canonical_url=?
       OR id=(SELECT submission_id FROM roadmap_submission_manifests WHERE canonical_url=?) LIMIT 1`,
    ).bind(url, url).first<{ id: string; title: string; status: string; manifest_url: string }>();
    if (existing) {
      return {
        kind: 'submission',
        id: existing.id,
        title: existing.title,
        status: existing.status,
        manifest_url: existing.manifest_url,
      };
    }
  }

  const bookKeys = candidateBookKeys(manifest);
  if (bookKeys.length) {
    const marks = Array(bookKeys.length).fill('?').join(',');
    const book = await env.ATLAS.prepare(`SELECT key FROM books WHERE key IN (${marks}) LIMIT 1`)
      .bind(...bookKeys).first<{ key: string }>();
    if (book) return { kind: 'book', key: book.key };
  }
  return null;
}

async function hydrateRows(env: Env, rows: SubmissionRow[]): Promise<RoadmapSubmissionItem[]> {
  const volumes = rows.length ? await env.ATLAS.prepare(
    `SELECT submission_id,manifest_url FROM roadmap_submission_manifests
     WHERE submission_id IN (SELECT value FROM json_each(?)) ORDER BY position`,
  ).bind(JSON.stringify(rows.map(r => r.id))).all<{ submission_id: string; manifest_url: string }>() : { results: [] };
  const bySubmission = new Map<string, string[]>();
  for (const volume of volumes.results) {
    const urls = bySubmission.get(volume.submission_id) ?? [];
    urls.push(volume.manifest_url);
    bySubmission.set(volume.submission_id, urls);
  }
  const effectiveUserId = (r: SubmissionRow): string | null =>
    r.submitted_by ?? (r.credit_name ? findIdentity(r.credit_name)?.account_id || null : null);
  const userIds = [...new Set(rows.map(effectiveUserId).filter((id): id is string => Boolean(id)))];
  const byUser: Awaited<ReturnType<typeof people>> = new Map();
  for (let i = 0; i < userIds.length; i += MAX_IDS) {
    for (const [id, person] of await people(env, userIds.slice(i, i + MAX_IDS))) byUser.set(id, person);
  }

  return rows.map(row => {
    const uid = effectiveUserId(row);
    const person = uid ? byUser.get(uid) : undefined;
    const named = Boolean(uid && person) && !person?.anonymous;
    const creditName = row.credit_name ? findIdentity(row.credit_name)?.canonical ?? row.credit_name : null;
    return {
      id: row.id,
      manifest_url: row.manifest_url,
      volume_manifests: bySubmission.get(row.id) ?? [row.manifest_url],
      canonical_url: row.canonical_url,
      source_url: row.source_url,
      title: row.title,
      edition: row.edition,
      year: row.year,
      holder: row.holder,
      rights: row.rights,
      page_count: row.page_count,
      stage: ((ROADMAP_STAGES as readonly string[]).includes(row.stage) ? row.stage : 'dictionaries') as RoadmapStage,
      status: (row.status as RoadmapStatus) || 'planned',
      note: row.note,
      source_key: row.source_key,
      created_at: row.created_at,
      credit: {
        user: uid,
        name: named ? (person?.name ?? creditName) : creditName,
        image: named ? (person?.image ?? null) : null,
        anonymous: !named && !row.credit_name,
      },
    };
  });
}

/** List community-submitted Roadmap documents newest first with resolved contributor credits. */
export async function listRoadmapSubmissions(env: Env, limit = MAX_ROADMAP_LIST): Promise<RoadmapSubmissionItem[]> {
  const capped = Math.max(1, Math.min(MAX_ROADMAP_LIST, limit));
  const res = await env.ATLAS.prepare(
    `SELECT id,manifest_url,canonical_url,source_url,title,edition,year,holder,rights,page_count,
            stage,status,note,submitted_by,credit_name,source_key,created_at
     FROM roadmap_submissions
     WHERE status<>'rejected' AND source_key IS NOT 'longkan-nlk'
     ORDER BY created_at DESC, id
     LIMIT ?`,
  ).bind(capped).all<SubmissionRow>();
  return hydrateRows(env, res.results);
}

/** List Roadmap documents credited to a specific signed-in user via `roadmap_submissions_user` index. */
export async function listUserRoadmapSubmissions(env: Env, userId: string, limit = 50): Promise<RoadmapSubmissionItem[]> {
  const capped = Math.max(1, Math.min(MAX_LIST, limit));
  const res = await env.ATLAS.prepare(
    `SELECT id,manifest_url,canonical_url,source_url,title,edition,year,holder,rights,page_count,
            stage,status,note,submitted_by,credit_name,source_key,created_at
     FROM roadmap_submissions
     WHERE submitted_by=? AND status<>'rejected' AND source_key IS NOT 'longkan-nlk'
     ORDER BY created_at DESC
     LIMIT ?`,
  ).bind(userId, capped).all<SubmissionRow>();
  return hydrateRows(env, res.results);
}

/** Link a backfilled or existing Roadmap submission's credit to a contributor account (admin-only). */
export async function linkRoadmapCredit(env: Env, submissionId: string, userId: string): Promise<RoadmapSubmissionItem> {
  const existing = await env.ATLAS.prepare(
    `SELECT id,manifest_url,canonical_url,source_url,title,edition,year,holder,rights,page_count,
            stage,status,note,submitted_by,credit_name,source_key,created_at
     FROM roadmap_submissions WHERE id=?`,
  ).bind(submissionId).first<SubmissionRow>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap submission not found.');
  const now = new Date().toISOString();
  await env.ATLAS.prepare(
    'UPDATE roadmap_submissions SET submitted_by=?, updated_at=? WHERE id=?',
  ).bind(userId, now, submissionId).run();
  const [item] = await hydrateRows(env, [{ ...existing, submitted_by: userId }]);
  return item;
}

const MXC_URI_RE = /^mxc:\/\/[a-zA-Z0-9._-]+(?::\d+)?\/[a-zA-Z0-9._-]+$/;
const DIRECT_FILE_EXT_RE = /\.(?:pdf|djvu|caj|zip)$/i;

const URL_OR_DOMAIN_RE = /^(?:https?:\/\/|mxc:\/\/|www\.|[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:\/|$))/i;

/** Detect URLs or bare hostnames mistakenly supplied as a holding institution name (館藏地). */
export function isUrlLikeHolder(value: string | null | undefined): boolean {
  if (!value) return false;
  const trimmed = value.trim();
  return URL_OR_DOMAIN_RE.test(trimmed) || /https?:\/\//i.test(trimmed);
}

const MODERN_COPYRIGHT_ISBN_RE = /\bISBN(?:-1[03])?[:：\s-]*[0-9X-]{10,}/i;
const MODERN_COPYRIGHT_NOTICE_RE = /(?:©|\bcopyright\b|版權所有|版权所有|all\s+rights\s+reserved)/i;
const MODERN_COMMERCIAL_PRESS_RE = /(?:(?:19[89]\d|20[0-2]\d)\s*年?[^\n]{0,20}(?:出版社|書店|书店|印書館|印书馆|Publishing\s+House)|(?:出版社|書店|书店|印書館|印书馆|Publishing\s+House)[^\n]{0,20}(?:19[89]\d|20[0-2]\d)\s*年?)/i;
const FACSIMILE_OR_REPRINT_RE = /(?:影印|複製|复制|翻刻|再造善本|叢刊|丛刊|叢書|丛书|四庫全書|四库全書|四库全书|縮印|缩印|影本)/;
const OPEN_LICENSE_RE = /\b(?:CC[\s-]?BY(?:[\s-]?SA)?|CC0|Public\s+Domain|MIT|Apache[\s-]?2(?:\.0)?|GPL|BSD|ODC)\b|開源|开源|オープンデータ/i;

/** Detect modern copyrighted publications (e.g. ISBN-bearing or recent commercial press books) that
 *  belong in the private Philology Library rather than the public Glyph Atlas Roadmap.
 *  Explicitly open-licensed datasets are exempted; institutional IIIF `rights` fields are not passed here. */
export function isModernCopyrightedPublication(
  fields: Array<string | null | undefined>,
  stage?: string | null,
): boolean {
  const combined = fields.filter((v): v is string => Boolean(v && v.trim())).join(' ');
  if (!combined) return false;
  if (OPEN_LICENSE_RE.test(combined) && !MODERN_COPYRIGHT_ISBN_RE.test(combined)) return false;
  if (stage === 'corpora' && OPEN_LICENSE_RE.test(combined)) return false;
  if (MODERN_COPYRIGHT_ISBN_RE.test(combined) || MODERN_COPYRIGHT_NOTICE_RE.test(combined)) {
    return true;
  }
  return MODERN_COMMERCIAL_PRESS_RE.test(combined) && !FACSIMILE_OR_REPRINT_RE.test(combined);
}

function assertNotModernCopyrighted(
  fields: Array<string | null | undefined>,
  stage?: string | null,
): void {
  if (isModernCopyrightedPublication(fields, stage)) {
    throw new RoadmapSubmissionError(
      400,
      'Modern copyrighted publications are not eligible for the Glyph Atlas Roadmap; route them to the Philology Library instead.',
    );
  }
}

/** Recognize Matrix mxc:// uploads, QQ group file links (*.ftn.qq.com), and direct PDF/ZIP/DJVU URLs
 *  so chat-shared scans can be added to the Roadmap without fetching multi-hundred-MB payloads as IIIF JSON. */
export function parseDirectFileSubmission(rawUrl: string): ParsedIiifManifest | null {
  const trimmed = rawUrl.trim();
  if (trimmed.startsWith('mxc://')) {
    if (!MXC_URI_RE.test(trimmed) || trimmed.length > 512) {
      throw new RoadmapSubmissionError(400, 'Enter a valid mxc:// media URI.');
    }
    return {
      manifest_url: trimmed,
      canonical_url: trimmed,
      source_url: null,
      title: 'Matrix Upload',
      holder: 'Matrix',
      rights: null,
      page_count: 0,
      iiif_version: 3,
    };
  }
  let u: URL;
  try {
    u = validatePublicHttpsUrl(trimmed);
  } catch {
    return null;
  }
  const host = u.hostname.toLowerCase();
  const isQqFile = host === 'ftn.qq.com' || host.endsWith('.ftn.qq.com');
  const isFileDrop = host === 'file.mkpo.li' || host.endsWith('.file.mkpo.li');
  if (isFileDrop) {
    throw new RoadmapSubmissionError(400, 'file.mkpo.li is a temporary upload dropbox, not a public Roadmap source.');
  }
  const isDirectExt = DIRECT_FILE_EXT_RE.test(u.pathname);
  if (!isQqFile && !isDirectExt) return null;

  const rawSegment = u.pathname.split('/').filter(Boolean).pop() ?? '';
  let decodedName = '';
  try {
    decodedName = decodeURIComponent(rawSegment);
  } catch {
    decodedName = rawSegment;
  }
  const looksLikeFilename = decodedName.includes('.') && decodedName.length <= 200;
  const holder = isQqFile ? 'QQ Group File' : null;
  const title = looksLikeFilename
    ? decodedName.replace(DIRECT_FILE_EXT_RE, '').trim() || decodedName
    : 'Document';
  return {
    manifest_url: u.href,
    canonical_url: canonicalizeManifestUrl(trimmed),
    source_url: u.href,
    title,
    holder,
    rights: null,
    page_count: 0,
    iiif_version: 3,
  };
}

const NPM_DISPLAY_ACT_RE = /^Display\/(image|record)\/([A-Za-z0-9_-]+)$/i;

/** Recognize institutional rare-book viewer URLs that do not expose a public IIIF manifest
 *  (e.g. Taiwan National Palace Museum's rarebooks-maps.npm.edu.tw dynamic viewer). */
export function parseKnownCatalogSubmission(rawUrl: string): ParsedIiifManifest | null {
  let u: URL;
  try {
    u = validatePublicHttpsUrl(rawUrl.trim());
  } catch {
    return null;
  }
  const host = u.hostname.toLowerCase();
  if (host === 'rarebooks-maps.npm.edu.tw' && /^\/index\.php\/?$/i.test(u.pathname)) {
    const act = (u.searchParams.get('act') ?? '').trim();
    const match = NPM_DISPLAY_ACT_RE.exec(act);
    if (!match) return null;
    const cleanUrl = `https://rarebooks-maps.npm.edu.tw/index.php?act=Display/${match[1].toLowerCase()}/${match[2]}`;
    return {
      manifest_url: cleanUrl,
      canonical_url: canonicalizeManifestUrl(cleanUrl),
      source_url: cleanUrl,
      title: '國立故宮博物院古籍善本',
      holder: '國立故宮博物院',
      rights: null,
      page_count: 0,
      iiif_version: 3,
    };
  }
  return null;
}

// #2235: match the accession across all volumes, including percent-encoded Commons filenames.
function checkWithdrawnSource(url: string) {
  let decoded: string;
  try { decoded = decodeURIComponent(url); } catch { decoded = url; }
  if (/CNTS-00047969657(?!\d)/i.test(decoded)) {
    throw new RoadmapSubmissionError(409, 'This edition is withdrawn pending source review (#2235).');
  }
}

/** Resolve and validate an IIIF manifest URL (or direct QQ/Matrix/PDF/known-catalog URL) without writing to the database. */
export async function previewRoadmapSubmission(
  env: Env,
  rawUrl: unknown,
  fetcher: typeof fetch = fetch,
): Promise<ParsedIiifManifest & { duplicate: DuplicateInfo | null }> {
  const url = typeof rawUrl === 'string' ? rawUrl.trim() : '';
  if (!url) throw new RoadmapSubmissionError(400, 'Provide an IIIF manifest URL, library page URL, or direct file URL.');
  checkWithdrawnSource(url);
  const direct = parseDirectFileSubmission(url) ?? parseKnownCatalogSubmission(url);
  if (direct) {
    const duplicate = await findDuplicate(env, direct);
    return { ...direct, duplicate };
  }
  let manifest: ParsedIiifManifest;
  try {
    manifest = await fetchIiifManifest(url, fetcher);
  } catch (error) {
    if (error instanceof IiifError) throw new RoadmapSubmissionError(error.status, error.message);
    throw error;
  }
  checkWithdrawnSource(manifest.manifest_url);
  if (manifest.source_url) checkWithdrawnSource(manifest.source_url);
  const duplicate = await findDuplicate(env, manifest);
  return { ...manifest, duplicate };
}

async function volumeManifests(env: Env, primary: { manifest_url: string; canonical_url: string }, raw: unknown, ownId?: string) {
  if (!Array.isArray(raw) || raw.length > 50) {
    throw new RoadmapSubmissionError(400, 'Provide at most 50 volume manifest URLs.');
  }
  const volumes = new Map([[primary.canonical_url, primary.manifest_url]]);
  for (const url of raw) {
    if (typeof url !== 'string' || url.length > 2048) throw new RoadmapSubmissionError(400, 'Invalid volume manifest URL.');
    let canonical: string;
    try { canonical = canonicalizeManifestUrl(url); }
    catch { throw new RoadmapSubmissionError(400, 'Volume manifests must use public HTTPS URLs.'); }
    checkWithdrawnSource(canonical);
    if (volumes.has(canonical)) continue;
    const duplicate = await findDuplicate(env, { manifest_url: canonical, canonical_url: canonical, source_url: null });
    if (duplicate && !(duplicate.kind === 'submission' && duplicate.id === ownId)) {
      throw new RoadmapSubmissionError(409, 'This volume is already on the Roadmap or in the corpus.', { duplicate });
    }
    volumes.set(canonical, canonical);
  }
  return [...volumes].map(([canonical_url, manifest_url], position) => ({ canonical_url, manifest_url, position }));
}

function insertVolumes(env: Env, id: string, volumes: Awaited<ReturnType<typeof volumeManifests>>) {
  return volumes.map(v => env.ATLAS.prepare(
    'INSERT INTO roadmap_submission_manifests (submission_id,position,manifest_url,canonical_url) VALUES (?,?,?,?)',
  ).bind(id, v.position, v.manifest_url, v.canonical_url));
}

/** Validate an IIIF manifest URL, enforce duplicate checks, and store the Roadmap proposal with user credit.
 *  When `userId` is null (authenticated via `ROADMAP_BOT_TOKEN`), accepts an optional `credit_name` (max 100 chars),
 *  auto-linking `submitted_by` if an unambiguous non-anonymous display name matches in ACCOUNTS. */
export async function createRoadmapSubmission(
  env: Env,
  userId: string | null,
  input: Record<string, unknown>,
  fetcher: typeof fetch = fetch,
): Promise<RoadmapSubmissionItem> {
  const preview = await previewRoadmapSubmission(env, input.url, fetcher);
  if (preview.duplicate) {
    throw new RoadmapSubmissionError(409, 'This IIIF document is already on the Roadmap or in the corpus.', {
      duplicate: preview.duplicate,
    });
  }

  const title = cleanOptionalText(input.title, 300) ?? cleanOptionalText(preview.title, 1000) ?? preview.title;
  const edition = cleanOptionalText(input.edition, 300);
  const year = parseYear(input.year);
  const rawHolder = cleanOptionalText(input.holder, 200);
  if (rawHolder && isUrlLikeHolder(rawHolder)) {
    throw new RoadmapSubmissionError(400, 'Holder must be an institution name, not a URL or domain.');
  }
  const holder = rawHolder ?? (isUrlLikeHolder(preview.holder) ? null : cleanOptionalText(preview.holder, 200));
  const stage = parseStage(input.stage);
  const note = cleanOptionalText(input.note, 1000);
  assertNotModernCopyrighted([title, edition, note], stage);
  const volumes = await volumeManifests(env, preview, input.volume_manifests ?? preview.volume_manifests ?? []);
  const creditName = userId === null ? cleanOptionalText(input.credit_name, 100) : null;
  const submittedBy = userId ?? (creditName ? await matchUserByDisplayName(env, creditName) : null);
  const id = crypto.randomUUID();
  const now = new Date().toISOString();

  try {
    await env.ATLAS.batch([env.ATLAS.prepare(
      `INSERT INTO roadmap_submissions
         (id,manifest_url,canonical_url,source_url,title,edition,year,holder,rights,page_count,
          stage,status,note,submitted_by,credit_name,source_key,created_at,updated_at)
       VALUES (?,?,?,?,?,?,?,?,?,?,?, 'planned', ?, ?, ?, NULL, ?, ?)`,
    ).bind(
      id,
      preview.manifest_url,
      preview.canonical_url,
      preview.source_url,
      title,
      edition,
      year,
      holder,
      preview.rights,
      preview.page_count,
      stage,
      note,
      submittedBy,
      creditName,
      now,
      now,
    ), ...insertVolumes(env, id, volumes)]);
  } catch (error) {
    if (error instanceof Error && /UNIQUE/i.test(error.message)) {
      const dup = await findDuplicate(env, preview);
      throw new RoadmapSubmissionError(409, 'This IIIF document is already on the Roadmap.', dup ? { duplicate: dup } : {});
    }
    throw error;
  }

  const [item] = await hydrateRows(env, [{
    id,
    manifest_url: preview.manifest_url,
    canonical_url: preview.canonical_url,
    source_url: preview.source_url,
    title,
    edition,
    year,
    holder,
    rights: preview.rights,
    page_count: preview.page_count,
    stage,
    status: 'planned',
    note,
    submitted_by: submittedBy,
    credit_name: creditName,
    source_key: null,
    created_at: now,
  }]);
  return item;
}

/** Update metadata fields on an existing Roadmap submission (bot token or admin). */
export async function updateRoadmapSubmission(
  env: Env,
  submissionId: string,
  input: Record<string, unknown>,
): Promise<RoadmapSubmissionItem> {
  const row = await env.ATLAS.prepare(
    `SELECT id,manifest_url,canonical_url,source_url,title,edition,year,holder,rights,page_count,
            stage,status,note,submitted_by,credit_name,source_key,created_at
       FROM roadmap_submissions WHERE id=?`,
  ).bind(submissionId).first<SubmissionRow>();
  if (!row) throw new RoadmapSubmissionError(404, 'Roadmap submission not found.');

  let changed = false;
  const volumes = Object.hasOwn(input, 'volume_manifests')
    ? await volumeManifests(env, row, input.volume_manifests, submissionId) : null;
  if (volumes) changed = true;
  let title = row.title;
  if (Object.hasOwn(input, 'title')) {
    const nextTitle = cleanOptionalText(input.title, 300);
    if (!nextTitle) throw new RoadmapSubmissionError(400, 'Title cannot be empty.');
    title = nextTitle;
    changed = true;
  }

  let edition = row.edition;
  if (Object.hasOwn(input, 'edition')) {
    edition = cleanOptionalText(input.edition, 300);
    changed = true;
  }

  let year = row.year;
  if (Object.hasOwn(input, 'year')) {
    year = parseYear(input.year);
    changed = true;
  }

  let holder = row.holder;
  if (Object.hasOwn(input, 'holder')) {
    const nextHolder = cleanOptionalText(input.holder, 200);
    if (nextHolder && isUrlLikeHolder(nextHolder)) {
      throw new RoadmapSubmissionError(400, 'Holder must be an institution name, not a URL or domain.');
    }
    holder = nextHolder;
    changed = true;
  }

  let note = row.note;
  if (Object.hasOwn(input, 'note')) {
    note = cleanOptionalText(input.note, 1000);
    changed = true;
  }

  let stage = row.stage;
  if (Object.hasOwn(input, 'stage')) {
    stage = parseStage(input.stage);
    changed = true;
  }

  let creditName = row.credit_name;
  let submittedBy = row.submitted_by;
  if (Object.hasOwn(input, 'credit_name')) {
    creditName = cleanOptionalText(input.credit_name, 100);
    submittedBy = creditName ? await matchUserByDisplayName(env, creditName) : null;
    changed = true;
  }

  if (!changed) {
    throw new RoadmapSubmissionError(400, 'Provide at least one field to update (title, edition, year, holder, note, stage, credit_name, or volume_manifests).');
  }

  const now = new Date().toISOString();
  const writes = [env.ATLAS.prepare(
    `UPDATE roadmap_submissions
        SET title=?, edition=?, year=?, holder=?, note=?, stage=?, credit_name=?, submitted_by=?, updated_at=?
      WHERE id=?`,
  ).bind(title, edition, year, holder, note, stage, creditName, submittedBy, now, submissionId)];
  if (volumes) writes.push(
    env.ATLAS.prepare('DELETE FROM roadmap_submission_manifests WHERE submission_id=?').bind(submissionId),
    ...insertVolumes(env, submissionId, volumes),
  );
  try { await env.ATLAS.batch(writes); }
  catch (error) {
    if (error instanceof Error && /UNIQUE/i.test(error.message)) throw new RoadmapSubmissionError(409, 'This volume is already on the Roadmap.');
    throw error;
  }

  const [item] = await hydrateRows(env, [{
    ...row,
    title,
    edition,
    year,
    holder,
    note,
    stage,
    credit_name: creditName,
    submitted_by: submittedBy,
  }]);
  return item;
}

/** Delete a community Roadmap submission by id (bot token or admin). */
export async function deleteRoadmapSubmission(env: Env, submissionId: string): Promise<{ deleted: true; id: string }> {
  const existing = await env.ATLAS.prepare(
    `SELECT id FROM roadmap_submissions WHERE id=?`,
  ).bind(submissionId).first<{ id: string }>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap submission not found.');
  await env.ATLAS.prepare(`DELETE FROM roadmap_submissions WHERE id=?`).bind(submissionId).run();
  return { deleted: true, id: submissionId };
}

export type RoadmapOverrideTarget = 'work' | 'edition';
export type RoadmapOverrideOp = 'patch' | 'delete' | 'merge_work' | 'add_work' | 'add_edition';

export type RoadmapOverrideItem = {
  id: string;
  target_type: RoadmapOverrideTarget;
  work_title: string;
  edition_match: string;
  op: RoadmapOverrideOp;
  patch: Record<string, unknown>;
  reason: string;
  updated_by: string;
  updated_at: string;
};

type OverrideRow = {
  id: string;
  target_type: string;
  work_title: string;
  edition_match: string;
  op: string;
  patch_json: string;
  reason: string;
  updated_by: string;
  updated_at: string;
};

const VALID_OVERRIDE_STATUSES = new Set(['planned', 'underway', 'published']);

function sanitizeOverridePatch(
  targetType: RoadmapOverrideTarget,
  op: RoadmapOverrideOp,
  rawPatch: unknown,
  workTitle?: string | null,
): Record<string, unknown> {
  if (op === 'delete') return {};
  if (!rawPatch || typeof rawPatch !== 'object' || Array.isArray(rawPatch)) {
    throw new RoadmapSubmissionError(400, 'Provide a patch object with fields to update.');
  }
  const src = rawPatch as Record<string, unknown>;
  const out: Record<string, unknown> = {};
  if (op === 'merge_work') {
    if (targetType !== 'work') {
      throw new RoadmapSubmissionError(400, 'merge_work is only supported for target_type="work".');
    }
    const targetTitle = cleanOptionalText(src.merge_into, 300);
    if (!targetTitle) throw new RoadmapSubmissionError(400, 'merge_work requires patch.merge_into (target work title).');
    out.merge_into = targetTitle;
    return out;
  }
  if (op === 'add_work') {
    if (targetType !== 'work') {
      throw new RoadmapSubmissionError(400, 'add_work is only supported for target_type="work".');
    }
    if (!Object.hasOwn(src, 'stage')) {
      throw new RoadmapSubmissionError(400, 'add_work requires patch.stage.');
    }
    out.stage = parseStage(src.stage);
    if (Object.hasOwn(src, 'by')) out.by = cleanOptionalText(src.by, 200) ?? '';
    if (Object.hasOwn(src, 'volumes')) out.volumes = cleanOptionalText(src.volumes, 100) ?? '';
    if (Object.hasOwn(src, 'desc')) out.desc = cleanOptionalText(src.desc, 1000) ?? '';
    if (Object.hasOwn(src, 'credit')) out.credit = cleanOptionalText(src.credit, 100) ?? '';
    if (Object.hasOwn(src, 'lang')) out.lang = cleanOptionalText(src.lang, 32) ?? '';
    if (Object.hasOwn(src, 'aliases')) out.aliases = parseAliases(src.aliases, workTitle);
    assertNotModernCopyrighted([workTitle, typeof out.desc === 'string' ? out.desc : null], String(out.stage));
    return out;
  }
  if (op === 'add_edition') {
    if (targetType !== 'edition') {
      throw new RoadmapSubmissionError(400, 'add_edition is only supported for target_type="edition".');
    }
    const edition = cleanOptionalText(src.edition, 300);
    if (!edition) throw new RoadmapSubmissionError(400, 'add_edition requires patch.edition.');
    out.edition = edition;
    const year = parseYear(src.year);
    if (year) out.year = year;
    if (Object.hasOwn(src, 'holder')) {
      const next = cleanOptionalText(src.holder, 200) ?? '';
      if (next && isUrlLikeHolder(next)) {
        throw new RoadmapSubmissionError(400, 'Holder must be an institution name, not a URL or domain.');
      }
      out.holder = next;
    } else {
      out.holder = '';
    }
    if (Object.hasOwn(src, 'href')) {
      const next = cleanOptionalText(src.href, 1000) ?? '';
      if (next) validatePublicHttpsUrl(next);
      if (next) out.href = next;
    }
    if (Object.hasOwn(src, 'iiif')) {
      const next = cleanOptionalText(src.iiif, 1000) ?? '';
      if (next) validatePublicHttpsUrl(next);
      if (next) out.iiif = next;
    }
    if (Object.hasOwn(src, 'brief')) {
      const next = cleanOptionalText(src.brief, 1000) ?? '';
      if (next) out.brief = next;
    }
    if (Object.hasOwn(src, 'volumes')) {
      const next = cleanOptionalText(src.volumes, 100) ?? '';
      if (next) out.volumes = next;
    }
    const part = parsePart(src.part);
    if (part) out.part = part;
    const pages = parseScanPages(src.pages);
    if (pages) out.pages = pages;
    if (Object.hasOwn(src, 'credit')) {
      const next = cleanOptionalText(src.credit, 100) ?? '';
      if (next) out.credit = next;
    }
    assertNotModernCopyrighted([workTitle, edition, typeof out.brief === 'string' ? out.brief : null]);
    const st = Object.hasOwn(src, 'status') ? String(src.status ?? '').trim() : 'planned';
    if (!VALID_OVERRIDE_STATUSES.has(st)) {
      throw new RoadmapSubmissionError(400, `Unknown edition status: ${st}`);
    }
    out.status = st;
    return out;
  }
  if (targetType === 'work') {
    if (Object.hasOwn(src, 'title')) {
      const next = cleanOptionalText(src.title, 300);
      if (!next) throw new RoadmapSubmissionError(400, 'Work title cannot be empty.');
      out.title = next;
    }
    if (Object.hasOwn(src, 'by')) out.by = cleanOptionalText(src.by, 200) ?? '';
    if (Object.hasOwn(src, 'volumes')) out.volumes = cleanOptionalText(src.volumes, 100) ?? '';
    if (Object.hasOwn(src, 'desc')) out.desc = cleanOptionalText(src.desc, 1000) ?? '';
    if (Object.hasOwn(src, 'credit')) out.credit = cleanOptionalText(src.credit, 100) ?? '';
    if (Object.hasOwn(src, 'lang')) out.lang = cleanOptionalText(src.lang, 32) ?? '';
    if (Object.hasOwn(src, 'stage')) out.stage = parseStage(src.stage);
    if (Object.hasOwn(src, 'aliases')) out.aliases = parseAliases(src.aliases, typeof out.title === 'string' ? out.title : workTitle);
  } else {
    if (Object.hasOwn(src, 'edition')) {
      const next = cleanOptionalText(src.edition, 300);
      if (!next) throw new RoadmapSubmissionError(400, 'Edition label cannot be empty.');
      out.edition = next;
    }
    if (Object.hasOwn(src, 'year')) out.year = parseYear(src.year) ?? '';
    if (Object.hasOwn(src, 'holder')) {
      const next = cleanOptionalText(src.holder, 200) ?? '';
      if (next && isUrlLikeHolder(next)) {
        throw new RoadmapSubmissionError(400, 'Holder must be an institution name, not a URL or domain.');
      }
      out.holder = next;
    }
    if (Object.hasOwn(src, 'href')) {
      const next = cleanOptionalText(src.href, 1000) ?? '';
      if (next) validatePublicHttpsUrl(next);
      out.href = next;
    }
    if (Object.hasOwn(src, 'iiif')) {
      const next = cleanOptionalText(src.iiif, 1000) ?? '';
      if (next) validatePublicHttpsUrl(next);
      out.iiif = next;
    }
    if (Object.hasOwn(src, 'brief')) out.brief = cleanOptionalText(src.brief, 1000) ?? '';
    if (Object.hasOwn(src, 'part')) out.part = parsePart(src.part);
    if (Object.hasOwn(src, 'pages')) out.pages = parseScanPages(src.pages);
    if (Object.hasOwn(src, 'volumes')) out.volumes = cleanOptionalText(src.volumes, 100) ?? '';
    if (Object.hasOwn(src, 'credit')) out.credit = cleanOptionalText(src.credit, 100) ?? '';
    if (Object.hasOwn(src, 'status')) {
      const st = String(src.status ?? '').trim();
      if (!VALID_OVERRIDE_STATUSES.has(st)) {
        throw new RoadmapSubmissionError(400, `Unknown edition status: ${st}`);
      }
      out.status = st;
    }
  }
  if (!Object.keys(out).length) {
    throw new RoadmapSubmissionError(400, 'Provide at least one valid field in patch.');
  }
  return out;
}

/** List live Roadmap overrides in chronological application order. */
export async function listRoadmapOverrides(env: Env, limit = 500): Promise<RoadmapOverrideItem[]> {
  try {
    const res = await env.ATLAS.prepare(
      `SELECT id,target_type,work_title,edition_match,op,patch_json,reason,updated_by,updated_at
         FROM roadmap_overrides
        ORDER BY updated_at ASC
        LIMIT ?`,
    ).bind(Math.max(1, Math.min(limit, 1000))).all<OverrideRow>();
    return res.results.map(r => {
      let patch: Record<string, unknown> = {};
      try {
        const parsed = JSON.parse(r.patch_json);
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) patch = parsed;
      } catch {
        patch = {};
      }
      return {
        id: r.id,
        target_type: r.target_type as RoadmapOverrideTarget,
        work_title: r.work_title,
        edition_match: r.edition_match,
        op: r.op as RoadmapOverrideOp,
        patch,
        reason: r.reason,
        updated_by: r.updated_by,
        updated_at: r.updated_at,
      };
    });
  } catch (err) {
    if (String(err).includes('no such table')) return [];
    throw err;
  }
}

/** Record a live Roadmap override (rename/patch/delete/merge any curated or live work/edition). */
export async function createRoadmapOverride(
  env: Env,
  input: Record<string, unknown>,
  updatedBy: string,
): Promise<RoadmapOverrideItem> {
  const targetType = String(input.target_type ?? '').trim() as RoadmapOverrideTarget;
  if (targetType !== 'work' && targetType !== 'edition') {
    throw new RoadmapSubmissionError(400, 'target_type must be "work" or "edition".');
  }
  const op = String(input.op ?? 'patch').trim() as RoadmapOverrideOp;
  if (op !== 'patch' && op !== 'delete' && op !== 'merge_work' && op !== 'add_work' && op !== 'add_edition') {
    throw new RoadmapSubmissionError(400, 'op must be "patch", "delete", "merge_work", "add_work", or "add_edition".');
  }
  const workTitle = cleanOptionalText(input.work_title, 300);
  if (!workTitle) throw new RoadmapSubmissionError(400, 'work_title is required.');
  const editionMatch = cleanOptionalText(input.edition_match, 300) ?? '';
  if (targetType === 'edition' && op !== 'add_edition' && !editionMatch) {
    throw new RoadmapSubmissionError(400, 'edition_match is required when target_type="edition".');
  }
  const patch = sanitizeOverridePatch(targetType, op, input.patch, workTitle);
  const reason = cleanOptionalText(input.reason, 500) ?? '';
  const id = crypto.randomUUID();
  const now = new Date().toISOString();
  const patchJson = JSON.stringify(patch);

  await env.ATLAS.prepare(
    `INSERT INTO roadmap_overrides (id,target_type,work_title,edition_match,op,patch_json,reason,updated_by,updated_at)
     VALUES (?,?,?,?,?,?,?,?,?)`,
  ).bind(id, targetType, workTitle, editionMatch, op, patchJson, reason, updatedBy, now).run();

  return {
    id,
    target_type: targetType,
    work_title: workTitle,
    edition_match: editionMatch,
    op,
    patch,
    reason,
    updated_by: updatedBy,
    updated_at: now,
  };
}

/** Delete/revert a live Roadmap override by id. */
export async function deleteRoadmapOverride(env: Env, overrideId: string): Promise<{ deleted: true; id: string }> {
  const existing = await env.ATLAS.prepare(
    `SELECT id FROM roadmap_overrides WHERE id=?`,
  ).bind(overrideId).first<{ id: string }>();
  if (!existing) throw new RoadmapSubmissionError(404, 'Roadmap override not found.');
  await env.ATLAS.prepare(`DELETE FROM roadmap_overrides WHERE id=?`).bind(overrideId).run();
  return { deleted: true, id: overrideId };
}
