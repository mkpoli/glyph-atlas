// A publication's count rows (`cells` of `facets.json.gz` and `corpus.json.gz`, some hundred thousand rows
// of a few small integers) held as one typed array a column. An isolate has 128 MB for everything it
// keeps, and a row as an object takes several times the room of its numbers.

/** What a column holds for null, or for a column the row does not reach. An unknown value is -1. */
export const NONE = -2;
export type Column = Int8Array | Int16Array | Int32Array;

function narrowed(column: Column): Column {
  let least = 0, most = 0;
  for (const value of column) { if (value < least) least = value; if (value > most) most = value; }
  return least >= -128 && most < 128 ? Int8Array.from(column) : least >= -32768 && most < 32768 ? Int16Array.from(column) : column;
}

/** The values a column holds. It holds few, so a run of one value is looked up once. */
export function valuesOf(column: Column): Set<number> {
  const found = new Set<number>(), seen = new Uint8Array(256);
  let last = NaN;
  for (let i = 0; i < column.length; i++) {
    const value = column[i];
    if (value === last) continue;
    last = value;
    const slot = value + 128;
    if (slot >= 0 && slot < 256) { if (seen[slot]) continue; seen[slot] = 1; }
    found.add(value);
  }
  return found;
}

const CELLS = new TextEncoder().encode('"cells":');
const OPEN = 91, CLOSE = 93, COMMA = 44, MINUS = 45, NULL = 110, ZERO = 48;

/** Reads an answer's bytes: its `cells`, rows of integers and nulls, into `width` columns, and the rest of
 *  the file as JSON, with `cells` empty. The rows never stand as text or as arrays of their own. */
export function readCells(bytes: Uint8Array, width: number): { columns: Column[]; body: any } {
  let from = -1;
  for (let i = bytes.indexOf(CELLS[0]); i >= 0; i = bytes.indexOf(CELLS[0], i + 1)) {
    if (CELLS.every((byte, k) => bytes[i + k] === byte)) { from = i + CELLS.length; break; }
  }
  const malformed = (at: number) => new Error(`The count rows cannot be read at byte ${at}.`);
  if (from < 0) throw new Error('The answer has no count rows.');
  let at = from;
  const skip = () => { while (bytes[at] <= 32) at++; };
  skip();
  if (bytes[at] !== OPEN) throw malformed(at);
  // Rows hold no nested lists, so each ends at a bracket, and two brackets in a row end them all.
  let rows = 0;
  for (let i = at + 1, open = false; i < bytes.length; i++) {
    if (bytes[i] === OPEN) open = true;
    else if (bytes[i] === CLOSE) { if (!open) break; open = false; rows++; }
  }
  const columns: Column[] = Array.from({ length: width }, () => new Int32Array(rows).fill(NONE));
  at++;
  for (let row = 0; row < rows; row++) {
    if (bytes[at] <= 32) skip();
    if (row) { if (bytes[at++] !== COMMA) throw malformed(at); if (bytes[at] <= 32) skip(); }
    if (bytes[at++] !== OPEN) throw malformed(at);
    for (let k = 0; ; k++) {
      if (bytes[at] <= 32) skip();
      let value = NONE;
      if (bytes[at] === NULL) at += 4;
      else {
        const minus = bytes[at] === MINUS;
        if (minus) at++;
        const digits = at;
        value = 0;
        for (let d = bytes[at] - ZERO; d >= 0 && d < 10; d = bytes[++at] - ZERO) value = value * 10 + d;
        if (at === digits || value > 0x7fffffff) throw malformed(at);
        if (minus) value = -value;
      }
      if (k < width) columns[k][row] = value;
      if (bytes[at] <= 32) skip();
      const next = bytes[at++];
      if (next === CLOSE) break;
      if (next !== COMMA) throw malformed(at);
    }
  }
  skip();
  if (bytes[at] !== CLOSE) throw malformed(at);
  const decoder = new TextDecoder();
  const body = JSON.parse(`${decoder.decode(bytes.subarray(0, from))}[]${decoder.decode(bytes.subarray(at + 1))}`);
  // One at a time, so each wide column is let go of before the next is narrowed.
  for (let k = 0; k < width; k++) columns[k] = narrowed(columns[k]);
  return { columns, body };
}

/** Rows read one at a time from columns, then `extra` rows. A loop over them is handed the same object
 *  each time with the next row's values: take what is needed of it, or copy it, before the next. */
export class CountRows<Row extends object> implements Iterable<Row> {
  readonly length: number;
  constructor(private readonly size: number, private readonly blank: () => Row, private readonly fill: (row: Row, at: number) => void,
    private readonly extra: readonly Row[] = []) { this.length = size + extra.length; }
  /** These rows with others after them. */
  with(extra: readonly Row[]): CountRows<Row> {
    return extra.length ? new CountRows(this.size, this.blank, this.fill, [...this.extra, ...extra]) : this;
  }
  [Symbol.iterator](): Iterator<Row> {
    const { size, fill, extra, length } = this, row = this.blank();
    const step = { done: false, value: row } as { done: boolean; value: Row };
    let at = 0;
    return {
      next() {
        if (at < size) fill(row, at++);
        else if (at < length) step.value = extra[at++ - size];
        else { step.done = true; step.value = undefined as unknown as Row; }
        return step as IteratorResult<Row>;
      },
    };
  }
}
