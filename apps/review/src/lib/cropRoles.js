// UnitRole is optional. Unfiltered Explore shows every crop; filtering to a book hides explicit
// non-headwords by default while keeping untagged books and unclassified crops visible.
const secondary = new Set(['gloss', 'note', 'header', 'toc', 'heading', 'section-label', 'other'])
export const roleGroups = ['headword', 'nonheadword', 'unclassified']
export const defaultRoles = roleGroups
export const bookDefaultRoles = ['headword', 'unclassified']

export function defaultRolesFor(bookFiltered = false) {
  return bookFiltered ? bookDefaultRoles : defaultRoles
}

export function cropRole(item) {
  if (item.role === 'headword') return 'headword'
  return secondary.has(item.role) ? 'nonheadword' : 'unclassified'
}

export function roleCounts(items, runs = []) {
  const counts = { headword: 0, nonheadword: 0, unclassified: 0 }
  for (const item of items) counts[cropRole(item)]++
  for (const run of runs) for (const crop of run.crops ?? []) counts[cropRole(crop)]++
  return counts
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
