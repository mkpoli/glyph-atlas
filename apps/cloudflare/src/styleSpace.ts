// /style-space's data: 3D UMAP coordinates, metadata, and WebP glyph sprite sheets built by
// glyph-style and uploaded to R2 under `style-space/<version>/`. Each version is immutable so
// meta.json, points.bin, and sprite sheets can never mix across rebuilds.
import { StorageUnavailable } from './busy';
import { STYLE_SPACE_VERSIONS } from './styleSpaceVersion';

export const STYLE_SPACE_PREFIX = '/atlas/style-space/';
const FILE = /^(?:meta\.json|points\.bin|sheets\/sheet_\d{2,3}\.webp)$/;
const TYPES: Record<string, string> = {
  json: 'application/json; charset=utf-8',
  bin: 'application/octet-stream',
  webp: 'image/webp',
};
const EDGE_ORIGIN = 'https://glyphatlas.org/_style-space/';
const IMMUTABLE_CACHE = 'public, max-age=31536000, immutable';

type Edge = {
  match(request: Request): Promise<Response | undefined>;
  put(request: Request, response: Response): Promise<void>;
};
const edgeCache = (): Edge | null =>
  typeof caches === 'undefined' ? null : (caches as unknown as { default: Edge }).default;

function etagMatches(header: string | null, etag: string): boolean {
  if (!header) return false;
  const bare = etag.replace(/^W\//, '');
  return header.split(',').some(tag => tag.trim() === '*' || tag.trim().replace(/^W\//, '') === bare);
}

export async function styleSpaceRoute(
  env: Env,
  request: Request,
  path: string,
  ctx?: ExecutionContext,
  versions: readonly string[] = STYLE_SPACE_VERSIONS,
): Promise<Response | null> {
  if (!path.startsWith(STYLE_SPACE_PREFIX)) return null;
  if (request.method !== 'GET' && request.method !== 'HEAD') return null;

  const rest = path.slice(STYLE_SPACE_PREFIX.length);
  const slash = rest.indexOf('/');
  if (slash < 0) return null;
  const version = rest.slice(0, slash);
  const file = rest.slice(slash + 1);
  if (!versions.includes(version) || !FILE.test(file)) return null;

  const key = `style-space/${version}/${file}`;
  const head = request.method === 'HEAD';
  const contentType = TYPES[file.split('.').pop()!] ?? 'application/octet-stream';
  const edge = edgeCache();
  const edgeKey = new Request(EDGE_ORIGIN + key);

  let cached = await edge?.match(edgeKey).catch(() => undefined);
  if (!cached) {
    let object: R2ObjectBody | null;
    try {
      object = await env.MEDIA.get(key);
    } catch (error) {
      throw new StorageUnavailable(`${key} could not be read`, { cause: error });
    }
    if (!object) {
      return Response.json(
        { detail: 'The style space data has not been published yet.' },
        {
          status: 404,
          headers: { 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' },
        },
      );
    }
    cached = new Response(object.body, {
      headers: {
        'content-type': contentType,
        'content-length': String(object.size),
        etag: object.httpEtag,
        'last-modified': object.uploaded.toUTCString(),
        'cache-control': IMMUTABLE_CACHE,
      },
    });
    if (edge && ctx) ctx.waitUntil(edge.put(edgeKey, cached.clone()).catch(() => {}));
  }

  const etag = cached.headers.get('etag') ?? '';
  const headers: Record<string, string> = {
    'content-type': contentType,
    etag,
    'last-modified': cached.headers.get('last-modified') ?? '',
    'cache-control': IMMUTABLE_CACHE,
    'x-content-type-options': 'nosniff',
  };
  const contentLength = cached.headers.get('content-length');
  if (contentLength) headers['content-length'] = contentLength;

  if (etagMatches(request.headers.get('if-none-match'), etag)) {
    cached.body?.cancel().catch(() => {});
    return new Response(null, { status: 304, headers });
  }
  if (head) {
    cached.body?.cancel().catch(() => {});
    return new Response(null, { headers });
  }
  return new Response(cached.body, { headers });
}
