// Pure session combo state and tier helpers for Quick Review.
// Counts completed rounds without rewarding speed or majority agreement.

export const COMBO_MILESTONES = [3, 5, 10, 25, 50, 100]

/** Visual tier for a combo count: 0 (hidden), 1 (2-4), 2 (5-9), 3 (10-24), 4 (25+). */
export function comboTier(count) {
  if (count >= 25) return 4
  if (count >= 10) return 3
  if (count >= 5) return 2
  if (count >= 2) return 1
  return 0
}

/** True when advancing from `prev` to `next` crosses a celebrated combo milestone. */
export function crossedComboMilestone(prev, next) {
  return COMBO_MILESTONES.some(m => prev < m && next >= m)
}

/** Advance session combo on a saved round. */
export function advanceCombo(state) {
  const count = (state?.count ?? 0) + 1
  const best = Math.max(state?.best ?? 0, count)
  return { count, best, milestone: crossedComboMilestone(state?.count ?? 0, count) }
}

/** Step back session combo on an explicit round undo without wiping the session run. */
export function stepBackCombo(state) {
  const count = Math.max(0, (state?.count ?? 0) - 1)
  return { count, best: Math.max(state?.best ?? 0, count), milestone: false }
}
