import { afterEach, describe, expect, it } from 'bun:test';
import { rareRecord, recordCode, recordId } from './rare';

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
});
