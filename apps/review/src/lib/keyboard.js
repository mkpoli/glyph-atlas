/**
 * Shared keyboard-shortcut guards and inspector key resolution.
 *
 * Keeps IME composition, text fields, interactive controls, and stacked dialogs safe from
 * accidental single-key triggers while making every action in the crop inspector reachable
 * from the keyboard.
 */

export const SAVE_KEY = 'v'
export const FAVOURITE_KEY = 'f'
export const ADVANCE_KEY = 'a'
export const ADD_FORM_KEY = '/'
export const HELP_KEY = '?'

const CODE_LETTERS = { KeyV: SAVE_KEY, KeyF: FAVOURITE_KEY, KeyA: ADVANCE_KEY }

const EDITABLE_SELECTOR = 'input, textarea, select, [contenteditable="true"], .character-search, .ids-composer'
const INTERACTIVE_SELECTOR = [
  'button',
  'a[href]',
  'input',
  'textarea',
  'select',
  'summary',
  '[contenteditable="true"]',
  '[role="button"]',
  '[role="link"]',
  '[role="switch"]',
  '[role="tab"]',
  '[role="menuitem"]',
  '.crop-viewport',
  '.character-search',
  '.ids-composer',
].join(', ')

/** True while an IME is composing (including Safari's out-of-order confirming keydown with keyCode 229). */
export const isComposing = event => Boolean(event?.isComposing || event?.keyCode === 229)

/** True when the event target is a text-entry or custom editor surface that owns letter/digit keys. */
export const isEditableTarget = target => Boolean(target?.closest?.(EDITABLE_SELECTOR))

/** True when the event target is a native or custom interactive control that owns bare Enter/Space. */
export const isInteractiveTarget = target => Boolean(target?.closest?.(INTERACTIVE_SELECTOR))

/** True when `dialog` is the topmost open `<dialog>` in the document. */
export function isTopDialog(dialog, doc = typeof document !== 'undefined' ? document : null) {
  if (!dialog || !doc) return false
  return [...doc.querySelectorAll('dialog[open]')].at(-1) === dialog
}

/**
 * Resolve a keydown event inside `CharacterDialog` to an action name, or `null` when the key
 * belongs to another control or is unavailable.
 *
 * Actions returned:
 * - `'save'`       — Ctrl/Cmd/Shift+Enter from anywhere, `V` outside text inputs (including
 *                    physical `KeyV` when an active CJK IME reports `key === 'Process'`), or
 *                    bare `Enter` when focus is not on another interactive control
 * - `'previous'`   — `ArrowLeft` (outside editable/crop-viewport surfaces)
 * - `'next'`       — `ArrowRight` (outside editable/crop-viewport surfaces)
 * - `'favourite'`  — `F` (outside editable/crop-viewport surfaces)
 * - `'advance'`    — `A` (outside editable/crop-viewport surfaces)
 * - `'help'`       — `?` (outside editable/crop-viewport surfaces)
 */
export function resolveInspectorKey(event, {
  busy = false,
  canSave = false,
  hasPrevious = false,
  hasNext = false,
  hasFavourite = false,
  editable = isEditableTarget(event?.target),
  interactive = isInteractiveTarget(event?.target),
  inViewport = Boolean(event?.target?.closest?.('.crop-viewport')),
} = {}) {
  if (!event || event.defaultPrevented) return null

  const key = event.key ?? ''
  const mod = Boolean(event.metaKey || event.ctrlKey)
  const alt = Boolean(event.altKey)
  const shift = Boolean(event.shiftKey)

  // Outside editable surfaces, an active CJK IME turns physical letter keys into `key === 'Process'`
  // (`keyCode === 229`, `isComposing === false`). Resolve `event.code` so reviewers can press V/F/A
  // without toggling their IME to English.
  const imeProcessLetter = !editable && !inViewport && !event.isComposing && !mod && !alt && !shift
    && key === 'Process' ? (CODE_LETTERS[event.code] ?? '') : ''

  if (!imeProcessLetter && isComposing(event)) return null

  const lower = imeProcessLetter || key.toLowerCase()

  // Ctrl+Enter / Cmd+Enter / Shift+Enter save from anywhere inside the inspector (except during IME composition).
  if (key === 'Enter' && (mod || shift) && !alt) {
    return !busy && canSave ? 'save' : null
  }

  // Other modifier combinations belong to the browser or OS.
  if (mod || alt) return null

  // `?` opens/toggles the keyboard shortcuts reference (requires Shift on US layouts, so allow shift).
  if (key === HELP_KEY && !editable && !inViewport) {
    return 'help'
  }

  if (shift || busy) return null

  if (editable || inViewport) return null

  if (key === 'ArrowLeft' && hasPrevious) return 'previous'
  if (key === 'ArrowRight' && hasNext) return 'next'

  if (lower === SAVE_KEY && canSave) return 'save'
  if (key === 'Enter' && !interactive && canSave) return 'save'

  if (lower === FAVOURITE_KEY && hasFavourite) return 'favourite'
  if (lower === ADVANCE_KEY) return 'advance'

  return null
}
