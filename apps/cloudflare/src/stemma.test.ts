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
  return { MEDIA: { get: async (key: string) => make(key), head: async (key: string) => make(key) } } as unknown as Env;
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

  it('answers 404 before the first build and ignores other paths', async () => {
    expect((await stemmaRoute(fakeEnv({}), req(), STEMMA_PATH))!.status).toBe(404);
    expect(await stemmaRoute(fakeEnv({}), req(), '/atlas/stemma/other.json')).toBeNull();
  });
});
