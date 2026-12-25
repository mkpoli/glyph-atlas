import { describe, expect, it } from 'bun:test';
import { CountRows, NONE, readCells, valuesOf } from './countRows';

const bytes = (text: string) => new TextEncoder().encode(text);

describe('count rows', () => {
  it('are read into columns, with the rest of the file as JSON', () => {
    const { columns, body } = readCells(bytes('{"pub":"P","cell":["char","n"],"cells":[[-1,7,null],[147350,192386,0],[3,-4,2]],"chars":{"3":["]","\\"cells\\":[["]}}'), 3);
    expect(columns.map(c => [...c])).toEqual([[-1, 147350, 3], [7, 192386, -4], [NONE, 0, 2]]);
    expect(body).toEqual({ pub: 'P', cell: ['char', 'n'], cells: [], chars: { 3: [']', '"cells":[['] } });
  });
  it('take the least room their values fit in', () => {
    const { columns } = readCells(bytes('{"cells":[[127,128,40000],[-128,-32768,1]]}'), 3);
    expect(columns.map(c => c.constructor.name)).toEqual(['Int8Array', 'Int16Array', 'Int32Array']);
    expect(columns.map(c => [...c])).toEqual([[127, -128], [128, -32768], [40000, 1]]);
  });
  it('may be spaced, empty, short of a column or past them', () => {
    expect(readCells(bytes('{ "cells": [ [1 , 2],\n [ 3 ,4 ] ] , "x": 1 }'), 2).columns.map(c => [...c])).toEqual([[1, 3], [2, 4]]);
    expect(readCells(bytes('{"cells":[],"chars":{}}'), 2)).toMatchObject({ body: { cells: [], chars: {} } });
    expect(readCells(bytes('{"cells":[[1],[2,3,4]]}'), 2).columns.map(c => [...c])).toEqual([[1, 2], [NONE, 3]]);
  });
  it('are refused when they are not rows of integers', () => {
    for (const text of ['{"cells":[[1.5]]}', '{"cells":[["a"]]}', '{"cells":[[1,]]}', '{"cells":[[4294967296]]}', '{"cells":{}}', '{"cells":[[1][2]]}', '{"cells":[[1],', '{"cells":[[1', '{}'])
      expect(() => readCells(bytes(text), 2), text).toThrow();
  });
  it('name the values a column holds', () => {
    expect([...valuesOf(Int32Array.of(1, 1, NONE, 40000, 1, 40000, -200))]).toEqual([1, NONE, 40000, -200]);
  });
  it('are handed out one after another, the added ones last', () => {
    const at = Int8Array.of(5, 6), rows = new CountRows(2, () => ({ n: 0 }), (row, i) => { row.n = at[i]; }), more = rows.with([{ n: 9 }]);
    const read = (from: Iterable<{ n: number }>) => { const out = []; for (const row of from) out.push(row.n); return out; };
    expect([read(rows), read(more), read(more.with([{ n: 1 }])), read(more)]).toEqual([[5, 6], [5, 6, 9], [5, 6, 9, 1], [5, 6, 9]]);
    expect([rows.length, more.length]).toEqual([2, 3]);
    expect(rows.with([])).toBe(rows);
  });
});
