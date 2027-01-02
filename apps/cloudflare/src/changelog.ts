// Central multi-project changelog API backed by pre-built JSON shards in R2 (`changelog/`).
// Serves Glyph Atlas's own /changelog page and sibling Philology sites via CORS.

import { edgeCopy, unstored } from './edgeCopy';
import { held } from './held';
import { people, type Person } from './accounts';
import { findIdentity, type IdentityRecord } from './identities';
import { OPEN } from './open';

export type ChangelogKind = 'feat' | 'fix' | 'data' | 'perf' | 'docs' | 'internal';

export type ChangelogSource = 'pr' | 'pre-pr' | 'direct';

export type ChangelogCredit = {
  name: string;
  kind: 'github' | 'community';
  href?: string;
  user?: string;
  github?: string;
  image?: string | null;
};

export type ChangelogEntry = {
  id: string;
  project: string;
  repo: string;
  date: string;
  timestamp: string;
  kind: ChangelogKind;
  user_visible: boolean;
  source: ChangelogSource;
  pr?: number;
  commits?: string[];
  href: string;
  title: string;
  summary?: string;
  scope?: string;
  credits: ChangelogCredit[];
  issues?: number[];
  milestone_id?: string;
};

export type ChangelogProjectTotals = {
  all: number;
  user_visible: number;
  internal: number;
  prs: number;
  pre_pr: number;
  direct: number;
  withheld: number;
  credits: number;
};

export type ChangelogProjectMeta = {
  id: string;
  repo: string;
  name: string;
  site?: string | null;
  founded?: string | null;
  latest?: string | null;
  totals: ChangelogProjectTotals;
  top_credits: Array<ChangelogCredit & { count: number }>;
};

export type ChangelogMonthBucket = {
  month: string;
  count: number;
};

export type ChangelogManifest = {
  schema_version: number;
  generated_at: string;
  languages: string[];
  projects: ChangelogProjectMeta[];
};

export type ChangelogShard = {
  schema_version: number;
  project: string;
  lang: string;
  generated_at: string;
  meta: ChangelogProjectMeta;
  entries: ChangelogEntry[];
};

export type ChangelogResponse = {
  project: string;
  lang: string;
  resolved_lang: string;
  generated_at: string | null;
  month: string | null;
  months: ChangelogMonthBucket[];
  projects: ChangelogProjectMeta[];
  totals: ChangelogProjectTotals;
  top_credits: Array<ChangelogCredit & { count: number }>;
  total_matched: number;
  offset: number;
  limit: number;
  has_more: boolean;
  entries: ChangelogEntry[];
};

const CORE_LANGS = new Set(['en', 'zh-Hant', 'zh-Hans', 'ja', 'ko', 'vi']);
const LANG_FALLBACKS: Record<string, string> = {
  lzh: 'zh-Hant',
  'ja-x-classical': 'ja',
  'ko-Kore': 'ko',
  'vi-Hani': 'vi',
};
const VALID_KINDS = new Set<ChangelogKind>(['feat', 'fix', 'data', 'perf', 'docs', 'internal']);
const PROJECT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
const MONTH_RE = /^\d{4}-\d{2}$/;
const COPY_TTL = 900;
const VERSION_LAG = 30;
const IGNORED_CREDIT_PHRASES = new Set([
  'holding institutions',
  'unpublished',
  'another source',
  'name',
]);
const DATE_OR_NUM_RE = /^(?:\d{4}-\d{2}-\d{2}|\d+)$/;

function cleanRawCreditName(raw: string): string {
  let s = raw.replace(/[\u200e\u200f\u2066-\u2069]/g, '').trim();
  if (s.includes('(')) {
    const before = s.split('(', 1)[0].trim();
    if (before && (!s.includes(')') || /\([^)]*\)\s*$/.test(s))) {
      s = before;
    }
  }
  return s.replace(/^[.,;:!?"'()[\]<>`*]+|[.,;:!?"'()[\]<>`*]+$/g, '').trim();
}

export function resolveIdentity(raw: string): IdentityRecord | null {
  const direct = findIdentity(raw);
  if (direct) return direct;
  const paren = raw.match(/\(([^)]+)\)?/);
  if (paren) {
    const byInner = findIdentity(paren[1]);
    if (byInner) return byInner;
  }
  const cleaned = cleanRawCreditName(raw);
  if (cleaned && cleaned !== raw) {
    return findIdentity(cleaned);
  }
  return null;
}

export function canonicalizeCredit(credit: ChangelogCredit): ChangelogCredit | null {
  const rawName = (credit.name ?? '').trim();
  if (!rawName) return null;
  if (IGNORED_CREDIT_PHRASES.has(rawName.toLowerCase())) return null;

  const ident = resolveIdentity(rawName)
    ?? (credit.github ? resolveIdentity(credit.github) : null)
    ?? (credit.user ? resolveIdentity(credit.user) : null);

  if (ident) {
    if (ident.maintainer) return null;
    const out: ChangelogCredit = {
      name: ident.canonical,
      kind: credit.kind === 'github' && !ident.account_id ? 'github' : 'community',
    };
    if (ident.github) {
      out.github = ident.github;
      out.href = `https://github.com/${ident.github}`;
    } else if (credit.href) {
      out.href = credit.href;
    }
    if (ident.account_id) {
      out.user = ident.account_id;
    } else if (credit.user) {
      out.user = credit.user;
    }
    if (credit.image !== undefined) out.image = credit.image;
    return out;
  }

  const cleaned = cleanRawCreditName(rawName);
  if (!cleaned || IGNORED_CREDIT_PHRASES.has(cleaned.toLowerCase()) || DATE_OR_NUM_RE.test(cleaned)) return null;
  const out: ChangelogCredit = {
    name: cleaned,
    kind: credit.kind === 'github' ? 'github' : 'community',
  };
  const ghHandle = credit.github?.replace(/^@/, '')
    || (credit.kind === 'github' && cleaned.startsWith('@') ? cleaned.slice(1) : undefined);
  if (ghHandle) {
    out.github = ghHandle;
    out.href = credit.href || `https://github.com/${ghHandle}`;
  } else if (credit.href) {
    out.href = credit.href;
  }
  if (credit.user) out.user = credit.user;
  if (credit.image !== undefined) out.image = credit.image;
  return out;
}

function creditKey(credit: ChangelogCredit): string {
  if (credit.user) return `u:${credit.user}`;
  if (credit.github) return `n:${credit.github.replace(/^@/, '').toLowerCase()}`;
  return `n:${credit.name.replace(/^@/, '').toLowerCase()}`;
}

function mergeCreditInto(map: Map<string, ChangelogCredit>, credit: ChangelogCredit): void {
  const key = creditKey(credit);
  const existing = map.get(key);
  if (!existing) {
    map.set(key, { ...credit });
    return;
  }
  if (existing.kind !== 'github' && credit.kind === 'github') {
    existing.kind = 'github';
    if (!existing.user && credit.name.startsWith('@')) existing.name = credit.name;
  }
  if (!existing.user && credit.user) existing.user = credit.user;
  if (!existing.github && credit.github) existing.github = credit.github;
  if (!existing.href && credit.href) existing.href = credit.href;
  if (!existing.image && credit.image) existing.image = credit.image;
}

export function normalizeEntryCredits(entries: ChangelogEntry[]): ChangelogEntry[] {
  return entries.map((entry) => {
    if (!entry.credits?.length) return entry;
    const deduped = new Map<string, ChangelogCredit>();
    for (const raw of entry.credits) {
      const canon = canonicalizeCredit(raw);
      if (canon) mergeCreditInto(deduped, canon);
    }
    return { ...entry, credits: [...deduped.values()] };
  });
}

function summarizeCreditsFromEntries(entries: ChangelogEntry[]): {
  topCredits: Array<ChangelogCredit & { count: number }>;
  uniqueCount: number;
} {
  const counts = new Map<string, number>();
  const meta = new Map<string, ChangelogCredit>();
  for (const entry of entries) {
    for (const c of entry.credits ?? []) {
      const key = creditKey(c);
      counts.set(key, (counts.get(key) ?? 0) + 1);
      mergeCreditInto(meta, c);
    }
  }
  const topCredits = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || (meta.get(a[0])?.name ?? '').localeCompare(meta.get(b[0])?.name ?? ''))
    .slice(0, 40)
    .map(([key, count]) => ({ ...meta.get(key)!, count }));
  return { topCredits, uniqueCount: counts.size };
}

function attachAvatar(credit: ChangelogCredit, byUser: Map<string, Person>): ChangelogCredit {
  const person = credit.user ? byUser.get(credit.user) : undefined;
  let image: string | null = credit.image ?? null;
  if (person && !person.anonymous && person.image) {
    image = person.image;
  } else if (!image && credit.github) {
    image = `https://avatars.githubusercontent.com/${encodeURIComponent(credit.github)}?s=64`;
  }
  return { ...credit, image };
}

async function resolveCreditAvatars(
  env: Env,
  topCredits: Array<ChangelogCredit & { count: number }>,
  entries: ChangelogEntry[],
): Promise<{
  topCredits: Array<ChangelogCredit & { count: number }>;
  entries: ChangelogEntry[];
}> {
  const userIds = new Set<string>();
  for (const c of topCredits) if (c.user) userIds.add(c.user);
  for (const e of entries) for (const c of e.credits ?? []) if (c.user) userIds.add(c.user);

  let byUser = new Map<string, Person>();
  if (userIds.size > 0 && env.ACCOUNTS) {
    try {
      byUser = await people(env, userIds);
    } catch {
      byUser = new Map();
    }
  }

  return {
    topCredits: topCredits.map((c) => ({ ...attachAvatar(c, byUser), count: c.count })),
    entries: entries.map((e) => (
      e.credits?.length ? { ...e, credits: e.credits.map((c) => attachAvatar(c, byUser)) } : e
    )),
  };
}

export function resolveChangelogLang(raw: string | null): string {
  if (!raw) return 'en';
  const trimmed = raw.trim();
  if (CORE_LANGS.has(trimmed)) return trimmed;
  if (LANG_FALLBACKS[trimmed]) return LANG_FALLBACKS[trimmed];
  const lower = trimmed.toLowerCase();
  if (lower.startsWith('zh-hant') || lower === 'zh-tw' || lower === 'zh-hk' || lower === 'zh-mo') return 'zh-Hant';
  if (lower.startsWith('zh')) return 'zh-Hans';
  if (lower.startsWith('ja')) return 'ja';
  if (lower.startsWith('ko')) return 'ko';
  if (lower.startsWith('vi')) return 'vi';
  return 'en';
}

async function readR2Json<T>(env: Env, key: string): Promise<T | null> {
  const obj = await env.MEDIA.get(key);
  if (!obj) return null;
  try {
    return (await obj.json()) as T;
  } catch {
    return null;
  }
}

async function loadShard(env: Env, project: string, lang: string): Promise<{ shard: ChangelogShard; resolvedLang: string } | null> {
  if (lang !== 'en') {
    const localized = await readR2Json<ChangelogShard>(env, `changelog/${project}/${lang}.json`);
    if (localized?.entries) return { shard: localized, resolvedLang: lang };
  }
  const fallback = await readR2Json<ChangelogShard>(env, `changelog/${project}/en.json`);
  if (fallback?.entries) return { shard: fallback, resolvedLang: 'en' };
  return null;
}

export function filterChangelogEntries(
  entries: ChangelogEntry[],
  opts: {
    kinds: Set<ChangelogKind> | null;
    includeInternal: boolean;
    source: ChangelogSource | null;
    credit: string | null;
    month?: string | null;
    q: string | null;
  },
): ChangelogEntry[] {
  const resolvedCredit = opts.credit ? resolveIdentity(opts.credit) : null;
  const creditNeedle = resolvedCredit
    ? resolvedCredit.canonical.toLowerCase()
    : (opts.credit ? cleanRawCreditName(opts.credit).replace(/^@/, '').toLowerCase() : null);
  const creditUser = resolvedCredit?.account_id || null;
  const creditGithub = resolvedCredit?.github ? resolvedCredit.github.toLowerCase() : null;
  const queryNeedle = opts.q ? opts.q.toLowerCase() : null;
  const monthPrefix = opts.month && MONTH_RE.test(opts.month) ? opts.month : null;
  const showInternal = opts.includeInternal || (opts.kinds !== null && opts.kinds.has('internal'));

  return entries.filter((entry) => {
    if (!showInternal && !entry.user_visible) return false;
    if (opts.kinds && !opts.kinds.has(entry.kind)) return false;
    if (opts.source && entry.source !== opts.source) return false;
    if (monthPrefix && !entry.date.startsWith(monthPrefix)) return false;
    if (creditNeedle) {
      const hit = entry.credits?.some((c) => {
        if (creditUser && c.user === creditUser) return true;
        if (creditGithub && c.github?.toLowerCase() === creditGithub) return true;
        return c.name.replace(/^@/, '').toLowerCase() === creditNeedle;
      });
      if (!hit) return false;
    }
    if (queryNeedle) {
      const prText = entry.pr ? `#${entry.pr}` : '';
      const creditText = (entry.credits ?? []).map((c) => c.name).join(' ');
      const haystack = `${entry.title} ${entry.summary ?? ''} ${entry.scope ?? ''} ${prText} ${entry.project} ${creditText}`.toLowerCase();
      if (!haystack.includes(queryNeedle)) return false;
    }
    return true;
  });
}

function summarizeMonths(entries: ChangelogEntry[]): ChangelogMonthBucket[] {
  const counts = new Map<string, number>();
  for (const entry of entries) {
    const month = entry.date?.slice(0, 7);
    if (!month || !MONTH_RE.test(month)) continue;
    counts.set(month, (counts.get(month) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort((a, b) => b[0].localeCompare(a[0]))
    .map(([month, count]) => ({ month, count }));
}

function emptyTotals(): ChangelogProjectTotals {
  return { all: 0, user_visible: 0, internal: 0, prs: 0, pre_pr: 0, direct: 0, withheld: 0, credits: 0 };
}

function aggregateTotals(projects: ChangelogProjectMeta[]): ChangelogProjectTotals {
  const totals = emptyTotals();
  for (const proj of projects) {
    totals.all += proj.totals.all;
    totals.user_visible += proj.totals.user_visible;
    totals.internal += proj.totals.internal;
    totals.prs += proj.totals.prs;
    totals.pre_pr += proj.totals.pre_pr;
    totals.direct += proj.totals.direct ?? 0;
    totals.withheld += proj.totals.withheld ?? 0;
  }
  return totals;
}

export async function queryChangelog(env: Env, url: URL): Promise<ChangelogResponse> {
  const q = url.searchParams;
  const rawProject = (q.get('project') || 'glyph-atlas').trim();
  const project = rawProject === 'all' || PROJECT_ID_RE.test(rawProject) ? rawProject : 'glyph-atlas';
  const requestedLang = (q.get('lang') || 'en').trim();
  const targetLang = resolveChangelogLang(requestedLang);

  const rawKinds = (q.get('kind') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const parsedKinds = rawKinds.length && !rawKinds.includes('all')
    ? new Set(rawKinds.filter((k): k is ChangelogKind => VALID_KINDS.has(k as ChangelogKind)))
    : null;
  const kinds = parsedKinds && parsedKinds.size > 0 ? parsedKinds : null;
  const includeInternal = q.get('include_internal') === '1' || q.get('include_internal') === 'true';
  const rawSource = q.get('source');
  const source = rawSource === 'pr' || rawSource === 'pre-pr' || rawSource === 'direct' ? rawSource : null;
  const credit = (q.get('credit') || '').trim() || null;
  const rawMonth = (q.get('month') || '').trim();
  const month = MONTH_RE.test(rawMonth) ? rawMonth : null;
  const search = (q.get('q') || '').trim() || null;

  const limitRaw = Number.parseInt(q.get('limit') || '50', 10);
  const limit = Number.isFinite(limitRaw) ? Math.max(1, Math.min(200, limitRaw)) : 50;
  const offsetRaw = Number.parseInt(q.get('offset') || '0', 10);
  const offset = Number.isFinite(offsetRaw) ? Math.max(0, offsetRaw) : 0;

  const manifest = await readR2Json<ChangelogManifest>(env, 'changelog/manifest.json');
  const projects = manifest?.projects ?? [];

  let entries: ChangelogEntry[] = [];
  let resolvedLang = targetLang;
  let totals = emptyTotals();
  let generatedAt = manifest?.generated_at ?? null;

  if (project === 'all') {
    const loaded = await Promise.all(projects.map((p) => loadShard(env, p.id, targetLang)));
    const allEntries: ChangelogEntry[] = [];
    const langsUsed = new Set<string>();
    for (const res of loaded) {
      if (!res) continue;
      langsUsed.add(res.resolvedLang);
      allEntries.push(...res.shard.entries);
    }
    allEntries.sort((a, b) => (b.timestamp || b.date).localeCompare(a.timestamp || a.date) || b.id.localeCompare(a.id));
    entries = normalizeEntryCredits(allEntries);
    resolvedLang = langsUsed.size === 1 ? [...langsUsed][0] : (langsUsed.has(targetLang) ? targetLang : 'en');
    totals = aggregateTotals(projects);
  } else {
    const loaded = await loadShard(env, project, targetLang);
    if (loaded) {
      entries = normalizeEntryCredits(loaded.shard.entries);
      resolvedLang = loaded.resolvedLang;
      totals = { ...emptyTotals(), ...loaded.shard.meta.totals };
      generatedAt = loaded.shard.generated_at ?? generatedAt;
    }
  }

  const creditSummary = summarizeCreditsFromEntries(entries);
  totals.credits = creditSummary.uniqueCount;

  const baseMatched = filterChangelogEntries(entries, {
    kinds: kinds && kinds.size > 0 ? kinds : null,
    includeInternal,
    source,
    credit,
    q: search,
  });
  const months = summarizeMonths(baseMatched);
  const matched = month ? baseMatched.filter((e) => e.date.startsWith(month)) : baseMatched;
  const slice = matched.slice(offset, offset + limit);

  const enriched = await resolveCreditAvatars(env, creditSummary.topCredits, slice);

  return {
    project,
    lang: requestedLang,
    resolved_lang: resolvedLang,
    generated_at: generatedAt,
    month,
    months,
    projects,
    totals,
    top_credits: enriched.topCredits,
    total_matched: matched.length,
    offset,
    limit,
    has_more: offset + slice.length < matched.length,
    entries: enriched.entries,
  };
}

// The manifest is uploaded after the lists it names and carries their digest (`scripts/changelog/publish.py`),
// so its ETag is the version of them all. An isolate asks for it once in `VERSION_LAG` seconds.
const heldVersion = held<string>();
let lastVersion = '0';
const changelogVersion = (env: Env, now = Date.now()) =>
  heldVersion(async () => lastVersion = (await env.MEDIA.head('changelog/manifest.json'))?.etag ?? '0', now, VERSION_LAG)
    // While the store does not answer, the lists last seen still can.
    .catch(() => lastVersion);

export async function changelogRoute(env: Env, url: URL, ctx: ExecutionContext): Promise<Response> {
  const versioned = new URL(url);
  versioned.pathname = '/_changelog';
  versioned.searchParams.set('v', await changelogVersion(env));
  const cacheKey = new Request(versioned);
  const cached = await caches.default.match(cacheKey);
  if (cached) return unstored(cached, 'no-cache');

  const payload = await queryChangelog(env, url);
  const response = Response.json(payload, {
    headers: {
      ...OPEN,
      'cache-control': `public, max-age=${payload.entries.length > 0 ? COPY_TTL : 60}`,
      'x-content-type-options': 'nosniff',
    },
  });
  ctx.waitUntil(caches.default.put(cacheKey, edgeCopy(response)));
  return unstored(response, 'no-cache');
}
