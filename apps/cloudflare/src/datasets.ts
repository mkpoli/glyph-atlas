// Open training dataset releases stored in R2 under `datasets/` and served at `/atlas/datasets/`.
// `datasets/index.json` lists published scripts and their latest version; versioned release files
// under `datasets/<script>/<version>/` are immutable.
import { edgeCopy } from './edgeCopy';
import { StorageUnavailable } from './busy';
import { OPEN } from './open';

const SCRIPT = /^[a-z][a-z0-9-]{0,31}$/;
const VERSION = /^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:-[a-z0-9]{1,16})?$/;
const FILE = /^(?:[a-z0-9-]+\.(?:tar\.gz|tsv\.gz|parquet)|data\/train-[0-9]{5}-of-[0-9]{5}\.parquet|manifest\.json|README\.md|ATTRIBUTION\.md|LICENSE-DATA)$/;

function contentType(file: string): string {
  if (file.endsWith('.tar.gz') || file.endsWith('.tsv.gz')) return 'application/gzip';
  if (file.endsWith('.parquet')) return 'application/vnd.apache.parquet';
  if (file.endsWith('.json')) return 'application/json; charset=utf-8';
  if (file.endsWith('.md')) return 'text/markdown; charset=utf-8';
  return 'text/plain; charset=utf-8';
}

function isDownload(file: string): boolean {
  return file.endsWith('.tar.gz') || file.endsWith('.tsv.gz') || file.endsWith('.parquet');
}

type ByteRange = { offset: number; length: number; end: number };

/** Parse a single HTTP byte range (`bytes=start-end`, `bytes=start-`, `bytes=-suffix`) against `size`.
 *  Returns `'invalid'` when unsatisfiable, or `null` when no single-range header is present. */
function parseByteRange(header: string | null, size: number): ByteRange | 'invalid' | null {
  if (!header) return null;
  const match = /^bytes=([^,]+)$/.exec(header.trim());
  if (!match) return null;
  const [rawStart, rawEnd] = match[1].split('-');
  if (rawEnd === undefined || (rawStart === '' && rawEnd === '')) return 'invalid';
  if (size <= 0) return 'invalid';
  if (rawStart === '') {
    const suffix = Number(rawEnd);
    if (!Number.isSafeInteger(suffix) || suffix <= 0) return 'invalid';
    const length = Math.min(suffix, size);
    return { offset: size - length, length, end: size - 1 };
  }
  const start = Number(rawStart);
  if (!Number.isSafeInteger(start) || start < 0 || start >= size) return 'invalid';
  const end = rawEnd === '' ? size - 1 : Math.min(Number(rawEnd), size - 1);
  if (!Number.isSafeInteger(end) || end < start) return 'invalid';
  return { offset: start, length: end - start + 1, end };
}

export async function datasetsRoute(env: Env, request: Request, path: string, ctx?: ExecutionContext): Promise<Response | null> {
  if (path !== '/atlas/datasets' && !path.startsWith('/atlas/datasets/')) return null;
  const head = request.method === 'HEAD';
  const cache = !head && typeof caches !== 'undefined' ? caches.default : null;

  if (path === '/atlas/datasets' || path === '/atlas/datasets/' || path === '/atlas/datasets/index.json') {
    const cacheKey = cache ? new Request('https://glyphatlas.org/atlas/datasets/index.json') : null;
    if (cache && cacheKey) {
      const hit = await cache.match(cacheKey).catch(() => undefined);
      if (hit) return hit;
    }
    let object: R2ObjectBody | R2Object | null;
    try {
      object = head ? await env.MEDIA.head('datasets/index.json') : await env.MEDIA.get('datasets/index.json');
    } catch (error) {
      throw new StorageUnavailable('datasets/index.json could not be read', { cause: error });
    }
    if (!object) {
      const empty = JSON.stringify({ schema_version: 1, updated_at: null, datasets: {} });
      const res = new Response(head ? null : empty, {
        status: 200,
        headers: {
          ...OPEN,
          'content-type': 'application/json; charset=utf-8',
          'cache-control': 'public, max-age=300',
          'x-content-type-options': 'nosniff',
        },
      });
      if (cache && cacheKey) {
        const put = cache.put(cacheKey, edgeCopy(res)).catch(() => {});
        if (ctx) ctx.waitUntil(put); else await put;
      }
      return res;
    }
    const res = new Response(head ? null : (object as R2ObjectBody).body, {
      status: 200,
      headers: {
        ...OPEN,
        'content-type': 'application/json; charset=utf-8',
        'content-length': String(object.size),
        etag: object.httpEtag,
        'cache-control': 'public, max-age=300',
        'x-content-type-options': 'nosniff',
      },
    });
    if (cache && cacheKey) {
      const put = cache.put(cacheKey, edgeCopy(res)).catch(() => {});
      if (ctx) ctx.waitUntil(put); else await put;
    }
    return res;
  }

  const rest = path.slice('/atlas/datasets/'.length);
  const parts = rest.split('/');
  if (parts.length < 3) return null;
  const [script, version, ...fileParts] = parts;
  const file = fileParts.join('/');
  if (!SCRIPT.test(script) || !VERSION.test(version) || !FILE.test(file)) return null;

  const key = `datasets/${script}/${version}/${file}`;
  const rangeHeader = head ? null : request.headers.get('range');
  const fileCacheKey = cache && !rangeHeader ? new Request(`https://glyphatlas.org/atlas/datasets/${script}/${version}/${file}`) : null;
  if (cache && fileCacheKey) {
    const hit = await cache.match(fileCacheKey).catch(() => undefined);
    if (hit) return hit;
  }
  let object: R2ObjectBody | R2Object | null;
  let range: ByteRange | null = null;
  try {
    if (rangeHeader) {
      const meta = await env.MEDIA.head(key);
      if (!meta) {
        return Response.json({ detail: 'No such dataset file.' }, {
          status: 404,
          headers: { ...OPEN, 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' },
        });
      }
      const parsed = parseByteRange(rangeHeader, meta.size);
      if (parsed === 'invalid') {
        return new Response(null, {
          status: 416,
          headers: { ...OPEN, 'content-range': `bytes */${meta.size}`, 'accept-ranges': 'bytes', 'x-content-type-options': 'nosniff' },
        });
      }
      range = parsed;
      object = range
        ? await env.MEDIA.get(key, { range: { offset: range.offset, length: range.length } })
        : await env.MEDIA.get(key);
    } else {
      object = head ? await env.MEDIA.head(key) : await env.MEDIA.get(key);
    }
  } catch (error) {
    throw new StorageUnavailable(`${key} could not be read`, { cause: error });
  }
  if (!object) {
    return Response.json({ detail: 'No such dataset file.' }, {
      status: 404,
      headers: { ...OPEN, 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' },
    });
  }

  const headers: Record<string, string> = {
    ...OPEN,
    'content-type': contentType(file),
    'content-length': String(range ? range.length : object.size),
    'accept-ranges': 'bytes',
    etag: object.httpEtag,
    'cache-control': 'public, max-age=31536000, immutable',
    'x-content-type-options': 'nosniff',
  };
  if (range) {
    headers['content-range'] = `bytes ${range.offset}-${range.end}/${object.size}`;
  }
  if (isDownload(file)) {
    const basename = file.split('/').pop()!;
    headers['content-disposition'] = `attachment; filename="${basename}"`;
  }
  const res = new Response(head ? null : (object as R2ObjectBody).body, { status: range ? 206 : 200, headers });
  if (cache && fileCacheKey && !range) {
    const put = cache.put(fileCacheKey, res.clone()).catch(() => {});
    if (ctx) ctx.waitUntil(put); else await put;
  }
  return res;
}
