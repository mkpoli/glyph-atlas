export class RoadmapVoteError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const MAX_KEY_LENGTH = 240;
const MAX_VOTES_PER_USER = 200;
const VALID_KEY_PREFIX = /^(?:src|url|ed|work|part):.+$/;

export function normalizeVoteKey(raw: unknown): string {
  if (typeof raw !== 'string') throw new RoadmapVoteError(400, 'Provide an item_key.');
  const key = raw.trim();
  if (!key || key.length > MAX_KEY_LENGTH || /[\u0000-\u001f\u007f]/.test(key) || !VALID_KEY_PREFIX.test(key)) {
    throw new RoadmapVoteError(400, 'Invalid item_key.');
  }
  return key;
}

export async function listRoadmapVotes(
  env: Env,
  userId: string | null,
): Promise<{ counts: Record<string, number>; mine: string[] }> {
  const countsQuery = env.ATLAS.prepare(
    'SELECT item_key, COUNT(*) AS votes FROM roadmap_votes GROUP BY item_key',
  );

  let countsRows: { item_key: string; votes: number }[];
  let mine: string[] = [];

  if (userId) {
    const mineQuery = env.ATLAS.prepare(
      'SELECT item_key FROM roadmap_votes WHERE user_id = ?1',
    ).bind(userId);
    const [countsResult, mineResult] = await env.ATLAS.batch([countsQuery, mineQuery]);
    countsRows = (countsResult.results ?? []) as { item_key: string; votes: number }[];
    mine = ((mineResult.results ?? []) as { item_key: string }[]).map(r => r.item_key);
  } else {
    const countsResult = await countsQuery.all<{ item_key: string; votes: number }>();
    countsRows = countsResult.results ?? [];
  }

  const counts: Record<string, number> = {};
  for (const row of countsRows) {
    if (row.item_key && row.votes > 0) counts[row.item_key] = Number(row.votes);
  }

  return { counts, mine };
}

export async function toggleRoadmapVote(
  env: Env,
  userId: string,
  input: Record<string, unknown>,
): Promise<{ item_key: string; voted: boolean; count: number }> {
  const itemKey = normalizeVoteKey(input?.item_key);
  const desired = typeof input?.voted === 'boolean' ? input.voted : null;

  let shouldVote: boolean;
  if (desired !== null) {
    shouldVote = desired;
  } else {
    const existing = await env.ATLAS.prepare(
      'SELECT 1 AS ok FROM roadmap_votes WHERE item_key = ?1 AND user_id = ?2',
    ).bind(itemKey, userId).first<{ ok: number }>();
    shouldVote = !existing;
  }

  if (shouldVote) {
    const [existing, held] = await env.ATLAS.batch([
      env.ATLAS.prepare('SELECT 1 AS ok FROM roadmap_votes WHERE item_key = ?1 AND user_id = ?2').bind(itemKey, userId),
      env.ATLAS.prepare('SELECT COUNT(*) AS total FROM roadmap_votes WHERE user_id = ?1').bind(userId),
    ]);
    const alreadyVoted = (existing.results?.length ?? 0) > 0;
    const total = Number(((held.results?.[0] as { total?: number } | undefined)?.total) ?? 0);
    if (!alreadyVoted && total >= MAX_VOTES_PER_USER) {
      throw new RoadmapVoteError(400, `You can vote for at most ${MAX_VOTES_PER_USER} items.`);
    }
  }

  const mutation = shouldVote
    ? env.ATLAS.prepare(
        'INSERT OR IGNORE INTO roadmap_votes (item_key, user_id, created_at) VALUES (?1, ?2, ?3)',
      ).bind(itemKey, userId, new Date().toISOString())
    : env.ATLAS.prepare(
        'DELETE FROM roadmap_votes WHERE item_key = ?1 AND user_id = ?2',
      ).bind(itemKey, userId);

  const [, countResult] = await env.ATLAS.batch([
    mutation,
    env.ATLAS.prepare('SELECT COUNT(*) AS votes FROM roadmap_votes WHERE item_key = ?1').bind(itemKey),
  ]);

  const row = countResult.results?.[0] as { votes?: number } | undefined;
  return { item_key: itemKey, voted: shouldVote, count: Number(row?.votes ?? 0) };
}
