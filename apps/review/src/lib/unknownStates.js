/** The three layers a crop's reading can be marked unknown at: its grapheme, its structure, or its form. */
import { UNRESOLVED, isGraphemeUnknown } from './identity.js'
import { builtAs, structureState } from './formState.js'

export const UNKNOWN_LAYERS = ['grapheme', 'structure', 'form']

/** The interface string naming each unknown layer. */
export const unknownLayerLabel = layer =>
  layer === 'grapheme' ? 'grapheme.unknown' : layer === 'structure' ? 'form.structureUnknown' : 'form.structureOnly'

const FILING = new Set(['asserted', 'accepted', 'adjudicated'])
const UNKNOWN_FORM_STATES = new Set(['unresolved', 'unreadable'])

/** Whether a crop still belongs to the unknown layer it was listed under. */
export function isUnknownLayer(item, layer) {
  if (layer === 'grapheme') return isGraphemeUnknown(item)
  if (layer === 'structure') return structureState(item) === UNRESOLVED
  return (FILING.has(item?.structure?.status) && builtAs(item).some(value => value.structure))
    || (FILING.has(item?.form?.status) && (item.form.values ?? []).some(value => UNKNOWN_FORM_STATES.has(value.state)))
}
