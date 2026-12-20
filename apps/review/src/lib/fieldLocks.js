export const LOCK_FIELDS = ['bbox', 'grapheme', 'form', 'style']

/** Return the ordered field names currently locked as human-verified on a crop record. */
export function lockedFields(fieldStatus) {
  if (!fieldStatus || typeof fieldStatus !== 'object') return []
  return LOCK_FIELDS.filter(field => fieldStatus[field] === 'human_verified')
}

/** Build the release endpoint path for a crop's field locks. */
export function releaseLockPath(id) {
  return `/atlas/characters/${encodeURIComponent(id)}/locks/release`
}
