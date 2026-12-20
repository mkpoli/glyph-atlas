import { describe, expect, it } from 'bun:test';
import { drawingFile } from './drawings';

const name = `${'ab'.repeat(32)}.svg`, svg = '<svg xmlns="http://www.w3.org/2000/svg"/>';
const env = { MEDIA: { async get(key: string) {
  if (key !== `ids/${name}`) return null;
  const bytes = new TextEncoder().encode(svg);
  return { body: new Response(bytes).body!, size: bytes.length, httpEtag: '"e"' };
} } } as any;

describe('drawingFile', () => {
  it('serves a stored drawing as an SVG that runs nothing', async () => {
    const response = (await drawingFile(env, name))!;
    expect(await response.text()).toBe(svg);
    expect(response.headers.get('content-type')).toBe('image/svg+xml');
    expect(response.headers.get('content-security-policy')).toContain("default-src 'none'");
  });
  it('answers a sequence not drawn yet as missing for a while, 204 for optional probes, and nothing for a name that is not a key', async () => {
    const missing = (await drawingFile(env, `${'cd'.repeat(32)}.svg`))!;
    expect(missing.status).toBe(404);
    expect(missing.headers.get('cache-control')).toBe('public, max-age=300');
    const optionalMissing = (await drawingFile(env, `${'cd'.repeat(32)}.svg`, new Request(`https://glyphatlas.org/atlas/ids/${'cd'.repeat(32)}.svg?optional=1`)))!;
    expect(optionalMissing.status).toBe(204);
    expect(optionalMissing.headers.get('cache-control')).toBe('public, max-age=300');
    const optionalFound = (await drawingFile(env, name, new Request(`https://glyphatlas.org/atlas/ids/${name}?optional=1`)))!;
    expect(optionalFound.status).toBe(200);
    expect(await optionalFound.text()).toBe(svg);
    for (const bad of ['../x.svg', 'AB.svg', `${'ab'.repeat(32)}.png`, `ids/${name}`]) expect(await drawingFile(env, bad)).toBeNull();
  });
});
