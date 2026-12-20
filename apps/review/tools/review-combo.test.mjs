import { describe, expect, it } from 'bun:test'
import { advanceCombo, comboTier, crossedComboMilestone, stepBackCombo } from '../src/lib/reviewCombo.js'

describe('reviewCombo', () => {
  it('assigns tiers and detects milestone crossings', () => {
    expect(comboTier(0)).toBe(0)
    expect(comboTier(1)).toBe(0)
    expect(comboTier(2)).toBe(1)
    expect(comboTier(5)).toBe(2)
    expect(comboTier(10)).toBe(3)
    expect(comboTier(25)).toBe(4)

    expect(crossedComboMilestone(1, 2)).toBe(false)
    expect(crossedComboMilestone(2, 3)).toBe(true)
    expect(crossedComboMilestone(4, 5)).toBe(true)
    expect(crossedComboMilestone(9, 10)).toBe(true)
  })

  it('advances combo, tracks best, and steps back gently on undo', () => {
    let s = { count: 0, best: 0 }
    s = advanceCombo(s)
    expect(s).toEqual({ count: 1, best: 1, milestone: false })
    s = advanceCombo(s)
    expect(s).toEqual({ count: 2, best: 2, milestone: false })
    s = advanceCombo(s)
    expect(s).toEqual({ count: 3, best: 3, milestone: true })

    s = stepBackCombo(s)
    expect(s).toEqual({ count: 2, best: 3, milestone: false })
    expect(stepBackCombo({ count: 0, best: 3 })).toEqual({ count: 0, best: 3, milestone: false })
  })
})
