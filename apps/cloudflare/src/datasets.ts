// Open training dataset releases stored in R2 under `datasets/` and served at `/atlas/datasets/`.
// `datasets/index.json` lists published scripts and their latest version; versioned release files
// under `datasets/<script>/<version>/` are immutable.
import { StorageUnavailable } from './busy';
import { OPEN } from './open';

const SCRIPT = /^[a-z][a-z0-9-]{0,31}$/;
const VERSION = /^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:-[a-z0-9]{1,16})?$/;
const FILE = /^(?:[a-z0-9-]+\.tar\.gz|data\/train-[0-9]{5}-of-[0-9]{5}\.parquet|manifest\.json|README\.md|ATTRIBUTION\.md|LICENSE-DATA)$/;

function contentType(file: string): string {
  if (file.endsWith('.tar.gz')) return 'application/gzip';
  if (file.endsWith('.parquet')) return 'application/vnd.apache.parquet';
  if (file.endsWith('.json')) return 'application/json; charset=utf-8';
  if (file.endsWith('.md')) return 'text/markdown; charset=utf-8';
  return 'text/plain; charset=utf-8';
}

function isDownload(file: string): boolean {
  return file.endsWith('.tar.gz') || file.endsWith('.parquet');
}

export async function datasetsRoute(env: Env, request: Request, path: string): Promise<Response | null> {
  if (path !== '/atlas/datasets' && !path.startsWith('/atlas/datasets/')) return null;
  const head = request.method === 'HEAD';

  if (path === '/atlas/datasets' || path === '/atlas/datasets/' || path === '/atlas/datasets/index.json') {
    let object: R2ObjectBody | R2Object | null;
    try {
      object = head ? await env.MEDIA.head('datasets/index.json') : await env.MEDIA.get('datasets/index.json');
    } catch (error) {
      throw new StorageUnavailable('datasets/index.json could not be read', { cause: error });
    }
    if (!object) {
      const empty = JSON.stringify({ schema_version: 1, updated_at: null, datasets: {} });
      return new Response(head ? null : empty, {
        status: 200,
        headers: {
          ...OPEN,
          'content-type': 'application/json; charset=utf-8',
          'cache-control': 'public, max-age=300',
          'x-content-type-options': 'nosniff',
        },
      });
    }
    return new Response(head ? null : (object as R2ObjectBody).body, {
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
  }

  const rest = path.slice('/atlas/datasets/'.length);
  const parts = rest.split('/');
  if (parts.length < 3) return null;
  const [script, version, ...fileParts] = parts;
  const file = fileParts.join('/');
  if (!SCRIPT.test(script) || !VERSION.test(version) || !FILE.test(file)) return null;

  const key = `datasets/${script}/${version}/${file}`;
  let object: R2ObjectBody | R2Object | null;
  try {
    object = head ? await env.MEDIA.head(key) : await env.MEDIA.get(key);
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
    'content-length': String(object.size),
    etag: object.httpEtag,
    'cache-control': 'public, max-age=31536000, immutable',
    'x-content-type-options': 'nosniff',
  };
  if (isDownload(file)) {
    const basename = file.split('/').pop()!;
    headers['content-disposition'] = `attachment; filename="${basename}"`;
  }
  return new Response(head ? null : (object as R2ObjectBody).body, { status: 200, headers });
}
