// Central multi-project changelog API backed by pre-built JSON shards in R2 (`changelog/`).
// Serves Glyph Atlas's own /changelog page and sibling Philology sites via CORS.

import { OPEN } from './open';

export type ChangelogKind = 'feat' | 'fix' | 'data' | 'perf' | 'docs' | 'internal';

export type ChangelogCredit = {
  name: string;
  kind: 'github' | 'community';
  href?: string;
};

export type ChangelogEntry = {
  id: string;
  project: string;
  repo: string;
  date: string;
  timestamp: string;
  kind: ChangelogKind;
  user_visible: boolean;
  source: 'pr' | 'pre-pr';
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
const SHARD_TTL = 900;
const RESPONSE_TTL = 300;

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
    source: 'pr' | 'pre-pr' | null;
    credit: string | null;
    q: string | null;
  },
): ChangelogEntry[] {
  const creditNeedle = opts.credit ? opts.credit.replace(/^@/, '').toLowerCase() : null;
  const queryNeedle = opts.q ? opts.q.toLowerCase() : null;
  const showInternal = opts.includeInternal || (opts.kinds !== null && opts.kinds.has('internal'));

  return entries.filter((entry) => {
    if (!showInternal && !entry.user_visible) return false;
    if (opts.kinds && !opts.kinds.has(entry.kind)) return false;
    if (opts.source && entry.source !== opts.source) return false;
    if (creditNeedle) {
      const hit = entry.credits?.some((c) => c.name.replace(/^@/, '').toLowerCase() === creditNeedle);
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

function emptyTotals(): ChangelogProjectTotals {
  return { all: 0, user_visible: 0, internal: 0, prs: 0, pre_pr: 0, credits: 0 };
}

function aggregateMeta(projects: ChangelogProjectMeta[]): {
  totals: ChangelogProjectTotals;
  top_credits: Array<ChangelogCredit & { count: number }>;
} {
  const totals = emptyTotals();
  const creditMap = new Map<string, ChangelogCredit & { count: number }>();
  for (const proj of projects) {
    totals.all += proj.totals.all;
    totals.user_visible += proj.totals.user_visible;
    totals.internal += proj.totals.internal;
    totals.prs += proj.totals.prs;
    totals.pre_pr += proj.totals.pre_pr;
    for (const c of proj.top_credits ?? []) {
      const key = c.name.replace(/^@/, '').toLowerCase();
      const existing = creditMap.get(key);
      if (existing) {
        existing.count += c.count;
        if (existing.kind !== 'github' && c.kind === 'github') {
          existing.kind = 'github';
          existing.href = c.href;
        }
      } else {
        creditMap.set(key, { ...c });
      }
    }
  }
  const top_credits = [...creditMap.values()].sort((a, b) => b.count - a.count).slice(0, 30);
  totals.credits = creditMap.size;
  return { totals, top_credits };
}

export async function queryChangelog(env: Env, url: URL): Promise<ChangelogResponse> {
  const q = url.searchParams;
  const rawProject = (q.get('project') || 'glyph-atlas').trim();
  const project = rawProject === 'all' || PROJECT_ID_RE.test(rawProject) ? rawProject : 'glyph-atlas';
  const requestedLang = (q.get('lang') || 'en').trim();
  const targetLang = resolveChangelogLang(requestedLang);

  const rawKinds = (q.get('kind') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const kinds = rawKinds.length && !rawKinds.includes('all')
    ? new Set(rawKinds.filter((k): k is ChangelogKind => VALID_KINDS.has(k as ChangelogKind)))
    : null;
  const includeInternal = q.get('include_internal') === '1' || q.get('include_internal') === 'true';
  const rawSource = q.get('source');
  const source = rawSource === 'pr' || rawSource === 'pre-pr' ? rawSource : null;
  const credit = (q.get('credit') || '').trim() || null;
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
  let top_credits: Array<ChangelogCredit & { count: number }> = [];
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
    entries = allEntries;
    resolvedLang = langsUsed.size === 1 ? [...langsUsed][0] : (langsUsed.has(targetLang) ? targetLang : 'en');
    const agg = aggregateMeta(projects);
    totals = agg.totals;
    top_credits = agg.top_credits;
  } else {
    const loaded = await loadShard(env, project, targetLang);
    if (loaded) {
      entries = loaded.shard.entries;
      resolvedLang = loaded.resolvedLang;
      totals = loaded.shard.meta.totals;
      top_credits = loaded.shard.meta.top_credits ?? [];
      generatedAt = loaded.shard.generated_at ?? generatedAt;
    }
  }

  const matched = filterChangelogEntries(entries, {
    kinds: kinds && kinds.size > 0 ? kinds : null,
    includeInternal,
    source,
    credit,
    q: search,
  });
  const slice = matched.slice(offset, offset + limit);

  return {
    project,
    lang: requestedLang,
    resolved_lang: resolvedLang,
    generated_at: generatedAt,
    projects,
    totals,
    top_credits,
    total_matched: matched.length,
    offset,
    limit,
    has_more: offset + slice.length < matched.length,
    entries: slice,
  };
}

export async function changelogRoute(env: Env, url: URL, ctx: ExecutionContext): Promise<Response> {
  const cacheKey = new Request(url.toString());
  const cached = await caches.default.match(cacheKey);
  if (cached) return cached;

  const payload = await queryChangelog(env, url);
  const ttl = payload.entries.length > 0 ? RESPONSE_TTL : 60;
  const response = Response.json(payload, {
    headers: {
      ...OPEN,
      'cache-control': `public, max-age=${ttl}, s-maxage=${SHARD_TTL}`,
      'x-content-type-options': 'nosniff',
    },
  });
  ctx.waitUntil(caches.default.put(cacheKey, response.clone()));
  return response;
}
