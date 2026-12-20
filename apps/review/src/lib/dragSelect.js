import { dragSelection, normalizeRect, rectsIntersect } from './selection.js'

const DRAG_THRESHOLD = 6
const IGNORE_EMPTY = 'a, button, input, textarea, select, label, summary, [contenteditable="true"], dialog, [role="dialog"], .section-head, .quiz-section-head, .book-more, .all-skipped-notice'

/**
 * Svelte action enabling mouse drag-to-select on tile grids:
 * 1. Dragging from empty space draws a rubber-band marquee rectangle and selects all intersecting tiles. Empty space
 *    includes the page background beside the grid's rows, and a tile while `canPaint()` is false.
 * 2. Dragging across tiles (when `canPaint()` is true) paints selection on or off like a photo gallery.
 */
export function dragSelect(node, getOptions) {
  let options = getOptions
  let active = null
  let overlay = null
  let suppressClick = false

  function removeOverlay() {
    if (overlay) { overlay.remove(); overlay = null }
  }

  function ensureOverlay() {
    if (!overlay) {
      overlay = document.createElement('div')
      overlay.className = 'drag-marquee'
      overlay.setAttribute('aria-hidden', 'true')
      document.body.appendChild(overlay)
    }
    return overlay
  }

  function updateOverlay(rect) {
    const el = ensureOverlay()
    el.style.left = rect.left + 'px'
    el.style.top = rect.top + 'px'
    el.style.width = rect.width + 'px'
    el.style.height = rect.height + 'px'
  }

  function hitMarquee(rect) {
    const opt = options()
    const hits = []
    for (const tile of node.querySelectorAll(opt.tileSelector)) {
      const id = opt.idOf(tile)
      if (!id || !opt.canSelect(id)) continue
      const box = tile.getBoundingClientRect()
      if (rectsIntersect(rect, box)) hits.push(id)
    }
    return hits
  }

  function tileAt(clientX, clientY) {
    const opt = options()
    const el = document.elementFromPoint(clientX, clientY)?.closest?.(opt.tileSelector)
    if (!el || !node.contains(el)) return null
    const id = opt.idOf(el)
    return id && opt.canSelect(id) ? id : null
  }

  function applyMove(clientX, clientY) {
    if (!active) return
    const opt = options()
    const startClientX = active.startDocX - window.scrollX
    const startClientY = active.startDocY - window.scrollY
    if (!active.started) {
      if (Math.hypot(clientX - startClientX, clientY - startClientY) < DRAG_THRESHOLD) return
      active.started = true
      document.body.classList.add('drag-selecting')
      opt.onStart?.(active.mode)
    }
    if (active.mode === 'marquee') {
      const rect = normalizeRect(startClientX, startClientY, clientX, clientY)
      updateOverlay(rect)
      opt.onApply(dragSelection(active.base, hitMarquee(rect), { mode: 'marquee', additive: active.additive }))
    } else {
      const id = tileAt(clientX, clientY)
      if (id) active.touched.add(id)
      opt.onApply(dragSelection(active.base, active.touched, { mode: active.mode }))
    }
  }

  function onPointerMove(e) {
    if (!active || e.pointerId !== active.pointerId) return
    active.lastX = e.clientX
    active.lastY = e.clientY
    applyMove(e.clientX, e.clientY)
  }

  function onScroll() {
    if (active?.started && active.mode === 'marquee') applyMove(active.lastX, active.lastY)
  }

  function finish() {
    if (!active) return
    const wasStarted = active.started
    active = null
    removeOverlay()
    document.body.classList.remove('drag-selecting')
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', onPointerUp)
    window.removeEventListener('pointercancel', onPointerUp)
    window.removeEventListener('scroll', onScroll, true)
    if (wasStarted) {
      suppressClick = true
      setTimeout(() => { suppressClick = false }, 0)
    }
  }

  function onPointerUp(e) {
    if (active && e.pointerId === active.pointerId) finish()
  }

  function onClickCapture(e) {
    if (suppressClick) {
      suppressClick = false
      e.preventDefault()
      e.stopPropagation()
    }
  }

  function onPointerDown(e) {
    if (e.pointerType !== 'mouse' || e.button !== 0) return
    if (document.querySelector('dialog[open]')) return
    const opt = options()
    const target = e.target
    if (!(target instanceof Element)) return

    const tile = target.closest(opt.tileSelector)
    if (tile && node.contains(tile) && opt.canPaint?.()) {
      if (opt.ignoreOnTile && target.closest(opt.ignoreOnTile)) return
      const id = opt.idOf(tile)
      if (!id || !opt.canSelect(id)) return
      const current = opt.getSelected()
      const mode = current.has(id) ? 'paint-remove' : 'paint-add'
      active = {
        pointerId: e.pointerId,
        mode,
        base: new Set(current),
        touched: new Set([id]),
        additive: false,
        startDocX: e.clientX + window.scrollX,
        startDocY: e.clientY + window.scrollY,
        lastX: e.clientX,
        lastY: e.clientY,
        started: false,
      }
    } else {
      if (!tile && target.closest(IGNORE_EMPTY)) return
      if (!opt.canMarquee?.()) {
        // The grid's background never starts a text selection, even while the marquee is held back.
        if (!tile) e.preventDefault()
        return
      }
      active = {
        pointerId: e.pointerId,
        mode: 'marquee',
        base: new Set(opt.getSelected()),
        touched: new Set(),
        additive: Boolean(e.shiftKey || e.ctrlKey || e.metaKey),
        startDocX: e.clientX + window.scrollX,
        startDocY: e.clientY + window.scrollY,
        lastX: e.clientX,
        lastY: e.clientY,
        started: false,
      }
    }

    // A marquee pressed on a tile keeps its default, so the tile still takes focus; its native drag is refused in `onDragStart`.
    if (!(tile && active.mode === 'marquee')) e.preventDefault()
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', onPointerUp)
    window.addEventListener('pointercancel', onPointerUp)
    window.addEventListener('scroll', onScroll, true)
  }

  function onDragStart(e) {
    if (active) e.preventDefault()
  }

  /** A press on a container of the grid itself, level with its rows, is on the page background beside them. */
  function onGutterDown(e) {
    const target = e.target
    if (!(target instanceof Element) || target === node || !target.contains(node)) return
    const root = document.documentElement
    if (e.clientX >= root.clientWidth || e.clientY >= root.clientHeight) return
    const box = node.getBoundingClientRect()
    if (e.clientY < box.top || e.clientY > box.bottom) return
    onPointerDown(e)
  }

  node.addEventListener('pointerdown', onPointerDown)
  node.addEventListener('dragstart', onDragStart)
  document.addEventListener('pointerdown', onGutterDown)
  window.addEventListener('click', onClickCapture, true)

  return {
    update(next) { options = next },
    destroy() {
      finish()
      node.removeEventListener('pointerdown', onPointerDown)
      node.removeEventListener('dragstart', onDragStart)
      document.removeEventListener('pointerdown', onGutterDown)
      window.removeEventListener('click', onClickCapture, true)
    },
  }
}
