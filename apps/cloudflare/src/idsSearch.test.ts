import { describe, expect, it } from 'bun:test';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { idsPattern, isOpenPattern, narrows } from './idsPattern';
import { describedCharacters, idsMatches, matchIds, type IdsTable } from './idsSearch';

const table: IdsTable = gunzipSync(readFileSync(new URL('../../review/static/data/ids-search.txt.gz', import.meta.url))).toString();
const find = (pattern: string, texts: string) => matchIds(table, idsPattern(pattern)!, texts.split(' ')).sort().join(' ');
const sorted = (texts: string) => texts.split(' ').sort().join(' ');

describe('an IDS pattern', () => {
  it('writes every open part ⬚, and one the text ends before', () => {
    expect(idsPattern('⿰衤⬚')).toBe('⿰衤⬚');
    expect(idsPattern('⿰衤？')).toBe('⿰衤⬚');
    expect(idsPattern(' ⿰ 衤 ')).toBe('⿰衤⬚');
    expect(idsPattern('⿱⿰木')).toBe('⿱⿰木⬚⬚');
    expect(idsPattern('⿰衤x')).toBe('⿰衤X');
    expect(idsPattern('⿰衤Ｘ')).toBe('⿰衤X');
  });
  it('is parts held anywhere without an operator', () => {
    expect(idsPattern('衤')).toBe('衤');
    expect(idsPattern(' 木 口 ')).toBe('木口');
    expect(isOpenPattern('木口')).toBe(false);
    expect(narrows('衤')).toBe(true);
  });
  it('is none with an open part and no operator, with a part too many or with what is no part', () => {
    for (const text of ['', 'X', '衤X', '衤⬚', '木⿰', '木1', '木'.repeat(9), '⿰衤刀刀', '⿰衤1', '⿰'.repeat(65)]) expect(idsPattern(text)).toBeNull();
  });
  it('tells an open pattern from a description', () => {
    expect(isOpenPattern('⿰衤X')).toBe(true);
    expect(isOpenPattern('⿰衤')).toBe(true);
    expect(isOpenPattern('⿰衤刀')).toBe(false);
    expect(isOpenPattern('⿰&X-00087;刀')).toBe(false);
    expect(narrows('⿰⬚⬚')).toBe(false);
    expect(narrows('⿰XY')).toBe(false);
    expect(narrows('⿰XX')).toBe(true);
    expect(narrows('⿰衤⬚')).toBe(true);
  });
});

describe('the characters a pattern finds', () => {
  const texts = '初 被 複 裏 衣 依 森 林 朋 明 冧 は 人';
  it('finds a part at the place it is named, whatever stands in the open one', () => {
    expect(find('⿰衤X', texts)).toBe(sorted('初 被 複'));
    expect(find('⿰衤', texts)).toBe(sorted('初 被 複'));
    expect(find('⿰⬚月', texts)).toBe(sorted('朋 明'));
  });
  it('opens a component where the pattern goes deeper', () => {
    expect(find('⿱⬚⿰木木', texts)).toBe(sorted('森 冧'));
  });
  it('takes a named part at every place, in each of a character\'s descriptions', () => {
    expect(find('⿰木⿱X口', '枯 格 林 語 ⿰木⿱龍口')).toBe(sorted('枯 格 ⿰木⿱龍口'));
    expect(find('⿰⿱X口⬚', '故 林 部')).toBe(sorted('故 部'));
  });
  it('groups the parts otherwise only where nothing is found, with a part written as an entity too', () => {
    const [direct, grouped] = ['⿰木⿰&CDP-8BF5;⿰木木', '⿰⿰木&CDP-8BF5;⿰木木'];
    expect(find('⿰木⿰&CDP-8BF5;X', `${direct} ${grouped}`)).toBe(direct);
    expect(find('⿰木⿰&CDP-8BF5;X', grouped)).toBe(grouped);
  });
  it('finds parts with no operator wherever they stand, as often as they are named', () => {
    expect(find('衤', `${texts} 裁`)).toBe(sorted('初 被 複 裏 依 裁'));
    expect(find('木', texts)).toBe(sorted('森 林 冧'));
    expect(find('木木木', texts)).toBe('森');
    expect(find('口木', '枯 杏 困 呆 林 語')).toBe(sorted('枯 杏 呆'));
    expect(find('衤刀', '初 裏 ⿰衤⿱龍刀 初\u{E0100}')).toBe(sorted('初 ⿰衤⿱龍刀 初\u{E0100}'));
  });
  it('reads no part in how two parts overlap or in what is taken away', () => {
    expect(find('一', '女 人 ⿰人㇯木一')).toBe('女');
  });
  it('reads descriptions that name each other alike in any order', () => {
    const circular = '{}\n乙\t⿰甲口\n甲\t⿰乙木';
    for (const order of [['甲', '乙'], ['乙', '甲']]) {
      expect(matchIds(circular, '木木', order)).toEqual([]);
      expect(matchIds(circular, '木口', order).sort()).toEqual(['乙', '甲']);
    }
  });
  it('takes one letter for one part', () => {
    expect(find('⿰XX', texts)).toBe(sorted('林 朋'));
  });
  it('matches a text that is a description itself, and one with a variation selector', () => {
    expect(find('⿰衤X', '⿰衤龍 ⿰木龍 初\u{E0100}')).toBe(sorted('⿰衤龍 初\u{E0100}'));
  });
  it('are kept by the texts asked of, not their number', async () => {
    const kept = new Map<string, Response>(), before = (globalThis as any).caches;
    (globalThis as any).caches = { default: { match: async (r: Request) => kept.get(r.url)?.clone(), put: async (r: Request, a: Response) => { kept.set(r.url, a.clone()); } } };
    try {
      const file = readFileSync(new URL('../../review/static/data/ids-search.txt.gz', import.meta.url)), waits: Promise<unknown>[] = [];
      let reads = 0;
      const env = { ASSETS: { fetch: async () => { reads++; return new Response(file); } } } as unknown as Env;
      const ctx = { waitUntil: (p: Promise<unknown>) => { waits.push(p); } } as unknown as ExecutionContext;
      const ask = async (text: string) => { const found = await idsMatches(env, ctx, 'https://glyphatlas.org', '⿰XX', [text]); await Promise.all(waits); return [...found]; };
      expect(await ask('木')).toEqual([]);
      expect(await ask('林')).toEqual(['林']);
      expect(await ask('林')).toEqual(['林']);
      expect(reads).toBe(2);
    } finally { (globalThis as any).caches = before; }
  });
  it('finds a character of the whole table by its parts at any depth, once a day', async () => {
    const kept = new Map<string, Response>(), before = (globalThis as any).caches;
    (globalThis as any).caches = { default: { match: async (r: Request) => kept.get(r.url)?.clone(), put: async (r: Request, a: Response) => { kept.set(r.url, a.clone()); } } };
    try {
      const file = readFileSync(new URL('../../review/static/data/ids-search.txt.gz', import.meta.url)), waits: Promise<unknown>[] = [];
      let reads = 0;
      const env = { ASSETS: { fetch: async () => { reads++; return new Response(file); } } } as unknown as Env;
      const ctx = { waitUntil: (p: Promise<unknown>) => { waits.push(p); } } as unknown as ExecutionContext;
      for (const pattern of ['竹口口口人小丶', '𥫗品人⺗', '⿱𥫗⿳⿱口⿰口口𠆢⿰小丶']) expect(await describedCharacters(env, ctx, pattern)).toEqual(['𥶟']);
      await Promise.all(waits);
      expect(await describedCharacters(env, ctx, '𥫗品人⺗')).toEqual(['𥶟']);
      expect(reads).toBe(3);
      expect(await describedCharacters({ ASSETS: { fetch: async () => new Response('', { status: 503 }) } } as unknown as Env, ctx, '𥫗朿貝')).toEqual([]);
    } finally { (globalThis as any).caches = before; }
  }, 30_000);
});
