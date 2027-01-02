import { afterEach, beforeEach, expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { answer, currentPointer } from './atlas3Answers';

const before = (globalThis as any).caches;
beforeEach(() => { (globalThis as any).caches = { default: { match: async () => undefined, put: async () => {} } }; });
afterEach(() => { (globalThis as any).caches = before; });

/** A bucket whose pointer names `pub.now`, noting each answer it is asked for; a read of a key in `waits`
 *  ends when its promise does. */
const bucket = (pub: { now: string }, waits: Record<string, Promise<void>> = {}) => {
  const asked: string[] = [];
  const get = async (key: string) => {
    if (key === 'v3/pointer.json') return new Response(gzipSync(JSON.stringify({ pub: pub.now, through_gen: 1 })));
    asked.push(key); await waits[key];
    return new Response(gzipSync(JSON.stringify({ key })));
  };
  return { asked, env: { MEDIA: { get } } as unknown as Env };
};
// The isolate asks for the pointer again once a minute has passed.
let clock = Date.now();
const point = async (env: Env, pub: { now: string }, to: string) => { pub.now = to; await currentPointer(env, clock += 120_000); };
const OLD = '20261224T000000Z', NEW = '20261225T000000Z';
const at = (pub: string) => `v3/pub/${pub}/x.json.gz`;

it('only the publication the pointer names is kept, whether it moves on or back', async () => {
  const pub = { now: OLD }, { asked, env } = bucket(pub), held = new Map<string, any>();
  for (const now of [OLD, NEW, OLD]) {
    await point(env, pub, now);
    await answer(env, now, 'x.json.gz', held);
    await answer(env, now, 'x.json.gz', held);
    expect([...held.keys()]).toEqual([at(now)]);
  }
  expect(asked).toEqual([at(OLD), at(NEW), at(OLD)]);
});

it('the answers of the publication before are let go of before the next is read', async () => {
  let end!: () => void;
  const pub = { now: OLD }, { env } = bucket(pub, { [at(NEW)]: new Promise<void>(resolve => { end = resolve; }) }), held = new Map<string, any>();
  await point(env, pub, OLD);
  await answer(env, OLD, 'x.json.gz', held);
  await point(env, pub, NEW);
  const next = answer(env, NEW, 'x.json.gz', held);
  expect(held.size).toBe(0);
  end();
  await next;
  expect([...held.keys()]).toEqual([at(NEW)]);
});

it('a read the pointer moves away from answers and is not kept', async () => {
  let end!: () => void;
  const pub = { now: OLD }, { env } = bucket(pub, { [at(OLD)]: new Promise<void>(resolve => { end = resolve; }) }), held = new Map<string, any>();
  await point(env, pub, OLD);
  const late = answer(env, OLD, 'x.json.gz', held);
  await point(env, pub, NEW);
  await answer(env, NEW, 'x.json.gz', held);
  end();
  expect(await late).toEqual({ key: at(OLD) });
  expect([...held.keys()]).toEqual([at(NEW)]);
});

it('a read the pointer leaves and comes back to is kept alone', async () => {
  let end!: () => void;
  const pub = { now: OLD }, { env } = bucket(pub, { [at(OLD)]: new Promise<void>(resolve => { end = resolve; }) }), held = new Map<string, any>();
  await point(env, pub, OLD);
  const slow = answer(env, OLD, 'x.json.gz', held);
  await point(env, pub, NEW);
  await answer(env, NEW, 'x.json.gz', held);
  await point(env, pub, OLD);
  end();
  await slow;
  expect([...held.keys()]).toEqual([at(OLD)]);
});
