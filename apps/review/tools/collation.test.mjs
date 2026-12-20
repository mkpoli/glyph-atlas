import { describe, expect, it } from 'bun:test'
import { answered, applyAction, CATEGORIES, inFilter, isEmpty, keyAction, mergeAnswers, outline, progress, stripWindow } from '../src/lib/collation.js'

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
    expect(inFilter('style', item('mark'), { style: true })).toBe(true)
    expect(inFilter('done', item('mark'), { label: 'none' })).toBe(true)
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
