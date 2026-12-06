export class RoadmapVoteError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const MAX_KEY_LENGTH = 240;

export function normalizeVoteKey(raw: unknown): string {
  if (typeof raw !== 'string') throw new RoadmapVoteError(400, 'Provide an item_key.');
  const key = raw.trim();
  if (!key || key.length > MAX_KEY_LENGTH || /[\u0000-\u001f\u007f]/.test(key)) {
    throw new RoadmapVoteError(400, 'Invalid item_key.');
  }
  return key;
}

export async function listRoadmapVotes(
  env: Env,
  userId: string | null,
): Promise<{ counts: Record<string, number>; mine: string[] }> {
  const countsResult = await env.ATLAS.prepare(
    'SELECT item_key, COUNT(*) AS votes FROM roadmap_votes GROUP BY item_key',
  ).all<{ item_key: string; votes: number }>();

  const counts: Record<string, number> = {};
  for (const row of countsResult.results ?? []) {
    if (row.item_key && row.votes > 0) counts[row.item_key] = Number(row.votes);
  }

  let mine: string[] = [];
  if (userId) {
    const mineResult = await env.ATLAS.prepare(
      'SELECT item_key FROM roadmap_votes WHERE user_id = ?1',
    ).bind(userId).all<{ item_key: string }>();
    mine = (mineResult.results ?? []).map(r => r.item_key);
  }

  return { counts, mine };
}

export async function toggleRoadmapVote(
  env: Env,
  userId: string,
  input: Record<string, unknown>,
): Promise<{ item_key: string; voted: boolean; count: number }> {
  const itemKey = normalizeVoteKey(input?.item_key);

  const existing = await env.ATLAS.prepare(
    'SELECT 1 AS ok FROM roadmap_votes WHERE item_key = ?1 AND user_id = ?2',
  ).bind(itemKey, userId).first<{ ok: number }>();

  let voted: boolean;
  if (existing) {
    await env.ATLAS.prepare(
      'DELETE FROM roadmap_votes WHERE item_key = ?1 AND user_id = ?2',
    ).bind(itemKey, userId).run();
    voted = false;
  } else {
    await env.ATLAS.prepare(
      'INSERT OR IGNORE INTO roadmap_votes (item_key, user_id, created_at) VALUES (?1, ?2, ?3)',
    ).bind(itemKey, userId, new Date().toISOString()).run();
    voted = true;
  }

  const row = await env.ATLAS.prepare(
    'SELECT COUNT(*) AS votes FROM roadmap_votes WHERE item_key = ?1',
  ).bind(itemKey).first<{ votes: number }>();

  return { item_key: itemKey, voted, count: Number(row?.votes ?? 0) };
}
