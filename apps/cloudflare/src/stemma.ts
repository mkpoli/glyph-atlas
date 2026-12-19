// /stemma's data, rebuilt daily from the atlas by .github/workflows/stemma.yml into R2 `stemma/edition-stemma.json`.
import { StorageUnavailable } from './busy';

export const STEMMA_PATH = '/atlas/stemma/editions.json';
const KEY = 'stemma/edition-stemma.json';
const EDGE = 'https://glyphatlas.org/_stemma/edition-stemma.json';
const EDGE_SECONDS = 600; // a new build reaches readers within ten minutes

type Edge = { match(request: Request): Promise<Response | undefined>; put(request: Request, response: Response): Promise<void> };
const edgeCache = (): Edge | null => (typeof caches === 'undefined' ? null : (caches as unknown as { default: Edge }).default);

function etagMatches(header: string | null, etag: string): boolean {
  if (!header) return false;
  const bare = etag.replace(/^W\//, '');
  return header.split(',').some(tag => tag.trim() === '*' || tag.trim().replace(/^W\//, '') === bare);
}

export async function stemmaRoute(env: Env, request: Request, path: string): Promise<Response | null> {
  if (path !== STEMMA_PATH) return null;
  const head = request.method === 'HEAD';
  const edge = edgeCache();
  let cached = await edge?.match(new Request(EDGE)).catch(() => undefined);
  if (!cached) {
    let object: R2ObjectBody | null;
    try {
      object = await env.MEDIA.get(KEY);
    } catch (error) {
      throw new StorageUnavailable(`${KEY} could not be read`, { cause: error });
    }
    if (!object) {
      return Response.json({ detail: 'The edition stemma has not been built yet.' }, {
        status: 404,
        headers: { 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' },
      });
    }
    cached = new Response(await object.arrayBuffer(), {
      headers: {
        'content-type': 'application/json; charset=utf-8',
        etag: object.httpEtag,
        'last-modified': object.uploaded.toUTCString(),
        'cache-control': `public, max-age=${EDGE_SECONDS}`,
      },
    });
    await edge?.put(new Request(EDGE), cached.clone()).catch(() => {});
  }
  const etag = cached.headers.get('etag') ?? '';
  const headers = {
    'content-type': 'application/json; charset=utf-8',
    etag,
    'last-modified': cached.headers.get('last-modified') ?? '',
    'cache-control': `public, max-age=${EDGE_SECONDS}, stale-while-revalidate=86400`,
    'x-content-type-options': 'nosniff',
  };
  if (etagMatches(request.headers.get('if-none-match'), etag)) return new Response(null, { status: 304, headers });
  return new Response(head ? null : cached.body, { headers });
}
