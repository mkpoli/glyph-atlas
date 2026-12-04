import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import {
  DEFAULT_PREFERENCES,
  PreferencesError,
  getPreferences,
  hiddenFromRanking,
  isValidTimezone,
  updatePreferences,
} from './preferences';

function setup() {
  const db = new Database(':memory:');
  db.exec('PRAGMA foreign_keys = ON');
  const migrations = new URL('../migrations-accounts/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  const at = '2026-12-04T00:00:00.000Z';
  db.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u1', 'Ada', 'ada@example.test', at, at);
  db.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u2', 'Bea', 'bea@example.test', at, at);
  return { db, env: { ACCOUNTS: d1(db) } as unknown as Env };
}

describe('user preferences', () => {
  it('returns defaults when no row exists and persists partial updates', async () => {
    const { env } = setup();
    expect(await getPreferences(env, 'u1')).toEqual(DEFAULT_PREFERENCES);

    const updated = await updatePreferences(env, 'u1', {
      gamification_ui: false,
      public_ranking: false,
      notify_awards: false,
      timezone: 'Asia/Tokyo',
    }, '2026-12-04T01:00:00.000Z');
    expect(updated).toEqual({
      ...DEFAULT_PREFERENCES,
      gamification_ui: false,
      public_ranking: false,
      notify_awards: false,
      timezone: 'Asia/Tokyo',
    });

    // A partial update preserves previously saved fields.
    const second = await updatePreferences(env, 'u1', { notify_toasts: true }, '2026-12-04T02:00:00.000Z');
    expect(second.gamification_ui).toBe(false);
    expect(second.timezone).toBe('Asia/Tokyo');
    expect(second.notify_toasts).toBe(true);
    expect(await getPreferences(env, 'u1')).toEqual(second);
  });

  it('validates booleans and IANA timezones', async () => {
    const { env } = setup();
    expect(isValidTimezone('UTC')).toBe(true);
    expect(isValidTimezone('Asia/Tokyo')).toBe(true);
    expect(isValidTimezone('America/New_York')).toBe(true);
    expect(isValidTimezone('Not/A_Zone')).toBe(false);
    expect(isValidTimezone('')).toBe(false);

    await expect(updatePreferences(env, 'u1', { timezone: 'Mars/Olympus' })).rejects.toBeInstanceOf(PreferencesError);
    await expect(updatePreferences(env, 'u1', { gamification_ui: 'yes' })).rejects.toBeInstanceOf(PreferencesError);
  });

  it('cascades preferences when the user is deleted and queries by primary key', async () => {
    const { db, env } = setup();
    await updatePreferences(env, 'u1', { public_ranking: false });
    await updatePreferences(env, 'u2', { public_ranking: true });

    expect(await hiddenFromRanking(env, ['u1', 'u2', null, 'missing'])).toEqual(new Set(['u1']));

    const plan = (db.query('EXPLAIN QUERY PLAN SELECT timezone FROM user_preferences WHERE user=?').all('u1') as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(plan).toContain('PRIMARY KEY');
    expect(plan).not.toContain('TEMP B-TREE');

    db.prepare('DELETE FROM "user" WHERE id=?').run('u1');
    expect(db.query('SELECT count(*) AS n FROM user_preferences WHERE user=?').get('u1')).toEqual({ n: 0 });
  });
});
