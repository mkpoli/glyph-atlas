// /stemma's data, rebuilt daily from the atlas by .github/workflows/stemma.yml into R2 `stemma/edition-stemma.json`.
import { StorageUnavailable } from './busy';

export const STEMMA_PATH = '/atlas/stemma/editions.json';
const KEY = 'stemma/edition-stemma.json';

export async function stemmaRoute(env: Env, request: Request, path: string): Promise<Response | null> {
  if (path !== STEMMA_PATH) return null;
  const head = request.method === 'HEAD';
  let object: R2ObjectBody | R2Object | null;
  try {
    object = head ? await env.MEDIA.head(KEY) : await env.MEDIA.get(KEY);
  } catch (error) {
    throw new StorageUnavailable(`${KEY} could not be read`, { cause: error });
  }
  if (!object) {
    return Response.json({ detail: 'The edition stemma has not been built yet.' }, {
      status: 404,
      headers: { 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' },
    });
  }
  const headers = {
    'content-type': 'application/json; charset=utf-8',
    etag: object.httpEtag,
    'last-modified': object.uploaded.toUTCString(),
    'cache-control': 'public, max-age=600, stale-while-revalidate=86400',
    'x-content-type-options': 'nosniff',
  };
  if (request.headers.get('if-none-match') === object.httpEtag) return new Response(null, { status: 304, headers });
  return new Response(head ? null : (object as R2ObjectBody).body, {
    headers: { ...headers, 'content-length': String(object.size) },
  });
}
