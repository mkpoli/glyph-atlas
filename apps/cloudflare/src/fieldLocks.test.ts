import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync, readdirSync } from 'node:fs';
import { d1 } from './forms.test';
import {
  FIELD, FIELDS, auditLockStatement, cutWritableSql, encodeLockValue, fieldLocksQuery,
  fieldWritableSql, lockFieldStatement, releaseFieldLockStatement,
} from './fieldLocks';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(name => name.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  db.exec(`INSERT OR IGNORE INTO codes(field,code,key) VALUES
    ('state',0,'pending'),('state',1,'checked'),('state',2,'flagged');
    INSERT INTO crops(id,kind,book,char,form,style,state,quiz,shuffle,cut,revision) VALUES(1,0,1,1,1,1,0,1,1,0,0);`);
  return { db, env: { ATLAS: d1(db) } as unknown as Env };
}

function writable(db: Database, field: 0 | 1 | 2 | 3): boolean {
  return (db.query(`SELECT ${fieldWritableSql('c', field)} AS ok FROM crops c WHERE c.id=1`).get() as { ok: number }).ok === 1;
}

function cutWritable(db: Database): boolean {
  return (db.query(`SELECT ${cutWritableSql('c')} AS ok FROM crops c WHERE c.id=1`).get() as { ok: number }).ok === 1;
}

describe('field-lock guards', () => {
  it('adds independent provenance columns and lock/audit tables', () => {
    const { db } = setup();
    const columns = new Set((db.query('PRAGMA table_info(crops)').all() as { name: string }[]).map(row => row.name));
    for (const name of ['bbox_run', 'grapheme_run', 'form_run', 'style_run']) expect(columns.has(name)).toBe(true);
    expect((db.query("SELECT count(*) AS n FROM sqlite_master WHERE type='table' AND name IN ('crop_field_locks','field_lock_audit')").get() as { n: number }).n).toBe(2);
  });

  it('guards a field independently and also stops for flagged states and effective form issues', async () => {
    const { db, env } = setup();
    for (const field of FIELDS) expect(writable(db, field)).toBe(true);
    expect(cutWritable(db)).toBe(true);

    await lockFieldStatement(env, { crop: 1, field: FIELD.style, cut: 0, revision: 0, value: 'regular',
      actor: 'reviewer-1', submission: 'u1:s1', at: 10 }).run();
    expect(writable(db, FIELD.style)).toBe(false);
    for (const field of [FIELD.bbox, FIELD.grapheme, FIELD.form]) expect(writable(db, field)).toBe(true);
    expect(cutWritable(db)).toBe(false);
    expect(db.query(fieldLocksQuery()).get(1)).toEqual({
      field: FIELD.style, cut: 0, revision: 0, verified_value: '"regular"',
      actor: 'reviewer-1', submission: 'u1:s1', at: 10,
    });

    db.exec('UPDATE crops SET state=2 WHERE id=1');
    for (const field of FIELDS) expect(writable(db, field)).toBe(false);
    db.exec('UPDATE crops SET state=0 WHERE id=1; DELETE FROM crop_field_locks');
    for (const field of FIELDS) expect(writable(db, field)).toBe(true);

    db.exec("INSERT INTO form_glyphs(crop,family,decision,issue) VALUES(1,'U+4E00','d1','character')");
    for (const field of FIELDS) expect(writable(db, field)).toBe(false);
    db.exec(`DELETE FROM form_glyphs;
      INSERT INTO form_clusters(id,key,family,label,count,coherence,shape_position,size_position,list,issue)
        VALUES(1,'c1','U+4E00','一',1,1,0,0,'l1','crop');
      UPDATE crops SET cluster=1 WHERE id=1;`);
    for (const field of FIELDS) expect(writable(db, field)).toBe(false);
    db.exec("UPDATE form_clusters SET issue='mixed' WHERE id=1");
    for (const field of FIELDS) expect(writable(db, field)).toBe(true);
  });

  it('leaves an empty field open under a flag, unless a claim names its value', async () => {
    const { db, env } = setup();
    db.exec('UPDATE crops SET state=2,char=NULL WHERE id=1');
    expect(writable(db, FIELD.grapheme)).toBe(true);
    expect(cutWritable(db)).toBe(false);
    await lockFieldStatement(env, { crop: 1, field: FIELD.grapheme, cut: 0, revision: 0, value: '羫',
      actor: 'reviewer-1', submission: 'u1:s1', at: 10 }).run();
    expect(writable(db, FIELD.grapheme)).toBe(false);
  });

  it('writes canonical lock values, releases locks and appends audit rows', async () => {
    const { db, env } = setup();
    expect(encodeLockValue({ y: 2, x: 1, h: 4, w: 3 })).toBe('{"h":4,"w":3,"x":1,"y":2}');
    await lockFieldStatement(env, { crop: 1, field: FIELD.grapheme, cut: 0, revision: 0, value: '一',
      actor: 'u1', submission: 's1', at: 5 }).run();
    await auditLockStatement(env, { crop: 1, field: FIELD.grapheme, action: 'invalidate', oldCut: 0, newCut: 1,
      oldValue: '一', newValue: null, actor: 'publisher', reason: 'redraw', at: 6 }).run();
    expect(db.query('SELECT action,old_cut,new_cut,old_value,new_value,actor,reason,at FROM field_lock_audit').get())
      .toEqual({ action: 'invalidate', old_cut: 0, new_cut: 1, old_value: '"一"', new_value: null,
        actor: 'publisher', reason: 'redraw', at: 6 });
    await releaseFieldLockStatement(env, 1, FIELD.grapheme).run();
    expect(db.query('SELECT count(*) AS n FROM crop_field_locks').get()).toEqual({ n: 0 });
  });
});
