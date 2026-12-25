import { describe, expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { RoadmapVoteError, listRoadmapVotes, normalizeVoteKey, toggleRoadmapVote } from './roadmapVotes';

function makeDb() {
  const db = new Database(':memory:');
  const sql = readFileSync(join(import.meta.dir, '../migrations-atlas/0032_roadmap_votes.sql'), 'utf8');
  db.exec(sql);
  const ATLAS = {
    prepare(query: string) {
      let args: unknown[] = [];
      const stmt = db.query(query);
      const isSelect = /^\s*SELECT\b/i.test(query);
      return {
        bind(...values: unknown[]) {
          args = values;
          return this;
        },
        async all<T>() {
          return { results: stmt.all(...(args as any[])) as T[] };
        },
        async first<T>() {
          return (stmt.get(...(args as any[])) as T | null) ?? null;
        },
        async run() {
          stmt.run(...(args as any[]));
          return { success: true };
        },
        _exec() {
          if (isSelect) return { results: stmt.all(...(args as any[])) };
          stmt.run(...(args as any[]));
          return { success: true, results: [] };
        },
      };
    },
    async batch(statements: Array<{ _exec(): unknown }>) {
      return statements.map(s => s._exec());
    },
  };
  return { db, env: { ATLAS } as unknown as Env };
}

describe('roadmap priority votes', () => {
  test('normalizeVoteKey rejects empty, unprefixed, control chars, and overly long keys', () => {
    expect(normalizeVoteKey('  work:說文解字注  ')).toBe('work:說文解字注');
    expect(normalizeVoteKey('src:yupian-ncl')).toBe('src:yupian-ncl');
    expect(normalizeVoteKey('part:隸書序|ed:甲書|明刻本|')).toBe('part:隸書序|ed:甲書|明刻本|');
    expect(() => normalizeVoteKey('')).toThrow(RoadmapVoteError);
    expect(() => normalizeVoteKey('   ')).toThrow(RoadmapVoteError);
    expect(() => normalizeVoteKey('arbitrary-key')).toThrow(RoadmapVoteError);
    expect(() => normalizeVoteKey('work:')).toThrow(RoadmapVoteError);
    expect(() => normalizeVoteKey('work:bad\nkey')).toThrow(RoadmapVoteError);
    expect(() => normalizeVoteKey('work:' + 'a'.repeat(240))).toThrow(RoadmapVoteError);
  });

  test('toggles and idempotently sets votes per user and aggregates counts accurately', async () => {
    const { env } = makeDb();

    expect(await listRoadmapVotes(env, null)).toEqual({ counts: {}, mine: [] });

    expect(await toggleRoadmapVote(env, 'u1', { item_key: 'ed:篇海|金崇慶本', voted: true })).toEqual({
      item_key: 'ed:篇海|金崇慶本',
      voted: true,
      count: 1,
    });
    // Idempotent repeat
    expect(await toggleRoadmapVote(env, 'u1', { item_key: 'ed:篇海|金崇慶本', voted: true })).toEqual({
      item_key: 'ed:篇海|金崇慶本',
      voted: true,
      count: 1,
    });
    expect(await toggleRoadmapVote(env, 'u2', { item_key: 'ed:篇海|金崇慶本' })).toEqual({
      item_key: 'ed:篇海|金崇慶本',
      voted: true,
      count: 2,
    });
    expect(await toggleRoadmapVote(env, 'u1', { item_key: 'work:說文長箋' })).toEqual({
      item_key: 'work:說文長箋',
      voted: true,
      count: 1,
    });

    const u1View = await listRoadmapVotes(env, 'u1');
    expect(u1View.counts).toEqual({ 'ed:篇海|金崇慶本': 2, 'work:說文長箋': 1 });
    expect(u1View.mine.sort()).toEqual(['ed:篇海|金崇慶本', 'work:說文長箋']);

    const anonView = await listRoadmapVotes(env, null);
    expect(anonView).toEqual({ counts: { 'ed:篇海|金崇慶本': 2, 'work:說文長箋': 1 }, mine: [] });

    // Explicit unvote
    expect(await toggleRoadmapVote(env, 'u1', { item_key: 'ed:篇海|金崇慶本', voted: false })).toEqual({
      item_key: 'ed:篇海|金崇慶本',
      voted: false,
      count: 1,
    });
    expect((await listRoadmapVotes(env, 'u1')).mine).toEqual(['work:說文長箋']);
  });

  test('uses covering indexes with zero temp B-trees on all vote queries', () => {
    const { db } = makeDb();
    const explain = (sql: string, ...params: unknown[]) =>
      (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(params as any[])) as { detail: string }[])
        .map(r => r.detail)
        .join(' | ');

    const groupPlan = explain('SELECT item_key, COUNT(*) AS votes FROM roadmap_votes GROUP BY item_key');
    expect(groupPlan).toContain('USING COVERING INDEX');
    expect(groupPlan).not.toContain('TEMP B-TREE');

    const userPlan = explain('SELECT item_key FROM roadmap_votes WHERE user_id = ?1', 'u1');
    expect(userPlan).toContain('idx_roadmap_votes_user');
    expect(userPlan).not.toContain('TEMP B-TREE');

    const userCountPlan = explain('SELECT COUNT(*) AS total FROM roadmap_votes WHERE user_id = ?1', 'u1');
    expect(userCountPlan).toContain('idx_roadmap_votes_user');
    expect(userCountPlan).not.toContain('TEMP B-TREE');

    const singlePlan = explain('SELECT COUNT(*) AS votes FROM roadmap_votes WHERE item_key = ?1', 'k1');
    expect(singlePlan).toContain('USING COVERING INDEX');
    expect(singlePlan).not.toContain('TEMP B-TREE');
  });
});
