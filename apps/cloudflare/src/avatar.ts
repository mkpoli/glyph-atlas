// A signed-in reader's picture: their initial, the picture of an account elsewhere, their Gravatar, or
// an image they upload. An upload is cropped and encoded in the browser (WebP where supported, falling
// back to PNG or JPEG on browsers such as Safari), so the Worker only checks and stores it.
import type { Viewer } from './auth';
import { boundedBytes } from './reverse';

type Answer = { status: number; body: Record<string, unknown> };
const UPLOAD_MAX = 256 * 1024;
// Connected accounts whose picture is the one read from the provider when the account was connected.
const PICTURED = new Set(['google', 'discord', 'line', 'kakao']);
export const AVATAR_PATH = /^\/api\/avatars\/([0-9a-f-]{36})\/([0-9a-f]{16})\.(webp|jpg|png)$/;
export const PICTURE_PATH = /^\/api\/avatars\/([0-9a-f-]{36})$/;

const hex = (bytes: ArrayBuffer) => [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('');
// Magic bytes for the three raster formats the browser encoder may send.
const isWebp = (bytes: Uint8Array) => bytes.length > 12 && String.fromCharCode(...bytes.slice(0, 4)) === 'RIFF'
  && String.fromCharCode(...bytes.slice(8, 12)) === 'WEBP';
const isJpeg = (bytes: Uint8Array) => bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
const PNG_MAGIC = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
const isPng = (bytes: Uint8Array) => bytes.length >= PNG_MAGIC.length && PNG_MAGIC.every((b, i) => bytes[i] === b);

const UPLOAD_FORMATS = {
  'image/webp': { ext: 'webp', match: isWebp },
  'image/jpeg': { ext: 'jpg', match: isJpeg },
  'image/png': { ext: 'png', match: isPng },
} as const;
type UploadType = keyof typeof UPLOAD_FORMATS;
const EXT_TYPES = { webp: 'image/webp', jpg: 'image/jpeg', png: 'image/png' } as const;
export type AvatarExt = keyof typeof EXT_TYPES;

/** The address of the Gravatar for an email address, or null when Gravatar has none for it. */
export async function gravatar(email: string): Promise<string | null> {
  const hash = hex(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(email.trim().toLowerCase())));
  const url = `https://gravatar.com/avatar/${hash}?s=256`;
  const found = await fetch(url + '&d=404', { method: 'HEAD' }).catch(() => null);
  return found?.ok ? url : null;
}

/** The stored key of `user`'s own upload that `image` names, and null for anything else. */
const uploadedKey = (image: string | null, user: string) => {
  const match = image?.match(AVATAR_PATH);
  return match && match[1] === user ? `avatars/${match[1]}/${match[2]}.${match[3]}` : null;
};

/** Set the reader's picture from `source`, the uploaded bytes coming in `request` for `upload`. */
export async function setAvatar(env: Env, me: Viewer, source: string, request: Request): Promise<Answer> {
  if (me.anonymous) return { status: 403, body: { detail: 'Sign in to an account to choose a picture.' } };
  const row = await env.ACCOUNTS.prepare('SELECT email,image FROM "user" WHERE id=?').bind(me.id).first<{ email: string; image: string | null }>();
  if (!row) return { status: 404, body: { detail: 'No such user.' } };
  let image: string | null;
  if (source === 'initial') image = null;
  else if (source === 'gravatar') {
    image = await gravatar(row.email);
    if (!image) return { status: 404, body: { detail: 'Gravatar has no picture for this address.' } };
  } else if (source === 'github') {
    const account = await env.ACCOUNTS.prepare("SELECT accountId FROM account WHERE userId=? AND providerId='github'").bind(me.id).first<{ accountId: string }>();
    if (!account) return { status: 404, body: { detail: 'No GitHub account is connected.' } };
    image = `https://avatars.githubusercontent.com/u/${encodeURIComponent(account.accountId)}?v=4`;
  } else if (PICTURED.has(source)) {
    const profile = await env.ACCOUNTS.prepare('SELECT p.image FROM account a JOIN account_profiles p ON p.account=a.id WHERE a.userId=? AND a.providerId=?')
      .bind(me.id, source).first<{ image: string | null }>();
    if (!profile?.image?.startsWith('https://')) return { status: 404, body: { detail: 'That account has no picture.' } };
    image = profile.image;
  } else if (source === 'upload') {
    const type = request.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase() ?? '';
    if (!Object.hasOwn(UPLOAD_FORMATS, type)) return { status: 415, body: { detail: 'Send the picture as WebP, JPEG, or PNG.' } };
    const format = UPLOAD_FORMATS[type as UploadType];
    const bytes = await boundedBytes(request, UPLOAD_MAX);
    if (!bytes) return { status: 413, body: { detail: 'The picture is too large.' } };
    if (!format.match(bytes)) return { status: 415, body: { detail: 'Send the picture as WebP, JPEG, or PNG.' } };
    const name = hex(await crypto.subtle.digest('SHA-256', bytes)).slice(0, 16);
    await env.MEDIA.put(`avatars/${me.id}/${name}.${format.ext}`, bytes, { httpMetadata: { contentType: type, cacheControl: 'public, max-age=31536000, immutable' } });
    image = `/api/avatars/${me.id}/${name}.${format.ext}`;
  } else return { status: 422, body: { detail: 'Unknown picture source.' } };
  await env.ACCOUNTS.prepare('UPDATE "user" SET image=?,updatedAt=? WHERE id=?').bind(image, new Date().toISOString(), me.id).run();
  // An upload the reader has moved on from is removed, and its edge-cache copy is purged.
  const old = uploadedKey(row.image, me.id);
  if (old && old !== uploadedKey(image, me.id)) {
    // The new picture is saved by now, so a store that fails here is logged; deleting the account deletes the rest.
    await env.MEDIA.delete(old).catch(error => console.error('old avatar not deleted', String(error)));
    if (typeof caches !== 'undefined' && typeof caches.default?.delete === 'function') {
      await caches.default.delete(new Request(`https://glyphatlas.org/api/${old}`)).catch(() => {});
    }
  }
  return { status: 200, body: { image } };
}

/** An uploaded picture, which never changes under its name. */
export async function avatar(env: Env, user: string, name: string, ext: AvatarExt = 'webp', ctx?: ExecutionContext): Promise<Response> {
  const cache = typeof caches !== 'undefined' ? caches.default : null;
  const cacheKey = cache ? new Request(`https://glyphatlas.org/api/avatars/${user}/${name}.${ext}`) : null;
  if (cache && cacheKey) {
    const cached = await cache.match(cacheKey).catch(() => undefined);
    if (cached) return cached;
  }
  const object = await env.MEDIA.get(`avatars/${user}/${name}.${ext}`);
  if (!object) return new Response('Not found', { status: 404 });
  const response = new Response(object.body, { headers: { 'content-type': EXT_TYPES[ext], 'cache-control': 'public, max-age=31536000, immutable',
    'x-content-type-options': 'nosniff' } });
  if (cache && cacheKey) {
    const put = cache.put(cacheKey, response.clone()).catch(() => {});
    if (ctx) ctx.waitUntil(put);
    else await put;
  }
  return response;
}

/** Where a user's picture is now, for a sister site to show beside their name. An anonymous or banned user,
 *  one who chose the initial and one who is gone have none. */
export async function picture(env: Env, user: string): Promise<Response> {
  const row = await env.ACCOUNTS.prepare('SELECT image FROM "user" WHERE id=? AND image IS NOT NULL AND isAnonymous IS NOT 1 AND banned IS NOT 1')
    .bind(user).first<{ image: string }>();
  const headers = { 'cache-control': 'public, max-age=300', 'x-content-type-options': 'nosniff' };
  return row?.image ? new Response(null, { status: 302, headers: { ...headers, location: row.image } }) : new Response('Not found', { status: 404, headers });
}
