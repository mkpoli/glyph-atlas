import { beforeEach, describe, expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { IDS_DIGITS, LIST_PAGE, SUMMARY_DIGITS, cardList, characterObject, characterIds, familySummaries, referenceShard, structureSource } from './atlas3Reference';

const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
} };
beforeEach(() => edge.clear());

function bucket(objects: Record<string, unknown>) {
  const reads: string[] = [];
  const MEDIA = { get: async (name: string) => {
    reads.push(name);
    const value = objects[name];
    return value === undefined ? null : { arrayBuffer: async () => new Uint8Array(gzipSync(JSON.stringify(value))).buffer };
  } };
  return { env: { MEDIA } as unknown as Env, reads };
}

describe('reference objects', () => {
  it('name a shard by the first hex digits of the SHA-256, as reference.py does', async () => {
    // Python: hashlib.sha256(key.encode()).hexdigest()[:digits]
    expect(await referenceShard('U+3042', SUMMARY_DIGITS)).toBe('08e');
    expect(await referenceShard('好', IDS_DIGITS)).toBe('f8');
  });

  it('read a card by its code points and answer null for one no card has', async () => {
    const { env } = bucket({ 'v3/reference/char/U+3042-U+3099.json.gz': { grapheme: 9 } });
    expect((await characterObject(env, 'U+3042 U+3099'))?.grapheme).toBe(9);
    expect(await characterObject(env, 'U+0000')).toBeNull();
  });

  it('read each family shard once and answer only the families asked for', async () => {
    const a = await referenceShard('U+3044', SUMMARY_DIGITS), b = await referenceShard('U+3046', SUMMARY_DIGITS);
    // Each shard also holds a family nobody asked for.
    const { env, reads } = bucket({
      [`v3/reference/summary/${a}.json.gz`]: { 'U+3044': { 'U+3044': { char: 'い' }, 'U+1B006': { char: '𛀆' } }, 'U+9999': { 'U+9999': { char: '香' } } },
      [`v3/reference/summary/${b}.json.gz`]: { 'U+3046': { 'U+3046': { char: 'う' } }, 'U+6C34': { 'U+6C34': { char: '水' } } } });
    const found = await familySummaries(env, ['U+3044', 'U+3044', 'U+3046']);
    expect([...found.keys()].sort()).toEqual(['U+1B006', 'U+3044', 'U+3046']);
    expect(found.get('U+1B006')).toEqual({ char: '𛀆' });
    expect(reads.length).toBe(2);
    expect((await familySummaries(env, ['U+3099'])).size).toBe(0);
  });

  it('find a structure and answer null for a character the shard lacks', async () => {
    const { env } = bucket({
      [`v3/reference/ids/${await referenceShard('姥', IDS_DIGITS)}.json.gz`]: { '姥': [['⿰女老'], null, ['st:0123456789abcdef0123456789abcdef', '⿰女老']] },
      [`v3/reference/ids/${await referenceShard('峰', IDS_DIGITS)}.json.gz`]: { '峰': [['⿰山夆'], null] } });
    expect(await characterIds(env, '姥')).toEqual({ sequences: ['⿰女老'], shapes: null,
      structure: { id: 'st:0123456789abcdef0123456789abcdef', label: '⿰女老' }, ucv: [], grid: null });
    expect(await characterIds(env, '峰')).toEqual({ sequences: ['⿰山夆'], shapes: null, structure: null, ucv: [], grid: null });
    expect(await characterIds(env, 'constructor')).toBeNull();
  });

  it('read a UCV grid after the UCV forms, or after an empty list where there are none', async () => {
    const tee = '\u6703\u{E0103}';
    const { env } = bucket({
      [`v3/reference/ids/${await referenceShard('獪', IDS_DIGITS)}.json.gz`]: { '獪': [['⿰犭會'], null, null, [],
        ['188', ['亼', '丁'], ['會', '㑹'], [['亼', '會', [['獪', 'char', '']]], ['丁', '會', [[`⿰犭${tee}`, 'ids', '']]],
          ['亼', '㑹', []], ['丁', '㑹', [['獪\u{E0100}', 'figure', 'MJ000000']]]]]] } });
    expect((await characterIds(env, '獪'))?.grid).toEqual({ ucv: '188', rows: ['亼', '丁'], cols: ['會', '㑹'], cells: [
      { row: '亼', col: '會', forms: [{ text: '獪', kind: 'char', mj: '' }] },
      { row: '丁', col: '會', forms: [{ text: `⿰犭${tee}`, kind: 'ids', mj: '' }] },
      { row: '亼', col: '㑹', forms: [] },
      { row: '丁', col: '㑹', forms: [{ text: '獪\u{E0100}', kind: 'figure', mj: 'MJ000000' }] }] });
  });

  it('name the policy the structures were read under, or null before a load carries one', async () => {
    const source = { scheme: 'babelstone-ids', version: '2025-06-27', policy: 'structure-v1' };
    expect(await structureSource(bucket({ 'v3/reference/structure.json.gz': source }).env)).toEqual(source);
  });

  it('page a list across two objects at most', async () => {
    const items = Array.from({ length: LIST_PAGE + 10 }, (_, i) => ({ i }));
    const { env, reads } = bucket({
      'v3/reference/list/graphemes/0.json.gz': { total: items.length, offset: 0, items: items.slice(0, LIST_PAGE) },
      'v3/reference/list/graphemes/1.json.gz': { total: items.length, offset: LIST_PAGE, items: items.slice(LIST_PAGE) } });
    const page = await cardList(env, 'graphemes', LIST_PAGE - 2, 5);
    expect(page).toEqual({ items: items.slice(LIST_PAGE - 2, LIST_PAGE + 3), total: LIST_PAGE + 10 });
    expect(reads.length).toBe(2);
  });
});
