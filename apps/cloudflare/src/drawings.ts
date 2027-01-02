// Drawings of forms named by an ideographic description sequence, made by the composer when the site
// is built and stored in R2 as `ids/<sha256 of the sequence's composed form>.svg` (`loadDrawing` in the
// review app). A sequence keeps its key when the composer redraws it, so a drawing is cached for a day
// rather than for good, and a sequence not drawn yet is answered as missing for five minutes.
import { edgeCopy } from './edgeCopy';

const FILE = /^[0-9a-f]{64}\.svg$/;
const HEADERS = { 'content-type': 'image/svg+xml', 'cache-control': 'public, max-age=86400',
  'x-content-type-options': 'nosniff', 'content-security-policy': "default-src 'none'; style-src 'unsafe-inline'" };

/** The drawing stored under `ids/<name>`, a 404 (or 204 when `?optional=1`) when nothing is drawn, or null when the name is malformed. */
export async function drawingFile(env: Env, name: string, request?: Request, ctx?: ExecutionContext): Promise<Response | null> {
  if (!FILE.test(name)) return null;
  const url = request ? new URL(request.url) : null;
  const optional = url?.searchParams.get('optional') === '1';
  const cache = request && typeof caches !== 'undefined' ? (caches as any).default as Cache : null;
  const key = url ? new Request(new URL(url.pathname + (optional ? '?optional=1' : ''), url)) : null;
  const hit = cache && key ? await cache.match(key) : undefined;
  if (hit) return hit;
  const object = await env.MEDIA.get(`ids/${name}`);
  const response = object ? new Response(object.body, { headers: { ...HEADERS, 'content-length': String(object.size), etag: object.httpEtag } })
    : optional ? new Response(null, { status: 204, headers: { 'cache-control': 'public, max-age=300' } })
    : Response.json({ detail: 'No drawing of this sequence.' }, { status: 404, headers: { 'cache-control': 'public, max-age=300' } });
  if (cache && key && ctx) ctx.waitUntil(cache.put(key, edgeCopy(response)));
  return response;
}
