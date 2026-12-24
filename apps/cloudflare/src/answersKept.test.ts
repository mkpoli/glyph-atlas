import { afterEach, beforeEach, expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { answer } from './atlas3Answers';

const before = (globalThis as any).caches;
beforeEach(() => { (globalThis as any).caches = { default: { match: async () => undefined, put: async () => {} } }; });
afterEach(() => { (globalThis as any).caches = before; });

/** A bucket that notes each key it is asked for; a read of a key in `waits` ends when its promise does. */
const bucket = (waits: Record<string, Promise<void>> = {}) => {
  const asked: string[] = [];
  const get = async (key: string) => { asked.push(key); await waits[key]; return new Response(gzipSync(JSON.stringify({ key }))); };
  return { asked, env: { MEDIA: { get } } as unknown as Env };
};
const at = (pub: string) => `v3/pub/${pub}/x.json.gz`;

it('a newer publication lets go of the answers of the one before', async () => {
  const { asked, env } = bucket(), held = new Map<string, any>();
  await answer(env, '20261224T000000Z', 'x.json.gz', held);
  await answer(env, '20261224T000000Z', 'x.json.gz', held);
  await answer(env, '20261225T000000Z', 'x.json.gz', held);
  expect(asked).toEqual([at('20261224T000000Z'), at('20261225T000000Z')]);
  expect([...held.keys()]).toEqual([at('20261225T000000Z')]);
});

it('a read of an older publication that ends late answers and is not kept', async () => {
  let end!: () => void;
  const old = '20261224T000000Z', { env } = bucket({ [at(old)]: new Promise<void>(resolve => { end = resolve; }) }), held = new Map<string, any>();
  const late = answer(env, old, 'x.json.gz', held);
  await answer(env, '20261225T000000Z', 'x.json.gz', held);
  end();
  expect(await late).toEqual({ key: at(old) });
  expect([...held.keys()]).toEqual([at('20261225T000000Z')]);
});
