import { afterEach, describe, expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { arithmeticFormula, convertArithmetic, isArithmetic } from './hanArithmetic';
import {
  HAN_INPUT_ORIGIN,
  codeBucket,
  fold,
  forgetHanInputCache,
  hanInputComponentMatches,
  hanInputRecombine,
  hanInputSearch,
  hasHanInputSyntax,
  partBucket,
  readClue,
  readQuery,
  runBucket,
  spellings,
  wordBucket,
} from './hanInput';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
  forgetHanInputCache();
});

function gz(text: string): Response {
  return new Response(gzipSync(Buffer.from(text, 'utf8')), {
    status: 200,
    headers: { 'content-type': 'application/gzip' },
  });
}

describe('hanArithmetic', () => {
  it('recognizes Korean and CBETA arithmetic formulas and rejects codes/dates', () => {
    expect(isArithmetic('氵+青')).toBe(true);
    expect(isArithmetic('日*月')).toBe(true);
    expect(isArithmetic('[木+目]')).toBe(true);
    expect(isArithmetic('木/子')).toBe(true);
    expect(isArithmetic('R+1929')).toBe(false);
    expect(isArithmetic('cangjie5:jnd')).toBe(false);
    expect(isArithmetic('12畫')).toBe(false);
  });

  it('converts Korean and CBETA formulas to IDS and searchable parts', () => {
    expect(convertArithmetic('氵+青', 'korean')).toMatchObject({ ids: '⿰氵青', parts: ['氵', '青'], problems: [] });
    expect(convertArithmetic('日*月', 'general')).toMatchObject({ ids: '⿰日月', parts: ['日', '月'], problems: [] });
    expect(convertArithmetic('[木/子]', 'general')).toMatchObject({ ids: '⿱木子', parts: ['木', '子'], problems: [] });
    expect(convertArithmetic('國-口+王', 'general')).toMatchObject({ ids: '⿻㇯國口王', parts: ['國', '王'], problems: [] });
    expect(arithmeticFormula('氵+青')).toMatchObject({ ids: '⿰氵青', parts: ['氵', '青'] });
  });
});

describe('hanInput clue parsing and folding', () => {
  it('folds Latin, IPA, katakana, and punctuation like han-input', () => {
    expect(fold('Chữ')).toBe('chu');
    expect(fold('tsɿ')).toBe('tsi');
    expect(fold('ユタヘヘミ')).toBe('ゆたへへみ');
    expect(fold('zhōng-wén')).toBe('zhongwen');
  });

  it('parses all han-input clue kinds', () => {
    expect(readClue('U+5B57', true)).toEqual({ kind: 'point', text: 'U+5B57', value: 0x5B57 });
    expect(readClue('u5b57', true)).toEqual({ kind: 'point', text: 'u5b57', value: 0x5B57 });
    expect(readClue('12畫', false)).toEqual({ kind: 'strokes', text: '12畫', value: 12 });
    expect(readClue('8画', true)).toEqual({ kind: 'strokes', text: '8画', value: 8 });
    expect(readClue('聲旁:青', true)).toEqual({ kind: 'role', text: '聲旁:青', role: 'phonetic', part: '青' });
    expect(readClue('形旁：氵', true)).toEqual({ kind: 'role', text: '形旁：氵', role: 'semantic', part: '氵' });
    expect(readClue('phonophore:青', true)).toEqual({ kind: 'role', text: 'phonophore:青', role: 'phonetic', part: '青' });
    expect(readClue('cangjie5:jnd', true)).toEqual({ kind: 'scoped', text: 'cangjie5:jnd', method: 'cangjie5', code: 'jnd' });
    expect(readClue('氵+青', true)).toEqual({ kind: 'arithmetic', text: '氵+青' });
    expect(readClue('⿰氵骨', true)).toEqual({ kind: 'ids', text: '⿰氵骨' });
    expect(readQuery('氵 12畫')).toEqual([
      { kind: 'part', text: '氵' },
      { kind: 'strokes', text: '12畫', value: 12 },
    ]);
    expect(hasHanInputSyntax('氵 12畫')).toBe(true);
    expect(hasHanInputSyntax('12畫')).toBe(true);
    expect(hasHanInputSyntax('聲旁:青')).toBe(true);
    expect(hasHanInputSyntax('cangjie5:jnd')).toBe(true);
    expect(hasHanInputSyntax('氵+青')).toBe(true);
    expect(hasHanInputSyntax('時')).toBe(false);
  });

  it('expands component spellings using IWDS variants', () => {
    const variants = { component: { '匕': [{ component: '七', group: 'ucv' }] } };
    expect(spellings(['口', '匕'], variants)).toEqual([['口', '匕'], ['口', '七']]);
  });
});

describe('hanInputSearch against sharded data', () => {
  function mockShards(files: Record<string, string>) {
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      const prefix = `${HAN_INPUT_ORIGIN}/data/`;
      if (url.startsWith(prefix)) {
        const key = url.slice(prefix.length);
        if (key in files) return gz(files[key]);
      }
      return new Response('', { status: 404 });
    }) as typeof fetch;
  }

  const baseFiles = {
    'chars.tsv.gz': [
      '清\t10\t11\t水',
      '滑\t20\t13\t水',
      '江\t30\t6\t水',
      '河\t40\t8\t水',
      '請\t50\t15\t言',
      '叱\t60\t5\t口',
    ].join('\n'),
    'variants.json.gz': JSON.stringify({
      component: { '匕': [{ component: '七', group: 'ucv' }] },
    }),
    'roles.tsv.gz': [
      '清\t氵\t青\trcc\t⿰氵青\tcmn\tqīng\t',
      '請\t訁\t青\trcc\t⿰訁青\tcmn\tqǐng\t',
      '江\t氵\t工\trcc\t⿰氵工\tcmn\tjiāng\t',
    ].join('\n'),
    [`p/${partBucket('氵')}.gz`]: '氵\t清滑江河\n',
    [`p/${partBucket('青')}.gz`]: '青\t清請\n',
    [`g/${runBucket('氵青')}.gz`]: '氵青\t清\n',
    [`g/${runBucket('口七')}.gz`]: '口七\t叱\n',
    [`c/${codeBucket(fold('jnd'))}.gz`]: [
      'jnd\tjnd\tcangjie5\t滑',
      'jnd\tjnd\twubi86\t清',
      'jnda\tjnda\tcangjie5\t江',
    ].join('\n'),
    [`r/${codeBucket(fold('じ'))}.gz`]: [
      'じ\tジ\t1\t河清',
      'じ\tじ\t2\t河',
    ].join('\n'),
    [`m/${wordBucket('river')}.gz`]: 'river\t江河\n',
  };

  it('intersects multi-clue queries and sorts by frequency rank', async () => {
    mockShards(baseFiles);
    expect(await hanInputSearch('氵 11畫', 8)).toEqual({ chars: ['清'], more: 0 });
    expect(await hanInputSearch('river ジ', 8)).toEqual({ chars: ['河'], more: 0 });
    expect(await hanInputSearch('形旁:氵 聲旁:青', 8)).toEqual({ chars: ['清'], more: 0 });
  });

  it('supports scoped method codes, unscoped codes, readings, meanings, roles, and stroke counts', async () => {
    mockShards(baseFiles);
    expect(await hanInputSearch('cangjie5:jnd', 8)).toEqual({ chars: ['滑', '江'], more: 0 });
    expect(await hanInputSearch('jnd', 8)).toEqual({ chars: ['滑', '清', '江'], more: 0 });
    expect(await hanInputSearch('river', 8)).toEqual({ chars: ['江', '河'], more: 0 });
    expect(await hanInputSearch('聲旁:青', 8)).toEqual({ chars: ['清', '請'], more: 0 });
    expect(await hanInputSearch('13畫', 8)).toEqual({ chars: ['滑'], more: 0 });
  });

  it('expands component variants for part runs and arithmetic formulas', async () => {
    mockShards(baseFiles);
    expect(await hanInputComponentMatches(['口', '匕'], 8)).toEqual(['叱']);
    expect(await hanInputSearch('氵+青', 8)).toEqual({ chars: ['清'], more: 0, ids: '⿰氵青' });
  });

  it('recombines components across 2–3 Han characters (e.g. 搖木 -> 榣, 𢪮)', async () => {
    mockShards({
      'chars.tsv.gz': [
        '搖\t100\t13\t手',
        '木\t50\t4\t木',
        '扌\t999\t3\t手',
        '䍃\t999\t10\t缶',
        '榣\t200\t14\t木',
        '𢪮\t300\t7\t手',
      ].join('\n'),
      'variants.json.gz': JSON.stringify({ component: {} }),
      [`i/${partBucket('搖')}.gz`]: '搖\t⿰扌䍃\tGHTJKV\tsrc\n',
      [`g/${runBucket('木䍃')}.gz`]: '木䍃\t榣\t⿰榣\n',
      [`g/${runBucket('扌木')}.gz`]: '扌木\t𢪮\t⿰𢪮\n',
    });
    const res = await hanInputRecombine(['搖', '木'], new Set(), 8);
    expect(res).toEqual({
      elements: ['搖', '木', '扌', '䍃'],
      recombined: [
        { char: '榣', ids: '⿰木䍃' },
        { char: '𢪮', ids: '⿰扌木' },
      ],
      contained: [],
      more: 0,
    });
    // Overflow reports remaining matches when capped by limit
    const capped = await hanInputRecombine(['搖', '木'], new Set(), 1);
    expect(capped?.recombined).toEqual([{ char: '榣', ids: '⿰木䍃' }]);
    expect(capped?.more).toBe(1);
    expect(await hanInputRecombine(['搖'], new Set(), 8)).toBeNull();
  });

  it('bounds total shard fetches on 3-char recombination and evaluates containment per description', async () => {
    let fetches = 0;
    const files: Record<string, string> = {
      'chars.tsv.gz': '舟\t10\t6\t舟\n扎\t20\t4\t手\n搬\t30\t13\t手\n般\t40\t10\t舟\n扌\t999\t3\t手\n乚\t999\t1\t乙\n',
      'variants.json.gz': JSON.stringify({ component: {} }),
      [`i/${partBucket('扎')}.gz`]: '扎\t⿰扌乚\tG\tsrc\n',
      [`i/${partBucket('搬')}.gz`]: '搬\t⿰扌攵\tG\tsrc\n搬\t⿰扌般\tG\tsrc\n',
      [`i/${partBucket('般')}.gz`]: '般\t⿰舟殳\tG\tsrc\n',
      [`p/${partBucket('舟')}.gz`]: '舟\t般搬\n',
      [`p/${partBucket('扌')}.gz`]: '扌\t扎搬\n',
    };
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      const prefix = `${HAN_INPUT_ORIGIN}/data/`;
      if (url.startsWith(prefix)) {
        const key = url.slice(prefix.length);
        if (key !== 'chars.tsv.gz' && key !== 'variants.json.gz') fetches += 1;
        if (key in files) return gz(files[key]);
      }
      return new Response('', { status: 404 });
    }) as typeof fetch;
    const res = await hanInputRecombine(['舟', '扎'], new Set(), 8);
    // Selects the description that actually supports the matched pair (⿰扌般), not the first unrelated one (⿰扌攵)
    expect(res?.contained).toEqual([{ char: '搬', ids: '⿰扌般' }]);
    expect(fetches).toBeLessThanOrEqual(36);

    // Dense 3-char query stays strictly within the shared 36-fetch budget
    fetches = 0;
    await hanInputRecombine(['明', '河', '清'], new Set(), 8);
    expect(fetches).toBeLessThanOrEqual(36);
  });

  it('falls back cleanly when han.mkpo.li is unreachable', async () => {
    globalThis.fetch = (async () => { throw new Error('offline'); }) as unknown as typeof fetch;
    expect(await hanInputSearch('氵 11畫', 8)).toEqual({ chars: [], more: 0 });
    expect(await hanInputComponentMatches(['口', '匕'], 8)).toEqual([]);
    expect(await hanInputRecombine(['搖', '木'], new Set(), 8)).toEqual({ elements: ['搖', '木'], recombined: [], contained: [], more: 0 });
  });
});
