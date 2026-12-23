// What a crop glyph's context menu offers: the glyph text, the IDS description when the crop has
// one, the IDS Workshop address, the whole-page image address when present, and download filenames.
import { isUnassigned } from './identity.js'
import { isDescription } from './ids.js'

/** The glyph text a crop is shown as, or '' when the crop has no character of its own. */
export function glyphMenuChar(item) {
  if (!item || isUnassigned(item)) return ''
  const text = item.written_character ?? item.label ?? item.char ?? ''
  return typeof text === 'string' ? text.trim() : ''
}

/** The IDS description carried by a crop: its built structure, or a form that is a description.
 *  A disputed slot is not a standing description, so it is left out. */
export function glyphMenuIds(item) {
  if (!item) return ''
  const structure = item.structure
  if (structure && structure.status !== 'disputed') {
    const value = structure.values?.[0]
    const label = value?.label ?? structure.label ?? ''
    if (typeof label === 'string' && label) return label
  }
  const form = item.form
  if (typeof form === 'string' && form) {
    if (isDescription(form)) return form
  } else if (form && form.status !== 'disputed') {
    const value = form.values?.find(entry => isDescription(entry?.text) || entry?.scheme === 'ids') ?? form.values?.[0]
    const text = typeof value?.text === 'string' ? value.text : ''
    if (text && (isDescription(text) || value?.scheme === 'ids')) return text
  }
  const ids = item.ids ?? item.ids_text ?? ''
  if (typeof ids === 'string' && isDescription(ids)) return ids
  const raw = item.written_character ?? item.label ?? item.char ?? ''
  return typeof raw === 'string' && isDescription(raw) ? raw : ''
}

/** The source work key (`document`) carried by a crop record, or '' when absent. */
export function glyphMenuWork(item) {
  if (!item) return ''
  const work = item.document ?? item.document_id ?? ''
  return typeof work === 'string' ? work.trim() : ''
}

/** The whole-page image address already carried by a crop record, or '' when it must be fetched. */
export function glyphMenuPageImage(item) {
  if (!item) return ''
  if (typeof item.page_image === 'string' && item.page_image) return item.page_image
  if (item.origin !== 'corpus' && item.full_page_available !== false && typeof item.image_sha256 === 'string' && item.image_sha256) {
    return '/images/' + item.image_sha256
  }
  return ''
}

/** A clean filename for saving a crop or whole-page image. */
export function glyphImageFilename(cropId, imageUrl = '', { suffix = '' } = {}) {
  const base = (typeof cropId === 'string' && cropId.trim() ? cropId.trim().replace(/[^a-zA-Z0-9._-]+/g, '_') : 'glyph')
    + (suffix ? `-${suffix}` : '')
  let ext = 'png'
  if (typeof imageUrl === 'string' && imageUrl) {
    try {
      const path = new URL(imageUrl, 'https://glyphatlas.org').pathname
      const match = /\.(png|webp|jpe?g|avif|gif)$/i.exec(path)
      if (match) ext = match[1].toLowerCase().replace('jpeg', 'jpg')
    } catch {}
  }
  return `${base}.${ext}`
}

/** The Workshop page a description or character opens. Text the path cannot carry goes in `?ids=`. */
export function workshopUrl(text) {
  const value = typeof text === 'string' ? text.trim() : ''
  if (!value) return ''
  if (!isDescription(value) || /[./]/.test(value)) return `https://ids.mkpo.li/?ids=${encodeURIComponent(value)}`
  return `https://ids.mkpo.li/${encodeURIComponent(value)}`
}
