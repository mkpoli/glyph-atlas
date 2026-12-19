import { afterEach, describe, expect, it } from 'bun:test';
import { rareMatchRecords, rareMatches, rareOf, rareRecord, recordCode, recordId } from './rare';

const real = globalThis.fetch;
afterEach(() => { globalThis.fetch = real; });
const answering = (body: unknown, status = 200) => {
  globalThis.fetch = (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;
};

describe('Rare Character Compendium codes', () => {
  it('reads the codes the Compendium writes and nothing else', () => {
    expect(recordId('R+1929')).toBe(0x1929);
    expect(recordId(' r+00a1 ')).toBe(0xA1);
    expect(recordId('R 1929')).toBe(0x1929);
    expect(recordId('Ｒ＋１９２９')).toBe(0x1929);
    expect(recordId('R+10000')).toBe(0x10000);
    for (const text of ['R+129', 'R+0000', 'R+01929', 'U+1929', 'R+12G9', '1929', '']) expect(recordId(text)).toBeNull();
    expect(recordCode(0xA1)).toBe('R+00A1');
    expect(recordCode(0x10000)).toBe('R+10000');
  });

  it('takes the record the code names and its description sequence', async () => {
    answering([{ id: 9, ids: '⿰木木' }, { id: 6441, ids: '⿰石解' }]);
    expect(await rareRecord(6441)).toEqual({ id: 6441, code: 'R+1929', ids: '⿰石解' });
  });

  it('has no record for an absent id, a description Glyph Atlas cannot name, or a failing Compendium', async () => {
    answering([{ id: 9, ids: '⿰木木' }]);
    expect(await rareRecord(6441)).toBeNull();
    answering([{ id: 6441, ids: '石' }]);
    expect(await rareRecord(6441)).toBeNull();
    answering({ error: 'down' }, 503);
    expect(await rareRecord(6441)).toBeNull();
    globalThis.fetch = (async () => { throw new Error('offline'); }) as unknown as typeof fetch;
    expect(await rareRecord(6441)).toBeNull();
  });

  it('finds matching record codes for a description sequence and keeps failures uncached', async () => {
    const calls: { url: string; init?: RequestInit & { cf?: Record<string, unknown> } }[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init: init as RequestInit & { cf?: Record<string, unknown> } });
      return Response.json([
        { id: 6441, ids: '⿰石解' },
        { id: 6441, ids: '⿰石解' },
        { id: 9001, ids: '⿰石解' },
        { id: 0 },
        { id: -3 },
        { id: 1.5 },
        { id: 'x' },
        null,
      ]);
    }) as typeof fetch;
    expect(await rareMatches('⿰石解')).toEqual(['R+1929', 'R+2329']);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('https://rare.glyphatlas.org/api/match?ids=%E2%BF%B0%E7%9F%B3%E8%A7%A3');
    expect(calls[0].init?.cf).toEqual({ cacheTtlByStatus: { '200-299': 3600, '300-599': 0 }, cacheEverything: true });
    // Preserves compatibility ideographs in IDS queries rather than collapsing them via NFC.
    await rareMatches('⿰\uFA55解');
    expect(calls[1].url).toBe('https://rare.glyphatlas.org/api/match?ids=%E2%BF%B0%EF%A9%95%E8%A7%A3');
  });

  it('skips non-IDS queries and returns empty on absent, invalid, or failing Compendium responses', async () => {
    let called = 0;
    globalThis.fetch = (async () => { called++; return Response.json([{ id: 6441 }]); }) as unknown as typeof fetch;
    for (const invalid of ['', '石', '⿰石', 'R+1929']) expect(await rareMatches(invalid)).toEqual([]);
    expect(called).toBe(0);

    answering([]);
    expect(await rareMatches('⿰石解')).toEqual([]);
    answering({ error: 'bad' }, 200);
    expect(await rareMatches('⿰石解')).toEqual([]);
    answering({ error: 'down' }, 503);
    expect(await rareMatches('⿰石解')).toEqual([]);
    globalThis.fetch = (async () => { throw new Error('offline'); }) as unknown as typeof fetch;
    expect(await rareMatches('⿰石解')).toEqual([]);
  });

  it('reads what each matched record is encoded as and the character it is a written form of', async () => {
    answering([
      { id: 8222, ids: '⿱山敢', encoded: '𭗐', relations: [{ character: '巖', relationship: 'homograph' }, { character: '嵌', relationship: 'erroneous' }] },
      { id: 8223, ids: '⿱山敢', relations: [{ character: '巖', relationship: 'unifiable' }, { character: '嵌', relationship: 'similar' }] },
      { id: 8224, ids: '⿱山敢', encoded: 'U+2D5D0', relations: [{ character: '⿱山甘', relationship: 'variant' }, { character: 7, relationship: 'variant' }] },
      { id: 8225, ids: '⿱山敢', encoded: '\uE000', relations: [{ character: '巖', relationship: 'unifiable' }, { character: '嵌', relationship: 'variant' }] },
      { id: 8222, ids: '⿱山敢' },
    ]);
    expect(await rareMatchRecords('⿱山敢')).toEqual([
      { code: 'R+201E', encoded: '𭗐', formOf: '嵌' },
      { code: 'R+201F', encoded: '巖' },
      { code: 'R+2020' },
      { code: 'R+2021', encoded: '巖' },
    ]);
  });

  it('formats single and homograph rare fields cleanly', () => {
    expect(rareOf([])).toEqual({});
    expect(rareOf(['R+1929'])).toEqual({ rare: { code: 'R+1929' } });
    expect(rareOf(['R+1929', 'R+2329'])).toEqual({ rare: { code: 'R+1929', codes: ['R+1929', 'R+2329'] } });
  });
});
