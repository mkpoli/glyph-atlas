import { describe, expect, it } from 'bun:test';
import { STYLE_SPACE_PREFIX, styleSpaceRoute } from './styleSpace';
import { STYLE_SPACE_VERSION } from './styleSpaceVersion';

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

const V = STYLE_SPACE_VERSION;
const urlPath = (file: string, version = V) => `${STYLE_SPACE_PREFIX}${version}/${file}`;
const req = (path: string, init: RequestInit = {}) => new Request(`https://glyphatlas.org${path}`, init);

describe('styleSpaceRoute', () => {
  it('serves versioned meta.json, points.bin, and sprite sheets from R2 with immutable caching', async () => {
    const env = fakeEnv({
      [`style-space/${V}/meta.json`]: '{"meta":{"count":1}}',
      [`style-space/${V}/points.bin`]: new Uint8Array([1, 2, 3, 4]),
      [`style-space/${V}/sheets/sheet_00.webp`]: new Uint8Array([82, 73, 70, 70]),
    });

    const meta = await styleSpaceRoute(env, req(urlPath('meta.json')), urlPath('meta.json'));
    expect(meta!.status).toBe(200);
    expect(meta!.headers.get('content-type')).toBe('application/json; charset=utf-8');
    expect(meta!.headers.get('cache-control')).toBe('public, max-age=31536000, immutable');
    expect(await meta!.json()).toEqual({ meta: { count: 1 } });

    const bin = await styleSpaceRoute(env, req(urlPath('points.bin')), urlPath('points.bin'));
    expect(bin!.status).toBe(200);
    expect(bin!.headers.get('content-type')).toBe('application/octet-stream');
    expect(new Uint8Array(await bin!.arrayBuffer())).toEqual(new Uint8Array([1, 2, 3, 4]));

    const sheet = await styleSpaceRoute(
      env,
      req(urlPath('sheets/sheet_00.webp')),
      urlPath('sheets/sheet_00.webp'),
    );
    expect(sheet!.status).toBe(200);
    expect(sheet!.headers.get('content-type')).toBe('image/webp');
    expect(sheet!.headers.get('etag')).toBe(`"etag-style-space/${V}/sheets/sheet_00.webp"`);
  });

  it('answers 304 to a matching etag and supports HEAD', async () => {
    const env = fakeEnv({ [`style-space/${V}/meta.json`]: '{}' });
    const path = urlPath('meta.json');
    const notModified = await styleSpaceRoute(
      env,
      req(path, { headers: { 'if-none-match': `W/"etag-style-space/${V}/meta.json"` } }),
      path,
    );
    expect(notModified!.status).toBe(304);

    const head = await styleSpaceRoute(env, req(path, { method: 'HEAD' }), path);
    expect(head!.status).toBe(200);
    expect(await head!.text()).toBe('');
  });

  it('answers 404 when missing and rejects unversioned, unknown-version, or traversal paths', async () => {
    const env = fakeEnv({ [`style-space/${V}/meta.json`]: '{}' });
    const missing = await styleSpaceRoute(env, req(urlPath('points.bin')), urlPath('points.bin'));
    expect(missing!.status).toBe(404);

    expect(await styleSpaceRoute(env, req('/atlas/style-space/meta.json'), '/atlas/style-space/meta.json')).toBeNull();
    expect(await styleSpaceRoute(env, req(urlPath('meta.json', '000000000000')), urlPath('meta.json', '000000000000'))).toBeNull();
    expect(await styleSpaceRoute(env, req(urlPath('../secret.json')), urlPath('../secret.json'))).toBeNull();
    expect(await styleSpaceRoute(env, req(urlPath('index.html')), urlPath('index.html'))).toBeNull();
    expect(await styleSpaceRoute(env, req('/atlas/other/meta.json'), '/atlas/other/meta.json')).toBeNull();
  });
});
