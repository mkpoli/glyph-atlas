import { describe, expect, it } from 'bun:test'
import { FINE_STYLES, fineStyleOf, formatStyleParam, matchesStyleFilter, parseStyleParam, styleGroupsOf, styleParam, styleWholeGroups, toggleStyleGroup, toggleStyleParam } from './style.js'

describe('fine-grained multi-select style helpers', () => {
  it('parses single, comma-separated, and legacy alias values in canonical order', () => {
    expect(parseStyleParam('')).toEqual([])
    expect(parseStyleParam('all')).toEqual([])
    expect(parseStyleParam('ming,regular')).toEqual(['regular', 'ming'])
    expect(parseStyleParam('formal')).toEqual(['regular', 'ming', 'gothic', 'clerical', 'seal'])
    expect(parseStyleParam('printed')).toEqual(['ming', 'gothic'])
    expect(parseStyleParam('invalid,ming')).toEqual(['ming'])
    expect(styleParam('ming,regular,ming')).toBe('regular,ming')
    expect(formatStyleParam(FINE_STYLES)).toBe('')
  })

  it('toggles styles in multi-select mode and resets to all when every visible style is picked', () => {
    const avail = ['regular', 'ming', 'running']
    expect(toggleStyleParam('', 'ming', avail)).toBe('ming')
    expect(toggleStyleParam('ming', 'regular', avail)).toBe('regular,ming')
    expect(toggleStyleParam('regular,ming', 'running', avail)).toBe('')
    expect(toggleStyleParam('regular,ming', 'regular', avail)).toBe('ming')
    expect(toggleStyleParam('ming', 'ming', avail)).toBe('')
  })

  it('normalizes crop styles including legacy values', () => {
    expect(fineStyleOf({ style: 'ming' })).toBe('ming')
    expect(fineStyleOf({ style: 'formal' })).toBe('regular')
    expect(fineStyleOf({ style: 'printed' })).toBe('ming')
    expect(fineStyleOf({ style: 'mixed' })).toBe('unassessed')
    expect(fineStyleOf({})).toBe('unassessed')
  })

  it('matches crops against active style filters and drops moved styles', () => {
    expect(matchesStyleFilter({ style: 'regular' }, '')).toBe(true)
    expect(matchesStyleFilter({ style: 'running' }, 'running')).toBe(true)
    expect(matchesStyleFilter({ style: 'regular' }, 'running')).toBe(false)
    expect(matchesStyleFilter({ style: 'regular' }, 'regular,ming')).toBe(true)
    expect(matchesStyleFilter({ style: 'running' }, 'regular,ming')).toBe(false)
    expect(matchesStyleFilter({}, 'unassessed')).toBe(true)
    expect(matchesStyleFilter({}, 'running')).toBe(false)
  })

  it('toggles a style group as its fine styles, and names the groups a listing counted by group filters on', () => {
    expect(toggleStyleGroup('', 'formal')).toBe('regular,ming,gothic,clerical,seal')
    expect(toggleStyleGroup('regular', 'formal')).toBe('')
    expect(toggleStyleGroup('', 'cursive')).toBe('running,cursive')
    expect(toggleStyleGroup('running,cursive', 'formal', ['cursive', 'formal'])).toBe('')
    expect(toggleStyleGroup('running,cursive', 'unassessed')).toBe('running,cursive,unassessed')
    // A fine style an address names stands for its whole group.
    expect(toggleStyleGroup('regular', 'cursive')).toBe('regular,ming,gothic,running,cursive,clerical,seal')
    expect(toggleStyleGroup('regular', 'cursive', ['cursive', 'formal'])).toBe('')
    expect(toggleStyleGroup('regular,running', 'cursive')).toBe('regular,ming,gothic,clerical,seal')
    expect(styleGroupsOf('')).toBe('')
    expect(styleGroupsOf('regular')).toBe('formal')
    expect(styleGroupsOf('ming,running')).toBe('cursive,formal')
    expect(styleGroupsOf('regular,cursive,unassessed')).toBe('')
    expect(styleWholeGroups('regular')).toBe('regular,ming,gothic,clerical,seal')
    expect(styleWholeGroups('running,unassessed')).toBe('running,cursive,unassessed')
    expect(styleWholeGroups('')).toBe('')
  })
})
