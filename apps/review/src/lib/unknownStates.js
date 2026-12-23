/** The three layers a crop's reading can be marked unknown at: its grapheme, its structure, or its form. */
import { UNRESOLVED, claimedGrapheme, isGraphemeUnknown, isUnassigned, writtenLabel } from './identity.js'
import { builtAs, structureState } from './formState.js'

export const UNKNOWN_LAYERS = ['grapheme', 'structure', 'form']

/** The interface string naming each unknown layer. */
export const unknownLayerLabel = layer =>
  layer === 'grapheme' ? 'grapheme.unknown' : layer === 'structure' ? 'form.structureUnknown' : 'form.structureOnly'

const FILING = new Set(['asserted', 'accepted', 'adjudicated'])
const UNKNOWN_FORM_STATES = new Set(['unresolved', 'unreadable'])

const hasNamedForm = item =>
  (FILING.has(item?.form?.status) || item?.form?.status === 'disputed')
  && (item?.form?.values ?? []).some(v => v.form || v.text)

const isFormUnknownState = item =>
  FILING.has(item?.form?.status)
  && (item?.form?.values ?? []).some(v => UNKNOWN_FORM_STATES.has(v.state))

const hasNamedStructure = item =>
  FILING.has(item?.structure?.status)
  && (item?.structure?.values ?? []).some(v => v.structure)

const isStructureUnknownState = item =>
  FILING.has(item?.structure?.status)
  && (item?.structure?.values ?? []).some(v => v.state === UNRESOLVED)

/** Whether a crop still belongs to the unknown layer it was listed under. */
export function isUnknownLayer(item, layer) {
  if (layer === 'grapheme') return isGraphemeUnknown(item)
  if (layer === 'structure') return structureState(item) === UNRESOLVED
  return (FILING.has(item?.structure?.status) && builtAs(item).some(value => value.structure))
    || (FILING.has(item?.form?.status) && (item.form.values ?? []).some(value => UNKNOWN_FORM_STATES.has(value.state)))
}

/** Whether a crop matches the active composable layer filters (`g`, `st`, `fm`), mirroring `/atlas/filter`. */
export function matchesLayerFilter(item, { g = '', st = '', fm = '' } = {}) {
  if (!g && !st && !fm) return true
  const gUnknown = isGraphemeUnknown(item)
  const hasChar = !isUnassigned(item) && Boolean(writtenLabel(item))
  const hasG = !gUnknown && (Boolean(item?.grapheme) || Boolean(claimedGrapheme(item)) || hasChar)
  if (g === 'unknown' && !gUnknown) return false
  if (g === 'has' && !hasG) return false
  if (g === 'none' && hasG) return false

  const stHas = hasNamedStructure(item)
  const stUnk = isStructureUnknownState(item)
  const fmHasClaim = hasNamedForm(item)
  if (st === 'has' && !stHas) return false
  if (st === 'none' && (stHas || stUnk)) return false
  if (st === 'unknown' && !(stUnk && !fmHasClaim)) return false

  const fmUnkClaim = isFormUnknownState(item)
  const fmHas = fmHasClaim || (hasChar && !stHas && !stUnk && !fmUnkClaim)
  if (fm === 'has' && !fmHas) return false
  if (fm === 'none' && fmHas) return false
  if (fm === 'unknown' && !((stHas && !fmHasClaim) || fmUnkClaim)) return false

  return true
}
