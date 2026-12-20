import { describe, expect, mock, test } from 'bun:test'

mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key }))
const { issues, SKIP_KEY, NONE_KEY } = await import('../src/lib/issues.js')
import {
  ADD_FORM_KEY,
  ADVANCE_KEY,
  FAVOURITE_KEY,
  HELP_KEY,
  SAVE_KEY,
  isComposing,
  resolveInspectorKey,
} from '../src/lib/keyboard.js'

const keyEvent = (key, extra = {}) => ({
  key,
  defaultPrevented: false,
  isComposing: false,
  keyCode: 0,
  metaKey: false,
  ctrlKey: false,
  altKey: false,
  shiftKey: false,
  target: null,
  ...extra,
})

describe('inspector keyboard shortcuts', () => {
  test('single-letter inspector shortcuts do not collide with issue, skip, none, or digit keys', () => {
    const taken = new Set([
      ...issues.map(i => i.key.toLowerCase()),
      SKIP_KEY.toLowerCase(),
      NONE_KEY.toLowerCase(),
      ...'1234567890',
    ])
    for (const k of [SAVE_KEY, FAVOURITE_KEY, ADVANCE_KEY, ADD_FORM_KEY, HELP_KEY]) {
      expect(taken.has(k.toLowerCase())).toBe(false)
    }
  })

  test('V saves when allowed and ignores when disabled or busy', () => {
    expect(resolveInspectorKey(keyEvent('v'), { canSave: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('V'), { canSave: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('v'), { canSave: false })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v'), { canSave: true, busy: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v'), { canSave: true, editable: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v'), { canSave: true, inViewport: true })).toBe(null)
    // V still works when focus is on another button (e.g. a form chip or CopyId)
    expect(resolveInspectorKey(keyEvent('v'), { canSave: true, interactive: true })).toBe('save')
  })

  test('Ctrl+Enter, Cmd+Enter, and Shift+Enter save from anywhere, even inside editable fields', () => {
    expect(resolveInspectorKey(keyEvent('Enter', { ctrlKey: true }), { canSave: true, editable: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Enter', { metaKey: true }), { canSave: true, editable: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Enter', { shiftKey: true }), { canSave: true, editable: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Enter', { shiftKey: true }), { canSave: true, interactive: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Enter', { ctrlKey: true }), { canSave: false, editable: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter', { ctrlKey: true }), { canSave: true, busy: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter', { shiftKey: true, keyCode: 229 }), { canSave: true, editable: true })).toBe(null)
  })

  test('physical KeyV/KeyF/KeyA work outside editable fields when CJK IME reports Process (keyCode 229)', () => {
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyV', keyCode: 229 }), { canSave: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyV', keyCode: 229 }), { canSave: true, interactive: true })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyF', keyCode: 229 }), { hasFavourite: true })).toBe('favourite')
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyA', keyCode: 229 }), {})).toBe('advance')
    // Blocked inside editable fields, viewport, or during active composition
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyV', keyCode: 229 }), { canSave: true, editable: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyV', keyCode: 229 }), { canSave: true, inViewport: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Process', { code: 'KeyV', keyCode: 229, isComposing: true }), { canSave: true })).toBe(null)
  })

  test('bare Enter saves only when focus is not on an interactive control or editable surface', () => {
    expect(resolveInspectorKey(keyEvent('Enter'), { canSave: true, interactive: false, editable: false })).toBe('save')
    expect(resolveInspectorKey(keyEvent('Enter'), { canSave: true, interactive: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter'), { canSave: true, editable: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter'), { canSave: true, inViewport: true })).toBe(null)
  })

  test('IME composition (isComposing or keyCode 229) always blocks shortcuts', () => {
    expect(isComposing(keyEvent('Enter', { isComposing: true }))).toBe(true)
    expect(isComposing(keyEvent('Enter', { keyCode: 229 }))).toBe(true)
    expect(resolveInspectorKey(keyEvent('Enter', { isComposing: true }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter', { keyCode: 229 }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('Enter', { ctrlKey: true, keyCode: 229 }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v', { isComposing: true }), { canSave: true })).toBe(null)
  })

  test('ArrowLeft and ArrowRight navigate when previous/next exist', () => {
    expect(resolveInspectorKey(keyEvent('ArrowLeft'), { hasPrevious: true })).toBe('previous')
    expect(resolveInspectorKey(keyEvent('ArrowLeft'), { hasPrevious: false })).toBe(null)
    expect(resolveInspectorKey(keyEvent('ArrowRight'), { hasNext: true })).toBe('next')
    expect(resolveInspectorKey(keyEvent('ArrowRight'), { hasNext: false })).toBe(null)
    expect(resolveInspectorKey(keyEvent('ArrowRight'), { hasNext: true, inViewport: true })).toBe(null)
  })

  test('F toggles favourite, A toggles advance, ? toggles help', () => {
    expect(resolveInspectorKey(keyEvent('f'), { hasFavourite: true })).toBe('favourite')
    expect(resolveInspectorKey(keyEvent('f'), { hasFavourite: false })).toBe(null)
    expect(resolveInspectorKey(keyEvent('a'))).toBe('advance')
    expect(resolveInspectorKey(keyEvent('?', { shiftKey: true }))).toBe('help')
    expect(resolveInspectorKey(keyEvent('?', { shiftKey: true }), { editable: true })).toBe(null)
  })

  test('modifier keys (Ctrl/Meta/Alt/Shift) do not trigger single-letter shortcuts', () => {
    expect(resolveInspectorKey(keyEvent('v', { ctrlKey: true }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v', { metaKey: true }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v', { altKey: true }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('v', { shiftKey: true }), { canSave: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('f', { ctrlKey: true }), { hasFavourite: true })).toBe(null)
    expect(resolveInspectorKey(keyEvent('a', { ctrlKey: true }))).toBe(null)
  })
})
