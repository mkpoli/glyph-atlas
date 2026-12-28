import { describe, expect, test } from 'bun:test';
import { b2Store, bothStores, withStorage } from './storage';

type Sent = { method: string; url: URL; headers: Headers };
function b2(answers: ((sent: Sent) => Response)[]) {
  const sent: Sent[] = [];
  const store = b2Store('id', 'secret', async request => {
    const entry = { method: request.method, url: new URL(request.url), headers: request.headers };
    sent.push(entry);
    return answers[Math.min(sent.length, answers.length) - 1](entry);
  });
  return { store, sent };
}
const missing = () => new Response('', { status: 404 });

/** An in-memory store that counts its reads. */
function memory(files: Record<string, string>, broken = false) {
  const reads: string[] = [];
  const guard = () => { if (broken) throw new Error('down') };
  return { files, reads, store: {
    get: async (key: string) => { guard(); reads.push(key); return key in files ? { size: files[key].length, text: async () => files[key], arrayBuffer: async () => new TextEncoder().encode(files[key]).buffer } : null },
    head: async (key: string) => { guard(); return key in files ? { key } : null },
    put: async (key: string, value: string) => { guard(); files[key] = value; return { key } },
    delete: async (keys: string | string[]) => { guard(); for (const key of [keys].flat()) delete files[key] },
    list: async ({ prefix = '', cursor }: { prefix?: string; cursor?: string } = {}) => {
      const names = Object.keys(files).filter(key => key.startsWith(prefix)).sort(), at = Number(cursor ?? 0);
      const objects = names.slice(at, at + 1).map(key => ({ key }));
      return at + 1 < names.length ? { objects, truncated: true, cursor: String(at + 1) } : { objects, truncated: false };
    },
  } as any };
}

describe('B2 as a store', () => {
  test('a range is asked for as stored bytes and says the whole size', async () => {
    const { store, sent } = b2([() => new Response('cde', { status: 206, headers: { 'content-range': 'bytes 2-4/100', etag: '"e1"' } })]);
    const object = (await store.get('packs/a b+(1).bin', { range: { offset: 2, length: 3 } }) as any)!;
    expect(await object.text()).toBe('cde');
    expect([object.size, object.httpEtag, object.etag]).toEqual([100, '"e1"', 'e1']);
    expect(sent[0].headers.get('range')).toBe('bytes=2-4');
    expect(sent[0].headers.get('authorization')).toStartWith('AWS4-HMAC-SHA256 ');
    expect(sent[0].url.href).toBe('https://s3.us-west-004.backblazeb2.com/glyph-atlas/packs/a%20b%2B%281%29.bin?response-content-encoding=identity');
  });
  test('a whole file sent for a range is an error', async () => {
    expect(b2([() => new Response('all')]).store.get('a', { range: { offset: 0, length: 1 } })).rejects.toThrow('range');
  });
  test('a missing file is null and is not asked for twice', async () => {
    const { store, sent } = b2([missing]);
    expect(await store.get('a')).toBeNull();
    expect(await store.head('a')).toBeNull();
    expect(sent.map(s => s.method)).toEqual(['GET', 'HEAD']);
  });
  test('a busy answer is asked again once; a refusal is not', async () => {
    const busy = b2([() => new Response('', { status: 503 }), () => new Response('ok')]);
    expect(await (await store(busy).get('a'))!.text()).toBe('ok');
    const down = b2([() => new Response('', { status: 503 })]);
    await expect(down.store.get('a')).rejects.toThrow('503');
    expect(down.sent.length).toBe(2);
    const refused = b2([() => new Response('', { status: 403 })]);
    await expect(refused.store.get('a')).rejects.toThrow('403');
    expect(refused.sent.length).toBe(1);
  });
  test('a broken connection is tried once more', async () => {
    const broken = b2([() => { throw new Error('reset') }, () => new Response('ok')]);
    expect(await (await broken.store.get('a'))!.text()).toBe('ok');
    const gone = b2([() => { throw new Error('reset') }]);
    await expect(gone.store.get('a')).rejects.toThrow('reset');
    expect(gone.sent.length).toBe(2);
  });
  test('a file B2 stops sending partway fails, in a read and in a listing', async () => {
    const stuck = () => new Response(new ReadableStream({ start: c => c.enqueue(new Uint8Array([1])) }));
    const store = b2Store('id', 'secret', async () => stuck(), 30);
    await expect((await store.get('a'))!.arrayBuffer()).rejects.toThrow('stopped partway');
    await expect(new Response((await store.get('a'))!.body).arrayBuffer()).rejects.toThrow('stopped partway');
    await expect(store.list({ prefix: 'a/' })).rejects.toThrow('stopped partway');
  });
  test('a file read slowly, or sent slowly but steadily, arrives whole', async () => {
    const steady = () => { let n = 0; return new Response(new ReadableStream({ async pull(c) { await Bun.sleep(15); n < 5 ? c.enqueue(new Uint8Array([n++])) : c.close() } })) };
    const store = b2Store('id', 'secret', async () => steady(), 40);
    expect([...new Uint8Array(await (await store.get('a'))!.arrayBuffer())]).toEqual([0, 1, 2, 3, 4]);
    const got: number[] = [];
    for await (const chunk of (await store.get('a'))!.body as any) { got.push(...chunk); await Bun.sleep(60); }
    expect(got).toEqual([0, 1, 2, 3, 4]);
  });
  test('a file asked for its body twice gives the same stream', async () => {
    const real = (globalThis as any).FixedLengthStream;
    (globalThis as any).FixedLengthStream = class extends TransformStream { constructor() { super(); } };
    try {
      const file = (await b2([() => new Response('ok', { headers: { 'content-length': '2' } })]).store.get('a'))!;
      expect(file.body).toBe(file.body);
      expect(await new Response(file.body).text()).toBe('ok');
    } finally { (globalThis as any).FixedLengthStream = real; }
  });
  test('a listing reads names and its next page', async () => {
    const { store, sent } = b2([() => new Response('<R><IsTruncated>true</IsTruncated><Contents><Key>a/&amp;1</Key></Contents><Contents><Key>a/2</Key></Contents><NextContinuationToken>n==</NextContinuationToken></R>')]);
    expect(await store.list({ prefix: 'a/', cursor: 'c' }) as any).toEqual({ objects: [{ key: 'a/&1' }, { key: 'a/2' }], truncated: true, cursor: 'n==' });
    expect(sent[0].url.searchParams.get('continuation-token')).toBe('c');
  });
  test('a write carries its type', async () => {
    const { store, sent } = b2([() => new Response('')]);
    await store.put('a', new Uint8Array([1]), { httpMetadata: { contentType: 'image/webp', contentEncoding: 'gzip' } });
    expect([sent[0].method, sent[0].headers.get('content-type'), sent[0].headers.get('content-encoding')]).toEqual(['PUT', 'image/webp', 'gzip']);
  });
});
const store = (of: { store: any }) => of.store;

describe('both stores', () => {
  test('a pack is read from B2, and from R2 when B2 lacks it', async () => {
    const r2 = memory({ 'packs/old': 'r2', 'packs/both': 'r2' }), other = memory({ 'packs/fresh': 'b2', 'packs/both': 'b2' });
    const media = bothStores(r2.store, other.store);
    expect(await Promise.all(['packs/old', 'packs/both', 'packs/fresh'].map(async key => (await media.get(key))!.text()))).toEqual(['r2', 'b2', 'b2']);
    expect(r2.reads).toEqual(['packs/old']);
    expect([await media.get('packs/none'), await media.head('packs/none')]).toEqual([null, null]);
    expect(await media.head('packs/old')).toEqual({ key: 'packs/old' } as any);
  });
  test('another lasting name is read from R2, and from B2 when R2 lacks it', async () => {
    const r2 = memory({ 'fonts/both': 'r2' }), other = memory({ 'fonts/both': 'b2', 'fonts/fresh': 'b2' });
    const media = bothStores(r2.store, other.store);
    expect(await Promise.all(['fonts/both', 'fonts/fresh'].map(async key => (await media.get(key))!.text()))).toEqual(['r2', 'b2']);
    expect(other.reads).toEqual(['fonts/fresh']);
  });
  test('while B2 is down a pack comes from R2, and B2 is asked again after a rest', async () => {
    let at = 0, asked = 0;
    const r2 = memory({ 'packs/a': 'r2' }), other = memory({ 'packs/a': 'b2' });
    const flaky = { ...other.store, get: async (key: string) => { if (!asked++) throw new Error('down'); return other.store.get(key) } } as any;
    const media = bothStores(r2.store, flaky, () => at);
    const text = async () => (await media.get('packs/a'))!.text();
    expect([await text(), await text(), asked]).toEqual(['r2', 'r2', 1]);
    at = 30_000;
    expect([await text(), asked]).toEqual(['b2', 2]);
  });
  test('a pack B2 stops sending partway comes from R2', async () => {
    const stuck = () => new Response(new ReadableStream({ start: c => c.enqueue(new Uint8Array([1])) }), { status: 206, headers: { 'content-range': 'bytes 0-1/9' } });
    const media = bothStores(memory({ 'packs/a': 'r2' }).store, b2Store('id', 'secret', async () => stuck(), 30));
    expect(await (await media.get('packs/a', { range: { offset: 0, length: 2 } }))!.text()).toBe('r2');
  });
  test('a pack too large to hold is given on as it comes', async () => {
    const other = b2([() => new Response('big', { headers: { 'content-length': String(5 << 20) } })]);
    const file = (await bothStores(memory({}).store, other.store).get('packs/a'))!;
    expect([file.size, await file.text()]).toEqual([5 << 20, 'big']);
  });
  test('a pack only B2 could hold is a failure while B2 is down, not a missing file', async () => {
    const media = bothStores(memory({}).store, memory({}, true).store, () => 0);
    await expect(media.get('packs/a')).rejects.toThrow('down');
    await expect(media.get('packs/a')).rejects.toThrow('down');
  });
  test('a write goes to B2, and to R2 while B2 is down', async () => {
    const r2 = memory({}), other = memory({});
    await bothStores(r2.store, other.store).put('avatars/a', 'x');
    expect([r2.files, other.files]).toEqual([{}, { 'avatars/a': 'x' }] as any);
    await bothStores(r2.store, memory({}, true).store).put('avatars/b', 'y');
    expect(r2.files).toEqual({ 'avatars/b': 'y' });
  });
  test('a file replaced under its name is R2 alone, whether B2 answers or not', async () => {
    const r2 = memory({}), down = memory({}, true);
    const media = bothStores(r2.store, down.store);
    for (const key of ['v3/pointer.json', 'similar/current.json', 'datasets/index.json', 'reverse/model.json', 'ids/a.svg', 'changelog/x/ja.json'])
      expect([await media.get(key), await media.head(key)]).toEqual([null, null]);
    await media.put('v3/pointer.json', 'x');
    await media.delete('v3/pointer.json');
    expect(r2.files).toEqual({});
  });
  test('a delete B2 fails still reaches R2, and is reported', async () => {
    const r2 = memory({ 'avatars/a': '' });
    await expect(bothStores(r2.store, memory({}, true).store).delete('avatars/a')).rejects.toThrow('down');
    expect(r2.files).toEqual({});
  });
  test('listing and deleting reach every file of both', async () => {
    const r2 = memory({ 'avatars/u/1': '', 'avatars/u/2': '', 'v/1': '' }), other = memory({ 'avatars/u/3': '', 'avatars/u/4': '' });
    const media = bothStores(r2.store, other.store), names: string[] = [];
    let cursor: string | undefined;
    do {
      const page = await media.list({ prefix: 'avatars/u/', cursor });
      names.push(...page.objects.map(object => object.key));
      cursor = page.truncated ? page.cursor : undefined;
    } while (cursor);
    expect(names).toEqual(['avatars/u/1', 'avatars/u/2', 'avatars/u/3', 'avatars/u/4']);
    await media.delete(names);
    expect([r2.files, other.files]).toEqual([{ 'v/1': '' }, {}] as any);
  });
});

test('without a B2 key the bindings are left as they are, and with one the same store is kept', () => {
  const MEDIA = memory({}).store;
  const plain = { MEDIA } as unknown as Env;
  expect(withStorage(plain)).toBe(plain);
  const keyed = { MEDIA, B2_KEY_ID: 'a', B2_APPLICATION_KEY: 'b' } as unknown as Env;
  expect(withStorage(keyed).MEDIA).not.toBe(MEDIA);
  expect(withStorage({ ...keyed }).MEDIA).toBe(withStorage(keyed).MEDIA);
});
