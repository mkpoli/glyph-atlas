import { describe, expect, it } from 'bun:test'
import { BOOK_AUTO_LOAD_LIMIT, BOOK_MORE_PER, BOOK_PER_DEFAULT, BOOK_PER_OPTIONS, bookPerParam, bookRemaining, nextEmptyBook } from '../src/lib/bookGallery.js'

const section = (document, { tiles = [], next = null, local = 100, corpus = 0 } = {}) => ({
  key: 'book:' + document,
  heading: document,
  head: { key: 'book:' + document, book: { document, next, count: { local, corpus } } },
  tiles,
})

describe('by-book gallery helpers', () => {
  it('computes unloaded crops remaining for a book without going negative', () => {
    expect(bookRemaining({ count: { local: 200, corpus: 50 } }, 60)).toBe(190)
    expect(bookRemaining({ count: { local: 20, corpus: 0 } }, 25)).toBe(0)
    expect(bookRemaining(null, 10)).toBe(0)
  })

  it('picks the first empty book that still has more crops on the server', () => {
    const sections = [
      section('book:shown', { tiles: [['a', 0, '']], next: '0.1.a' }),
      section('book:done', { tiles: [], next: null }),
      section('book:empty-1', { tiles: [], next: '0.2.b' }),
      section('book:empty-2', { tiles: [], next: '0.3.c' }),
    ]
    expect(nextEmptyBook(sections)?.document).toBe('book:empty-1')
  })

  it('skips a failed book and books that reached the auto-load cap', () => {
    const sections = [
      section('book:failed', { tiles: [], next: '0.1.a' }),
      section('book:capped', { tiles: [], next: '0.2.b' }),
      section('book:ready', { tiles: [], next: '0.3.c' }),
    ]
    const autoLoads = new Map([['book:capped', BOOK_AUTO_LOAD_LIMIT]])
    expect(nextEmptyBook(sections, { failedBook: 'book:failed', autoLoads })?.document).toBe('book:ready')
    autoLoads.set('book:ready', BOOK_AUTO_LOAD_LIMIT)
    expect(nextEmptyBook(sections, { failedBook: 'book:failed', autoLoads })).toBeNull()
  })

  it('requests larger per-book batches on continuation', () => {
    expect(BOOK_MORE_PER).toBe(120)
    expect(BOOK_AUTO_LOAD_LIMIT).toBeGreaterThanOrEqual(3)
  })

  it('validates customizable per-book crop counts', () => {
    expect(BOOK_PER_OPTIONS).toEqual([12, 24, 60, 120])
    expect(BOOK_PER_DEFAULT).toBe(60)
    expect(bookPerParam('12')).toBe(12)
    expect(bookPerParam(24)).toBe(24)
    expect(bookPerParam('120')).toBe(120)
    expect(bookPerParam('50')).toBeNull()
    expect(bookPerParam('')).toBeNull()
    expect(bookPerParam(null)).toBeNull()
  })
})
