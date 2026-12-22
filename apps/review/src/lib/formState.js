import { isUnassigned } from './identity.js'

/** The names a crop's form shows: each form's representation, or each competing one when people
 *  disagree; empty for a crop nobody has sorted, or one whose candidates were all rejected. */
export function formNames(form) {
  return (form?.values ?? []).filter(value => value.text).map(value => value.text)
}

/** What a crop is built as where no form names its shape (`built_as`): its structures `{ structure, label, by }`
 *  or states `{ state, by }`, several while people disagree; none once the crop has a form. */
export const builtAs = crop => formNames(crop?.form).length ? [] : crop?.structure?.values ?? []

/** The state a crop's structure slot holds (`unresolved`), when no form overrides it and the slot is not disputed. */
export const structureState = crop => {
  const values = builtAs(crop)
  return crop?.structure?.status === 'disputed' || values.length !== 1 ? null : values[0]?.state ?? null
}

/** The form a crop is shown as now: the form the site holds for it, or the character it is written
 *  as; none while people disagree, while only its structure is given or while nobody has assigned its
 *  character, so that any form chosen is a claim. */
export const formOf = crop => crop?.form?.status === 'disputed' || builtAs(crop).length ? ''
  : formNames(crop?.form)[0] ?? (isUnassigned(crop) ? '' : crop?.written_character ?? crop?.label ?? '')

/** Whether `crop` has been checked (`✓ 確認済み`), either by a review or a verified repair
 *  not superseded by a flagged, hard, or stale review state. */
export const isCheckedCrop = crop => Boolean(crop && (crop.state === 'checked'
  || (!['flagged', 'hard', 'stale'].includes(crop.state) && crop.repair?.verified && !crop.withheld && !crop.repair.withheld)))

/** Whether `crop`'s current form or structure reflects an already-selected state (an explicit form or
 *  structure claim, or a checked crop's confirmed character) rather than an unreviewed default label. */
export const hasSelectedForm = crop => {
  if (!crop) return false
  if (builtAs(crop).length > 0) return true
  if (crop.form?.status === 'disputed') return false
  if (formNames(crop.form).length > 0) return true
  return isCheckedCrop(crop) && Boolean(formOf(crop))
}

/** Merge a live `StructureDialog` standing map into a parent's `structureOf`, preserving metadata
 *  (`.folds`, `.links`, `.order`, `.added`) that `new Map(...)` alone would drop. */
export function mergeStanding(prev, live) {
  if (!live) return prev
  const merged = new Map([...(prev ?? []), ...live])
  const folds = live.folds ?? prev?.folds
  if (folds?.length) merged.folds = folds
  const links = live.links ?? prev?.links
  if (links?.length) merged.links = links
  const order = live.order ?? prev?.order
  if (order?.length) merged.order = order
  const added = Object.hasOwn(live, 'added') ? live.added : prev?.added
  if (added?.length) merged.added = added
  return merged
}
