import { prefetchCrop, readCrop } from './cropCache.js'
import { contextPreview } from './cropContextPreview.js'

// Hovering a crop for a moment loads its full record and context image, and shows the surrounding
// page beside the tile. The preview is a desktop aid: narrow screens and coarse pointers skip both the
// delay and the request. The state holds only what the preview draws, never the whole record.
const BIG_SCREEN = '(min-width: 1000px) and (hover: hover) and (pointer: fine)'
const DWELL_MS = 600, HIDE_MS = 160

export const cropContextTip = $state({ id: null, preview: null })

let anchor = null, hovered = null
let dwellTimer = 0, hideTimer = 0, sequence = 0
let query = null
const bigScreen = () => (query ??= matchMedia(BIG_SCREEN)).matches

function hide() {
  clearTimeout(dwellTimer); clearTimeout(hideTimer)
  dwellTimer = hideTimer = 0
  hovered = null
  sequence += 1
  anchor = null
  cropContextTip.id = null
  cropContextTip.preview = null
}

export function dismissCropContext() {
  if (cropContextTip.id !== null || hovered !== null) hide()
}

export const cropContextAnchor = () => anchor

function load(item, node, token) {
  if (hovered !== item.id || token !== sequence) return
  // Read ahead through the same cache as the inspector, never waiting out a busy database.
  prefetchCrop(item.id)
  readCrop(item.id).then(record => {
    if (hovered !== item.id || token !== sequence) return
    const preview = contextPreview(record)
    if (!preview) { hide(); return }
    const image = new Image()
    image.decoding = 'async'
    image.onload = () => {
      if (hovered !== item.id || token !== sequence) return
      if (!node.isConnected) { hide(); return }
      anchor = node
      cropContextTip.id = item.id
      cropContextTip.preview = preview
    }
    image.onerror = () => { if (hovered === item.id && token === sequence) hide() }
    image.src = preview.src
  }).catch(() => { if (hovered === item.id && token === sequence) hide() })
}

/** Svelte action: point at a crop tile to preview its surroundings after a short rest. */
export function showsCropContext(node, initial) {
  let item = initial.item
  function enter(event) {
    if (event.pointerType !== 'mouse' || event.buttons || !bigScreen()) return
    clearTimeout(dwellTimer); clearTimeout(hideTimer)
    dwellTimer = hideTimer = 0
    if (cropContextTip.id !== null && cropContextTip.id !== item.id) hide()
    if (cropContextTip.id === item.id) { hovered = item.id; return }
    hovered = item.id
    const token = ++sequence
    dwellTimer = setTimeout(() => { dwellTimer = 0; load(item, node, token) }, DWELL_MS)
  }
  function leave(event) {
    if (event.pointerType !== 'mouse') return
    clearTimeout(dwellTimer); dwellTimer = 0
    if (hovered === item.id) hovered = null
    if (cropContextTip.id === item.id) {
      clearTimeout(hideTimer)
      const id = item.id
      hideTimer = setTimeout(() => { if (cropContextTip.id === id) hide() }, HIDE_MS)
    } else if (hovered === null) sequence += 1
  }
  function press() { if (hovered === item.id || cropContextTip.id === item.id) hide() }
  node.addEventListener('pointerenter', enter)
  node.addEventListener('pointerleave', leave)
  node.addEventListener('pointerdown', press)
  node.addEventListener('click', press)
  return {
    update(next) {
      if (next.item?.id !== item.id) {
        if (hovered === item.id || cropContextTip.id === item.id) hide()
        item = next.item
      } else item = next.item
    },
    destroy() {
      node.removeEventListener('pointerenter', enter)
      node.removeEventListener('pointerleave', leave)
      node.removeEventListener('pointerdown', press)
      node.removeEventListener('click', press)
      if (hovered === item.id || cropContextTip.id === item.id) hide()
    },
  }
}
