import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { AVATAR_PATH, PICTURE_PATH, avatar, picture, setAvatar, type AvatarExt } from './avatar';

function setup() {
  const db = new Database(':memory:');
  const migrations = new URL('../migrations-accounts/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  const at = '2026-10-02T00:00:00.000Z';
  db.exec(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES('00000000-0000-0000-0000-000000000001','Ada','Ada@Example.org ',1,'${at}','${at}');
    INSERT INTO account(id,accountId,providerId,userId,createdAt,updatedAt) VALUES('a1','583231','github','00000000-0000-0000-0000-000000000001','${at}','${at}');`);
  const stored = new Map<string, Uint8Array>();
  const MEDIA = {
    get: async (key: string) => { const bytes = stored.get(key); return bytes ? { body: bytes } : null },
    put: async (key: string, bytes: Uint8Array) => { stored.set(key, bytes) },
    delete: async (key: string) => { stored.delete(key) },
  };
  const env = { ACCOUNTS: d1(db), MEDIA } as unknown as Env;
  const me = { id: '00000000-0000-0000-0000-000000000001', name: 'Ada', image: null, anonymous: false, admin: false };
  const image = () => (db.query('SELECT image FROM "user"').get() as { image: string | null }).image;
  return { db, env, me, stored, image };
}
const webp = (extra = 0) => new Uint8Array([...new TextEncoder().encode('RIFF'), 0, 0, 0, 0, ...new TextEncoder().encode('WEBPVP8 '), ...new Array(16 + extra).fill(1)]);
const png = (extra = 0) => new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, ...new Array(16 + extra).fill(2)]);
const jpeg = (extra = 0) => new Uint8Array([0xff, 0xd8, 0xff, 0xe0, ...new Array(16 + extra).fill(3)]);
const post = (body?: BodyInit, type = 'application/json') => new Request('https://glyphatlas.org/api/account/avatar', { method: 'POST', headers: { 'content-type': type }, body });
const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch });

describe('a reader\'s picture', () => {
  it('comes from GitHub, the initial, or an upload that replaces the last one', async () => {
    const { env, me, stored, image } = setup();
    expect((await setAvatar(env, me, 'github', post('{}'))).status).toBe(200);
    expect(image()).toBe('https://avatars.githubusercontent.com/u/583231?v=4');
    expect((await setAvatar(env, me, 'upload', post(webp(), 'image/webp'))).status).toBe(200);
    const first = image()!;
    expect(first).toMatch(/^\/api\/avatars\/00000000-0000-0000-0000-000000000001\/[0-9a-f]{16}\.webp$/);
    expect((await setAvatar(env, me, 'upload', post(webp(1), 'image/webp'))).status).toBe(200);
    expect(stored.size).toBe(1);
    expect((await setAvatar(env, me, 'initial', post('{}'))).status).toBe(200);
    expect(image()).toBeNull();
    expect(stored.size).toBe(0);
  });
  it('never removes an upload of another reader', async () => {
    const { db, env, me, stored } = setup();
    const theirs = 'avatars/00000000-0000-0000-0000-000000000002/0123456789abcdef.webp';
    stored.set(theirs, webp());
    db.exec(`UPDATE "user" SET image='/api/avatars/00000000-0000-0000-0000-000000000002/0123456789abcdef.webp'`);
    expect((await setAvatar(env, me, 'initial', post('{}'))).status).toBe(200);
    expect(stored.has(theirs)).toBe(true);
  });
  it('comes from a connected Google account, when it has a picture', async () => {
    const { db, env, me, image } = setup();
    expect((await setAvatar(env, me, 'google', post('{}'))).status).toBe(404);
    const at = '2026-10-02T00:00:00.000Z';
    db.exec(`INSERT INTO account(id,accountId,providerId,userId,createdAt,updatedAt) VALUES('a2','1234','google','00000000-0000-0000-0000-000000000001','${at}','${at}');
      INSERT INTO account_profiles(account,provider,image,at) VALUES('a2','google','https://lh3.googleusercontent.com/a/x=s256-c','${at}');`);
    expect((await setAvatar(env, me, 'google', post('{}'))).status).toBe(200);
    expect(image()).toBe('https://lh3.googleusercontent.com/a/x=s256-c');
  });
  it('accepts PNG and JPEG uploads, serves them with their type, and removes prior uploads across formats', async () => {
    const { env, me, stored, image } = setup();
    expect((await setAvatar(env, me, 'upload', post(png(), 'image/png'))).status).toBe(200);
    const pngPath = image()!;
    const pngMatch = pngPath.match(AVATAR_PATH);
    expect(pngMatch?.[3]).toBe('png');
    const servedPng = await avatar(env, pngMatch![1], pngMatch![2], pngMatch![3] as AvatarExt);
    expect(servedPng.status).toBe(200);
    expect(servedPng.headers.get('content-type')).toBe('image/png');

    expect((await setAvatar(env, me, 'upload', post(jpeg(), 'image/jpeg'))).status).toBe(200);
    const jpgPath = image()!;
    const jpgMatch = jpgPath.match(AVATAR_PATH);
    expect(jpgMatch?.[3]).toBe('jpg');
    expect(stored.size).toBe(1);
    const servedJpg = await avatar(env, jpgMatch![1], jpgMatch![2], jpgMatch![3] as AvatarExt);
    expect(servedJpg.status).toBe(200);
    expect(servedJpg.headers.get('content-type')).toBe('image/jpeg');

    expect('/api/avatars/00000000-0000-0000-0000-000000000001/0123456789abcdef.gif').not.toMatch(AVATAR_PATH);
  });
  it('refuses unsupported types, mismatched magic bytes, oversized bodies, and an anonymous user', async () => {
    const { env, me } = setup();
    expect((await setAvatar(env, me, 'upload', post(png(), 'image/webp'))).status).toBe(415);
    expect((await setAvatar(env, me, 'upload', post(webp(), 'image/png'))).status).toBe(415);
    expect((await setAvatar(env, me, 'upload', post(png(), 'image/jpeg'))).status).toBe(415);
    expect((await setAvatar(env, me, 'upload', post(new TextEncoder().encode('GIF89a0000000000'), 'image/gif'))).status).toBe(415);
    expect((await setAvatar(env, me, 'upload', post(webp(300 * 1024), 'image/webp'))).status).toBe(413);
    // A body sent without its length is read only until it passes the limit.
    let pulled = 0;
    const endless = new ReadableStream<Uint8Array>({ pull(controller) { pulled += 64 * 1024; controller.enqueue(webp(64 * 1024)) } });
    expect((await setAvatar(env, me, 'upload', post(endless, 'image/webp'))).status).toBe(413);
    expect(pulled).toBeLessThan(1024 * 1024);
    expect((await setAvatar(env, { ...me, anonymous: true }, 'initial', post('{}'))).status).toBe(403);
    expect((await setAvatar(env, me, 'elsewhere', post('{}'))).status).toBe(422);
  });
  it('takes the Gravatar of the address, trimmed and lower-cased, only when there is one', async () => {
    const { env, me, image } = setup();
    let asked = '';
    globalThis.fetch = (async (url: string) => { asked = url; return new Response(null, { status: 404 }) }) as typeof fetch;
    expect((await setAvatar(env, me, 'gravatar', post('{}'))).status).toBe(404);
    const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode('ada@example.org')))].map(b => b.toString(16).padStart(2, '0')).join('');
    expect(asked).toBe(`https://gravatar.com/avatar/${hash}?s=256&d=404`);
    globalThis.fetch = (async () => new Response(null, { status: 200 })) as unknown as typeof fetch;
    expect((await setAvatar(env, me, 'gravatar', post('{}'))).status).toBe(200);
    expect(image()).toBe(`https://gravatar.com/avatar/${hash}?s=256`);
  });
  it('is found by the user alone, and only for a signed-in user in good standing', async () => {
    const { db, env, me } = setup();
    const none = await picture(env, me.id);
    expect([none.status, none.headers.get('location')]).toEqual([404, null]);
    await setAvatar(env, me, 'github', post('{}'));
    const found = await picture(env, me.id);
    expect([found.status, found.headers.get('location')]).toEqual([302, 'https://avatars.githubusercontent.com/u/583231?v=4']);
    expect(found.headers.get('cache-control')).toBe('public, max-age=300');
    expect((await picture(env, '00000000-0000-0000-0000-000000000002')).status).toBe(404);
    for (const state of ['banned', 'isAnonymous']) {
      db.exec(`UPDATE "user" SET ${state}=1`);
      expect((await picture(env, me.id)).status).toBe(404);
      db.exec(`UPDATE "user" SET ${state}=0`);
      expect((await picture(env, me.id)).status).toBe(302);
    }
    expect('/api/avatars/00000000-0000-0000-0000-000000000001'.match(PICTURE_PATH)?.[1]).toBe(me.id);
    expect('/api/avatars/00000000-0000-0000-0000-000000000001/0123456789abcdef.webp').not.toMatch(PICTURE_PATH);
  });

  it('caches immutable uploaded avatars in caches.default on repeat reads', async () => {
    let gets = 0;
    const bytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const env = {
      MEDIA: {
        async get() {
          gets++;
          return { body: new Response(bytes).body };
        },
      },
    } as unknown as Env;
    const store = new Map<string, Response>();
    const prev = globalThis.caches;
    const waits: Promise<unknown>[] = [];
    const ctx = { waitUntil(p: Promise<unknown>) { waits.push(p); } } as unknown as ExecutionContext;
    (globalThis as unknown as { caches: unknown }).caches = {
      default: {
        async match(req: Request) { return store.get(req.url)?.clone(); },
        async put(req: Request, res: Response) { store.set(req.url, res.clone()); },
      },
    };
    try {
      const first = await avatar(env, '00000000-0000-0000-0000-000000000001', '0123456789abcdef', 'png', ctx);
      await Promise.all(waits);
      const second = await avatar(env, '00000000-0000-0000-0000-000000000001', '0123456789abcdef', 'png', ctx);
      expect(first.status).toBe(200);
      expect(second.status).toBe(200);
      expect(gets).toBe(1);
    } finally {
      (globalThis as unknown as { caches: unknown }).caches = prev;
    }
  });

  it('evicts the old uploaded avatar URL from caches.default when replaced', async () => {
    const { env, me } = setup();
    const deleted: string[] = [];
    const prev = globalThis.caches;
    (globalThis as unknown as { caches: unknown }).caches = {
      default: {
        async match() { return undefined; },
        async put() {},
        async delete(req: Request) { deleted.push(req.url); return true; },
      },
    };
    try {
      const first = await setAvatar(env, me, 'upload', post(new Uint8Array([0x52, 0x49, 0x46, 0x46, 0, 0, 0, 0, 0x57, 0x45, 0x42, 0x50, 1]), 'image/webp'));
      expect(first.status).toBe(200);
      const oldUrl = `https://glyphatlas.org${(first.body as { image: string }).image}`;
      const second = await setAvatar(env, me, 'initial', post('{}'));
      expect(second.status).toBe(200);
      expect(deleted).toContain(oldUrl);
    } finally {
      (globalThis as unknown as { caches: unknown }).caches = prev;
    }
  });
});
