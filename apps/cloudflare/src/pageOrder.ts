// Page typesetting / reading-order helpers for Worker listings (`browse.ts`, `bookTriage.ts`),
// matching the exact crop-box order shown on `/pages/[id]` (`crop.ts` + `lib/readingOrder.js`).
import { applyPageOrder } from './routes/pageCrops';

export type WritingMode = 'vertical-rl' | 'vertical-lr' | 'horizontal-tb' | 'horizontal-rl';
export type PageBox = { x: number; y: number; w: number; h: number };
export type OrderableUnit<T = unknown> = {
  id: string;
  line_id?: string | null;
  box?: PageBox | null;
  value?: T;
};

export const DEFAULT_WRITING_MODE: WritingMode = 'vertical-rl';

const MODE_ALIASES: Record<string, WritingMode> = {
  'vertical-rl': 'vertical-rl',
  'vertical-rtl': 'vertical-rl',
  'vertical-lr': 'vertical-lr',
  'vertical-ltr': 'vertical-lr',
  'horizontal-tb': 'horizontal-tb',
  'horizontal-ltr': 'horizontal-tb',
  'horizontal-rl': 'horizontal-rl',
  'horizontal-rtl': 'horizontal-rl',
};

export function normalizeWritingMode(value: unknown): WritingMode | null {
  if (typeof value !== 'string') return null;
  return MODE_ALIASES[value.trim().toLowerCase()] ?? null;
}

/** Extract an integer page sequence number from a page key's trailing segment (`:12`, `:p0016`), or null. */
export function pageSeq(key: string): number | null {
  if (!key) return null;
  const tail = key.slice(key.lastIndexOf(':') + 1);
  const match = /^p?(\d+)$/i.exec(tail);
  if (!match) return null;
  const value = Number(match[1]);
  return Number.isSafeInteger(value) ? value : null;
}

function median(values: number[]): number {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function validBox(box: PageBox | null | undefined): box is PageBox {
  return Boolean(
    box
    && Number.isFinite(box.x)
    && Number.isFinite(box.y)
    && Number.isFinite(box.w)
    && Number.isFinite(box.h)
    && box.w > 0
    && box.h > 0,
  );
}

function intervalOverlap(a1: number, a2: number, b1: number, b2: number): number {
  return Math.max(0, Math.min(a2, b2) - Math.max(a1, b1));
}

type BoxEntry<T> = { unit: T; box: PageBox; cx: number; cy: number; index: number };

function sortVertical<T>(entries: BoxEntry<T>[], columnDirection: 'rtl' | 'ltr' = 'rtl'): BoxEntry<T>[] {
  const rtl = columnDirection !== 'ltr';
  const medW = median(entries.map(e => e.box.w)) || 1;
  const orderedSeed = [...entries].sort((a, b) =>
    (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.cy - b.cy) || (a.index - b.index),
  );
  const columns: {
    items: BoxEntry<T>[];
    sumCx: number; sumX1: number; sumX2: number; sumW: number;
    meanCx: number; avgX1: number; avgX2: number; avgW: number;
  }[] = [];

  for (const item of orderedSeed) {
    let bestCol: typeof columns[number] | null = null;
    let bestDist = Infinity;
    for (const col of columns) {
      const refW = Math.min(item.box.w, col.avgW, medW * 1.4);
      const overlap = intervalOverlap(item.box.x, item.box.x + item.box.w, col.avgX1, col.avgX2);
      const dist = Math.abs(item.cx - col.meanCx);
      const sameColumn = overlap >= refW * 0.35 && dist <= Math.max(refW * 0.6, medW * 0.45);
      if (sameColumn && dist < bestDist) {
        bestDist = dist;
        bestCol = col;
      }
    }
    if (bestCol) {
      bestCol.items.push(item);
      const n = bestCol.items.length;
      bestCol.sumCx += item.cx;
      bestCol.sumX1 += item.box.x;
      bestCol.sumX2 += item.box.x + item.box.w;
      bestCol.sumW += item.box.w;
      bestCol.meanCx = bestCol.sumCx / n;
      bestCol.avgX1 = bestCol.sumX1 / n;
      bestCol.avgX2 = bestCol.sumX2 / n;
      bestCol.avgW = bestCol.sumW / n;
    } else {
      columns.push({
        items: [item],
        sumCx: item.cx,
        sumX1: item.box.x,
        sumX2: item.box.x + item.box.w,
        sumW: item.box.w,
        meanCx: item.cx,
        avgX1: item.box.x,
        avgX2: item.box.x + item.box.w,
        avgW: item.box.w,
      });
    }
  }

  columns.sort((a, b) => (rtl ? (b.meanCx - a.meanCx) : (a.meanCx - b.meanCx)));
  const ordered: BoxEntry<T>[] = [];
  for (const col of columns) {
    col.items.sort((a, b) => (a.cy - b.cy) || (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.index - b.index));
    ordered.push(...col.items);
  }
  return ordered;
}

function sortHorizontal<T>(entries: BoxEntry<T>[], rowDirection: 'ltr' | 'rtl' = 'ltr'): BoxEntry<T>[] {
  const rtl = rowDirection === 'rtl';
  const medH = median(entries.map(e => e.box.h)) || 1;
  const byTop = [...entries].sort((a, b) =>
    (a.cy - b.cy) || (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.index - b.index),
  );
  const rows: {
    items: BoxEntry<T>[];
    sumCy: number; sumY1: number; sumY2: number; sumH: number;
    meanCy: number; avgY1: number; avgY2: number; avgH: number;
  }[] = [];

  for (const item of byTop) {
    let bestRow: typeof rows[number] | null = null;
    let bestDist = Infinity;
    for (const row of rows) {
      const refH = Math.min(item.box.h, row.avgH, medH * 1.4);
      const overlap = intervalOverlap(item.box.y, item.box.y + item.box.h, row.avgY1, row.avgY2);
      const dist = Math.abs(item.cy - row.meanCy);
      const sameRow = overlap >= refH * 0.35 && dist <= Math.max(refH * 0.6, medH * 0.45);
      if (sameRow && dist < bestDist) {
        bestDist = dist;
        bestRow = row;
      }
    }
    if (bestRow) {
      bestRow.items.push(item);
      const n = bestRow.items.length;
      bestRow.sumCy += item.cy;
      bestRow.sumY1 += item.box.y;
      bestRow.sumY2 += item.box.y + item.box.h;
      bestRow.sumH += item.box.h;
      bestRow.meanCy = bestRow.sumCy / n;
      bestRow.avgY1 = bestRow.sumY1 / n;
      bestRow.avgY2 = bestRow.sumY2 / n;
      bestRow.avgH = bestRow.sumH / n;
    } else {
      rows.push({
        items: [item],
        sumCy: item.cy,
        sumY1: item.box.y,
        sumY2: item.box.y + item.box.h,
        sumH: item.box.h,
        meanCy: item.cy,
        avgY1: item.box.y,
        avgY2: item.box.y + item.box.h,
        avgH: item.box.h,
      });
    }
  }

  rows.sort((a, b) => a.meanCy - b.meanCy);
  const ordered: BoxEntry<T>[] = [];
  for (const row of rows) {
    row.items.sort((a, b) => (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.cy - b.cy) || (a.index - b.index));
    ordered.push(...row.items);
  }
  return ordered;
}

/** Sort units geometrically into reading order; units without valid boxes stay appended in original order. */
export function sortUnitsByReadingOrder<T extends OrderableUnit>(
  units: T[],
  direction: unknown = DEFAULT_WRITING_MODE,
): T[] {
  if (!Array.isArray(units) || units.length < 2) return [...(units ?? [])];
  const mode = normalizeWritingMode(direction) ?? DEFAULT_WRITING_MODE;
  const withBox: BoxEntry<T>[] = [];
  const withoutBox: T[] = [];
  for (let i = 0; i < units.length; i++) {
    const unit = units[i];
    if (validBox(unit.box)) {
      withBox.push({
        unit,
        box: unit.box,
        cx: unit.box.x + unit.box.w / 2,
        cy: unit.box.y + unit.box.h / 2,
        index: i,
      });
    } else {
      withoutBox.push(unit);
    }
  }
  if (withBox.length < 2) return [...withBox.map(e => e.unit), ...withoutBox];
  let sorted: BoxEntry<T>[];
  if (mode === 'horizontal-tb') sorted = sortHorizontal(withBox, 'ltr');
  else if (mode === 'horizontal-rl') sorted = sortHorizontal(withBox, 'rtl');
  else if (mode === 'vertical-lr') sorted = sortVertical(withBox, 'ltr');
  else sorted = sortVertical(withBox, 'rtl');
  return [...sorted.map(e => e.unit), ...withoutBox];
}

/** Insert `insertedUnits` into `baseUnits` at their geometric reading-order positions without disturbing `baseUnits`. */
export function insertUnitsInReadingOrder<T extends OrderableUnit>(
  baseUnits: T[],
  insertedUnits: T[],
  writingMode: unknown = DEFAULT_WRITING_MODE,
): T[] {
  const base = [...(baseUnits ?? [])];
  if (!Array.isArray(insertedUnits) || !insertedUnits.length) return base;
  if (!base.length) return sortUnitsByReadingOrder(insertedUnits, writingMode);
  const withBox: T[] = [];
  const withoutBox: T[] = [];
  for (const unit of insertedUnits) {
    if (validBox(unit.box)) withBox.push(unit);
    else withoutBox.push(unit);
  }
  if (!withBox.length) return [...base, ...withoutBox];
  const baseIndex = new Map(base.map((u, idx) => [u, idx]));
  const sorted = sortUnitsByReadingOrder([...base, ...withBox], writingMode);
  const leading: T[] = [];
  const afterBuckets: T[][] = Array.from({ length: base.length }, () => []);
  let firstBaseIdx: number | null = null;
  let lastBaseIdx = -1;
  for (const unit of sorted) {
    const idx = baseIndex.get(unit);
    if (idx !== undefined) {
      if (firstBaseIdx === null) firstBaseIdx = idx;
      lastBaseIdx = idx;
    } else if (lastBaseIdx < 0) {
      leading.push(unit);
    } else {
      afterBuckets[lastBaseIdx].push(unit);
    }
  }
  const result: T[] = [];
  for (let i = 0; i < base.length; i++) {
    if (i === firstBaseIdx) result.push(...leading);
    result.push(base[i], ...afterBuckets[i]);
  }
  if (firstBaseIdx === null) result.push(...leading);
  result.push(...withoutBox);
  return result;
}

/**
 * Compute the exact display order for a page's units, matching `/pages/[id]` (`crop.ts` + `baselinePageOrder`):
 * - Saved `page_order` overrides (`savedIds`) keep ranked units in saved order and insert unranked units
 *   at their geometric reading-order positions.
 * - Mixed pages without a saved order sort geometrically in reading order.
 * - Line-sequenced pages keep their published order verbatim, inserting any unlined units geometrically.
 * - Unlined pages (detector-cut) sort geometrically in reading order.
 */
export function orderPageUnits<T extends OrderableUnit>(
  units: T[],
  { savedIds = null, writingMode = DEFAULT_WRITING_MODE, mixed = false }: {
    savedIds?: string[] | null;
    writingMode?: unknown;
    mixed?: boolean;
  } = {},
): T[] {
  if (units.length < 2) return units;
  const mode = normalizeWritingMode(writingMode) ?? DEFAULT_WRITING_MODE;
  const serverOrdered = savedIds && savedIds.length ? applyPageOrder(units, savedIds) : units;
  if (savedIds && savedIds.length) {
    const ranked = new Set(savedIds);
    if (serverOrdered.some(u => !ranked.has(u.id))) {
      const existing = serverOrdered.filter(u => ranked.has(u.id));
      const additions = serverOrdered.filter(u => !ranked.has(u.id));
      return insertUnitsInReadingOrder(existing, additions, mode);
    }
    return serverOrdered;
  }
  if (mixed) return sortUnitsByReadingOrder(serverOrdered, mode);
  const lined: T[] = [];
  const unlined: T[] = [];
  for (const u of serverOrdered) {
    if (u.line_id) lined.push(u);
    else unlined.push(u);
  }
  if (!unlined.length) return serverOrdered;
  if (!lined.length) return sortUnitsByReadingOrder(serverOrdered, mode);
  return insertUnitsInReadingOrder(lined, unlined, mode);
}
