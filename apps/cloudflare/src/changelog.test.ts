import { describe, expect, test } from 'bun:test';
import {
  canonicalizeCredit,
  filterChangelogEntries,
  normalizeEntryCredits,
  queryChangelog,
  resolveChangelogLang,
  type ChangelogEntry,
  type ChangelogManifest,
  type ChangelogShard,
} from './changelog';

const sampleEntries: ChangelogEntry[] = [
  {
    id: 'glyph-atlas#2186',
    project: 'glyph-atlas',
    repo: 'mkpoli/glyph-atlas',
    date: '2026-12-11',
    timestamp: '2026-12-11T11:56:50Z',
    kind: 'data',
    user_visible: true,
    source: 'pr',
    pr: 2186,
    href: 'https://github.com/mkpoli/glyph-atlas/pull/2186',
    title: 'Remove guessed description from 全補切義玉篇廣韻',
    summary: 'Removes unverified description text until the physical book is inspected.',
    scope: 'roadmap',
    credits: [{ name: '千千结', kind: 'community' }, { name: '玄晖allen', kind: 'community' }],
    issues: [2185],
  },
  {
    id: 'glyph-atlas#2180',
    project: 'glyph-atlas',
    repo: 'mkpoli/glyph-atlas',
    date: '2026-12-11',
    timestamp: '2026-12-11T08:00:00Z',
    kind: 'internal',
    user_visible: false,
    source: 'pr',
    pr: 2180,
    href: 'https://github.com/mkpoli/glyph-atlas/pull/2180',
    title: 'Bump wrangler dependency',
    scope: 'deps',
    credits: [],
  },
  {
    id: 'glyph-atlas@pre-2026-09-11-schema',
    project: 'glyph-atlas',
    repo: 'mkpoli/glyph-atlas',
    date: '2026-09-11',
    timestamp: '2026-09-11T10:00:00Z',
    kind: 'feat',
    user_visible: true,
    source: 'pre-pr',
    commits: ['93433c64e'],
    href: 'https://github.com/mkpoli/glyph-atlas/commit/93433c64e',
    title: 'Define record models and typed tables',
    scope: 'schema',
    credits: [],
  },
];

function fakeEnv(
  objects: Record<string, unknown>,
  users: Record<string, { id: string; name: string; image: string | null; isAnonymous: number }> = {},
): Env {
  return {
    MEDIA: {
      async get(key: string) {
        if (!(key in objects)) return null;
        const val = objects[key];
        return { async json() { return val; } };
      },
    },
    ACCOUNTS: {
      prepare() {
        return {
          bind(...ids: string[]) {
            return { ids };
          },
        };
      },
      async batch(stmts: Array<{ ids: string[] }>) {
        return stmts.map((stmt) => ({
          results: stmt.ids.map((id) => users[id]).filter(Boolean),
        }));
      },
    },
  } as unknown as Env;
}

describe('resolveChangelogLang', () => {
  test('maps core and classical locales cleanly', () => {
    expect(resolveChangelogLang('zh-Hant')).toBe('zh-Hant');
    expect(resolveChangelogLang('lzh')).toBe('zh-Hant');
    expect(resolveChangelogLang('ja-x-classical')).toBe('ja');
    expect(resolveChangelogLang('ko-Kore')).toBe('ko');
    expect(resolveChangelogLang('vi-Hani')).toBe('vi');
    expect(resolveChangelogLang('fr')).toBe('en');
    expect(resolveChangelogLang(null)).toBe('en');
  });
});

describe('filterChangelogEntries', () => {
  test('hides internal entries by default and reveals them when requested', () => {
    const visible = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: false, source: null, credit: null, q: null,
    });
    expect(visible.map((e) => e.id)).toEqual(['glyph-atlas#2186', 'glyph-atlas@pre-2026-09-11-schema']);

    const all = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: true, source: null, credit: null, q: null,
    });
    expect(all.length).toBe(3);
  });

  test('filters by credit, source, and search query', () => {
    const byCredit = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: false, source: null, credit: '千千结', q: null,
    });
    expect(byCredit.map((e) => e.id)).toEqual(['glyph-atlas#2186']);

    const byPrePr = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: false, source: 'pre-pr', credit: null, q: null,
    });
    expect(byPrePr.map((e) => e.id)).toEqual(['glyph-atlas@pre-2026-09-11-schema']);

    const direct = { ...sampleEntries[0], id: 'glyph-atlas@abcdef123', source: 'direct' as const };
    const byDirect = filterChangelogEntries([...sampleEntries, direct], {
      kinds: null, includeInternal: true, source: 'direct', credit: null, q: null,
    });
    expect(byDirect.map((e) => e.id)).toEqual(['glyph-atlas@abcdef123']);

    const byQuery = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: false, source: null, credit: null, q: '#2186',
    });
    expect(byQuery.map((e) => e.id)).toEqual(['glyph-atlas#2186']);

    const byMultiKind = filterChangelogEntries(sampleEntries, {
      kinds: new Set(['feat', 'data']), includeInternal: false, source: null, credit: null, q: null,
    });
    expect(byMultiKind.map((e) => e.id)).toEqual(['glyph-atlas#2186', 'glyph-atlas@pre-2026-09-11-schema']);
  });
});

describe('queryChangelog', () => {
  test('reads manifest and shard from R2 and falls back to en when localized shard is missing', async () => {
    const manifest: ChangelogManifest = {
      schema_version: 1,
      generated_at: '2026-12-11T12:00:00Z',
      languages: ['en', 'zh-Hant'],
      projects: [{
        id: 'glyph-atlas',
        repo: 'mkpoli/glyph-atlas',
        name: 'Glyph Atlas',
        site: 'https://glyphatlas.org',
        founded: '2026-09-11',
        latest: '2026-12-11',
        totals: { all: 3, user_visible: 2, internal: 1, prs: 2, pre_pr: 1, direct: 0, withheld: 0, credits: 2 },
        top_credits: [{ name: '千千结', kind: 'community', count: 1 }],
      }],
    };
    const shard: ChangelogShard = {
      schema_version: 1,
      project: 'glyph-atlas',
      lang: 'en',
      generated_at: '2026-12-11T12:00:00Z',
      meta: manifest.projects[0],
      entries: sampleEntries,
    };
    const env = fakeEnv({
      'changelog/manifest.json': manifest,
      'changelog/glyph-atlas/en.json': shard,
    });

    const res = await queryChangelog(env, new URL('https://glyphatlas.org/api/changelog?project=glyph-atlas&lang=lzh&limit=1'));
    expect(res.resolved_lang).toBe('en');
    expect(res.total_matched).toBe(2);
    expect(res.has_more).toBe(true);
    expect(res.entries.length).toBe(1);
    expect(res.entries[0].id).toBe('glyph-atlas#2186');
    expect(res.months).toEqual([
      { month: '2026-12', count: 1 },
      { month: '2026-09', count: 1 },
    ]);
  });

  test('dedupes aliases, resolves account & GitHub avatars, and filters by month', async () => {
    const entries: ChangelogEntry[] = [
      {
        ...sampleEntries[0],
        id: 'glyph-atlas#2201',
        date: '2026-12-12',
        timestamp: '2026-12-12T10:00:00Z',
        credits: [
          { name: 'クリス', kind: 'community' },
          { name: 'クリス (Syzygy', kind: 'community' },
          { name: 'NGWU YOH', kind: 'community' },
          { name: 'holding institutions', kind: 'community' },
        ],
      },
      {
        ...sampleEntries[0],
        id: 'glyph-atlas#2150',
        date: '2026-11-20',
        timestamp: '2026-11-20T10:00:00Z',
        credits: [
          { name: 'Syzygy', kind: 'community' },
          { name: 'Misura', kind: 'community' },
          { name: '@GengoJiro', kind: 'github', href: 'https://github.com/GengoJiro' },
        ],
      },
    ];
    const manifest: ChangelogManifest = {
      schema_version: 1,
      generated_at: '2026-12-12T12:00:00Z',
      languages: ['en'],
      projects: [{
        id: 'glyph-atlas',
        repo: 'mkpoli/glyph-atlas',
        name: 'Glyph Atlas',
        totals: { all: 2, user_visible: 2, internal: 0, prs: 2, pre_pr: 0, direct: 0, withheld: 0, credits: 5 },
        top_credits: [],
      }],
    };
    const shard: ChangelogShard = {
      schema_version: 1,
      project: 'glyph-atlas',
      lang: 'en',
      generated_at: '2026-12-12T12:00:00Z',
      meta: manifest.projects[0],
      entries,
    };
    const env = fakeEnv(
      {
        'changelog/manifest.json': manifest,
        'changelog/glyph-atlas/en.json': shard,
      },
      {
        'e75fdfb0-fbeb-435b-8762-7b009c718a28': {
          id: 'e75fdfb0-fbeb-435b-8762-7b009c718a28',
          name: 'Syzygy',
          image: '/api/avatars/e75fdfb0-fbeb-435b-8762-7b009c718a28/abcdef0123456789.webp',
          isAnonymous: 0,
        },
      },
    );

    // Filter by alias "クリス" matches canonical Syzygy across both entries
    const byAlias = await queryChangelog(env, new URL('https://glyphatlas.org/api/changelog?project=glyph-atlas&credit=%E3%82%AF%E3%83%AA%E3%82%B9'));
    expect(byAlias.total_matched).toBe(2);
    expect(byAlias.totals.credits).toBe(3); // Syzygy, Misura, @GengoJiro (no duplicates, no prose)
    const syz = byAlias.top_credits.find((c) => c.name === 'Syzygy');
    expect(syz?.count).toBe(2);
    expect(syz?.image).toBe('/api/avatars/e75fdfb0-fbeb-435b-8762-7b009c718a28/abcdef0123456789.webp');
    const misura = byAlias.top_credits.find((c) => c.name === 'Misura');
    expect(misura?.count).toBe(2);
    expect(misura?.image).toBeNull();
    const gengo = byAlias.top_credits.find((c) => c.name === 'GengoJiro');
    expect(gengo?.image).toBe('https://avatars.githubusercontent.com/GengoJiro?s=64');

    // Filter by month preserves full months list while slicing entries to that month
    const byMonth = await queryChangelog(env, new URL('https://glyphatlas.org/api/changelog?project=glyph-atlas&month=2026-11'));
    expect(byMonth.month).toBe('2026-11');
    expect(byMonth.months).toEqual([
      { month: '2026-12', count: 1 },
      { month: '2026-11', count: 1 },
    ]);
    expect(byMonth.total_matched).toBe(1);
    expect(byMonth.entries[0].id).toBe('glyph-atlas#2150');
  });
});

describe('canonicalizeCredit and normalizeEntryCredits', () => {
  test('merges aliases and drops maintainer & prose noise', () => {
    expect(canonicalizeCredit({ name: 'まくぽり', kind: 'community' })).toBeNull();
    expect(canonicalizeCredit({ name: 'holding institutions', kind: 'community' })).toBeNull();
    expect(canonicalizeCredit({ name: 'unpublished', kind: 'community' })).toBeNull();
    expect(canonicalizeCredit({ name: '2026-11-15', kind: 'community' })).toBeNull();
    expect(canonicalizeCredit({ name: 'another source', kind: 'community' })).toBeNull();
    expect(canonicalizeCredit({ name: '@KanazawaKureha', kind: 'github' })?.name).toBe('金沢呉羽');
    expect(canonicalizeCredit({ name: '@GengoJiro', kind: 'github' })?.user).toBe('73e1f823-cc51-449c-a196-dd28186a9fee');
    expect(canonicalizeCredit({ name: '千千結', kind: 'community' })?.name).toBe('千千结');
    const normalized = normalizeEntryCredits([{
      ...sampleEntries[0],
      credits: [
        { name: '千千結', kind: 'community' },
        { name: '@qqj-jj', kind: 'github' },
      ],
    }]);
    expect(normalized[0].credits.length).toBe(1);
    expect(normalized[0].credits[0].name).toBe('千千结');

    const uncatalogued = normalizeEntryCredits([{
      ...sampleEntries[0],
      credits: [
        { name: 'porges', kind: 'community' },
        { name: '@porges', kind: 'github', href: 'https://github.com/porges' },
      ],
    }]);
    expect(uncatalogued[0].credits.length).toBe(1);
    expect(uncatalogued[0].credits[0].name).toBe('@porges');
    expect(uncatalogued[0].credits[0].kind).toBe('github');
  });
});
