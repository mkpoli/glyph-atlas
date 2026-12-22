/**
 * Pure geometry and API payload helpers for the page-level multi-box batch editor (#1529).
 */

export const HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']

/** Keep a page-pixel box inside `[0..pageWidth, 0..pageHeight]` with minimum width/height. */
export function clampPageBox(box, pageWidth, pageHeight, minSize = 4) {
  const maxW = Math.max(minSize, Math.round(pageWidth || 0))
  const maxH = Math.max(minSize, Math.round(pageHeight || 0))
  const x = Math.round(Math.max(0, Math.min(box.x, maxW - minSize)))
  const y = Math.round(Math.max(0, Math.min(box.y, maxH - minSize)))
  const w = Math.round(Math.max(minSize, Math.min(box.w, maxW - x)))
  const h = Math.round(Math.max(minSize, Math.min(box.h, maxH - y)))
  return { x, y, w, h }
}

/** Translate a box by `(dx, dy)` in page pixels while preserving its dimensions inside the page. */
export function movePageBox(box, dx, dy, pageWidth, pageHeight) {
  const w = Math.round(box.w)
  const h = Math.round(box.h)
  const x = Math.round(Math.max(0, Math.min(box.x + dx, Math.max(0, pageWidth - w))))
  const y = Math.round(Math.max(0, Math.min(box.y + dy, Math.max(0, pageHeight - h))))
  return { x, y, w, h }
}

/** Resize a box by dragging one of the 8 edge/corner handles (`nw`, `n`, `ne`, `e`, `se`, `s`, `sw`, `w`). */
export function resizePageBox(box, handle, dx, dy, pageWidth, pageHeight, minSize = 4) {
  let x1 = box.x
  let y1 = box.y
  let x2 = box.x + box.w
  let y2 = box.y + box.h

  if (handle.includes('w')) x1 = Math.min(x2 - minSize, Math.max(0, box.x + dx))
  if (handle.includes('e')) x2 = Math.max(x1 + minSize, Math.min(pageWidth, box.x + box.w + dx))
  if (handle.includes('n')) y1 = Math.min(y2 - minSize, Math.max(0, box.y + dy))
  if (handle.includes('s')) y2 = Math.max(y1 + minSize, Math.min(pageHeight, box.y + box.h + dy))

  return clampPageBox({ x: x1, y: y1, w: x2 - x1, h: y2 - y1 }, pageWidth, pageHeight, minSize)
}

/** Return true when two page-pixel boxes differ in any integer coordinate. */
export function boxChanged(a, b) {
  if (!a || !b) return Boolean(a) !== Boolean(b)
  return Math.round(a.x) !== Math.round(b.x)
    || Math.round(a.y) !== Math.round(b.y)
    || Math.round(a.w) !== Math.round(b.w)
    || Math.round(a.h) !== Math.round(b.h)
}

/** Return true when a draft edit differs from the unit's current state on the page. */
export function editHasChanges(unit, edit) {
  if (!unit || !edit) return false
  if (edit.retire) return true
  const origChar = (unit.character ?? '').trim()
  const nextChar = (edit.character ?? '').trim()
  const isManual = Boolean(unit.manual || unit.isNew || String(unit.id ?? '').startsWith('mc:'))
  if (isManual ? (edit.character !== undefined && nextChar !== origChar) : (nextChar && nextChar !== origChar)) return true
  if (edit.box && boxChanged(unit.box, edit.box)) return true
  if (edit.badCrop) return true
  return false
}

/**
 * Build the route and JSON payload for saving a single edited crop in a page batch,
 * matching `CharacterDialog.svelte`'s save contract.
 */
export function buildBatchRequest(detail, edit, pixels = {}, submissionId = crypto.randomUUID()) {
  const target = detail.id
  if (edit?.retire) {
    return {
      route: '/atlas/characters/' + encodeURIComponent(target),
      payload: {
        id: submissionId,
        revision: detail.revision,
        ...pixels,
        verdict: 'wrong',
        issue: 'removed',
      },
    }
  }
  const currentChar = (detail.written_character ?? detail.label ?? '').trim()
  const nextChar = (edit.character ?? '').trim()
  const changingChar = Boolean(nextChar && nextChar !== currentChar)
  const movedBox = edit.box && boxChanged(detail.box, edit.box) ? edit.box : null
  const markBadCrop = Boolean(edit.badCrop && !movedBox)

  if (changingChar) {
    return {
      route: '/layers/units/' + encodeURIComponent(target),
      payload: {
        id: submissionId,
        revision: detail.revision,
        ...pixels,
        verdict: 'wrong',
        issue: 'character',
        character: nextChar,
        ...(movedBox ? { box: movedBox } : {}),
        ...(markBadCrop ? { bad_crop: true } : {}),
      },
    }
  }

  if (markBadCrop) {
    return {
      route: '/atlas/characters/' + encodeURIComponent(target),
      payload: {
        id: submissionId,
        revision: detail.revision,
        ...pixels,
        verdict: 'wrong',
        issue: 'crop',
      },
    }
  }

  if (movedBox) {
    return {
      route: '/atlas/characters/' + encodeURIComponent(target),
      payload: {
        id: submissionId,
        revision: detail.revision,
        ...pixels,
        verdict: 'match',
        issue: null,
        box: movedBox,
        ...(detail.origin === 'corpus' && detail.written_character ? { shown: detail.written_character } : {}),
      },
    }
  }

  return null
}

/** Coordinates of the 8 resize handles for a box in page pixels. */
export function handlePositions(box) {
  const mx = box.x + box.w / 2
  const my = box.y + box.h / 2
  const x2 = box.x + box.w
  const y2 = box.y + box.h
  return [
    { name: 'nw', x: box.x, y: box.y },
    { name: 'n', x: mx, y: box.y },
    { name: 'ne', x: x2, y: box.y },
    { name: 'e', x: x2, y: my },
    { name: 'se', x: x2, y: y2 },
    { name: 's', x: mx, y: y2 },
    { name: 'sw', x: box.x, y: y2 },
    { name: 'w', x: box.x, y: my },
  ]
}

/**
 * Return true when a unit row in the page glyph list should show the active highlight.
 * In edit mode, only the actively selected crop box is highlighted (superseding any URL `focus`).
 */
export function isUnitHighlighted(unitId, { editing = false, selectedId = null, focus = '' } = {}) {
  if (!unitId) return false
  return editing ? unitId === selectedId : unitId === focus
}

/**
 * Compute the next `scrollTop` for a scrollable list container so `itemRect` is brought into view.
 * `align: 'center'` centers the item in the container; `align: 'nearest'` scrolls only when clipped.
 */
export function computeListScrollTop(containerRect, itemRect, currentScrollTop = 0, { align = 'center' } = {}) {
  if (!containerRect || !itemRect) return Math.max(0, currentScrollTop)
  const containerBottom = containerRect.bottom ?? (containerRect.top + containerRect.height)
  const itemBottom = itemRect.bottom ?? (itemRect.top + itemRect.height)
  if (align === 'nearest') {
    if (itemRect.top < containerRect.top) {
      return Math.max(0, currentScrollTop + (itemRect.top - containerRect.top))
    }
    if (itemBottom > containerBottom) {
      return Math.max(0, currentScrollTop + (itemBottom - containerBottom))
    }
    return Math.max(0, currentScrollTop)
  }
  const delta = itemRect.top - containerRect.top - (containerRect.height - itemRect.height) / 2
  return Math.max(0, currentScrollTop + delta)
}
