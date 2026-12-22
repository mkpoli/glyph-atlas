import { describe, expect, it } from 'bun:test';
import { STYLE_SPACE_PREFIX, styleSpaceRoute } from './styleSpace';

function fakeEnv(objects: Record<string, string | Uint8Array>) {
  const make = (key: string) => {
    const val = objects[key];
    if (val === undefined) return null;
    const bytes = typeof val === 'string' ? new TextEncoder().encode(val) : val;
    return {
      size: bytes.byteLength,
      httpEtag: `"etag-${key}"`,
      uploaded: new Date('2026-12-20T03:50:00Z'),
      body: new ReadableStream({
        start(c) {
          c.enqueue(bytes);
          c.close();
        },
      }),
    };
  };
  return {
    MEDIA: { get: async (key: string) => make(key) },
  } as unknown as Env;
}

const req = (path: string, init: RequestInit = {}) => new Request(`https://glyphatlas.org${path}`, init);

describe('styleSpaceRoute', () => {
  it('serves meta.json, points.bin, and sprite sheets from R2', async () => {
    const env = fakeEnv({
      'style-space/meta.json': '{"meta":{"count":1}}',
      'style-space/points.bin': new Uint8Array([1, 2, 3, 4]),
      'style-space/sheets/sheet_00.webp': new Uint8Array([82, 73, 70, 70]),
    });

    const meta = await styleSpaceRoute(env, req(`${STYLE_SPACE_PREFIX}meta.json`), `${STYLE_SPACE_PREFIX}meta.json`);
    expect(meta!.status).toBe(200);
    expect(meta!.headers.get('content-type')).toBe('application/json; charset=utf-8');
    expect(await meta!.json()).toEqual({ meta: { count: 1 } });

    const bin = await styleSpaceRoute(env, req(`${STYLE_SPACE_PREFIX}points.bin`), `${STYLE_SPACE_PREFIX}points.bin`);
    expect(bin!.status).toBe(200);
    expect(bin!.headers.get('content-type')).toBe('application/octet-stream');
    expect(new Uint8Array(await bin!.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]));

    const sheet = await styleSpaceRoute(
      env,
      req(`${STYLE_SPACE_PREFIX}sheets/sheet_00.webp`),
      `${STYLE_SPACE_PREFIX}sheets/sheet_00.webp`,
    );
    expect(sheet!.status).toBe(200);
    expect(sheet!.headers.get('content-type')).toBe('image/webp');
    expect(sheet!.headers.get('etag')).toBe('"etag-style-space/sheets/sheet_00.webp"');
  });

  it('answers 304 to a matching etag and supports HEAD', async () => {
    const env = fakeEnv({ 'style-space/meta.json': '{}' });
    const path = `${STYLE_SPACE_PREFIX}meta.json`;
    const notModified = await styleSpaceRoute(
      env,
      req(path, { headers: { 'if-none-match': 'W/"etag-style-space/meta.json"' } }),
      path,
    );
    expect(notModified!.status).toBe(304);

    const head = await styleSpaceRoute(env, req(path, { method: 'HEAD' }), path);
    expect(head!.status).toBe(200);
    expect(await head!.text()).toBe('');
  });

  it('answers 404 when missing and rejects invalid or traversal paths', async () => {
    const env = fakeEnv({ 'style-space/meta.json': '{}' });
    const missing = await styleSpaceRoute(env, req(`${STYLE_SPACE_PREFIX}points.bin`), `${STYLE_SPACE_PREFIX}points.bin`);
    expect(missing!.status).toBe(404);

    expect(await styleSpaceRoute(env, req('/atlas/style-space/../secret.json'), '/atlas/style-space/../secret.json')).toBeNull();
    expect(await styleSpaceRoute(env, req('/atlas/style-space/index.html'), '/atlas/style-space/index.html')).toBeNull();
    expect(await styleSpaceRoute(env, req('/atlas/other/meta.json'), '/atlas/other/meta.json')).toBeNull();
  });
});
