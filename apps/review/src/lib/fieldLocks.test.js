import { describe, it, expect } from 'bun:test'
import { LOCK_FIELDS, lockedFields } from './fieldLocks.js'

describe('lockedFields', () => {
  it('returns empty list when field_status is absent or all machine_predicted', () => {
    expect(lockedFields(null)).toEqual([])
    expect(lockedFields(undefined)).toEqual([])
    expect(lockedFields({
      bbox: 'machine_predicted',
      grapheme: 'machine_predicted',
      form: 'machine_predicted',
      style: 'machine_predicted',
    })).toEqual([])
  })

  it('returns only human_verified fields in canonical order', () => {
    expect(lockedFields({
      style: 'human_verified',
      form: 'machine_predicted',
      bbox: 'human_verified',
      grapheme: 'human_flagged',
    })).toEqual(['bbox', 'style'])
    expect(LOCK_FIELDS).toEqual(['bbox', 'grapheme', 'form', 'style'])
  })
})
