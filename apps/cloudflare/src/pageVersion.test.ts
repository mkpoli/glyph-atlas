import { expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { pageVersion } from './pageVersion';

const site = (gen: number, pub: string, corpus: Record<string, number>) => ({
  CATALOGUE_LAG: '0',
  ATLAS: { prepare: () => ({ first: async () => ({ gen, import: 1 }) }) },
  MEDIA: { get: async (key: string) => new Response(gzipSync(JSON.stringify(key === 'v3/pointer.json' ? { pub, through_gen: 0 } : corpus))) },
}) as unknown as Env;

it('moves with the pointer and, for the book list, with the corpus index', async () => {
  const clock = Date.now; let now = clock();
  Date.now = () => now;
  const at = (env: Env, path: string) => { now += 120_000; return pageVersion(env, path); };
  try {
    const before = await at(site(2, 'p1', { a: 1 }), '/books');
    expect(await at(site(2, 'p2', { a: 1 }), '/books')).not.toBe(before);
    expect(await at(site(2, 'p1', { a: 1, b: 4 }), '/books')).not.toBe(before);
    expect(await at(site(2, 'p1', { a: 1 }), '/books')).toBe(before);
    expect(await at(site(2, 'p1', { a: 1, b: 2 }), '/books')).not.toBe(await at(site(2, 'p1', { a: 2, b: 1 }), '/books'));
    expect(await at(site(2, 'p1', { a: 1 }), '/character/U+6F22')).toBe(await at(site(2, 'p1', { b: 9 }), '/character/U+6F22'));
  } finally { Date.now = clock; }
});
