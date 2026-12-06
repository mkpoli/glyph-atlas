// Same-origin proxy for the han2ids int8 ONNX browser model files served at ids.mkpo.li/ocr/models/.
// Keeps model weights out of Glyph Atlas's own bundle while letting crop detection fetch them cleanly.

const ALLOWED = new Set(['itos.json', 'encoder-int8.onnx', 'decoder-int8.onnx']);
const UPSTREAM = 'https://ids.mkpo.li/ocr/models/';
const CACHE_CONTROL = 'public, max-age=86400';

export async function han2idsModelFile(
  name: string,
  request: Request,
  ctx?: ExecutionContext,
  fetcher: typeof fetch = fetch,
): Promise<Response | null> {
  if (!ALLOWED.has(name)) return null;
  const cache = typeof caches !== 'undefined' ? caches.default : null;
  const cacheKey = new Request(new URL(`/atlas/han2ids/models/${name}`, request.url).href, { method: 'GET' });
  if (cache && request.method === 'GET') {
    const hit = await cache.match(cacheKey);
    if (hit) return hit;
  }
  const upstream = await fetcher(UPSTREAM + name, { method: request.method === 'HEAD' ? 'HEAD' : 'GET' });
  if (!upstream.ok) return null;
  const headers = new Headers();
  headers.set('content-type', name.endsWith('.json') ? 'application/json; charset=utf-8' : 'application/octet-stream');
  const len = upstream.headers.get('content-length');
  if (len) headers.set('content-length', len);
  headers.set('cache-control', CACHE_CONTROL);
  const response = new Response(request.method === 'HEAD' ? null : upstream.body, { status: 200, headers });
  if (cache && ctx && request.method === 'GET') {
    ctx.waitUntil(cache.put(cacheKey, response.clone()));
  }
  return response;
}
