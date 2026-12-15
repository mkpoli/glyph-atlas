import { afterEach, describe, expect, it } from 'bun:test';
import { TABLE } from './irgWorkingSet.fixture';
import { candidateIndex, candidateNamed, candidateTerm, candidatesOf, forgetWorkingSet, irgOf, parseWorkingSet, workingSet, WORKING_SET_TABLE } from './irgWorkingSet';


const real = globalThis.fetch;
afterEach(() => { globalThis.fetch = real; forgetWorkingSet(); });

describe('IRG Working Set 2024 candidates', () => {
  const list = parseWorkingSet(TABLE), index = candidateIndex(list);

  it('reads every well-formed row, and labels only those under review Extension K (planned)', () => {
    expect(list.map(c => c.code)).toEqual(['WS2024-00001', 'WS2024-00003', 'WS2024-00004', 'WS2024-00005', 'WS2024-00006', 'WS2024-00007']);
    expect(list.map(c => c.planned)).toEqual(['ext_k', 'ext_k', 'ext_k', null, null, null]);
    expect(list[2]).toEqual({ set: 'WS2024', serial: '00004', code: 'WS2024-00004', ids: '⿰石解', description: '⿰石解', sources: ['VN-F0004', 'UK-30117'],
      status: 'pending', unified_to: null, planned: 'ext_k', url: 'https://hc.jsecs.org/irg/ws2024/app/index.php?id=00004' });
    expect(list[4].unified_to).toBe('U+523B');
  });

  it('keeps unknown statuses and impossible targets out of the label and the unification', () => {
    const odd = parseWorkingSet('00010\t⿰木水\t\t\tUK-1\t\t\n00011\t⿰木火\t\t\tUK-2\tWithdrawn \t\n00012\t⿰木土\t\t\tUK-3\tunified\tU+110000\n00013\t⿰木金\t\t\tUK-4\tunified\tU+D800\n');
    expect(odd.map(c => [c.status, c.planned, c.unified_to])).toEqual([['unknown', null, null], ['withdrawn', null, null], ['unified', null, null], ['unified', null, null]]);
  });

  it('describes a candidate by the first alternative Glyph Atlas can name, and by none for the review tool\'s own parts', () => {
    const [both, own] = parseWorkingSet('00020\t⿲木晋戈;⿰木戬\t\t\tGZ-1\tactive\t\n00021\t⿰&S2-01;可\t\t\tGZ-2\tactive\t\n');
    expect([both.description, own.description]).toEqual(['⿲木晋戈', null]);
    const alt = candidateIndex([both, own]);
    expect(candidatesOf(alt, '⿰木戬').map(c => c.serial)).toEqual(['00020']);
  });

  it('follows a chain of unifications to its end, and stops on a loop', () => {
    const chain = candidateIndex(parseWorkingSet('00031\t⿰木一\t\t\tGZ-31\tunified\tWS2024-00032\n00032\t⿰木二\t\t\tGZ-32\tunified\tWS2024-00033\n00033\t⿰木三\t\t\tGZ-33\tactive\t\n00034\t⿰木四\t\t\tGZ-34\tunified\tWS2024-00035\n00035\t⿰木五\t\t\tGZ-35\tunified\tWS2024-00034\n'));
    expect(candidateNamed(chain, 'GZ-31')?.serial).toBe('00033');
    expect(['00034', '00035']).toContain(candidateNamed(chain, 'GZ-34')!.serial);
  });

  it('names a candidate by serial or source reference, following a unification into another candidate', () => {
    expect(candidateNamed(index, 'WS2024-00003')?.serial).toBe('00003');
    expect(candidateNamed(index, 'ws2024-3')?.serial).toBe('00003');
    expect(candidateNamed(index, 'gz-3932501')?.serial).toBe('00003');
    expect(candidateNamed(index, 'VN-F0004')?.serial).toBe('00004');
    expect(candidateNamed(index, 'UTC-03396')?.serial).toBe('00003');
    expect(candidateNamed(index, 'KC-07952')?.unified_to).toBe('U+523B');
    expect(candidateNamed(index, 'WS2024-09999')).toBeNull();
    expect(candidateNamed(index, 'GZ-0000000')).toBeNull();
  });

  it('asks for the table only for a term shaped like a serial or a source reference', () => {
    for (const term of ['WS2024-00003', 'ws2024 3', 'GZ-3932501', 'VN-F0004', 'Ｔ13-1234']) expect(candidateTerm(term)).toBe(true);
    for (const term of ['e-mail', 'R+1929', '⿰石解', 'とき']) expect(candidateTerm(term)).toBe(false);
  });

  it('lists the candidates of a description, the named one first, and none that was unified', () => {
    expect(candidatesOf(index, '⿰㐅丂').map(c => c.serial)).toEqual(['00003']);
    expect(candidatesOf(index, '⿰木木')).toEqual([]);
    expect(candidatesOf(null, '⿰㐅丂')).toEqual([]);
    expect(irgOf(index, '⿰石解').irg?.map(c => c.code)).toEqual(['WS2024-00004']);
    expect(irgOf(index, '⿰土土')).toEqual({});
  });

  it('reads the table once and keeps the last one read when a later read fails', async () => {
    let asked = 0;
    globalThis.fetch = (async (input: RequestInfo | URL) => { asked++; expect(String(input)).toBe(WORKING_SET_TABLE); return new Response(TABLE); }) as typeof fetch;
    expect((await workingSet(0))?.bySerial.size).toBe(6);
    expect((await workingSet(1000))?.bySerial.size).toBe(6);
    expect(asked).toBe(1);
    globalThis.fetch = (async () => { asked++; return new Response('', { status: 503 }); }) as unknown as typeof fetch;
    expect((await workingSet(10 * 3600 * 1000))?.bySerial.size).toBe(6);
    // After a failure the table is not asked for again for a minute.
    expect((await workingSet(10 * 3600 * 1000 + 30_000))?.bySerial.size).toBe(6);
    expect(asked).toBe(2);
    forgetWorkingSet();
    expect(await workingSet(0)).toBeNull();
    expect(await workingSet(1000)).toBeNull();
    expect(asked).toBe(3);
  });
});
