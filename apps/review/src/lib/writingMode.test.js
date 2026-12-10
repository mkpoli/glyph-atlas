import { describe, expect, it } from 'bun:test'
import { DEFAULT_WRITING_MODE, normalizeWritingMode, resolvePageWritingMode } from './writingMode.js'

describe('writingMode', () => {
  it('normalizes canonical writing modes and reading-order aliases', () => {
    expect(normalizeWritingMode('vertical-rl')).toBe('vertical-rl')
    expect(normalizeWritingMode('vertical-rtl')).toBe('vertical-rl')
    expect(normalizeWritingMode('vertical-lr')).toBe('vertical-lr')
    expect(normalizeWritingMode('horizontal-tb')).toBe('horizontal-tb')
    expect(normalizeWritingMode('horizontal-ltr')).toBe('horizontal-tb')
    expect(normalizeWritingMode('horizontal-rl')).toBe('horizontal-rl')
    expect(normalizeWritingMode('unknown')).toBeNull()
    expect(normalizeWritingMode(null)).toBeNull()
  })

  it('defaults to vertical-rl when no metadata is registered', () => {
    expect(resolvePageWritingMode({ id: 'guangyun-song:1:p0001', document_id: 'guangyun-song:1', seq: 0 })).toBe(DEFAULT_WRITING_MODE)
    expect(resolvePageWritingMode(null)).toBe('vertical-rl')
  })

  it('prefers explicit server writing_mode over registry defaults', () => {
    const registry = { 'demo-book': { mode: 'vertical-rl' } }
    expect(resolvePageWritingMode({ document_id: 'demo-book:1', seq: 0, writing_mode: 'horizontal-tb' }, registry)).toBe('horizontal-tb')
  })

  it('matches exact document_id or book prefix and applies pageId, exact page, and narrowest range overrides', () => {
    const registry = {
      'demo-book': {
        mode: 'vertical-rl',
        pages: [
          { from: 1, to: 10, mode: 'horizontal-tb' },
          { from: 3, to: 5, mode: 'vertical-lr' },
          { page: 4, mode: 'horizontal-rl' },
          { pageId: 'demo-book:1:p0004', mode: 'vertical-rl' },
        ],
      },
      'demo-book:2': {
        mode: 'horizontal-tb',
      },
    }
    // Exact pageId beats exact page number
    expect(resolvePageWritingMode({ id: 'demo-book:1:p0004', document_id: 'demo-book:1', seq: 3 }, registry)).toBe('vertical-rl')
    // Exact page number (1-based: seq 3 -> page 4) beats range
    expect(resolvePageWritingMode({ id: 'other-id', document_id: 'demo-book:1', seq: 3 }, registry)).toBe('horizontal-rl')
    // Narrower range [3, 5] beats broader range [1, 10]
    expect(resolvePageWritingMode({ id: 'demo-book:1:p0003', document_id: 'demo-book:1', seq: 2 }, registry)).toBe('vertical-lr')
    // Broader range [1, 10] applies on page 2
    expect(resolvePageWritingMode({ id: 'demo-book:1:p0002', document_id: 'demo-book:1', seq: 1 }, registry)).toBe('horizontal-tb')
    // Outside ranges falls back to book default
    expect(resolvePageWritingMode({ id: 'demo-book:1:p0015', document_id: 'demo-book:1', seq: 14 }, registry)).toBe('vertical-rl')
    // Exact document_id match overrides prefix
    expect(resolvePageWritingMode({ id: 'demo-book:2:p0001', document_id: 'demo-book:2', seq: 0 }, registry)).toBe('horizontal-tb')
  })
})
