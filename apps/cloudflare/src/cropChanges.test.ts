import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { cropAssertionsQuery, cropChanges, cropEventsQuery } from './cropChanges';

function migrated(dir: string) {
  const db = new Database(':memory:');
  const migrations = new URL(`../${dir}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  return db;
}

function setup() {
  const atlas = migrated('migrations-atlas');
  const accounts = migrated('migrations-accounts');
  const at = '2026-12-04T00:00:00.000Z';
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,image,createdAt,updatedAt,isAnonymous) VALUES(?,?,?,1,?,?,?,?)`)
    .run('u1', 'Ada', 'ada@example.test', '/p/ada.webp', at, at, null);
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,image,createdAt,updatedAt,isAnonymous) VALUES(?,?,?,1,?,?,?,?)`)
    .run('u2', 'anon-00aa', 'anon@example.invalid', null, at, at, 1);

  atlas.exec(`
    INSERT OR IGNORE INTO codes(field,code,key) VALUES
      ('kind',0,'match'),('kind',1,'wrong'),('kind',2,'unsure'),('kind',3,'undo'),('kind',99,'mark'),
      ('state',1,'checked'),('state',2,'flagged'),
      ('issue',1,'wrong_character'),
      ('style',1,'kaishu');
    INSERT INTO graphemes(id,text) VALUES(1,'明');
    INSERT INTO actors(id,key,user,via,at) VALUES(1,'u1','u1','account',1),(2,'u2','u2','anonymous',1);
    INSERT INTO submissions(id,key,actor,request,response,at) VALUES(1,'s1',1,'{}','{}',1000),(2,'s2',2,'{}','{}',2000);
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,state,label,style,note)
      VALUES(10,42,1,0,0,1,1,1733270400000,0,1,1,1,'clear');
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,state)
      VALUES(11,42,2,0,0,2,2,1733270500000,99,1);
    INSERT INTO assertions(id,submission,crop,subject,predicate,object,tier,asserted_by,asserted_at)
      VALUES('a1','sub1',42,'c:42','has_form','fm:1','observed','u1','2026-12-04T01:00:00.000Z'),
            ('a2',NULL,42,'c:42','has_form','fm:2','derived','model','2026-12-04T02:00:00.000Z');
    INSERT INTO assertion_actions(id,submission,assertion,action,actor,at)
      VALUES('x1','sub2','a1','accept','u2','2026-12-04T03:00:00.000Z');
  `);

  return { atlas, accounts, env: { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env };
}

describe('per-crop change attribution', () => {
  it('returns review events, human claims, and rulings newest first with resolved people', async () => {
    const { env } = setup();
    const list = await cropChanges(env, 42);
    expect(list).toEqual([
      { id: 'ax:x1', at: '2026-12-04T03:00:00.000Z', type: 'action', kind: 'accept', user: 'u2', name: 'anon-00aa', image: null, anonymous: true },
      { id: 'as:a1', at: '2026-12-04T01:00:00.000Z', type: 'claim', kind: 'has_form', user: 'u1', name: 'Ada', image: '/p/ada.webp', anonymous: false },
      { id: 'ev:10', at: '2024-12-04T00:00:00.000Z', type: 'review', kind: 'match', state: 'checked', issue: null, style: 'kaishu', label: '明', note: 'clear', user: 'u1', name: 'Ada', image: '/p/ada.webp', anonymous: false },
    ]);
  });

  it('uses the events (crop, revision) key and assertion_crop indexes without full table scans', () => {
    const { atlas } = setup();
    const evPlan = (atlas.query(`EXPLAIN QUERY PLAN ${cropEventsQuery()}`).all(42, 20) as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(evPlan).toContain('sqlite_autoindex_events_1');
    expect(evPlan).not.toContain('TEMP B-TREE');
    const asPlan = (atlas.query(`EXPLAIN QUERY PLAN ${cropAssertionsQuery()}`).all(42, 20) as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(asPlan).toContain('assertion_crop');
  });
});
