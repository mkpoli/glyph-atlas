import { expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { publicId } from './atlas3';
import { currentItems } from './atlas3Crops';
import { EVIDENCE_SQL, ComponentFormError, componentForms, formEvidence, setComponentForm } from './componentForms';

const CROP = 16777217;

function made() {
  const db = new Database(':memory:');
  for (const name of ['0063_component_forms', '0064_component_form_evidence']) db.exec(readFileSync(join(import.meta.dir, `../migrations-atlas/${name}.sql`), 'utf8'));
  db.exec(`CREATE TABLE crops(id INTEGER PRIMARY KEY); INSERT INTO crops VALUES(${CROP})`);
  const prepare = (sql: string) => ({ bind: (...args: any[]) => ({
    all: async () => ({ results: db.query(sql).all(...args) }),
    first: async () => db.query(sql).get(...args),
    run: async () => { db.query(sql).run(...args) },
  }) });
  return { ATLAS: { prepare }, db } as unknown as Env & { db: Database };
}
const ann = { id: 'ann', admin: false }, bob = { id: 'bob', admin: false }, root = { id: 'root', admin: true };

test('an added form is listed for everyone and taken away only by its adder or an admin', async () => {
  const env = made();
  for (const form of ['⿱丿土', '戶']) await setComponentForm(env, ann, { base: '壬', form, added: true });
  await setComponentForm(env, bob, { base: '壬', form: '戶', added: true });
  expect((await componentForms(env, null)).forms).toHaveLength(2);
  expect((await componentForms(env, bob)).forms.some(row => row.mine)).toBe(false);
  await setComponentForm(env, bob, { base: '壬', form: '戶', added: false });
  expect((await componentForms(env, ann)).forms.filter(row => row.mine)).toHaveLength(2);
  await setComponentForm(env, ann, { base: '壬', form: '戶', added: false });
  await setComponentForm(env, root, { base: '壬', form: '⿱丿土', added: false });
  expect((await componentForms(env, root)).forms).toEqual([]);
});

test('a component is kept under its own character, whatever form storing it picks', async () => {
  const env = made();
  for (const base of ['艹', '艹\u{E0100}']) await setComponentForm(env, ann, { base, form: '木', added: true });
  expect((await componentForms(env, ann)).forms).toEqual([{ base: '艹', form: '木', mine: true, evidence: false }]);
});

test('text that is no form, a description as the component, and the component itself are refused', async () => {
  const env = made();
  for (const input of [{ base: '壬', form: '⿱丿' }, { base: '壬', form: '&GW-no-such;' }, { base: '壬', form: '' }, { base: '⿱丿土', form: '壬' }, { base: '壬', form: '壬' }, { base: '壬', form: 'A' }])
    await expect(setComponentForm(env, ann, { ...input, added: true })).rejects.toThrow(ComponentFormError);
});

test('a form added with a crop open keeps the crop, and one the site does not hold is refused', async () => {
  const env = made(), items = async (_: Env, ids: number[]) => ids.map(id => ({ id: publicId(id), source: '字彙' }));
  expect(await setComponentForm(env, ann, { base: '單', form: '⿱吅甲', crop: publicId(CROP), added: true })).toMatchObject({ evidence: true });
  await setComponentForm(env, ann, { base: '單', form: '⿱吅田', added: true });
  expect((await componentForms(env, null)).forms.map(row => [row.form, row.evidence])).toEqual([['⿱吅田', false], ['⿱吅甲', true]]);
  expect(await formEvidence(env, '單', items)).toEqual({ evidence: [{ form: '⿱吅甲', item: { id: publicId(CROP), source: '字彙' } }] });
  expect(await formEvidence(env, '壬', items)).toEqual({ evidence: [] });
  await expect(setComponentForm(env, ann, { base: '單', form: '⿱吅十', crop: publicId(CROP + 1), added: true })).rejects.toThrow('published');
  // The crop a form first came with stays.
  expect(await setComponentForm(env, bob, { base: '單', form: '⿱吅田', crop: publicId(CROP), added: true })).toMatchObject({ evidence: false, mine: false });
});

test('the crops of a component are read along the key', () => {
  const plan = made().db.query(`EXPLAIN QUERY PLAN ${EVIDENCE_SQL}`).all('單', 60) as { detail: string }[];
  expect(plan.map(row => row.detail).join()).toMatch(/^SEARCH component_forms USING PRIMARY KEY \(base=\?\)$/);
});

test('a crop the site no longer holds is looked for once, however many forms came with it', async () => {
  const asked = async (ids: number[]) => {
    let reads = 0;
    const env = { ATLAS: { prepare: () => ({ bind: () => ({ first: async () => { reads++; return null }, all: async () => { reads++; return { results: [] } } }) }) } } as unknown as Env;
    expect((await currentItems(env, ids, async () => [])).size).toBe(0);
    return reads;
  };
  const once = await asked([CROP]);
  expect(once).toBeGreaterThan(0);
  expect(await asked([CROP, CROP, CROP])).toBe(once);
});
