import type { Env } from '../env';
import { Problem } from '../busy';
import { actorFor, actorStats } from './review';

type Json = Record<string, any>;

export type PageCropRow = {
  id: string;
  page_key: string;
  document_id: string | null;
  x: number;
  y: number;
  w: number;
  h: number;
  character: string | null;
  actor: number;
  user: string | null;
  active: number;
  revision: number;
  created_at: number;
  updated_at: number;
};

const MIN_BOX = 3;
const MAX_COORD = 100_000;
const MAX_CHAR_LEN = 32;

function parseBox(raw: unknown): { x: number; y: number; w: number; h: number } {
  if (!raw || typeof raw !== 'object') throw new Problem(400, 'A box with x, y, w, h is required.');
  const b = raw as Record<string, unknown>;
  const x = Math.round(Number(b.x));
  const y = Math.round(Number(b.y));
  const w = Math.round(Number(b.w));
  const h = Math.round(Number(b.h));
  if (![x, y, w, h].every(Number.isFinite)) throw new Problem(400, 'Box coordinates must be finite numbers.');
  if (x < 0 || y < 0 || w < MIN_BOX || h < MIN_BOX || x + w > MAX_COORD || y + h > MAX_COORD) {
    throw new Problem(400, `Box must be at least ${MIN_BOX}x${MIN_BOX} within page bounds.`);
  }
  return { x, y, w, h };
}

function parseCharacter(raw: unknown): string | null {
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== 'string') throw new Problem(400, 'Character must be a string.');
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if ([...trimmed].length > MAX_CHAR_LEN) throw new Problem(400, 'Character label is too long.');
  return trimmed;
}

export function formatPageCrop(row: PageCropRow): Json {
  return {
    id: row.id,
    line_id: null,
    box: { x: row.x, y: row.y, w: row.w, h: row.h },
    character: row.character,
    code_point: null,
    image: null,
    state: row.character ? 'checked' : 'unreviewed',
    issue: null,
    tone: null,
    image_size: null,
    manual: true,
    revision: row.revision,
  };
}

/** List active user-drawn manual crops on a page. Returns `[]` if the table is not yet migrated. */
export async function listPageCrops(env: Env, pageKey: string): Promise<Json[]> {
  try {
    const res = await env.ATLAS.prepare(
      `SELECT id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at
       FROM page_crops WHERE page_key=? AND active=1 ORDER BY created_at, id`,
    ).bind(pageKey).all<PageCropRow>();
    return (res.results ?? []).map(formatPageCrop);
  } catch (error) {
    if (/no such table:\s*page_crops/i.test(String(error))) return [];
    throw error;
  }
}

async function readJson(request: Request): Promise<Json> {
  try {
    const parsed = await request.json();
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Problem(400, 'Expected a JSON object.');
    }
    return parsed as Json;
  } catch (error) {
    if (error instanceof Problem) throw error;
    throw new Problem(400, 'Invalid JSON body.');
  }
}

/**
 * Handle manual page-crop writes on live pages:
 * - `POST /atlas/pages/:key/units` creates a new user-drawn crop and credits `actor_stats.reviews` (+1).
 * - `POST /atlas/pages/:key/units/:id` updates box/character or retires (`active: false`, decrementing `actor_stats`).
 */
export async function pageCropsRoute(
  env: Env,
  request: Request,
  path: string,
  userId: string,
): Promise<Response | null> {
  const createMatch = path.match(/^\/atlas\/pages\/([^/]+)\/units$/);
  if (createMatch) {
    const pageKey = decodeURIComponent(createMatch[1]);
    const input = await readJson(request);
    const box = parseBox(input.box);
    const character = parseCharacter(input.character);
    const documentId = typeof input.document_id === 'string' && input.document_id.trim()
      ? input.document_id.trim()
      : null;
    const idem = typeof input.idempotency_key === 'string' && input.idempotency_key.trim()
      ? input.idempotency_key.trim().slice(0, 128)
      : null;

    if (idem) {
      const existing = await env.ATLAS.prepare(
        `SELECT id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at
         FROM page_crops WHERE idempotency_key=?`,
      ).bind(idem).first<PageCropRow>();
      if (existing) {
        return Response.json({ item: formatPageCrop(existing) }, { status: 200 });
      }
    }

    const actor = await actorFor(env, userId);
    const now = Date.now();
    const id = `mc:${crypto.randomUUID()}`;
    await env.ATLAS.batch([
      env.ATLAS.prepare(
        `INSERT INTO page_crops(id,page_key,document_id,x,y,w,h,character,actor,user,idempotency_key,active,revision,created_at,updated_at)
         VALUES(?,?,?,?,?,?,?,?,?,?,?,1,0,?,?)`,
      ).bind(id, pageKey, documentId, box.x, box.y, box.w, box.h, character, actor, userId, idem, now, now),
      actorStats(env, actor, 1, 0, now),
    ]);

    const item = formatPageCrop({
      id,
      page_key: pageKey,
      document_id: documentId,
      x: box.x,
      y: box.y,
      w: box.w,
      h: box.h,
      character,
      actor,
      user: userId,
      active: 1,
      revision: 0,
      created_at: now,
      updated_at: now,
    });
    return Response.json({ item }, { status: 201 });
  }

  const updateMatch = path.match(/^\/atlas\/pages\/([^/]+)\/units\/([^/]+)$/);
  if (updateMatch) {
    const pageKey = decodeURIComponent(updateMatch[1]);
    const cropId = decodeURIComponent(updateMatch[2]);
    const existing = await env.ATLAS.prepare(
      `SELECT id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at
       FROM page_crops WHERE id=? AND page_key=?`,
    ).bind(cropId, pageKey).first<PageCropRow>();
    if (!existing) throw new Problem(404, 'Manual crop not found on this page.');

    const input = await readJson(request);
    const now = Date.now();
    const nextBox = input.box !== undefined ? parseBox(input.box) : { x: existing.x, y: existing.y, w: existing.w, h: existing.h };
    const nextChar = input.character !== undefined ? parseCharacter(input.character) : existing.character;
    const nextActive = input.active === false ? 0 : existing.active;
    const nextRev = existing.revision + 1;

    const stmts = [
      env.ATLAS.prepare(
        `UPDATE page_crops SET x=?,y=?,w=?,h=?,character=?,active=?,revision=?,updated_at=? WHERE id=?`,
      ).bind(nextBox.x, nextBox.y, nextBox.w, nextBox.h, nextChar, nextActive, nextRev, now, cropId),
    ];
    if (existing.active === 1 && nextActive === 0) {
      stmts.push(
        env.ATLAS.prepare(
          `UPDATE actor_stats SET reviews=max(0, coalesce(reviews,0)-1) WHERE actor=?`,
        ).bind(existing.actor),
      );
    }
    await env.ATLAS.batch(stmts);

    const updated = formatPageCrop({
      ...existing,
      ...nextBox,
      character: nextChar,
      active: nextActive,
      revision: nextRev,
      updated_at: now,
    });
    return Response.json({ item: updated, active: nextActive === 1 }, { status: 200 });
  }

  return null;
}
