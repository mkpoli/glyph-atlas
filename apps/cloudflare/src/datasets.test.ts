import { describe, expect, it } from 'bun:test';
import { datasetsRoute } from './datasets';
import { opened } from './open';

function fakeEnv(objects: Record<string, string | Uint8Array>) {
  const make = (key: string, range?: { offset: number; length: number }) => {
    const val = objects[key];
    if (val === undefined) return null;
    const bytes = typeof val === 'string' ? new TextEncoder().encode(val) : val;
    const slice = range ? bytes.subarray(range.offset, range.offset + range.length) : bytes;
    return {
      size: bytes.byteLength,
      httpEtag: `"etag-${key}"`,
      body: new ReadableStream({
        start(c) {
          c.enqueue(slice);
          c.close();
        },
      }),
    };
  };
  return {
    MEDIA: {
      async get(key: string, opts?: { range?: { offset: number; length: number } }) {
        return make(key, opts?.range);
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

  it('serves full-atlas tsv.gz and top-level parquet files with HTTP Range (206 / 416) support', async () => {
    const env = fakeEnv({
      'datasets/atlas/2026-12-07/atlas-index-2026-12-07.tsv.gz': new Uint8Array([10, 20, 30, 40, 50]),
      'datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet': new Uint8Array([0, 1, 2, 3, 4, 5, 6, 7]),
    });

    const tsv = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.tsv.gz'),
      '/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.tsv.gz',
    );
    expect(tsv?.status).toBe(200);
    expect(tsv?.headers.get('content-type')).toBe('application/gzip');
    expect(tsv?.headers.get('accept-ranges')).toBe('bytes');
    expect(tsv?.headers.get('content-disposition')).toBe('attachment; filename="atlas-index-2026-12-07.tsv.gz"');

    const partial = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet', {
        headers: { range: 'bytes=2-5' },
      }),
      '/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet',
    );
    expect(partial?.status).toBe(206);
    expect(partial?.headers.get('content-range')).toBe('bytes 2-5/8');
    expect(partial?.headers.get('content-length')).toBe('4');
    expect(new Uint8Array(await partial!.arrayBuffer())).toEqual(new Uint8Array([2, 3, 4, 5]));

    const suffix = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet', {
        headers: { range: 'bytes=-3' },
      }),
      '/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet',
    );
    expect(suffix?.status).toBe(206);
    expect(suffix?.headers.get('content-range')).toBe('bytes 5-7/8');
    expect(new Uint8Array(await suffix!.arrayBuffer())).toEqual(new Uint8Array([5, 6, 7]));

    const badRange = await datasetsRoute(
      env,
      new Request('https://glyphatlas.org/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet', {
        headers: { range: 'bytes=99-120' },
      }),
      '/atlas/datasets/atlas/2026-12-07/atlas-index-2026-12-07.parquet',
    );
    expect(badRange?.status).toBe(416);
    expect(badRange?.headers.get('content-range')).toBe('bytes */8');
  });
});
