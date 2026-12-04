import { describe, expect, it } from 'bun:test';
import { datasetsRoute } from './datasets';
import { opened } from './open';

function fakeEnv(objects: Record<string, string | Uint8Array>) {
  const make = (key: string) => {
    const val = objects[key];
    if (val === undefined) return null;
    const bytes = typeof val === 'string' ? new TextEncoder().encode(val) : val;
    return {
      size: bytes.byteLength,
      httpEtag: `"etag-${key}"`,
      body: new ReadableStream({
        start(c) {
          c.enqueue(bytes);
          c.close();
        },
      }),
    };
  };
  return {
    MEDIA: {
      async get(key: string) {
        return make(key);
      },
      async head(key: string) {
        const obj = make(key);
        return obj ? { size: obj.size, httpEtag: obj.httpEtag } : null;
      },
    },
  } as unknown as Env;
}

describe('datasetsRoute', () => {
  it('marks /atlas/datasets routes as CORS-open', () => {
    expect(opened('/atlas/datasets')).toBe(true);
    expect(opened('/atlas/datasets/index.json')).toBe(true);
    expect(opened('/atlas/datasets/tangut/2026-12-03/manifest.json')).toBe(true);
  });

  it('returns an empty index when datasets/index.json is absent', async () => {
    const env = fakeEnv({});
    const res = await datasetsRoute(env, new Request('https://glyphatlas.org/atlas/datasets'), '/atlas/datasets');
    expect(res?.status).toBe(200);
    expect(res?.headers.get('access-control-allow-origin')).toBe('*');
    expect(await res?.json()).toEqual({ schema_version: 1, updated_at: null, datasets: {} });
  });

  it('serves index.json and immutable release files with download headers', async () => {
    const env = fakeEnv({
      'datasets/index.json': JSON.stringify({ schema_version: 1, updated_at: '2026-12-03T00:00:00Z', datasets: { tangut: { latest: '2026-12-03' } } }),
      'datasets/tangut/2026-12-03/tangut-2026-12-03.tar.gz': new Uint8Array([1, 2, 3, 4]),
      'datasets/tangut/2026-12-03/data/train-00000-of-00001.parquet': new Uint8Array([5, 6]),
      'datasets/tangut/2026-12-03/manifest.json': '{"script":"tangut"}',
    });

    const idx = await datasetsRoute(env, new Request('https://glyphatlas.org/atlas/datasets/index.json'), '/atlas/datasets/index.json');
    expect(idx?.status).toBe(200);
    expect((await idx?.json() as any).datasets.tangut.latest).toBe('2026-12-03');

    const tar = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/tangut/2026-12-03/tangut-2026-12-03.tar.gz'),
      '/atlas/datasets/tangut/2026-12-03/tangut-2026-12-03.tar.gz',
    );
    expect(tar?.status).toBe(200);
    expect(tar?.headers.get('content-type')).toBe('application/gzip');
    expect(tar?.headers.get('content-disposition')).toBe('attachment; filename="tangut-2026-12-03.tar.gz"');
    expect(tar?.headers.get('cache-control')).toContain('immutable');
    expect(new Uint8Array(await tar!.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]));

    const pq = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/tangut/2026-12-03/data/train-00000-of-00001.parquet', { method: 'HEAD' }),
      '/atlas/datasets/tangut/2026-12-03/data/train-00000-of-00001.parquet',
    );
    expect(pq?.status).toBe(200);
    expect(pq?.headers.get('content-type')).toBe('application/vnd.apache.parquet');
    expect(pq?.headers.get('content-length')).toBe('2');
    expect(await pq?.text()).toBe('');
  });

  it('rejects invalid paths and returns 404 for missing release files', async () => {
    const env = fakeEnv({});
    const bad = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/tangut/2026-12-03/../../secret'),
      '/atlas/datasets/tangut/2026-12-03/../../secret',
    );
    expect(bad).toBeNull();

    const missing = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/tangut/2026-12-03/manifest.json'),
      '/atlas/datasets/tangut/2026-12-03/manifest.json',
    );
    expect(missing?.status).toBe(404);
  });
});
