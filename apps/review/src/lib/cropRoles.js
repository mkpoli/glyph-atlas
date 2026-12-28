// UnitRole is optional. Unfiltered Explore shows every crop; filtering to a book hides explicit
// non-headwords, ruby and headers by default while keeping untagged books and unclassified crops visible.
const secondary = new Set(['gloss', 'note', 'toc', 'heading', 'section-label', 'other'])
const typeRoles = ['main', 'warichu', 'ruby']
const own = new Set(['headword', ...typeRoles, 'header'])
export const roleGroups = ['headword', 'nonheadword', ...typeRoles, 'header', 'unclassified']
export const defaultRoles = roleGroups
export const bookDefaultRoles = ['headword', 'main', 'warichu', 'unclassified']

export function defaultRolesFor(bookFiltered = false) {
  return bookFiltered ? bookDefaultRoles : defaultRoles
}

export function cropRole(item) {
  if (own.has(item.role)) return item.role
  return secondary.has(item.role) ? 'nonheadword' : 'unclassified'
}

/** The name of a crop's role in `cropRole.*`: a dictionary's body text has its own. */
export const roleName = item => item.role === 'gloss' ? 'gloss' : cropRole(item)

/** Whether a crop stands apart from the text itself, and is framed so. */
export const isAuxiliary = item => item.role !== 'gloss' && ['nonheadword', 'header'].includes(cropRole(item))

export function roleCounts(items, runs = []) {
  const counts = Object.fromEntries(roleGroups.map(role => [role, 0]))
  for (const item of items) counts[cropRole(item)]++
  for (const run of runs) for (const crop of run.crops ?? []) counts[cropRole(crop)]++
  return counts
}

export const hasRoles = counts => roleGroups.some(role => role !== 'unclassified' && counts[role] > 0)

/** The choices a list offers: a dictionary's roles, those of a book in type, or both where it holds both. */
export function offeredRoles(counts) {
  const dictionary = counts.headword + counts.nonheadword > 0
  const type = typeRoles.some(role => counts[role] > 0)
  if (!dictionary && !type && !counts.header) return roleGroups
  return roleGroups.filter(role => role === 'unclassified' || counts[role] > 0
    || (dictionary && role === 'nonheadword') || (type && typeRoles.includes(role)))
}

/** `roles` with one offered choice turned over. Choices that are not offered follow the default they match. */
export function toggleRole(roles, role, offered = roleGroups, fallback = defaultRoles) {
  const chosen = offered.filter(other => other === role ? !roles.includes(role) : roles.includes(other))
  if (!chosen.length) return roles
  if (chosen.length === offered.length) return roleGroups
  return chosen.join() === offered.filter(other => fallback.includes(other)).join() ? fallback : chosen
}

export function inRoles(item, roles) {
  if (item.origin === 'run' && item.crops?.length) return item.crops.every(crop => inRoles(crop, roles))
  return roles.includes(cropRole(item))
}

export function readRoles(param, bookFiltered = false) {
  const fallback = defaultRolesFor(bookFiltered)
  if (param === 'all') return roleGroups
  const choices = param?.split(',') ?? []
  return choices.length && choices.every(value => roleGroups.includes(value))
    ? roleGroups.filter(value => choices.includes(value)) : fallback
}

export function roleParam(roles, bookFiltered = false) {
  const fallback = defaultRolesFor(bookFiltered)
  const selected = roleGroups.filter(role => roles.includes(role))
  if (selected.join() === fallback.join()) return ''
  if (selected.length === roleGroups.length) return 'all'
  return selected.join()
}
