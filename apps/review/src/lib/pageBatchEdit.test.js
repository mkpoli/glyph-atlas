import { describe, expect, it } from 'bun:test'
import {
  boxChanged,
  buildBatchRequest,
  clampPageBox,
  computeListScrollTop,
  editHasChanges,
  handlePositions,
  isUnitHighlighted,
  movePageBox,
  resizePageBox,
} from './pageBatchEdit.js'

describe('pageBatchEdit geometry', () => {
  it('moves and clamps a box within page bounds without shrinking it', () => {
    const box = { x: 100, y: 80, w: 60, h: 70 }
    expect(movePageBox(box, 20, -10, 500, 400)).toEqual({ x: 120, y: 70, w: 60, h: 70 })
    expect(movePageBox(box, -200, 500, 500, 400)).toEqual({ x: 0, y: 330, w: 60, h: 70 })
  })

  it('resizes from all corners and edges with minSize enforcement', () => {
    const box = { x: 100, y: 100, w: 80, h: 80 }
    expect(resizePageBox(box, 'nw', -20, 10, 500, 400)).toEqual({ x: 80, y: 110, w: 100, h: 70 })
    expect(resizePageBox(box, 'se', 30, -20, 500, 400)).toEqual({ x: 100, y: 100, w: 110, h: 60 })
    expect(resizePageBox(box, 'w', 200, 0, 500, 400, 10)).toEqual({ x: 170, y: 100, w: 10, h: 80 })
  })

  it('computes 8 handle coordinates and detects box changes', () => {
    const box = { x: 10, y: 20, w: 40, h: 60 }
    expect(handlePositions(box)).toHaveLength(8)
    expect(boxChanged(box, { x: 10, y: 20, w: 40, h: 60 })).toBe(false)
    expect(boxChanged(box, { x: 11, y: 20, w: 40, h: 60 })).toBe(true)
    expect(clampPageBox({ x: -5, y: -5, w: 1000, h: 1000 }, 200, 150)).toEqual({ x: 0, y: 0, w: 200, h: 150 })
  })
})

describe('pageBatchEdit request builder', () => {
  const detail = {
    id: 'c_123',
    revision: 2,
    written_character: '鯼',
    label: '鯼',
    origin: 'corpus',
    box: { x: 10, y: 20, w: 80, h: 80 },
  }
  const pixels = { source_revision: 'abc123' }

  it('routes box-only adjustments to /atlas/characters/:id with match verdict', () => {
    const edit = { box: { x: 15, y: 22, w: 80, h: 80 }, character: '鯼', badCrop: false }
    expect(editHasChanges({ box: detail.box, character: '鯼' }, edit)).toBe(true)
    const req = buildBatchRequest(detail, edit, pixels, 'sub-1')
    expect(req).toEqual({
      route: '/atlas/characters/c_123',
      payload: {
        id: 'sub-1',
        revision: 2,
        source_revision: 'abc123',
        verdict: 'match',
        issue: null,
        box: { x: 15, y: 22, w: 80, h: 80 },
        shown: '鯼',
      },
    })
  })

  it('routes character relabels (+ optional box) to /layers/units/:id', () => {
    const edit = { box: { x: 12, y: 20, w: 80, h: 80 }, character: '緃', badCrop: false }
    const req = buildBatchRequest(detail, edit, pixels, 'sub-2')
    expect(req).toEqual({
      route: '/layers/units/c_123',
      payload: {
        id: 'sub-2',
        revision: 2,
        source_revision: 'abc123',
        verdict: 'wrong',
        issue: 'character',
        character: '緃',
        box: { x: 12, y: 20, w: 80, h: 80 },
      },
    })
  })

  it('routes bad_crop marks without a new box to /atlas/characters/:id', () => {
    const edit = { box: detail.box, character: '鯼', badCrop: true }
    const req = buildBatchRequest(detail, edit, pixels, 'sub-3')
    expect(req).toEqual({
      route: '/atlas/characters/c_123',
      payload: {
        id: 'sub-3',
        revision: 2,
        source_revision: 'abc123',
        verdict: 'wrong',
        issue: 'crop',
      },
    })
  })

  it('supports IDS sequences and clearing a manual crop back to blank', () => {
    const manual = { id: 'mc:abc', manual: true, box: detail.box, character: '鯼' }
    expect(editHasChanges(manual, { character: '⿰亻反' })).toBe(true)
    expect(editHasChanges(manual, { character: '' })).toBe(true)
    expect(editHasChanges(manual, { character: '鯼' })).toBe(false)

    const idsReq = buildBatchRequest(detail, { box: detail.box, character: '⿰亻反', badCrop: false }, pixels, 'sub-4')
    expect(idsReq?.route).toBe('/layers/units/c_123')
    expect(idsReq?.payload.character).toBe('⿰亻反')
  })

  it('routes retire/remove on pre-existing dataset crops to /atlas/characters/:id with issue removed (#2031, #3161)', () => {
    const edit = { box: detail.box, character: '鯼', badCrop: false, retire: true }
    expect(editHasChanges({ box: detail.box, character: '鯼' }, edit)).toBe(true)
    const req = buildBatchRequest(detail, edit, pixels, 'sub-5')
    expect(req).toEqual({
      route: '/atlas/characters/c_123',
      payload: {
        id: 'sub-5',
        revision: 2,
        source_revision: 'abc123',
        verdict: 'wrong',
        issue: 'removed',
      },
    })
  })
})

describe('pageBatchEdit list highlight and scroll sync (#2658)', () => {
  it('highlights only selectedId in edit mode and focus outside edit mode', () => {
    expect(isUnitHighlighted('crop_063', { editing: true, selectedId: 'crop_063', focus: 'crop_001' })).toBe(true)
    expect(isUnitHighlighted('crop_001', { editing: true, selectedId: 'crop_063', focus: 'crop_001' })).toBe(false)
    expect(isUnitHighlighted('crop_001', { editing: true, selectedId: null, focus: 'crop_001' })).toBe(false)
    expect(isUnitHighlighted('crop_001', { editing: false, selectedId: 'crop_063', focus: 'crop_001' })).toBe(true)
    expect(isUnitHighlighted('crop_063', { editing: false, selectedId: 'crop_063', focus: 'crop_001' })).toBe(false)
    expect(isUnitHighlighted('', { editing: true, selectedId: '', focus: '' })).toBe(false)
  })

  it('centers an off-screen item in the list container and clamps at zero', () => {
    const container = { top: 400, bottom: 800, height: 400 }
    // Item 63 far below the visible list fold
    const itemBelow = { top: 3100, bottom: 3144, height: 44 }
    expect(computeListScrollTop(container, itemBelow, 0, { align: 'center' })).toBe(2522)

    // Item near the very top should clamp to 0 rather than go negative
    const itemTop = { top: 410, bottom: 454, height: 44 }
    expect(computeListScrollTop(container, itemTop, 0, { align: 'center' })).toBe(0)

    // Item scrolled above the viewport
    const itemAbove = { top: 200, bottom: 244, height: 44 }
    expect(computeListScrollTop(container, itemAbove, 1000, { align: 'center' })).toBe(622)
  })

  it('keeps already-visible items stationary under align nearest and scrolls only when clipped', () => {
    const container = { top: 400, bottom: 800, height: 400 }
    const visible = { top: 520, bottom: 564, height: 44 }
    expect(computeListScrollTop(container, visible, 300, { align: 'nearest' })).toBe(300)

    const clippedBelow = { top: 790, bottom: 834, height: 44 }
    expect(computeListScrollTop(container, clippedBelow, 300, { align: 'nearest' })).toBe(334)

    const clippedAbove = { top: 370, bottom: 414, height: 44 }
    expect(computeListScrollTop(container, clippedAbove, 300, { align: 'nearest' })).toBe(270)
  })
})
