import { describe, expect, it } from 'bun:test'
import { alignEditions, answered, applyAction, CATEGORIES, filterCounts, inFilter, isEmpty, keyAction, mergeAnswers, outline, progress, stripWindow } from '../src/lib/collation.js'

describe('collation keys', () => {
  it('maps the bench keys', () => {
    expect(CATEGORIES.map(c => keyAction(c.key))).toEqual(CATEGORIES.map(c => c.id))
    expect(keyAction('Q')).toBe('crop')
    expect([keyAction('0'), keyAction(' '), keyAction('s'), keyAction('C'), keyAction('z')]).toEqual(['skip', 'skip', 'style', 'wrong-c', 'wrong-z'])
    expect([keyAction('u'), keyAction('Backspace'), keyAction('ArrowLeft'), keyAction('ArrowRight'), keyAction('x')]).toEqual(['undo', 'undo', 'prev', 'next', null])
  })
})

describe('collation answers', () => {
  it('keeps style and wrong side across a new label, and toggles them', () => {
    const a = applyAction(null, 'style', 'p', 1)
    expect(a).toEqual({ pair: 'p', label: null, style: true, wrong: null, at: 1 })
    const b = applyAction(applyAction(a, 'wrong-z', 'p', 2), 'err', 'p', 3)
    expect(b).toEqual({ pair: 'p', label: 'err', style: true, wrong: 'z', at: 3 })
    expect(applyAction(b, 'wrong-z', 'p', 4).wrong).toBeNull()
    expect(applyAction(b, 'style', 'p', 4).style).toBe(false)
    expect(isEmpty({ label: null, style: false, wrong: null })).toBe(true)
    expect(answered({ label: 'skip' })).toBe(true)
  })

  it('counts labels without skips', () => {
    expect(progress({ a: { label: 'none' }, b: { label: 'skip' }, c: { label: null, style: true }, d: { label: 'none' } }))
      .toEqual({ done: 2, byLabel: { none: 2, skip: 1 } })
  })

  it('merges by the later answer', () => {
    const { merged, newer } = mergeAnswers({ a: { at: 5, label: 'x' }, b: { at: 5, label: 'y' } }, { a: { at: 9, label: 'z' }, b: { at: 1, label: 'w' }, c: { at: 2, label: 'v' } })
    expect(merged).toEqual({ a: { at: 9, label: 'z' }, b: { at: 5, label: 'y' }, c: { at: 2, label: 'v' } })
    expect(newer.sort()).toEqual(['a', 'c'])
  })
})

describe('collation filters', () => {
  const item = (cls, extra = {}) => ({ cls, ...extra })
  it('ports the bench tabs', () => {
    expect(inFilter('todo', item('diff-char'), null)).toBe(true)
    expect(inFilter('todo', item('diff-char'), { label: 'skip' })).toBe(false)
    expect(inFilter('todo', item('shape'), null)).toBe(false)
    expect(inFilter('shape', item('shape'), null)).toBe(true)
    expect(inFilter('added', item('grp'), { label: 'none' })).toBe(true)
    expect(inFilter('added', item('add'), null)).toBe(true)
    expect(inFilter('added', item('diff-char', { id: 'p1' }), null)).toBe(false)
    expect(inFilter('added', item('diff-char', { id: 'p1' }), { label: 'added' })).toBe(true)
    expect(inFilter('added', item('diff-char', { id: 'p1' }), null, new Set(['p1']))).toBe(true)
    expect(inFilter('added', item('diff-char', { id: 'p2' }), { label: 'repl' }, new Set(['p1']))).toBe(false)
    expect(inFilter('mark', item('mark'), { label: 'none' })).toBe(false)
    expect(inFilter('shift', item('diff-char', { shift: 0 }), null)).toBe(true)
    expect(inFilter('ucv', item('diff-char', { ucv: ['249'] }), null)).toBe(true)
    expect(inFilter('ucv', item('diff-char'), { label: 'ucv' })).toBe(true)
    expect(inFilter('ucv', item('diff-char'), null)).toBe(false)
    expect(inFilter('style', item('mark'), { style: true })).toBe(true)
    expect(inFilter('done', item('mark'), { label: 'none' })).toBe(true)
  })

  it('computes realtime counts for every filter tab', () => {
    const list = [
      item('diff-char', { id: 'p1', shift: 1, ucv: ['249'] }),
      item('diff-char', { id: 'p2' }),
      item('shape', { id: 'p3' }),
      item('grp', { id: 'p4' }),
      item('add', { id: 'p5' }),
      item('mark', { id: 'p6' }),
    ]
    const answers = { p1: { label: 'added', style: true }, p6: { label: 'none' } }
    expect(filterCounts(list, answers, new Set(['p2']))).toEqual({
      todo: 1,
      all: 6,
      shift: 1,
      shape: 1,
      added: 4,
      mark: 0,
      ucv: 1,
      style: 1,
      done: 2,
    })
  })
})

describe('collation strips', () => {
  it('places the page and the head inside a column strip', () => {
    const s = stripWindow({ x: 100, y: 100, w: 20, h: 20 }, { x: 0, y: 0, w: 1000, h: 1000 })
    expect(s.aspect).toBeCloseTo(40 / 134)
    expect(s.head).toBe('left:25.000%;top:17.910%;width:50.000%;height:14.925%')
    expect(s.image).toBe('left:-225.000%;top:-56.716%;width:2500.000%;height:746.269%')
    expect(stripWindow({ x: 0, y: 0, w: 0, h: 1 }, { x: 0, y: 0, w: 1, h: 1 })).toBeNull()
    expect(outline({ x: 10, y: 20, w: 10, h: 20 }, { width: 100, height: 200 })).toBe('left:10.000%;top:10.000%;width:10.000%;height:10.000%')
  })
})

describe('edition alignment', () => {
  it('aligns two edition streams by grapheme head into diff, same, left-only, and added pairs', () => {
    const left = {
      edition: 'ed-a',
      label: 'Edition A',
      heads: [
        ['a1', '峯', '峰', '卷1 圖1'],
        ['a2', '東', '', '卷1 圖2'],
        ['a3', '獨', '', '卷1 圖3'],
      ],
    }
    const right = {
      edition: 'ed-b',
      label: 'Edition B',
      heads: [
        ['b1', '峰', '', '卷1 圖1'],
        ['b2', '東', '', '卷1 圖2'],
        ['b3', '增', '', '卷1 圖4'],
      ],
    }
    const res = alignEditions(left, right)
    expect(res.work).toBe('ed-a|ed-b')
    expect(res.leftLabel).toBe('Edition A')
    expect(res.rightLabel).toBe('Edition B')
    expect(res.items.map(x => [x.id, x.cls])).toEqual([
      ['a1|b1', 'diff-char'],
      ['a3|', 'diff-char'],
      ['a2|b2', 'shape'],
      ['|b3', 'add'],
    ])
  })

  it('uses character order so distant grapheme-head collisions never pair across sections', () => {
    const left = {
      edition: 'ed-a',
      label: 'A',
      heads: [
        ['l1', '一', '', '卷1'],
        ['l2', '䄃', '殃', '卷1'],
        ['l3', '二', '', '卷1'],
        ['l4', '三', '', '卷11'],
        ['l5', '四', '', '卷11'],
      ],
    }
    const right = {
      edition: 'ed-b',
      label: 'B',
      heads: [
        ['r1', '一', '', '卷1'],
        ['r2', '二', '', '卷1'],
        ['r3', '三', '', '卷11'],
        ['r4', '殃', '', '卷11'],
        ['r5', '四', '', '卷11'],
      ],
    }
    const res = alignEditions(left, right)
    expect(res.items.find(x => x.id === 'l2|r4')).toBeUndefined()
    expect(res.items.find(x => x.id === 'l2|')?.cls).toBe('diff-char')
    expect(res.items.find(x => x.id === '|r4')?.cls).toBe('add')
  })

  it('aligns bounded equal-length variant slots while keeping missing leaves cleanly unpaired', () => {
    const left = {
      edition: 'ed-a',
      label: 'A',
      heads: [
        ['l1', '天', '', '卷1'],
        ['l2', '𡉪', '坻', '卷1'],
        ['l3', '地', '', '卷1'],
        ['l4', '缺1', '', '卷2'],
        ['l5', '缺2', '', '卷2'],
        ['l6', '缺3', '', '卷2'],
        ['l7', '缺4', '', '卷2'],
        ['l8', '人', '', '卷3'],
      ],
    }
    const right = {
      edition: 'ed-b',
      label: 'B',
      heads: [
        ['r1', '天', '', '卷1'],
        ['r2', '𡉙', '墍', '卷1'],
        ['r3', '地', '', '卷1'],
        ['r4', '人', '', '卷3'],
      ],
    }
    const res = alignEditions(left, right)
    expect(res.items.find(x => x.id === 'l2|r2')?.cls).toBe('diff-char')
    for (const id of ['l4|', 'l5|', 'l6|', 'l7|']) {
      expect(res.items.find(x => x.id === id)?.cls).toBe('diff-char')
    }
    expect(res.items.find(x => x.id === 'l8|r4')?.cls).toBe('shape')
  })
})
