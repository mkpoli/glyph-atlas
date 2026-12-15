import { describe, expect, test } from 'bun:test';
import { filterChangelogEntries, queryChangelog, resolveChangelogLang, type ChangelogEntry, type ChangelogManifest, type ChangelogShard } from './changelog';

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

function fakeEnv(objects: Record<string, unknown>): Env {
  return {
    MEDIA: {
      async get(key: string) {
        if (!(key in objects)) return null;
        const val = objects[key];
        return { async json() { return val; } };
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

    const byQuery = filterChangelogEntries(sampleEntries, {
      kinds: null, includeInternal: false, source: null, credit: null, q: '#2186',
    });
    expect(byQuery.map((e) => e.id)).toEqual(['glyph-atlas#2186']);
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
        totals: { all: 3, user_visible: 2, internal: 1, prs: 2, pre_pr: 1, credits: 2 },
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
  });
});
