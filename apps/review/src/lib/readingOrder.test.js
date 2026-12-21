import { describe, expect, it } from 'bun:test'
import { baselinePageOrder, mixedPageOrder, guessInsertIndex, insertUnitsInReadingOrder, moveUnitOrder, orderChanged, sortUnitsByReadingOrder } from './readingOrder.js'

describe('sortUnitsByReadingOrder', () => {
  it('sorts traditional vertical RTL columns right-to-left and top-to-bottom', () => {
    const units = [
      // Column 2 (left): x ~ 100
      { id: 'c2-b', box: { x: 100, y: 200, w: 60, h: 60 } },
      { id: 'c2-a', box: { x: 102, y: 100, w: 60, h: 60 } },
      // Column 1 (right): x ~ 300
      { id: 'c1-c', box: { x: 298, y: 300, w: 60, h: 60 } },
      { id: 'c1-a', box: { x: 300, y: 100, w: 60, h: 60 } },
      { id: 'c1-b', box: { x: 304, y: 200, w: 60, h: 60 } },
    ]
    const sorted = sortUnitsByReadingOrder(units, u => u.box, 'vertical-rtl')
    expect(sorted.map(u => u.id)).toEqual(['c1-a', 'c1-b', 'c1-c', 'c2-a', 'c2-b'])
  })

  it('handles slightly skewed columns without interleaving adjacent columns', () => {
    const units = [
      // Right column gently drifting left as y increases (skew)
      { id: 'r1', box: { x: 400, y: 50, w: 50, h: 50 } },
      { id: 'r2', box: { x: 392, y: 120, w: 50, h: 50 } },
      { id: 'r3', box: { x: 385, y: 190, w: 50, h: 50 } },
      // Left column gently drifting left
      { id: 'l1', box: { x: 280, y: 55, w: 50, h: 50 } },
      { id: 'l2', box: { x: 272, y: 125, w: 50, h: 50 } },
    ]
    const sorted = sortUnitsByReadingOrder([units[4], units[1], units[3], units[2], units[0]], u => u.box, 'vertical-rtl')
    expect(sorted.map(u => u.id)).toEqual(['r1', 'r2', 'r3', 'l1', 'l2'])
  })

  it('keeps double-column small notes (雙行小注) ordered right sub-column before left sub-column', () => {
    const units = [
      // Left sub-column (x=200..226)
      { id: 'note-L2', box: { x: 200, y: 140, w: 26, h: 26 } },
      { id: 'note-L1', box: { x: 200, y: 100, w: 26, h: 26 } },
      // Right sub-column (x=232..258)
      { id: 'note-R2', box: { x: 232, y: 140, w: 26, h: 26 } },
      { id: 'note-R1', box: { x: 232, y: 100, w: 26, h: 26 } },
    ]
    const sorted = sortUnitsByReadingOrder(units, u => u.box, 'vertical-rtl')
    expect(sorted.map(u => u.id)).toEqual(['note-R1', 'note-R2', 'note-L1', 'note-L2'])
  })

  it('sorts horizontal LTR rows top-to-bottom and left-to-right', () => {
    const units = [
      { id: 'r2-b', box: { x: 220, y: 200, w: 50, h: 50 } },
      { id: 'r1-b', box: { x: 210, y: 82, w: 50, h: 50 } },
      { id: 'r2-a', box: { x: 100, y: 198, w: 50, h: 50 } },
      { id: 'r1-a', box: { x: 100, y: 80, w: 50, h: 50 } },
    ]
    const sorted = sortUnitsByReadingOrder(units, u => u.box, 'horizontal-ltr')
    expect(sorted.map(u => u.id)).toEqual(['r1-a', 'r1-b', 'r2-a', 'r2-b'])
  })

  it('keeps units without boxes at the end without dropping them', () => {
    const units = [
      { id: 'no-box-1', box: null },
      { id: 'left', box: { x: 100, y: 100, w: 40, h: 40 } },
      { id: 'no-box-2', box: null },
      { id: 'right', box: { x: 300, y: 100, w: 40, h: 40 } },
    ]
    const sorted = sortUnitsByReadingOrder(units, u => u.box, 'vertical-rtl')
    expect(sorted.map(u => u.id)).toEqual(['right', 'left', 'no-box-1', 'no-box-2'])
  })
})

describe('moveUnitOrder and orderChanged', () => {
  it('moves items cleanly and clamps out-of-range targets', () => {
    expect(moveUnitOrder(['a', 'b', 'c', 'd'], 3, 1)).toEqual(['a', 'd', 'b', 'c'])
    expect(moveUnitOrder(['a', 'b', 'c'], 0, 99)).toEqual(['b', 'c', 'a'])
    expect(moveUnitOrder(['a', 'b', 'c'], 2, -5)).toEqual(['c', 'a', 'b'])
    expect(moveUnitOrder(['a', 'b'], 1, 1)).toEqual(['a', 'b'])
  })

  it('detects order changes accurately', () => {
    expect(orderChanged(['a', 'b', 'c'], ['a', 'b', 'c'])).toBe(false)
    expect(orderChanged(['a', 'b', 'c'], ['a', 'c', 'b'])).toBe(true)
    expect(orderChanged(['a', 'b'], ['a', 'b', 'c'])).toBe(true)
  })
})

describe('guessInsertIndex and insertUnitsInReadingOrder', () => {
  it('supports vertical-lr and horizontal-rl writing modes', () => {
    const cols = [
      { id: 'right', box: { x: 300, y: 100, w: 50, h: 50 } },
      { id: 'left', box: { x: 100, y: 100, w: 50, h: 50 } },
    ]
    expect(sortUnitsByReadingOrder(cols, u => u.box, 'vertical-lr').map(u => u.id)).toEqual(['left', 'right'])
    expect(sortUnitsByReadingOrder(cols, u => u.box, 'horizontal-rl').map(u => u.id)).toEqual(['right', 'left'])
  })

  it('inserts a missed vertical-rl box into its column without re-sorting existing units', () => {
    // Intentionally keep a non-canonical server order on existing units (c2 before c1)
    // to prove insertUnitsInReadingOrder preserves existing relative order.
    const base = [
      { id: 'c2-a', box: { x: 100, y: 100, w: 50, h: 50 } },
      { id: 'c1-a', box: { x: 300, y: 100, w: 50, h: 50 } },
      { id: 'c1-c', box: { x: 300, y: 260, w: 50, h: 50 } },
    ]
    const missed = { id: 'mc:mid', box: { x: 302, y: 180, w: 50, h: 50 } }
    expect(guessInsertIndex(base, missed, u => u.box, 'vertical-rl')).toBe(2)
    const merged = insertUnitsInReadingOrder(base, [missed], u => u.box, 'vertical-rl')
    expect(merged.map(u => u.id)).toEqual(['c2-a', 'c1-a', 'mc:mid', 'c1-c'])
  })

  it('inserts multiple missed boxes in reading order for horizontal-tb pages', () => {
    const base = [
      { id: 'r1-a', box: { x: 100, y: 80, w: 50, h: 50 } },
      { id: 'r1-c', box: { x: 260, y: 80, w: 50, h: 50 } },
      { id: 'r2-b', box: { x: 180, y: 200, w: 50, h: 50 } },
    ]
    const inserts = [
      { id: 'new:r2-a', box: { x: 100, y: 200, w: 50, h: 50 } },
      { id: 'new:r1-b', box: { x: 180, y: 82, w: 50, h: 50 } },
    ]
    const merged = insertUnitsInReadingOrder(base, inserts, u => u.box, 'horizontal-tb')
    expect(merged.map(u => u.id)).toEqual(['r1-a', 'new:r1-b', 'r1-c', 'new:r2-a', 'r2-b'])
  })
})

it('merges archived cuts in the writing direction while respecting an earlier saved order', () => {
  const row = (id, x) => ({ id, box: { x, y: 10, w: 40, h: 40 } })
  const units = [row('second', 150), row('first', 250), row('archive', 200)]
  expect(mixedPageOrder(units, null, 'vertical-rl').map(u => u.id)).toEqual(['first', 'archive', 'second'])
  expect(mixedPageOrder(units, ['second', 'first'], 'vertical-rl').map(u => u.id)).toEqual(['second', 'first', 'archive'])
  expect(units[0].id).toBe('second')
})

describe('baselinePageOrder', () => {
  it('sorts unordered detector-cut pages (no line_id, no order_custom) in vertical-rl reading order', () => {
    const units = [
      { id: 'u1', line_id: null, box: { x: 100, y: 200, w: 40, h: 40 } },
      { id: 'u2', line_id: null, box: { x: 300, y: 100, w: 40, h: 40 } },
      { id: 'u3', line_id: null, box: { x: 300, y: 200, w: 40, h: 40 } },
      { id: 'u4', line_id: null, box: { x: 100, y: 100, w: 40, h: 40 } },
    ]
    const ordered = baselinePageOrder({ units, order_custom: false }, 'vertical-rl')
    expect(ordered.map(u => u.id)).toEqual(['u2', 'u3', 'u4', 'u1'])
  })

  it('inserts newly published unranked glosses around partial custom ranked_ids in reading order', () => {
    const units = [
      { id: 'head1', line_id: null, box: { x: 300, y: 100, w: 80, h: 80 } },
      { id: 'head2', line_id: null, box: { x: 100, y: 100, w: 80, h: 80 } },
      { id: 'gloss_left', line_id: null, box: { x: 120, y: 220, w: 40, h: 40 } },
      { id: 'gloss_right', line_id: null, box: { x: 320, y: 220, w: 40, h: 40 } },
    ]
    const ordered = baselinePageOrder({ units, order_custom: true, ranked_ids: ['head1', 'head2'] }, 'vertical-rl')
    expect(ordered.map(u => u.id)).toEqual(['head1', 'gloss_right', 'head2', 'gloss_left'])
  })

  it('preserves server order on line-sequenced pages', () => {
    const units = [
      { id: 'a', line_id: 'l1', box: { x: 100, y: 200, w: 40, h: 40 } },
      { id: 'b', line_id: 'l1', box: { x: 300, y: 100, w: 40, h: 40 } },
    ]
    expect(baselinePageOrder({ units, order_custom: false }, 'vertical-rl').map(u => u.id)).toEqual(['a', 'b'])
  })

  it('inserts unlined glosses around lined headwords in reading order', () => {
    const units = [
      { id: 'g_left', line_id: null, box: { x: 120, y: 220, w: 40, h: 40 } },
      { id: 'h1', line_id: 'l1', box: { x: 300, y: 100, w: 80, h: 80 } },
      { id: 'g_right', line_id: null, box: { x: 320, y: 220, w: 40, h: 40 } },
      { id: 'h2', line_id: 'l2', box: { x: 100, y: 100, w: 80, h: 80 } },
    ]
    expect(baselinePageOrder({ units, order_custom: false }, 'vertical-rl').map(u => u.id)).toEqual(['h1', 'g_right', 'h2', 'g_left'])
  })

  it('anchors leading inserts before their geometric successor and appends boxless inserts when saved order differs from geometry', () => {
    const base = [
      { id: 'left', box: { x: 100, y: 100, w: 40, h: 40 } },
      { id: 'right', box: { x: 300, y: 100, w: 40, h: 40 } },
    ]
    const leading = insertUnitsInReadingOrder(base, [{ id: 'new-rightmost', box: { x: 500, y: 100, w: 40, h: 40 } }], unit => unit.box, 'vertical-rl')
    expect(leading.map(x => x.id)).toEqual(['left', 'new-rightmost', 'right'])

    const boxless = insertUnitsInReadingOrder(base, [{ id: 'no-box', box: null }], unit => unit.box, 'vertical-rl')
    expect(boxless.map(x => x.id)).toEqual(['left', 'right', 'no-box'])
  })
})
