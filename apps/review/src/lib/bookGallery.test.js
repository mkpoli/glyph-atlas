import { describe, expect, test } from 'bun:test'
import { removeFromBooks } from './bookGallery.js'

describe('removeFromBooks', () => {
  test('decrements local and corpus counts and drops emptied books without next cursor', () => {
    const books = [
      { document: 'book:a', records: ['book:a', 'book:a-corpus'], title: 'A', count: { local: 1, corpus: 2 }, next: null },
      { document: 'book:b', records: ['book:b'], title: 'B', count: { local: 0, corpus: 1 }, next: null },
      { document: 'book:c', records: ['book:c'], title: 'C', count: { local: 0, corpus: 1 }, next: '1.10.abc' },
    ]
    const updated = removeFromBooks(books, [
      { document: 'book:a-corpus', origin: 'corpus' },
      { document: 'book:b', origin: 'corpus' },
      { document: 'book:c', origin: 'corpus' },
    ])
    expect(updated).toEqual([
      { document: 'book:a', records: ['book:a', 'book:a-corpus'], title: 'A', count: { local: 1, corpus: 1 }, next: null },
      { document: 'book:c', records: ['book:c'], title: 'C', count: { local: 0, corpus: 0 }, next: '1.10.abc' },
    ])
  })

  test('returns original array when nothing matches', () => {
    const books = [{ document: 'book:a', records: ['book:a'], title: 'A', count: { local: 1, corpus: 0 }, next: null }]
    expect(removeFromBooks(books, [{ document: 'book:other', origin: 'collection' }])).toBe(books)
    expect(removeFromBooks(books, [])).toBe(books)
  })
})
