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
