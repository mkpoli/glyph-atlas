import { expect, it } from 'bun:test';
import type { Facet } from './atlas3Answers';
import { browseTallies, type Filter } from './routes/browse';

const NAMES = ['pending', 'seen', 'flagged', 'checked', 'hard', 'skipped'] as const;
const stateOf = new Map(NAMES.map((name, i) => [i, name]));
const every: Filter = { chars: null, book: null, category: null, state: null, withheld: true, productions: null, named: false };
const cell = (char: number, book: number, state: number, n: number, quiz = 1): Facet =>
  ({ char, book, production: 0, category: null, priority: null, state, quiz, style: null, n });

/** The same counts summed one key at a time, each key standing where its first row does. */
function oneByOne(cells: Facet[], counted: Filter) {
  const keys = new Map<string, Facet>();
  for (const c of cells) {
    if (!counted.withheld && c.quiz !== 1) continue;
    const key = `${c.char} ${c.book} ${c.state}`, found = keys.get(key);
    if (found) found.n += c.n; else keys.set(key, { ...c });
  }
  const sums = { byChar: new Map<number, number[]>(), byBook: new Map<number, number[]>() };
  for (const { char, book, state, n } of keys.values()) if (n > 0) for (const [by, id] of [[sums.byChar, char], [sums.byBook, book]] as const) {
    if (!by.has(id)) by.set(id, NAMES.map(() => 0));
    by.get(id)![state] += n;
  }
  return { byChar: [...sums.byChar], byBook: [...sums.byBook] };
}
const plain = (cells: Facet[], published: number, counted = every) => {
  const { byChar, byBook } = browseTallies(cells, published, counted, stateOf);
  return { byChar: [...byChar].map(([id, row]) => [id, row.n]), byBook: [...byBook].map(([id, row]) => [id, row.n]) };
};

it('a character whose only count a review changed keeps its place', () => {
  const cells = [cell(1, 1, 0, 2), cell(2, 1, 0, 1), cell(1, 1, 0, -1)];
  expect(plain(cells, 2).byChar).toEqual([[1, [1, 0, 0, 0, 0, 0]], [2, [1, 0, 0, 0, 0, 0]]]);
});

it('a count the reviews bring to nothing is left out', () => {
  expect(plain([cell(1, 1, 0, 1), cell(2, 2, 0, 1), cell(1, 1, 0, -1)], 2)).toEqual({ byChar: [[2, [1, 0, 0, 0, 0, 0]]], byBook: [[2, [1, 0, 0, 0, 0, 0]]] });
});

it('the counts and their order are those of summing every key apart', () => {
  let seed = 7;
  const upTo = (n: number) => ((seed = Math.imul(seed, 1103515245) + 12345 >>> 0) >>> 16) % n;
  for (let round = 0; round < 500; round++) {
    const published = Array.from({ length: upTo(30) }, () => cell(upTo(8) - 1, upTo(5), upTo(6), 1 + upTo(3), upTo(2)));
    const cells = [...published, ...Array.from({ length: upTo(12) }, () => cell(upTo(9) - 1, upTo(6), upTo(6), upTo(5) - 2, upTo(2)))];
    for (const counted of [every, { ...every, withheld: false }]) expect(plain(cells, published.length, counted)).toEqual(oneByOne(cells, counted) as any);
  }
});
