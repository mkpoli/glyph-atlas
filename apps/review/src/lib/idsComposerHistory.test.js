import { describe, expect, test } from 'bun:test'
import { HISTORY_LIMIT, historyShortcut, recordSnapshot, redoStep, undoStep } from './idsComposerHistory.js'

describe('idsComposerHistory', () => {
  test('records snapshots, merges typing runs, and enforces history limit', () => {
    const s0 = { tree: { op: '⿰', parts: ['木', '目'] }, chosen: null, draft: '⿰木目' }
    const s1 = { tree: { op: '⿱', parts: ['木', '目'] }, chosen: [0], draft: '⿱木目' }
    let past = recordSnapshot([], s0)
    expect(past).toEqual([s0])

    // Ongoing typing run merges into the previous step instead of creating duplicates.
    past = recordSnapshot(past, s1, { merge: true })
    expect(past).toEqual([s0])

    // Non-merged change appends a new step.
    past = recordSnapshot(past, s1, { merge: false })
    expect(past).toEqual([s0, s1])

    // Limit caps stack depth at HISTORY_LIMIT.
    let capped = []
    for (let i = 0; i < HISTORY_LIMIT + 15; i += 1) {
      capped = recordSnapshot(capped, { tree: null, chosen: null, draft: `s${i}` })
    }
    expect(capped).toHaveLength(HISTORY_LIMIT)
    expect(capped[0].draft).toBe('s15')
    expect(capped.at(-1).draft).toBe(`s${HISTORY_LIMIT + 14}`)
  })

  test('undoStep and redoStep round-trip tree, chosen path, and invalid/partial drafts', () => {
    const s0 = { tree: { op: '⿰', parts: ['木', '目'] }, chosen: [0], draft: '⿰木目' }
    const s1 = { tree: { op: '⿰', parts: ['木', '目'] }, chosen: [0], draft: '⿰木目x' } // invalid draft
    const s2 = { tree: { op: '⿱', parts: ['木', '目'] }, chosen: null, draft: '⿱木目' }

    let past = recordSnapshot([], s0)
    past = recordSnapshot(past, s1)
    let future = []

    const u1 = undoStep(past, future, s2)
    expect(u1).not.toBeNull()
    expect(u1.state).toEqual(s1)
    expect(u1.past).toEqual([s0])
    expect(u1.future).toEqual([s2])

    const u2 = undoStep(u1.past, u1.future, u1.state)
    expect(u2).not.toBeNull()
    expect(u2.state).toEqual(s0)
    expect(u2.past).toEqual([])
    expect(u2.future).toEqual([s2, s1])

    // Further undo is a no-op.
    expect(undoStep(u2.past, u2.future, u2.state)).toBeNull()

    // Redo walks back forward through invalid draft and valid tree.
    const r1 = redoStep(u2.past, u2.future, u2.state)
    expect(r1.state).toEqual(s1)
    const r2 = redoStep(r1.past, r1.future, r1.state)
    expect(r2.state).toEqual(s2)
    expect(redoStep(r2.past, r2.future, r2.state)).toBeNull()
  })

  test('historyShortcut recognizes Ctrl/Cmd+Z, Ctrl/Cmd+Shift+Z, Ctrl/Cmd+Y and non-Latin layouts', () => {
    expect(historyShortcut({ ctrlKey: true, key: 'z' })).toBe('undo')
    expect(historyShortcut({ metaKey: true, key: 'z' })).toBe('undo')
    expect(historyShortcut({ ctrlKey: true, shiftKey: true, key: 'Z' })).toBe('redo')
    expect(historyShortcut({ metaKey: true, shiftKey: true, key: 'z' })).toBe('redo')
    expect(historyShortcut({ ctrlKey: true, key: 'y' })).toBe('redo')
    expect(historyShortcut({ metaKey: true, key: 'Y' })).toBe('redo')

    // Non-ASCII layout fallback via event.code
    expect(historyShortcut({ ctrlKey: true, key: 'ㅋ', code: 'KeyZ' })).toBe('undo')
    expect(historyShortcut({ ctrlKey: true, shiftKey: true, key: 'ㅋ', code: 'KeyZ' })).toBe('redo')
    expect(historyShortcut({ ctrlKey: true, key: 'ㅛ', code: 'KeyY' })).toBe('redo')

    // QWERTZ/AZERTY Latin key takes precedence over physical KeyZ
    expect(historyShortcut({ ctrlKey: true, key: 'w', code: 'KeyZ' })).toBeNull()

    // Ignored modifiers and IME composition
    expect(historyShortcut({ ctrlKey: true, altKey: true, key: 'z' })).toBeNull()
    expect(historyShortcut({ ctrlKey: true, shiftKey: true, key: 'y' })).toBeNull()
    expect(historyShortcut({ ctrlKey: true, key: 'z', isComposing: true })).toBeNull()
    expect(historyShortcut({ ctrlKey: true, key: 'Process', code: 'KeyZ' })).toBeNull()
    expect(historyShortcut({ key: 'z' })).toBeNull()
  })
})
