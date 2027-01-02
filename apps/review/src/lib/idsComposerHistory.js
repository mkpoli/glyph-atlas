// Pure undo/redo history and keyboard shortcut helpers for IdsComposer.
// Snapshots hold { tree, chosen, draft } so valid tree edits and in-progress or
// invalid sequence-field drafts stay synchronized across undo and redo.

export const HISTORY_LIMIT = 100

/**
 * Push `snapshot` onto `past`. When `merge` is true (an ongoing typing run in
 * the sequence field) and `past` already has an entry, keep the pre-run state
 * as a single undo step.
 */
export function recordSnapshot(past, snapshot, { merge = false, limit = HISTORY_LIMIT } = {}) {
  if (merge && past.length) return past
  return [...past.slice(1 - limit), snapshot]
}

/**
 * Step one entry back from `past` while saving `current` onto `future`.
 * Returns `null` when there is nothing to undo.
 */
export function undoStep(past, future, current, { limit = HISTORY_LIMIT } = {}) {
  if (!past.length) return null
  const state = past.at(-1)
  return {
    state,
    past: past.slice(0, -1),
    future: [...future, current].slice(-limit),
  }
}

/**
 * Step one entry forward from `future` while saving `current` onto `past`.
 * Returns `null` when there is nothing to redo.
 */
export function redoStep(past, future, current, { limit = HISTORY_LIMIT } = {}) {
  if (!future.length) return null
  const state = future.at(-1)
  return {
    state,
    past: [...past, current].slice(-limit),
    future: future.slice(0, -1),
  }
}

/**
 * Recognize Ctrl/Cmd+Z (undo) and Ctrl/Cmd+Shift+Z / Ctrl/Cmd+Y (redo).
 * Falls back to physical `event.code` when `event.key` is non-ASCII (e.g. CJK
 * or non-Latin keyboard layouts) while respecting QWERTZ/AZERTY Latin `key`.
 */
export function historyShortcut(event) {
  if (!event || event.isComposing || event.key === 'Process') return null
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null
  const key = (event.key ?? '').toLowerCase()
  const isAscii = /^[a-z]$/.test(key)
  if (key === 'z' || (!isAscii && event.code === 'KeyZ')) {
    return event.shiftKey ? 'redo' : 'undo'
  }
  if ((key === 'y' || (!isAscii && event.code === 'KeyY')) && !event.shiftKey) {
    return 'redo'
  }
  return null
}
