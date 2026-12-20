import { describe, expect, it } from 'bun:test';
import { STEMMA_PATH, stemmaRoute } from './stemma';

function fakeEnv(objects: Record<string, string>) {
  const make = (key: string) => {
    const val = objects[key];
    if (val === undefined) return null;
    const bytes = new TextEncoder().encode(val);
    return {
      size: bytes.byteLength,
      httpEtag: `"etag-${key}"`,
      uploaded: new Date('2026-12-19T00:00:00Z'),
      body: new ReadableStream({ start(c) { c.enqueue(bytes); c.close() } }),
    };
  };
  const reads = { count: 0 };
  const env = { MEDIA: { get: async (key: string) => { reads.count++; const o = make(key); return o && { ...o, arrayBuffer: () => new Response(o.body).arrayBuffer() } } } } as unknown as Env;
  return Object.assign(env, { reads });
}

const req = (headers: Record<string, string> = {}) => new Request(`https://glyphatlas.org${STEMMA_PATH}`, { headers });

describe('stemmaRoute', () => {
  it('serves the built stemma from R2', async () => {
    const res = await stemmaRoute(fakeEnv({ 'stemma/edition-stemma.json': '{"stage1":{}}' }), req(), STEMMA_PATH);
    expect(res!.status).toBe(200);
    expect(res!.headers.get('etag')).toBe('"etag-stemma/edition-stemma.json"');
    expect(res!.headers.get('last-modified')).toBe('Sat, 19 Dec 2026 00:00:00 GMT');
    expect(await res!.json()).toEqual({ stage1: {} });
  });

  it('answers 304 to a matching etag', async () => {
    const env = fakeEnv({ 'stemma/edition-stemma.json': '{}' });
    const res = await stemmaRoute(env, req({ 'if-none-match': '"etag-stemma/edition-stemma.json"' }), STEMMA_PATH);
    expect(res!.status).toBe(304);
  });

  it('matches weak and listed etags', async () => {
    const env = fakeEnv({ 'stemma/edition-stemma.json': '{}' });
    const res = await stemmaRoute(env, req({ 'if-none-match': 'W/"x", W/"etag-stemma/edition-stemma.json"' }), STEMMA_PATH);
    expect(res!.status).toBe(304);
  });

  it('serves per-edition headword streams from R2', async () => {
    const path = '/atlas/stemma/editions/guangyun-naj.json';
    const env = fakeEnv({ 'stemma/editions/guangyun-naj.json': '{"edition":"guangyun-naj","heads":[]}' });
    const res = await stemmaRoute(env, new Request(`https://glyphatlas.org${path}`), path);
    expect(res!.status).toBe(200);
    expect(await res!.json()).toEqual({ edition: 'guangyun-naj', heads: [] });
    expect((await stemmaRoute(fakeEnv({}), new Request(`https://glyphatlas.org${path}`), path))!.status).toBe(404);
    expect(await stemmaRoute(env, new Request('https://glyphatlas.org/atlas/stemma/editions/../secret.json'), '/atlas/stemma/editions/../secret.json')).toBeNull();
  });

  it('answers 404 before the first build and ignores other paths', async () => {
    expect((await stemmaRoute(fakeEnv({}), req(), STEMMA_PATH))!.status).toBe(404);
    expect(await stemmaRoute(fakeEnv({}), req(), '/atlas/stemma/other.json')).toBeNull();
  });
});
