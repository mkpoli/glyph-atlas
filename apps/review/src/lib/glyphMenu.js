// The context menu for crop glyphs, shared by every Glyph. A right click on a glyph image opens it;
// right-clicking anything else — text, fields, links without a glyph — keeps the browser's own menu.
// While a tile is being selected in Explore, the tile's own handler takes the event first.
import { mount, unmount } from 'svelte'
import GlyphMenu from '../components/GlyphMenu.svelte'

let current = null

export function closeGlyphMenu({ refocus = false } = {}) {
  if (!current) return
  const { component, previous } = current
  current = null
  unmount(component)
  if (refocus && previous?.isConnected) previous.focus({ preventScroll: true })
}

export function openGlyphMenu({ cropId = '', char = '', ids = '', image = '', x = 0, y = 0, container = null } = {}) {
  closeGlyphMenu()
  const previous = document.activeElement
  const component = mount(GlyphMenu, {
    target: container ?? document.body,
    props: { cropId, char, ids, image, x, y, onclose: refocus => {
      if (current?.component === component) closeGlyphMenu({ refocus })
    } },
  })
  current = { component, previous }
}

const HOLDER = '.crop-paint[data-crop-id], .crop-viewport[data-crop-id]'

function glyphOf(node) {
  return node?.closest?.(HOLDER) ?? null
}

function openFrom(holder, x, y) {
  const img = holder.querySelector('img')
  const raw = holder.dataset.glyphImage || img?.currentSrc || img?.src || ''
  let image = ''
  try { image = raw ? new URL(raw, location.href).href : '' } catch {}
  openGlyphMenu({
    cropId: holder.dataset.cropId ?? '',
    char: holder.dataset.glyph ?? '',
    ids: holder.dataset.glyphIds ?? '',
    image,
    x, y,
    container: holder.closest('dialog') ?? document.body,
  })
}

if (typeof document !== 'undefined') {
  document.addEventListener('contextmenu', event => {
    // macOS opens the context menu on Control-click, where the button reads as the left one.
    if (event.defaultPrevented || !(event.button === 2 || (event.button === 0 && event.ctrlKey))) return
    if (event.target.closest?.('.crop-tools')) return
    const holder = glyphOf(event.target)
    if (!holder) return
    event.preventDefault()
    openFrom(holder, event.clientX, event.clientY)
  })
  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return
    if (!(event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey))) return
    const active = document.activeElement
    if (active?.closest?.('.crop-tools')) return
    // In select mode Explore opens the crop on the browser's context-menu key, so let that event through.
    if (active?.closest?.('.glyph-grid.selecting .glyph-tile')) return
    const holder = glyphOf(active) ?? (active?.matches?.('button, a[href], [role="button"], [tabindex]')
      ? active.querySelector?.(HOLDER) : null)
    if (!holder) return
    event.preventDefault()
    const rect = holder.getBoundingClientRect()
    openFrom(holder, rect.left + 8, rect.bottom)
  })
}
