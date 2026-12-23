// The context menu for crop glyphs, shared by every Glyph. A right click on a glyph image opens it;
// right-clicking anything else — text, fields, links without a glyph — keeps the browser's own menu.
// While a tile is being selected in Explore, the tile's own handler takes the event first.
import { mount, unmount } from 'svelte'
import GlyphMenu from '../components/GlyphMenu.svelte'

let current = null
let noticeTimer = null
let noticeEl = null

export function showGlyphMenuNotice(message, { container = null } = {}) {
  if (typeof document === 'undefined' || !message) return
  clearTimeout(noticeTimer)
  noticeEl?.remove()
  const el = document.createElement('div')
  el.className = 'save-toast'
  el.setAttribute('role', 'status')
  el.setAttribute('aria-live', 'polite')
  el.textContent = message
  ;(container ?? document.body).append(el)
  noticeEl = el
  noticeTimer = setTimeout(() => {
    if (noticeEl === el) { el.remove(); noticeEl = null }
  }, 2000)
}

export function closeGlyphMenu({ refocus = false } = {}) {
  if (!current) return
  const { component, previous } = current
  current = null
  unmount(component)
  if (refocus && previous?.isConnected) previous.focus({ preventScroll: true })
}

export function openGlyphMenu({
  cropId = '', char = '', ids = '', image = '',
  pageId = '', pageHref = '', pageImage = '', work = '',
  x = 0, y = 0, fromKeyboard = false, container = null,
} = {}) {
  closeGlyphMenu()
  const previous = document.activeElement
  const target = container ?? document.body
  const component = mount(GlyphMenu, {
    target,
    props: {
      cropId, char, ids, image, pageId, pageHref, pageImage, work,
      x, y, fromKeyboard,
      onnotice: message => showGlyphMenuNotice(message, { container: target }),
      onclose: refocus => {
        if (current?.component === component) closeGlyphMenu({ refocus })
      },
    },
  })
  current = { component, previous }
}

const HOLDER = '.crop-paint[data-crop-id], .crop-viewport[data-crop-id]'

function glyphOf(node) {
  return node?.closest?.(HOLDER) ?? null
}

function resolveUrl(raw) {
  if (!raw) return ''
  try { return new URL(raw, location.href).href } catch { return '' }
}

function openFrom(holder, x, y, { fromKeyboard = false } = {}) {
  const img = holder.querySelector('img')
  const rawImage = holder.dataset.glyphImage || img?.currentSrc || img?.src || ''
  openGlyphMenu({
    cropId: holder.dataset.cropId ?? '',
    char: holder.dataset.glyph ?? '',
    ids: holder.dataset.glyphIds ?? '',
    image: resolveUrl(rawImage),
    pageId: holder.dataset.pageId ?? '',
    pageHref: holder.dataset.pageHref ?? '',
    pageImage: resolveUrl(holder.dataset.pageImage ?? ''),
    work: holder.dataset.work ?? '',
    x, y, fromKeyboard,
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
    openFrom(holder, rect.left + 8, rect.bottom, { fromKeyboard: true })
  })
}
