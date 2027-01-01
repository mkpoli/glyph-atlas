import { describe, expect, it } from 'bun:test'
import { formCountState } from './formCount.js'

describe('formCountState', () => {
  it('returns none when a form has no crops', () => {
    expect(formCountState({})).toEqual({ mode: 'none', total: 0, checked: 0 })
    expect(formCountState({ count: 0, corpus_count: 0, checked_count: 0 })).toEqual({ mode: 'none', total: 0, checked: 0 })
  })

  it('returns unchecked without 0/ clutter when none are checked', () => {
    expect(formCountState({ count: 7301, corpus_count: 0, checked_count: 0 })).toEqual({ mode: 'unchecked', total: 7301, checked: 0 })
    expect(formCountState({ count: 5, corpus_count: 2 })).toEqual({ mode: 'unchecked', total: 7, checked: 0 })
  })

  it('returns partial when some but not all crops are checked', () => {
    expect(formCountState({ count: 7300, corpus_count: 1, checked_count: 124 })).toEqual({ mode: 'partial', total: 7301, checked: 124 })
  })

  it('returns all and clamps over-counts when every crop is checked', () => {
    expect(formCountState({ count: 4, corpus_count: 1, checked_count: 5 })).toEqual({ mode: 'all', total: 5, checked: 5 })
    expect(formCountState({ count: 4, corpus_count: 0, checked_count: 9 })).toEqual({ mode: 'all', total: 4, checked: 4 })
  })
})
