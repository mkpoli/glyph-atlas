// Immutable v1 pack built by scripts/atlas3/run_pack.py. Only the shadow path opens it.
const BLOCKS = 1024, PAGE = 2 ** 24, MAX = 1 << 20, HEADER = (BLOCKS + 1) * 8;
const encoder = new TextEncoder(), decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });

function bucket(key: string) {
  let crc = -1;
  for (const byte of encoder.encode(key)) {
    crc ^= byte;
    for (let j = 0; j < 8; j++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return ~crc & (BLOCKS - 1);
}

class Cursor {
  i = 0;
  constructor(readonly bytes: Uint8Array) {}
  uint() {
    let n = 0;
    for (let shift = 0; shift < 53 && this.i < this.bytes.length; shift += 7) {
      const byte = this.bytes[this.i++];
      n += (byte & 127) * 2 ** shift;
      if (byte < 128 && Number.isSafeInteger(n)) return n;
    }
    throw Error('Invalid run integer');
  }
  delta() {
    const n = this.uint();
    return n % 2 ? -(n + 1) / 2 : n / 2;
  }
  text() {
    const end = this.bytes.indexOf(0, this.i);
    if (end < 0) throw Error('Unterminated run key');
    const value = decoder.decode(this.bytes.subarray(this.i, end));
    this.i = end + 1;
    return value;
  }
}

type Hit = { ids: number[]; hand: number; book: number; written: string[] };
type Query = { parts: string[]; book: number | null; hands: number[] | null; form: string[] | null;
  source: boolean; offset: number; limit: number };
type Count = { text: string; n: number; vertical: number };

async function range(media: R2Bucket, key: string, offset: number, length: number, gzip: boolean) {
  if (length === 0) return new Uint8Array();
  if (length < 0 || length > MAX + 1024) throw Error('Invalid run range');
  const found = await media.get(key, { range: { offset, length } });
  if (!found) throw Error('Missing run pack');
  const reader = (gzip ? found.body.pipeThrough(new DecompressionStream('gzip')) : found.body).getReader();
  let n = 0;
  const chunks = [];
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    n += value.length;
    if (n > MAX) { await reader.cancel(); throw Error('Oversized run block'); }
    chunks.push(value);
  }
  if (!gzip && n !== length) throw Error('Short directory');
  const bytes = new Uint8Array(n);
  let pos = 0;
  for (const chunk of chunks) { bytes.set(chunk, pos); pos += chunk.length; }
  return bytes;
}

const directories = new WeakMap<R2Bucket, { descriptor: string; data: DataView }>();

export class RunPack {
  private remaining = 32;
  private constructor(private media: R2Bucket, private key: string, private directory: DataView) {}
  static async open(media: R2Bucket, descriptor: string) {
    if (!/^[0-9a-f]{64}:\d+:\d+$/.test(descriptor)) throw Error('Invalid run pack descriptor');
    const [digest, start, size] = descriptor.split(':'), key = 'v3/runs/v1/' + digest + '.bin';
    const held = directories.get(media);
    if (held?.descriptor === descriptor) return new RunPack(media, key, held.data);
    if (+size < HEADER + 4 || (+size - HEADER - 4) % 8 || +start > 0xffffffff) throw Error('Invalid directory');
    const bytes = await range(media, key, +start, +size, false);
    const data = new DataView(bytes.buffer);
    if (data.getUint32(data.byteLength - 4, true) !== +start) throw Error('Invalid run footer');
    directories.set(media, { descriptor, data });
    return new RunPack(media, key, data);
  }
  private at(i: number) { return this.directory.getUint32(i, true); }
  private async block(start: number, end: number) {
    if (--this.remaining < 0) throw Error('Shadow range budget exhausted');
    if (end > this.at(this.directory.byteLength - 4)) throw Error('Invalid block offset');
    return new Cursor(await range(this.media, this.key, start, end - start, true));
  }
  async line(id: number, reach: number): Promise<{ id: number; d: number }[]> {
    const page = Math.floor(id / PAGE);
    let lo = 0, hi = (this.directory.byteLength - HEADER - 4) / 8;
    const steps = [{ id, d: 0 }];
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (this.at(HEADER + mid * 8) < page) lo = mid + 1;
      else hi = mid;
    }
    const pos = HEADER + 8 * lo;
    if (pos + 8 >= this.directory.byteLength || this.at(pos) !== page) return steps;
    const c = await this.block(this.at(pos + 4), this.at(Math.min(pos + 12, this.directory.byteLength - 4)));
    let previous = page * PAGE;
    const next = new Map<number, number>(), prev = new Map<number, number>();
    while (c.i < c.bytes.length) {
      previous += c.delta();
      const second = previous + c.delta();
      next.set(previous, second);
      prev.set(second, previous);
    }
    for (const sign of [-1, 1]) {
      let here = id;
      for (let i = 1; i <= Math.min(reach, 7); i++) {
        const there = (sign === 1 ? next : prev).get(here);
        if (there === undefined) break;
        steps.push({ id: there, d: sign * i });
        here = there;
        // The inspector allows eleven neighbours. Beyond the seven-edge halo
        // continue from the boundary crop, even when it lives in another chunk.
        if (i === 7 && reach > i) {
          const more = await this.line(here, Math.min(4, reach - i));
          for (const step of more) if (sign * step.d > 0) steps.push({ id: step.id, d: step.d + sign * i });
        }
      }
    }
    return steps.sort((a, b) => a.d - b.d);
  }
  async counts(prefix: string, size: number) {
    const pos = 4 * (BLOCKS + 1 + bucket(String.fromCodePoint(prefix.codePointAt(0)!)));
    const c = await this.block(this.at(pos), this.at(pos + 4)), found: Count[] = [];
    while (c.i < c.bytes.length) {
      const length = c.uint(), text = c.text(), n = c.uint();
      if (size === length && text.startsWith(prefix)) found.push({ text, n, vertical: 1 });
    }
    return found;
  }
  async hits(parts: string[]) {
    const key = parts.join(''), slot = bucket(String.fromCharCode(parts.length) + key);
    const c = await this.block(this.at(slot * 4), this.at(slot * 4 + 4)), hits: Hit[] = [];
    while (c.i < c.bytes.length) {
      const size = c.uint(), name = c.text(), n = c.uint();
      if (size !== 2 && size !== 3) throw Error('Invalid run size');
      const match = size === parts.length && name === key;
      let first = 0;
      for (let j = 0; j < n; j++) {
        first += c.delta();
        const second = first + c.delta(), third = size === 3 ? second + c.delta() : 0;
        const tag = c.uint(), written = [];
        for (let k = 0; k < size; k++) written.push(c.text() || parts[k]);
        if (match) hits.push({ ids: size === 3 ? [first, second, third] : [first, second],
          hand: tag % 4, book: Math.floor(tag / 4), written });
      }
      if (match) break;
    }
    return hits;
  }
  // Use the same rarest triple and cap as D1. The anchor supplies the hand and shuffle order.
  async occurrences(q: Query, bounded?: { anchor: number; cap: number }) {
    const { parts, book } = q, size = parts.length;
    const scoped = (h: Hit) => book === null || h.book === book;
    let anchor = 0, hits: Hit[];
    if (size <= 3) hits = await this.hits(parts);
    else {
      if (bounded) {
        anchor = bounded.anchor;
        hits = (await this.hits(parts.slice(anchor, anchor + 3))).slice(0, bounded.cap);
      } else {
        const triples = await Promise.all(parts.slice(2).map((_, i) => this.hits(parts.slice(i, i + 3))));
        const probes = triples.map(t => Math.min(5000, t.filter(scoped).length));
        anchor = probes.indexOf(Math.min(...probes));
        hits = triples[anchor];
      }
      if (!hits.length) return [];
      const joins = parts.slice(1).map((_, i) => i).filter(i => i < anchor || i > anchor + 1);
      const links = await Promise.all(joins.map(async i => {
        const pairs = await this.hits(parts.slice(i, i + 2));
        return new Map(pairs.map(h => i < anchor ? [h.ids[1], h.ids[0]] : [h.ids[0], h.ids[1]]));
      }));
      hits = hits.filter(hit => {
        for (let j = anchor - 1; j >= 0; j--) {
          const left = links[j].get(hit.ids[0]);
          if (left === undefined) return false;
          hit.ids.unshift(left);
        }
        for (let j = anchor; j < links.length; j++) {
          const right = links[j].get(hit.ids.at(-1)!);
          if (right === undefined) return false;
          hit.ids.push(right);
        }
        return true;
      });
    }
    hits = hits.filter(h => scoped(h) && (!q.hands || q.hands.includes(h.hand)) && (!q.form || q.form.every((part, i) => h.written[i] === part)));
    if (q.source && book === null) hits.sort((a, b) => a.book - b.book || a.ids[anchor] - b.ids[anchor]);
    return hits.slice(q.offset, q.offset + q.limit).map(h => [h.book, ...h.ids]);
  }
}

// D1 remains authoritative. No extra reads without an explicit immutable pack descriptor.
// Never log queries, labels, or crop IDs.
export function shadowRuns(env: Env & { RUN_PACK_SHADOW?: string }, ctx: ExecutionContext, route: string,
  compare: (pack: RunPack) => Promise<boolean>) {
  const descriptor = env.RUN_PACK_SHADOW;
  if (!descriptor) return;
  ctx.waitUntil(RunPack.open(env.MEDIA, descriptor).then(compare)
    .then(match => console.log('run-pack', route, match ? 'match' : 'mismatch'))
    .catch(() => console.warn('run-pack', route, 'unavailable')));
}
