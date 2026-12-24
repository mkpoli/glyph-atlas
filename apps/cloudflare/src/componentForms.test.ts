import { expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { ComponentFormError, componentForms, setComponentForm } from './componentForms';

function made() {
  const db = new Database(':memory:');
  db.exec(readFileSync(join(import.meta.dir, '../migrations-atlas/0060_component_forms.sql'), 'utf8'));
  const prepare = (sql: string) => ({ bind: (...args: any[]) => ({
    all: async () => ({ results: db.query(sql).all(...args) }),
    first: async () => db.query(sql).get(...args),
    run: async () => { db.query(sql).run(...args) },
  }) });
  return { ATLAS: { prepare } } as unknown as Env;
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
  expect((await componentForms(env, ann)).forms).toEqual([{ base: '艹', form: '木', mine: true }]);
});

test('text that is no form, a description as the component, and the component itself are refused', async () => {
  const env = made();
  for (const input of [{ base: '壬', form: '⿱丿' }, { base: '壬', form: '&GW-no-such;' }, { base: '壬', form: '' }, { base: '⿱丿土', form: '壬' }, { base: '壬', form: '壬' }, { base: '壬', form: 'A' }])
    await expect(setComponentForm(env, ann, { ...input, added: true })).rejects.toThrow(ComponentFormError);
});
