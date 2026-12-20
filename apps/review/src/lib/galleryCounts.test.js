import { describe, expect, it } from 'bun:test'
import { countsMoved, withSummary } from './galleryCounts.js'

describe('galleryCounts', () => {
  it('detects style and review-state changes as facet moves', () => {
    const base = { label: '時', style: 'regular', state: 'pending' }
    expect(countsMoved(base, { ...base })).toBeNull()
    expect(countsMoved(base, { ...base, state: 'seen' })).toBeNull()
    expect(countsMoved(base, { ...base, state: 'checked' })).toBe('facets')
    expect(countsMoved(base, { ...base, state: 'flagged' })).toBe('facets')
    expect(countsMoved(base, { ...base, state: 'hard' })).toBe('facets')
    expect(countsMoved({ ...base, state: 'checked' }, { ...base, state: 'flagged' })).toBe('facets')
    expect(countsMoved({ ...base, state: 'flagged' }, { ...base, state: 'hard' })).toBeNull()
    expect(countsMoved({ ...base, state: 'checked' }, { ...base, state: 'pending' })).toBe('facets')
    expect(countsMoved(base, { ...base, style: 'ming' })).toBe('facets')
    expect(countsMoved(base, { ...base, label: '时' })).toBe('totals')
    expect(countsMoved(base, { ...base, form: { values: [] } })).toBeNull()
    expect(countsMoved(base, { ...base, form: { values: [{ text: '⿰日寺' }] } })).toBe('totals')
    expect(countsMoved({ ...base, form: { values: [{ text: '⿰日寺' }] } }, { ...base, form: { values: [] } })).toBe('totals')
  })

  it('copies styles and styles_reviewed into browse summary when not in gallery', () => {
    const summary = {
      counts: { checked: 1 },
      categories: [],
      documents: [],
      total: 10,
      available: 10,
      styles: { cursive: 4, unassessed: 6, formal: 0 },
      styles_reviewed: { cursive: 2, unassessed: 1, formal: 0 },
      reported_count: 0,
      withheld_count: 0,
    }
    const browse = withSummary({}, summary, false)
    expect(browse.styles).toEqual(summary.styles)
    expect(browse.styles_reviewed).toEqual(summary.styles_reviewed)
    const gallery = withSummary({ total: 99 }, summary, true)
    expect(gallery.total).toBe(99)
    expect(gallery.styles).toBeUndefined()
    expect(gallery.styles_reviewed).toBeUndefined()
  })
})
