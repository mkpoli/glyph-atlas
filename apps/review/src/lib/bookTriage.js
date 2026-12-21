import { cropPixels } from './cropPixels.js'

/**
 * Build the single-crop review request for a keyboard triage verdict (`o`, `x`, `m`, `i`).
 * Single-crop saves go to `/atlas/characters/:id` (never `/atlas/rounds`, which requires a single grapheme).
 */
export function triageVerdictRequest(item, kind, submissionId) {
  let verdict
  if (kind === 'ok') verdict = { verdict: 'match' }
  else if (kind === 'crop') verdict = { verdict: 'wrong', issue: 'crop' }
  else if (kind === 'merged') verdict = { verdict: 'wrong', issue: 'merged' }
  else if (kind === 'illegible') verdict = { verdict: 'unsure' }
  else return null

  return {
    route: `/atlas/characters/${encodeURIComponent(item.id)}`,
    body: {
      id: submissionId,
      revision: item.revision ?? 0,
      ...cropPixels(item),
      ...verdict,
      ...(kind === 'ok' && item.origin === 'corpus' && item.written_character
        ? { shown: item.written_character }
        : {}),
    },
  }
}

/**
 * Map a freshly saved crop record from `CharacterDialog` back to a book-triage tile decision.
 */
export function decisionFromCrop(updated, originalLabel = '', existing = null, how = 'saved') {
  const damaged = Boolean(updated?.insect_damage)
  const damageRevision = updated?.damage_revision ?? existing?.damageRevision ?? 0

  if (how === 'changed') {
    if (existing?.verdict && existing.verdict !== 'damaged') {
      return { ...existing, damaged, damageRevision }
    }
    if (damaged) {
      return { ...(existing ?? {}), verdict: 'damaged', damaged: true, damageRevision }
    }
    return null
  }

  const nextLabel = updated?.written_character || updated?.label || ''
  let verdict = existing?.verdict ?? ''
  let label = existing?.label

  if (updated?.state === 'checked') {
    if (nextLabel && nextLabel !== (originalLabel ?? '')) {
      verdict = 'label'
      label = nextLabel
    } else {
      verdict = 'ok'
      label = undefined
    }
  } else if (updated?.state === 'flagged') {
    if (updated.issue === 'crop') verdict = 'crop'
    else if (updated.issue === 'merged') verdict = 'merged'
    else if (updated.issue === 'unclear' || !updated.issue) verdict = 'illegible'
    else if (updated.issue === 'character') {
      verdict = 'label'
      label = nextLabel || label
    } else {
      verdict = 'crop'
    }
  } else if (damaged) {
    verdict = 'damaged'
  }

  if (!verdict && !damaged) return null
  return {
    ...(existing ?? {}),
    verdict: verdict || undefined,
    label,
    damaged,
    damageRevision,
  }
}
