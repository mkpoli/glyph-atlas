import { describe, expect, it } from 'bun:test'
import { formCountState } from './formCount.js'

describe('formCountState', () => {
  it('counts nothing for a form without crops', () => {
    expect(formCountState({})).toEqual({ total: 0, checked: 0, flagged: 0, done: false })
  })
  it('states the checked and the flagged beside all of them', () => {
    expect(formCountState({ count: 7300, corpus_count: 1, checked_count: 124, flagged_count: 12 }))
      .toEqual({ total: 7301, checked: 124, flagged: 12, done: false })
    expect(formCountState({ count: 5, corpus_count: 2, flagged_count: 7 })).toEqual({ total: 7, checked: 0, flagged: 7, done: false })
  })
  it('never states more than there are', () => {
    expect(formCountState({ count: 4, checked_count: 9, flagged_count: 2 })).toEqual({ total: 4, checked: 4, flagged: 0, done: true })
    expect(formCountState({ count: 4, checked_count: 3, flagged_count: 2 })).toEqual({ total: 4, checked: 3, flagged: 1, done: false })
  })
})
