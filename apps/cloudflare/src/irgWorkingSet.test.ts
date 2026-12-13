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
    expect(list[2]).toEqual({ set: 'WS2024', serial: '00004', code: 'WS2024-00004', ids: '⿰石解', sources: ['VN-F0004', 'UK-30117'],
      status: 'pending', unified_to: null, planned: 'ext_k', url: 'https://hc.jsecs.org/irg/ws2024/app/index.php?id=00004' });
    expect(list[4].unified_to).toBe('U+6797');
  });

  it('names a candidate by serial or source reference, following a unification into another candidate', () => {
    expect(candidateNamed(index, 'WS2024-00003')?.serial).toBe('00003');
    expect(candidateNamed(index, 'ws2024-3')?.serial).toBe('00003');
    expect(candidateNamed(index, 'gz-3932501')?.serial).toBe('00003');
    expect(candidateNamed(index, 'VN-F0004')?.serial).toBe('00004');
    expect(candidateNamed(index, 'UTC-03396')?.serial).toBe('00003');
    expect(candidateNamed(index, 'KC-07952')?.unified_to).toBe('U+6797');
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
    globalThis.fetch = (async () => new Response('', { status: 503 })) as unknown as typeof fetch;
    expect((await workingSet(10 * 3600 * 1000))?.bySerial.size).toBe(6);
    forgetWorkingSet();
    expect(await workingSet(0)).toBeNull();
  });
});
