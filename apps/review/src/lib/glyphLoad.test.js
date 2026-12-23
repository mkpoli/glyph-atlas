import { describe, expect, test } from 'bun:test'
import { nextErrorAction, settledOutcome } from './glyphLoad.js'

const fakeImg = ({ complete = false, naturalWidth = 0, src = '/atlas/media/a.webp', loading = 'lazy' } = {}) => ({
  complete,
  naturalWidth,
  src,
  loading,
  getAttribute: name => (name === 'src' ? src : name === 'loading' ? loading : null),
})

describe('settledOutcome', () => {
  test('returns arrived when complete with naturalWidth', () => {
    expect(settledOutcome(fakeImg({ complete: true, naturalWidth: 80, loading: 'lazy' }))).toBe('arrived')
    expect(settledOutcome(fakeImg({ complete: true, naturalWidth: 80, loading: 'eager' }))).toBe('arrived')
  })

  test('never marks deferred lazy images as broken before onerror', () => {
    expect(settledOutcome(fakeImg({ complete: true, naturalWidth: 0, loading: 'lazy' }))).toBe('pending')
  })

  test('marks already-failed eager images as broken', () => {
    expect(settledOutcome(fakeImg({ complete: true, naturalWidth: 0, loading: 'eager' }))).toBe('broken')
  })

  test('returns pending when incomplete or src is empty', () => {
    expect(settledOutcome(fakeImg({ complete: false, naturalWidth: 0, loading: 'eager' }))).toBe('pending')
    expect(settledOutcome(fakeImg({ complete: true, naturalWidth: 0, src: '', loading: 'eager' }))).toBe('pending')
  })
})

describe('nextErrorAction', () => {
  test('falls back from pending crop window before retrying direct image', () => {
    expect(nextErrorAction({ srcAttr: '/atlas/media/page.webp', rawWinSrc: '/atlas/media/page.webp', attempt: 0 }))
      .toEqual({ kind: 'fallback-window', src: '/atlas/media/page.webp' })
  })

  test('retries while on attempt 0 (idempotent if both settled and onerror fire), fails on attempt 1', () => {
    const src = '/atlas/media/6ca.webp'
    expect(nextErrorAction({ srcAttr: src, rawWinSrc: null, attempt: 0 }))
      .toEqual({ kind: 'retry', src })
    expect(nextErrorAction({ srcAttr: src, rawWinSrc: null, attempt: 1 }))
      .toEqual({ kind: 'failed', src })
  })
})
