// What a crop's page tells search engines: its source and holder, read from the record the page
// renders. Nothing is stated that the record does not carry. The page's JSON-LD is its citation's
// (`linkedData` in the Worker's citation module).
import { portableGraphemeLabel } from '../../../cloudflare/src/graphemeLabel.ts'
import { graphemeChar, isUnassigned } from './identity.js'

/** A collection record names its source as text, a corpus record as an object with a title. */
export const sourceTitle = record => typeof record.source === 'string' ? record.source : record.source?.title ?? null
export const holderOf = record => record.holder ?? (typeof record.source === 'object' ? record.source?.holder : null) ?? null

/** Title and description for a crop page, without treating an unassigned status label as a character. */
export function cropMeta(record, t) {
  const source = sourceTitle(record)
  const unassigned = isUnassigned(record)
  const label = unassigned ? null : (record.written_character ?? record.label) || null
  const grapheme = !label ? graphemeChar(record) : null
  const character = grapheme ? portableGraphemeLabel(grapheme) : null
  const heading = label
    ?? (character ? t('meta.crop.unassignedGrapheme', { character }) : t('meta.crop.unassigned'))
  const lead = label
    ? (source ? t('meta.crop.description', { character: label, source }) : label)
    : character
      ? (source ? t('meta.crop.unassignedGraphemeDescription', { character, source }) : heading)
      : (source ? t('meta.crop.unassignedDescription', { source }) : heading)
  const licence = record.licence && record.licence !== 'unknown' ? record.licence : null
  return {
    title: source ? `${heading} · ${source}` : heading,
    description: [lead, holderOf(record), licence].filter(Boolean).join(' · '),
  }
}

/** Search results and filtered collections have no stable landing page content of their own. */
export function indexCollection(params) {
  return !['q', 'grapheme', 'work'].some(key => params.get(key)?.trim())
    && (!params.get('group') || params.get('group') === 'all')
}

const dateAxisText = dating => {
  const axis = dating?.witness ?? dating?.composed ?? null
  if (!axis) return null
  if (axis.label) return String(axis.label)
  if (axis.text) return String(axis.text)
  if (typeof axis.start === 'number' && typeof axis.end === 'number' && axis.start !== axis.end) return `${axis.start}–${axis.end}`
  if (typeof axis.start === 'number') return String(axis.start)
  return null
}

/** Description for a book page from its published metadata (date, pages, crops, holder, licence). */
export function bookDescription(book, t) {
  if (!book) return t('meta.description')
  const parts = [
    dateAxisText(book.dating),
    book.page_count > 0 ? t(book.page_count === 1 ? 'books.pages.one' : 'books.pages.other', { count: book.page_count }) : null,
    book.box_count > 0 ? t('forms.glyphs.count', { count: book.box_count }) : null,
    book.holder || null,
    book.licence && book.licence !== 'unknown' ? book.licence : null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : t('meta.description')
}

/** Description for a page viewer from its loaded page record. */
export function pageDescription(record, t) {
  if (!record) return t('meta.description')
  const unitList = Array.isArray(record.units) ? record.units : (Array.isArray(record.boxes) ? record.boxes : [])
  const count = unitList.length
  const parts = [
    record.document_title || null,
    typeof record.seq === 'number' ? t('pages.pageNumber', { number: record.seq + 1 }) : null,
    count > 0 ? t('forms.glyphs.count', { count }) : null,
    record.holder || null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : t('meta.description')
}

/** Build a dynamic 1200x630 Open Graph card path served by the edge Worker (`/og/v1/...`). */
export function ogCardPath(kind, key, lang = 'en', extra = {}) {
  if (!key) return null
  const params = new URLSearchParams()
  if (lang) params.set('lang', lang)
  for (const [k, v] of Object.entries(extra)) {
    if (v) params.set(k, v)
  }
  const qs = params.toString()
  return `/og/v1/${kind}/${encodeURIComponent(key)}.png${qs ? '?' + qs : ''}`
}
