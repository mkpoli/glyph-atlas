import { gzipSync } from 'node:zlib';
import { describe, expect, it } from 'bun:test';
import {
  corpusBookKey,
  corpusBookPages,
  corpusIndexKey,
  corpusMapKey,
  corpusPageByKey,
  corpusPageIndex,
  corpusPageShard,
} from './corpusPages';

function makeEnv(objects: Map<string, Uint8Array>): Env {
  return {
    MEDIA: {
      async get(key: string) {
        const bytes = objects.get(key);
        if (!bytes) return null;
        return { body: new Response(bytes).body };
      },
    },
  } as unknown as Env;
}

describe('corpusPages', () => {
  it('reads corpus index and preserves IIIF, hosted photo, linked image, and plain non-IIIF page entries', async () => {
    const photo = `/atlas/media/${'b'.repeat(64)}.webp`;
    const objects = new Map<string, Uint8Array>([
      [corpusIndexKey(), gzipSync(JSON.stringify({ 'nlc:demo': 3 }))],
      [corpusMapKey(corpusPageShard('nlc:demo:p2')), gzipSync(JSON.stringify({ 'nlc:demo:p2': 'nlc:demo' }))],
      [corpusBookKey('nlc:demo'), gzipSync(JSON.stringify({
        document: 'nlc:demo',
        title: 'NLC Demo',
        holder: 'NLC',
        licence: 'PD',
        pages: [
          {
            id: 'nlc:demo:p1',
            seq: 0,
            page_number: 1,
            width: 1200,
            height: 1800,
            service: 'https://iiif.example/p1',
            source_url: null,
            units: [],
          },
          {
            id: 'nlc:demo:p2',
            seq: 1,
            page_number: 2,
            width: 1200,
            height: 1800,
            service: null,
            photo,
            source_url: 'https://nlc.example/view/2',
            units: [[42, 10, 20, 30, 40, 'l1']],
            others: [[77, 50, 60, 30, 40, null]],
          },
          {
            id: 'nlc:demo:p3',
            seq: 2,
            page_number: 3,
            width: 1200,
            height: 1800,
            service: null,
            link: 'https://blob.open-guji.example/p3.png',
            source_url: null,
            units: [],
          },
        ],
      }))],
    ]);

    const env = makeEnv(objects);
    expect(await corpusPageIndex(env)).toEqual({ 'nlc:demo': 3 });

    const book = await corpusBookPages(env, 'nlc:demo');
    expect(book?.pages[0].service).toBe('https://iiif.example/p1');
    expect(book?.pages[0].photo).toBeUndefined();
    expect(book?.pages[1].service).toBeNull();
    expect(book?.pages[1].photo).toBe(photo);
    expect(book?.pages[2].service).toBeNull();
    expect(book?.pages[2].photo).toBeUndefined();
    expect(book?.pages[2].link).toBe('https://blob.open-guji.example/p3.png');

    const found = await corpusPageByKey(env, 'nlc:demo:p2');
    expect(found).not.toBeNull();
    expect(found?.page.photo).toBe(photo);
    expect(found?.page.units.map(unit => unit[0])).toEqual([42, 77]);
    expect(book?.pages[1].units.map(unit => unit[0])).toEqual([42]);
    expect(found?.previous).toBe('nlc:demo:p1');
    expect(found?.next).toBe('nlc:demo:p3');
  });

  it('rejects synthetic corpus:* page keys and book keys containing slashes', async () => {
    const env = makeEnv(new Map());
    expect(await corpusPageByKey(env, 'corpus:nlc:demo:0')).toBeNull();
    expect(await corpusBookPages(env, '../etc/passwd')).toBeNull();
  });

  it('reuses decoded corpus books across concurrent and repeated reads on the same bucket', async () => {
    let gets = 0;
    const payload = gzipSync(JSON.stringify({ document: 'nlc:cached', title: 'Cached', pages: [] }));
    const env = {
      MEDIA: {
        async get(key: string) {
          gets++;
          if (key !== corpusBookKey('nlc:cached')) return null;
          return { body: new Response(payload).body };
        },
      },
    } as unknown as Env;

    const [a, b] = await Promise.all([corpusBookPages(env, 'nlc:cached'), corpusBookPages(env, 'nlc:cached')]);
    const c = await corpusBookPages(env, 'nlc:cached');
    expect(gets).toBe(1);
    expect(a).toBe(b);
    expect(c).toBe(a);
  });

  it('does not re-cache in isolate memory when an edge hit has already reached EDGE_SECONDS Age', async () => {
    let matches = 0;
    const payload = gzipSync(JSON.stringify({ document: 'nlc:aged', title: 'Aged', pages: [] }));
    const env = { MEDIA: { async get() { return null; } } } as unknown as Env;
    const prev = globalThis.caches;
    (globalThis as unknown as { caches: unknown }).caches = {
      default: {
        async match() {
          matches++;
          return new Response(payload, { headers: { age: '300' } });
        },
        async put() {},
      },
    };
    try {
      await corpusBookPages(env, 'nlc:aged');
      await corpusBookPages(env, 'nlc:aged');
      expect(matches).toBe(2);
    } finally {
      (globalThis as unknown as { caches: unknown }).caches = prev;
    }
  });
});
