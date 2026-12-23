import { describe, expect, it } from 'bun:test';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { idsPattern, isOpenPattern, narrows } from './idsPattern';
import { matchIds, type IdsTable } from './idsSearch';

const table: IdsTable = JSON.parse(gunzipSync(readFileSync(new URL('../../review/static/data/ids-search.json.gz', import.meta.url))).toString());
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
  it('is none without an operator first, with a part too many or with what is no part', () => {
    for (const text of ['', '衤', '衤X', '⿰衤刀刀', '⿰衤1', '⿰'.repeat(65)]) expect(idsPattern(text)).toBeNull();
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
  it('takes one letter for one part', () => {
    expect(find('⿰XX', texts)).toBe(sorted('林 朋'));
  });
  it('matches a text that is a description itself, and one with a variation selector', () => {
    expect(find('⿰衤X', '⿰衤龍 ⿰木龍 初\u{E0100}')).toBe(sorted('⿰衤龍 初\u{E0100}'));
  });
});
