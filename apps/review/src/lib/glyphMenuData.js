// What a crop glyph's context menu offers: the glyph text, the IDS description when the crop has
// one, and the IDS Workshop address for a description or character.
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

/** The Workshop page a description or character opens. Text the path cannot carry goes in `?ids=`. */
export function workshopUrl(text) {
  const value = typeof text === 'string' ? text.trim() : ''
  if (!value) return ''
  if (!isDescription(value) || /[./]/.test(value)) return `https://ids.mkpo.li/?ids=${encodeURIComponent(value)}`
  return `https://ids.mkpo.li/${encodeURIComponent(value)}`
}
