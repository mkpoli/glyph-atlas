import { beforeEach, describe, expect, it, setSystemTime, spyOn } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { StorageUnavailable } from './busy';
import { heldShards, isWithdrawn, mediaPlace, mediaResponse, rereadBudget, shardKey, withdrawnKey } from './atlas3Media';
import worker from './index';

// The Workers cache, as far as these reads use it.
const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
  delete: async (request: Request) => edge.delete(request.url),
} };
beforeEach(() => edge.clear());

let n = 0;
function setup() {
  // Each test takes its own prefix, since shards are held per isolate.
  const prefix = (0x100 + ++n).toString(16), key = prefix + 'a'.repeat(61), png = prefix + 'b'.repeat(61);
  const pack = new Uint8Array(64).map((_, i) => i);
  const reads: string[] = [], failing = new Set<string>();
  const objects = new Map<string, Uint8Array>([
    [shardKey(key), gzipSync(JSON.stringify({ objects: ['packs/p.bin'], keys: { ['a'.repeat(61)]: [0, 8, 4], ['b'.repeat(61)]: [0, 16, 2, 'image/png'] } }))],
    ['packs/p.bin', pack]]);
  const MEDIA = { get: async (name: string, options?: { range?: { offset: number; length: number } }) => {
    reads.push(name);
    if (failing.has(name)) throw new Error('R2 is unavailable');
    const bytes = objects.get(name);
    if (!bytes) return null;
    const body = options?.range ? bytes.slice(options.range.offset, options.range.offset + options.range.length) : bytes;
    // A copy of exactly these bytes: a Buffer's `.buffer` can be its whole shared pool.
    return { body: new Response(body).body!, arrayBuffer: async () => new Uint8Array(body).buffer };
  } };
  const waits: Promise<unknown>[] = [];
  const ctx = { waitUntil: (p: Promise<unknown>) => waits.push(p) } as unknown as ExecutionContext;
  return { env: { MEDIA } as unknown as Env, key, png, reads, ctx, waits, objects, failing };
}

describe('new-layout images', () => {
  it('find an image by its key in its shard', async () => {
    const { env, key, png } = setup();
    expect(await mediaPlace(env, key)).toEqual({ object: 'packs/p.bin', offset: 8, size: 4, type: 'image/webp' });
    expect((await mediaPlace(env, png))?.type).toBe('image/png');
    expect(await mediaPlace(env, key.slice(0, 63) + 'c')).toBeNull();
    expect(await mediaPlace(env, 'not-a-key')).toBeNull();
  });

  it('serve the bytes under their key, asked for again after a day, and answer a matching ETag with 304', async () => {
    const { env, key, ctx, waits } = setup();
    const url = `https://glyphatlas.org/atlas/media/${key}.webp`;
    const response = (await mediaResponse(env, new Request(url), key, ctx))!;
    expect([...new Uint8Array(await response.arrayBuffer())]).toEqual([8, 9, 10, 11]);
    expect(response.headers.get('cache-control')).toBe('public, max-age=86400');
    expect(response.headers.get('etag')).toBe(`"${key}"`);
    await Promise.all(waits);
    edge.delete(url);
    expect((await mediaResponse(env, new Request(url, { headers: { 'if-none-match': `"${key}"` } }), key, ctx))!.status).toBe(304);
    expect(await mediaResponse(env, new Request(url), 'not-a-key', ctx)).toBeNull();
  });

  it('negative-caches 404 responses for valid missing keys without turning If-None-Match into 304', async () => {
    const { env, key, reads, ctx, waits } = setup();
    const missingKey = key.slice(0, 63) + 'c';
    const url = `https://glyphatlas.org/atlas/media/${missingKey}.webp`;
    const first = (await mediaResponse(env, new Request(url), missingKey, ctx))!;
    expect(first.status).toBe(404);
    expect(first.headers.get('cache-control')).toBe('public, max-age=300');
    expect(await first.json()).toEqual({ detail: 'Image not found.' });
    await Promise.all(waits);
    expect(edge.has(url)).toBe(true);
    const readsAfterFirst = reads.length;
    const second = (await mediaResponse(env, new Request(url, { headers: { 'if-none-match': '*' } }), missingKey, ctx))!;
    expect(second.status).toBe(404);
    expect(reads.length).toBe(readsAfterFirst);
  });

  it('read a shard from R2 once, then from the isolate and the edge', async () => {
    const { env, key, reads } = setup();
    await mediaPlace(env, key);
    await mediaPlace(env, key);
    expect(reads.filter(name => name === shardKey(key))).toHaveLength(1);
    expect(edge.has(`https://glyphatlas.org/_shards/${shardKey(key)}`)).toBe(true);
    // A day on, the isolate reads it again, from the edge.
    edge.clear();
    await mediaPlace(env, key, undefined, Date.now() + 86_401_000);
    expect(reads.filter(name => name === shardKey(key))).toHaveLength(2);
  });

  it('normalizes the image cache key across query strings and headers, and answers 304 from cache', async () => {
    const { env, key, reads, ctx, waits } = setup();
    const url = `https://glyphatlas.org/atlas/media/${key}.webp`;
    const first = (await mediaResponse(env, new Request(`${url}?v=1`, { headers: { cookie: 'a=1' } }), key, ctx))!;
    expect(first.status).toBe(200);
    await Promise.all(waits);
    expect(edge.has(url)).toBe(true);
    const second = (await mediaResponse(env, new Request(`${url}?v=2`, { headers: { cookie: 'b=2' } }), key, ctx))!;
    expect(second.status).toBe(200);
    expect(reads.filter(name => name === 'packs/p.bin')).toHaveLength(1);
    const notModified = (await mediaResponse(env, new Request(url, { headers: { 'if-none-match': `"${key}"` } }), key, ctx))!;
    expect(notModified.status).toBe(304);
    const listMatch = (await mediaResponse(env, new Request(url, { headers: { 'if-none-match': `"other,with,comma", W/"${key}"` } }), key, ctx))!;
    expect(listMatch.status).toBe(304);
    const starMatch = (await mediaResponse(env, new Request(url, { headers: { 'if-none-match': '*' } }), key, ctx))!;
    expect(starMatch.status).toBe(304);
    const mismatch = (await mediaResponse(env, new Request(url, { headers: { 'if-none-match': `"other", "${key}x"` } }), key, ctx))!;
    expect(mismatch.status).toBe(200);
  });

  it('serve a key published after the shard was read, from one read straight to R2', async () => {
    const { env, key, reads, objects } = setup(), name = shardKey(key), later = key.slice(0, 3) + 'd'.repeat(61);
    const now = Date.now();
    await mediaPlace(env, key, undefined, now);
    objects.set(name, gzipSync(JSON.stringify({ objects: ['packs/p.bin'], keys: { ['a'.repeat(61)]: [0, 8, 4], ['d'.repeat(61)]: [0, 24, 3] } })));
    expect(await mediaPlace(env, later, undefined, now + 31_000)).toEqual({ object: 'packs/p.bin', offset: 24, size: 3, type: 'image/webp' });
    expect(reads.filter(r => r === name)).toHaveLength(2);
    // The edge copy is the new one, and the isolate holds it.
    expect(await mediaPlace(env, later, undefined, now + 32_000)).not.toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(2);
  });

  it('read a shard straight from R2 for missing keys only when the held copy is 30 seconds old', async () => {
    const { env, key, reads } = setup(), name = shardKey(key), bogus = (c: string) => key.slice(0, 3) + c.repeat(61);
    const now = Date.now();
    await mediaPlace(env, key, undefined, now);
    expect(await mediaPlace(env, bogus('c'), undefined, now + 1000)).toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(1);
    expect(await mediaPlace(env, bogus('c'), undefined, now + 31_000)).toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(2);
    expect(await mediaPlace(env, bogus('9'), undefined, now + 50_000)).toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(2);
    expect(await mediaPlace(env, bogus('9'), undefined, now + 62_000)).toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(3);
  });

  it('hold a shard read from the edge only until the edge copy expires', async () => {
    const { env, key, reads, objects } = setup(), name = shardKey(key), now = Date.now();
    edge.set(`https://glyphatlas.org/_shards/${name}`, new Response(objects.get(name)!.slice(), { headers: { 'x-shard-expires': String(now + 60_000) } }));
    await mediaPlace(env, key, undefined, now);
    expect(reads.filter(r => r === name)).toHaveLength(0);
    await mediaPlace(env, key, undefined, now + 61_000);
    expect(reads.filter(r => r === name)).toHaveLength(1);
  });
});

describe('shards that fail', () => {
  it('replace an edge copy that does not decode with the copy in R2', async () => {
    const { env, key, reads } = setup(), name = shardKey(key), url = `https://glyphatlas.org/_shards/${name}`;
    edge.set(url, new Response('not gzip', { headers: { 'x-shard-expires': String(Date.now() + 60_000) } }));
    expect(await mediaPlace(env, key)).not.toBeNull();
    expect(reads.filter(r => r === name)).toHaveLength(1);
    expect(edge.get(url)!.headers.get('x-shard-expires')).not.toBeNull();
    const { gunzipSync } = await import('node:zlib');
    expect(JSON.parse(gunzipSync(new Uint8Array(await edge.get(url)!.arrayBuffer())).toString()).objects).toEqual(['packs/p.bin']);
  });

  it('keep no edge copy of a shard in R2 that does not decode', async () => {
    const { env, key, objects } = setup(), name = shardKey(key);
    objects.set(name, gzipSync('{"objects": ['));
    await expect(mediaPlace(env, key)).rejects.toMatchObject({ status: 503, where: `${name} does not decode` });
    expect(edge.has(`https://glyphatlas.org/_shards/${name}`)).toBe(false);
    // The next request reads R2 again and finds the repaired shard.
    objects.set(name, gzipSync(JSON.stringify({ objects: ['packs/p.bin'], keys: { ['a'.repeat(61)]: [0, 8, 4] } })));
    expect(await mediaPlace(env, key)).not.toBeNull();
  });
});

// Shards named `s<i>`, each mapping `k<i>` to i, read through their own reader and budget.
function shardSet(count: number) {
  const objects = new Map<string, Uint8Array>(), reads: string[] = [], failing = new Set<string>();
  const gates = new Map<string, Promise<void>>();
  for (let i = 0; i < count; i++) objects.set(`s${i}`, gzipSync(JSON.stringify({ [`k${i}`]: i })));
  const MEDIA = { get: async (name: string) => {
    reads.push(name);
    await gates.get(name);
    if (failing.has(name)) throw new Error('R2 is unavailable');
    const bytes = objects.get(name);
    return bytes ? { arrayBuffer: async () => new Uint8Array(bytes).buffer } : null;
  } };
  const find = (key: string) => (shard: Record<string, number>) => Object.hasOwn(shard, key) ? shard[key] : undefined;
  return { env: { MEDIA } as unknown as Env, objects, reads, failing, gates, find };
}

describe('reads straight to R2', () => {
  it('stay within the budget when bogus keys arrive for many shards at once', async () => {
    const { env, reads, find } = shardSet(60), lookup = heldShards<Record<string, number>>(32, rereadBudget(2, 4));
    const now = Date.now(), names = Array.from({ length: 30 }, (_, i) => `s${i}`);
    await Promise.all(names.map(name => lookup(env, name, find('nothing'), undefined, now)));
    expect(reads).toHaveLength(30);
    // A minute on, every held copy is old enough to read again, but the bucket holds four reads.
    const answers = await Promise.all(names.flatMap(name => [1, 2, 3].map(j => lookup(env, name, find(`bogus${j}`), undefined, now + 60_000))));
    expect(answers.every(answer => answer === null)).toBe(true);
    expect(reads).toHaveLength(34);
    // Half a second refills one read, and keys a held copy has are answered without any.
    await Promise.all(names.slice(10).map(name => lookup(env, name, find('bogus'), undefined, now + 60_500)));
    expect(reads).toHaveLength(35);
    expect(await lookup(env, 's29', find('k29'), undefined, now + 60_500)).toBe(29);
    expect(reads).toHaveLength(35);
  });

  it('answer StorageUnavailable past the budget when null must mean the key is absent', async () => {
    const { env, reads, find } = shardSet(2), lookup = heldShards<Record<string, number>>(32, rereadBudget(1, 1), 86400, true);
    const now = Date.now();
    await Promise.all(['s0', 's1'].map(name => lookup(env, name, find('later'), undefined, now)));
    expect(await lookup(env, 's0', find('later'), undefined, now + 60_000)).toBeNull();
    await expect(lookup(env, 's1', find('later'), undefined, now + 60_000)).rejects.toMatchObject({ status: 503 });
    expect(reads).toHaveLength(3);
    expect(await lookup(env, 's1', find('later'), undefined, now + 61_000)).toBeNull();
  });

  it('answer a read that fails with StorageUnavailable, keep the held copy, and try again on the next miss', async () => {
    const { env, objects, reads, failing, find } = shardSet(1), lookup = heldShards<Record<string, number>>(32, rereadBudget(100, 100));
    const now = Date.now();
    expect(await lookup(env, 's0', find('k0'), undefined, now)).toBe(0);
    objects.set('s0', gzipSync(JSON.stringify({ k0: 0, later: 9 })));
    failing.add('s0');
    await expect(lookup(env, 's0', find('later'), undefined, now + 31_000)).rejects.toBeInstanceOf(StorageUnavailable);
    expect(reads).toHaveLength(2);
    // The held copy still answers what it has.
    expect(await lookup(env, 's0', find('k0'), undefined, now + 31_100)).toBe(0);
    failing.delete('s0');
    expect(await lookup(env, 's0', find('later'), undefined, now + 31_200)).toBe(9);
    expect(reads).toHaveLength(3);
  });

  it('keep only settled reads, so an unsettled read never blocks a later request', async () => {
    const { env, objects, gates, find } = shardSet(1), lookup = heldShards<Record<string, number>>(32, rereadBudget(100, 100));
    const now = Date.now();
    // Simulate a first request whose R2 read never settles (cancelled when its request ended).
    gates.set('s0', new Promise<void>(() => {}));
    void lookup(env, 's0', find('k0'), undefined, now);
    // The next request reads cleanly instead of awaiting the abandoned promise.
    gates.delete('s0');
    expect(await lookup(env, 's0', find('k0'), undefined, now + 100)).toBe(0);
    // Same for an abandoned reread on a missing key.
    objects.set('s0', gzipSync(JSON.stringify({ k0: 0, later: 9 })));
    gates.set('s0', new Promise<void>(() => {}));
    void lookup(env, 's0', find('later'), undefined, now + 31_000);
    gates.delete('s0');
    expect(await lookup(env, 's0', find('later'), undefined, now + 31_100)).toBe(9);
  });

  it('answer from the copy they read even when the isolate has dropped it since', async () => {
    const { env, objects, gates, find } = shardSet(40), lookup = heldShards<Record<string, number>>(32, rereadBudget(100, 100));
    const now = Date.now();
    await lookup(env, 's0', find('k0'), undefined, now);
    objects.set('s0', gzipSync(JSON.stringify({ k0: 0, later: 9 })));
    let open = () => {};
    gates.set('s0', new Promise<void>(done => { open = done; }));
    const waiting = lookup(env, 's0', find('later'), undefined, now + 31_000);
    // Thirty-nine other shards push s0 out of the isolate while its read is under way.
    await Promise.all(Array.from({ length: 39 }, (_, i) => lookup(env, `s${i + 1}`, find('x'), undefined, now + 31_000)));
    open();
    expect(await waiting).toBe(9);
  });
});

// The route itself, with no `DB` binding: a read of the old database would fail the request.
describe('the image route', () => {
  const get = (env: Env, ctx: ExecutionContext, key: string, headers: HeadersInit = {}) =>
    worker.fetch(new Request(`https://glyphatlas.org/atlas/media/${key}.webp`, { headers }), env, ctx);

  it('serves a mapped image under its key, with its content type', async () => {
    const { env, key, png, ctx, waits } = setup();
    const response = await get(env, ctx, key);
    expect(response.status).toBe(200);
    expect([...new Uint8Array(await response.arrayBuffer())]).toEqual([8, 9, 10, 11]);
    expect(Object.fromEntries(response.headers)).toMatchObject({ 'content-type': 'image/webp', 'content-length': '4',
      'cache-control': 'public, max-age=86400', 'etag': `"${key}"`, 'x-content-type-options': 'nosniff' });
    expect((await get(env, ctx, png)).headers.get('content-type')).toBe('image/png');
    await Promise.all(waits);
    expect(edge.has(`https://glyphatlas.org/atlas/media/${key}.webp`)).toBe(true);
  });

  it('answers a matching ETag with 304', async () => {
    const { env, key, ctx } = setup();
    expect((await get(env, ctx, key, { 'if-none-match': `"${key}"` })).status).toBe(304);
  });

  it('answers 404 for a key the map does not hold, and for a key in a shard not yet published', async () => {
    const { env, key, ctx, waits } = setup();
    const missingKey = key.slice(0, 63) + 'c';
    const missing = await get(env, ctx, missingKey);
    expect(missing.status).toBe(404);
    expect(missing.headers.get('cache-control')).toBe('public, max-age=300');
    expect(await missing.json()).toEqual({ detail: 'Image not found.' });
    await Promise.all(waits);
    expect(edge.has(`https://glyphatlas.org/atlas/media/${missingKey}.webp`)).toBe(true);
    expect((await get(env, ctx, 'fff' + 'a'.repeat(61))).status).toBe(404);
  });

  it('serves every image of a page published after its shards were cached', async () => {
    const pack = new Uint8Array(4), shards = new Map<string, Uint8Array>();
    const keys = Array.from({ length: 100 }, (_, i) => (0xa00 + i).toString(16) + 'e'.repeat(61));
    const MEDIA = { get: async (name: string, options?: object) => {
      const bytes = options ? pack : shards.get(name);
      return bytes ? { body: new Response(bytes.slice()).body!, arrayBuffer: async () => new Uint8Array(bytes).buffer } : null;
    } };
    const env = { MEDIA } as unknown as Env, ctx = { waitUntil: () => {} } as unknown as ExecutionContext;
    const old = gzipSync(JSON.stringify({ objects: ['packs/p.bin'], keys: {} }));
    const read = Date.now() - 3_600_000;
    for (const key of keys) {
      edge.set(`https://glyphatlas.org/_shards/${shardKey(key)}`, new Response(new Uint8Array(old), { headers: { 'x-shard-expires': String(read + 86_400_000) } }));
      shards.set(shardKey(key), gzipSync(JSON.stringify({ objects: ['packs/p.bin'], keys: { ['e'.repeat(61)]: [0, 0, 4] } })));
    }
    const answers = await Promise.all(keys.map(key => get(env, ctx, key)));
    expect(answers.filter(answer => answer.status === 200)).toHaveLength(100);
  });

  it('answers 503 when a mapped pack is missing', async () => {
    const { env, key, ctx } = setup();
    const broken = { MEDIA: { get: async (name: string, options?: object) => options ? null : (env as any).MEDIA.get(name) } } as unknown as Env;
    const response = await get(broken, ctx, key);
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ detail: 'Image publication is incomplete.' });
  });

  it('answers 503 busy with retry-after when R2 fails or a shard does not decode', async () => {
    for (const fault of ['shard', 'corrupt', 'pack'] as const) {
      const { env, key, ctx, failing, objects } = setup();
      if (fault === 'shard') failing.add(shardKey(key));
      if (fault === 'corrupt') objects.set(shardKey(key), new Uint8Array([1, 2, 3]));
      if (fault === 'pack') failing.add('packs/p.bin');
      const response = await get(env, ctx, key);
      expect(response.status).toBe(503);
      expect(response.headers.get('retry-after')).toBe('5');
      expect(await response.json()).toEqual({ detail: 'Storage is unavailable. Try again in a moment.', code: 'busy' });
    }
  });
});

describe('withdrawn images', () => {
  const url = (key: string) => `https://glyphatlas.org/atlas/media/${key}.webp`;
  const zipped = (value: unknown) => gzipSync(JSON.stringify(value));
  const digits = (key: string) => parseInt(key.slice(1, 9), 16);
  // The list is held per isolate, so each test starts an hour after the one before, and all after the tests above.
  let clock = Date.now() + 10 * 86_400_000;
  beforeEach(() => { clock += 3_600_000; setSystemTime(new Date(clock)); });
  const later = (seconds: number) => { clock += seconds * 1000; setSystemTime(new Date(clock)); };

  function site() {
    const at = setup();
    const list = (keys: string[]) => at.objects.set(withdrawnKey(at.key), zipped({ keys: keys.map(digits).sort((a, b) => a - b) }));
    list([]);
    const ask = async (key: string, headers = {}) => {
      const response = (await mediaResponse(at.env, new Request(url(key), { headers }), key, at.ctx))!;
      await response.clone().arrayBuffer();
      await Promise.all(at.waits);
      return response;
    };
    const unmap = () => at.objects.set(shardKey(at.key), zipped({ objects: ['packs/p.bin'], keys: { ['b'.repeat(61)]: [0, 16, 2, 'image/png'] } }));
    return { ...at, list, ask, unmap };
  }

  it('stop within five minutes although Cloudflare holds the image and an old map', async () => {
    const { key, png, list, ask, unmap } = site();
    expect((await ask(key)).status).toBe(200);
    expect(edge.get(url(key))!.headers.get('cache-control')).toBe('public, max-age=31536000');
    unmap(); list([key]);
    // Both copies would still answer: this is what went on before.
    expect((await ask(key)).status).toBe(200);
    later(301);
    expect(edge.get(url(key))!.status).toBe(200);
    expect((await ask(key)).status).toBe(404);
    // A browser that holds the image and asks again is told it is gone; its neighbour is served as ever.
    expect((await ask(key, { 'if-none-match': `"${key}"` })).status).toBe(404);
    expect((await ask(png)).status).toBe(200);
  });

  it('are asked of R2 once in five minutes, and served again once they come back', async () => {
    const { key, objects, reads, list, ask, unmap } = site();
    const mapped = objects.get(shardKey(key))!;
    unmap(); list([key]);
    expect((await ask(key)).status).toBe(404);
    const before = reads.length;
    expect((await ask(key)).status).toBe(404);
    expect(reads.length).toBe(before);
    objects.set(shardKey(key), mapped);
    later(301); edge.delete(`${url(key)}?listed`);
    const back = await ask(key);
    expect(back.status).toBe(200);
    expect(back.headers.get('cache-control')).toBe('public, max-age=300');
  });

  it('give a browser its whole day, however long Cloudflare has held the image', async () => {
    const { key, ask } = site();
    await ask(key);
    edge.get(url(key))!.headers.set('age', '9000000');
    const held = await ask(key);
    expect(held.headers.get('age')).toBeNull();
    expect(held.headers.get('cache-control')).toBe('public, max-age=86400');
  });

  it('keep a list read well when a read beside it fails, and warn once for a page of images', async () => {
    const warned = spyOn(console, 'warn').mockImplementation(() => {});
    try {
      const { env, key, objects, list } = site(), name = withdrawnKey(key), get = env.MEDIA.get;
      list([key]);
      let calls = 0;
      (env.MEDIA as any).get = async (asked: string) => {
        if (asked === name && calls++ === 0) { await new Promise(done => setTimeout(done, 5)); throw new Error('R2 is unavailable'); }
        return (get as any)(asked);
      };
      expect(await Promise.all([isWithdrawn(env, key), isWithdrawn(env, key)])).toEqual([true, true]);
      expect(await isWithdrawn(env, key)).toBe(true);
      expect(warned).toHaveBeenCalledTimes(0);
      objects.delete(name); edge.clear(); later(301);
      expect(await Promise.all(Array.from({ length: 50 }, () => isWithdrawn(env, key)))).not.toContain(false);
      expect(warned).toHaveBeenCalledTimes(1);
    } finally { warned.mockRestore(); }
  });

  it('serve an image that only shares the listed digits', async () => {
    const { key, list, ask } = site();
    list([key.slice(0, 9) + '0'.repeat(55)]);
    expect((await ask(key)).status).toBe(200);
  });

  it('serve without the list and warn when it cannot be read, or keep to the last one', async () => {
    const warned = spyOn(console, 'warn').mockImplementation(() => {});
    try {
      const { env, key, objects, failing, list, ask, unmap } = site(), name = withdrawnKey(key);
      failing.add(name);
      expect((await ask(key)).status).toBe(200);
      expect(warned).toHaveBeenCalledTimes(1);
      await ask(key);
      expect(warned).toHaveBeenCalledTimes(1);
      failing.clear(); unmap(); list([key]); later(31);
      expect((await ask(key)).status).toBe(404);
      for (const broken of [() => failing.add(name), () => { failing.clear(); objects.delete(name); }, () => objects.set(name, zipped({}))]) {
        broken(); edge.delete(`https://glyphatlas.org/_shards/${name}`); later(301);
        expect(await isWithdrawn(env, key)).toBe(true);
      }
      expect(warned).toHaveBeenCalledTimes(4);
    } finally { warned.mockRestore(); setSystemTime(); }
  });
});
