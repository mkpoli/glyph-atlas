/** Whether a recorded cut timestamp can be formatted as a calendar date (rejects null, empty, and invalid values). */
export function hasCutDate(value) {
  if (value === null || value === undefined || value === '' || typeof value === 'boolean') return false
  return !Number.isNaN(new Date(value).getTime())
}

/** Earlier cuts from a `/versions` answer: every cut before the last (current) one, oldest first. */
export function earlierVersions(payload) {
  const versions = Array.isArray(payload?.versions) ? payload.versions : []
  return versions.length > 1 ? versions.slice(0, -1) : []
}
