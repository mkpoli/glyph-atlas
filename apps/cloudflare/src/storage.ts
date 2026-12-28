import { AwsClient } from 'aws4fetch';

// The site's files across two stores (docs/file-storage.md). A new file whose name never takes other
// contents goes to Backblaze B2; earlier ones, and every file replaced under its name, are in R2 until they
// are moved. The image packs are in both or in B2 alone, so a read asks B2 for them, then R2. Any other read
// asks R2, then B2 for a lasting name R2 lacks.
const MOVED = /^packs\//;
const LASTING = new RegExp('^(?:packs/|v3/(?:pages|pub|review-evidence)/|fonts/|avatars/|datasets/[^/]+/[^/]+/'
  + '|reverse/(?:models|runtime)/|similar/[^/]+/)');

const ORIGIN = 'https://s3.us-west-004.backblazeb2.com/glyph-atlas/';
// How long B2 may stay silent, before an answer or within one, and the pause before the one retry of a busy answer.
const SILENT_MS = 10_000, RETRY_MS = 250;
// How long the moved files are read from R2 first after B2 failed, so that an outage is not waited for in every read.
const REST_MS = 30_000;
// Up to this size a moved file, or the piece of it that was asked for, is received whole before it is given
// on, so that a transfer that breaks off is still answered from R2.
const WHOLE_BYTES = 4 << 20;
const B2_CURSOR = 'b2:';

type Keys = { B2_KEY_ID?: string; B2_APPLICATION_KEY?: string };
type Fetcher = (request: Request) => Promise<Response>;
type Store = Pick<R2Bucket, 'get' | 'head' | 'put' | 'delete' | 'list'>;

const pathOf = (key: string) => key.split('/').map(part => encodeURIComponent(part).replace(/[!'()*]/g, c => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)).join('/');
const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
const unescaped = (text: string) => text.replace(/&(?:#(\d+)|#x([\da-f]+)|(\w+));/gi, (all, dec, hex, name) =>
  dec ? String.fromCodePoint(Number(dec)) : hex ? String.fromCodePoint(parseInt(hex, 16)) : ENTITIES[name] ?? all);
const tag = (xml: string, name: string) => { const found = xml.match(new RegExp(`<${name}>([^<]*)</${name}>`)); return found ? unescaped(found[1]) : undefined };

/** `body` that fails once B2 sends nothing for `silent` ms. Only a wait on B2 counts, so a slow reader is not cut off. */
function heard(body: ReadableStream<Uint8Array>, abort: AbortController, silent: number) {
  const reader = body.getReader();
  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      let timer: ReturnType<typeof setTimeout> | null = null;
      const silence = new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error('B2 stopped partway through a file')), silent) });
      try {
        const { done, value } = await Promise.race([reader.read(), silence]);
        if (done) controller.close(); else controller.enqueue(value);
      } catch (error) {
        abort.abort(error);
        throw error;
      } finally { clearTimeout(timer); }
    },
    cancel: reason => reader.cancel(reason),
  }, { highWaterMark: 0 });
}

/** A stream of known length, which the Workers runtime needs to send one with its `content-length`. */
const sized = (body: ReadableStream | null, length: string | null) =>
  body && length && typeof FixedLengthStream !== 'undefined' ? body.pipeThrough(new FixedLengthStream(Number(length))) : body;

/** B2 through its S3 interface, answering as the R2 binding does for the calls the site makes. */
export function b2Store(id: string, secret: string, send: Fetcher = request => fetch(request), silent = SILENT_MS): Store {
  const aws = new AwsClient({ accessKeyId: id, secretAccessKey: secret, service: 's3', region: 'us-west-004' });

  async function ask(url: string, init: RequestInit): Promise<Response> {
    for (let attempt = 0; ; attempt++) {
      const abort = new AbortController();
      const timer = setTimeout(() => abort.abort(new Error('B2 did not answer in time')), silent);
      let response: Response;
      try { response = await send(await aws.sign(url, { ...init, cache: 'no-store', signal: abort.signal } as RequestInit)); }
      catch (error) {
        // A connection that broke is tried once more; a store that said nothing for the whole wait is not.
        if (attempt || abort.signal.aborted) throw error;
        continue;
      } finally { clearTimeout(timer); }
      if (response.ok || response.status === 404) return response.body
        ? new Response(heard(response.body, abort, silent), { status: response.status, headers: response.headers }) : response;
      await response.body?.cancel();
      if (attempt || response.status < 500 && response.status !== 429) throw new Error(`B2 answered ${response.status} to ${init.method}`);
      await new Promise(resolve => setTimeout(resolve, RETRY_MS));
    }
  }

  function described(key: string, response: Response) {
    const total = response.headers.get('content-range')?.match(/\/(\d+)$/)?.[1] ?? response.headers.get('content-length');
    const httpEtag = response.headers.get('etag') ?? '';
    return { key, size: Number(total), httpEtag, etag: httpEtag.replaceAll('"', ''),
      uploaded: new Date(response.headers.get('last-modified') ?? 0) };
  }

  const store = {
    async get(key: string, options?: { range?: { offset: number; length: number } }) {
      const range = options?.range;
      // The stored bytes are wanted as they are, as R2 gives them: a file stored with `Content-Encoding: gzip`
      // is asked for as `identity`, or the runtime would unpack it.
      const response = await ask(`${ORIGIN}${pathOf(key)}?response-content-encoding=identity`, { method: 'GET',
        headers: range ? { range: `bytes=${range.offset}-${range.offset + range.length - 1}` } : {} });
      if (response.status === 404) { await response.body?.cancel(); return null; }
      if (range && response.status !== 206) { await response.body?.cancel(); throw new Error('B2 ignored a byte range'); }
      let body: ReadableStream | null | undefined;
      return { ...described(key, response), get body() { return body ??= sized(response.body, response.headers.get('content-length')) }, arrayBuffer: () => response.arrayBuffer(),
        text: () => response.text(), json: () => response.json(), blob: () => response.blob() };
    },
    async head(key: string) {
      const response = await ask(ORIGIN + pathOf(key), { method: 'HEAD' });
      return response.status === 404 ? null : described(key, response);
    },
    async put(key: string, value: BodyInit, options?: { httpMetadata?: R2HTTPMetadata }) {
      const meta = options?.httpMetadata, headers: Record<string, string> = {};
      if (meta?.contentType) headers['content-type'] = meta.contentType;
      if (meta?.contentEncoding) headers['content-encoding'] = meta.contentEncoding;
      if (meta?.cacheControl) headers['cache-control'] = meta.cacheControl;
      const response = await ask(ORIGIN + pathOf(key), { method: 'PUT', body: value, headers });
      await response.body?.cancel();
      if (!response.ok) throw new Error(`B2 answered ${response.status} to PUT`);
      return { key };
    },
    async delete(keys: string | string[]) {
      for (const key of [keys].flat()) await (await ask(ORIGIN + pathOf(key), { method: 'DELETE' })).body?.cancel();
    },
    async list({ prefix = '', cursor }: { prefix?: string; cursor?: string } = {}) {
      const query = new URLSearchParams({ 'list-type': '2', prefix, ...cursor ? { 'continuation-token': cursor } : {} });
      const response = await ask(`${ORIGIN}?${query.toString().replaceAll('+', '%20')}`, { method: 'GET' });
      if (!response.ok) throw new Error(`B2 answered ${response.status} to a listing`);
      const xml = await response.text();
      const objects = [...xml.matchAll(/<Contents>.*?<\/Contents>/gs)].map(([entry]) => ({ key: tag(entry, 'Key')! }));
      const next = tag(xml, 'NextContinuationToken');
      return tag(xml, 'IsTruncated') === 'true' && next ? { objects, truncated: true, cursor: next } : { objects, truncated: false };
    },
  };
  return store as unknown as Store;
}

/** `file` with its bytes at hand. */
async function received(file: R2ObjectBody) {
  const response = new Response(await file.arrayBuffer()), { key, size, httpEtag, etag, uploaded } = file;
  let body: ReadableStream | null | undefined;
  return { key, size, httpEtag, etag, uploaded, get body() { return body ??= response.body }, arrayBuffer: () => response.arrayBuffer(),
    text: () => response.text(), json: () => response.json(), blob: () => response.blob() } as unknown as R2ObjectBody;
}

/** One store over both. The site's own writes, whose names are new for new contents, go to B2, and to R2 while B2 fails. */
export function bothStores(r2: Store, b2: Store, now: () => number = Date.now): R2Bucket {
  let restUntil = 0;
  async function read<T>(key: string, from: (store: Store) => Promise<T | null>): Promise<T | null> {
    if (!LASTING.test(key)) return await from(r2);
    if (!MOVED.test(key) || now() < restUntil) return await from(r2) ?? await from(b2);
    let held: T | null;
    try { held = await from(b2); }
    catch (error) {
      restUntil = now() + REST_MS;
      console.error('b2 read failed, read from r2', key.split('/')[0], String(error));
      const copy = await from(r2);
      // In neither store that answered: B2 may hold it, so this is a failure and no missing file.
      if (copy === null) throw error;
      return copy;
    }
    return held ?? await from(r2);
  }
  const store = {
    get: (key: string, options?: R2GetOptions) => read(key, async store => {
      const file = await store.get(key, options as any);
      const length = (options?.range as { length?: number } | undefined)?.length ?? file?.size;
      return file && store === b2 && MOVED.test(key) && length! <= WHOLE_BYTES ? await received(file as R2ObjectBody) : file;
    }),
    head: (key: string) => read(key, store => store.head(key)),
    put: async (key: string, value: any, options?: R2PutOptions) => {
      if (!LASTING.test(key)) return await r2.put(key, value, options);
      try { return await b2.put(key, value, options); }
      catch (error) { console.error('b2 put failed, written to r2', key.split('/')[0], String(error)); return await r2.put(key, value, options); }
    },
    delete: async (keys: string | string[]) => {
      const lasting = [keys].flat().filter(key => LASTING.test(key));
      const done = await Promise.allSettled([r2.delete(keys), lasting.length ? b2.delete(lasting) : undefined]);
      for (const one of done) if (one.status === 'rejected') throw one.reason;
    },
    // R2's pages, then B2's. A name in both is listed twice.
    list: async (options: { prefix?: string; cursor?: string } = {}) => {
      if (!options.cursor?.startsWith(B2_CURSOR)) {
        const page = await r2.list(options);
        return page.truncated ? page : { ...page, truncated: true, cursor: B2_CURSOR };
      }
      const page = await b2.list({ ...options, cursor: options.cursor.slice(B2_CURSOR.length) || undefined });
      return page.truncated ? { ...page, cursor: B2_CURSOR + page.cursor } : page;
    },
  };
  return store as unknown as R2Bucket;
}

const wrapped = new WeakMap<object, Env>();
/** `env` with MEDIA over both stores, or `env` itself while the B2 key is not set. One per isolate, since
 *  the readers hold their copies by the MEDIA object. */
export function withStorage(env: Env): Env {
  const { B2_KEY_ID, B2_APPLICATION_KEY } = env as unknown as Keys;
  if (!B2_KEY_ID || !B2_APPLICATION_KEY) return env;
  let both = wrapped.get(env.MEDIA);
  if (!both) wrapped.set(env.MEDIA, both = { ...env, MEDIA: bothStores(env.MEDIA, b2Store(B2_KEY_ID, B2_APPLICATION_KEY)) });
  return both;
}
