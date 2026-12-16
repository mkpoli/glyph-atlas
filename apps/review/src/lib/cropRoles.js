// UnitRole is optional. An older book or a crop whose role is unknown stays visible by default.
const secondary = new Set(['gloss', 'note', 'header', 'toc', 'heading', 'section-label', 'other'])
export const roleGroups = ['headword', 'nonheadword', 'unclassified']
export const defaultRoles = ['headword', 'unclassified']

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

export function readRoles(param) {
  if (param === 'all') return roleGroups
  const choices = param?.split(',') ?? []
  return choices.length && choices.every(value => roleGroups.includes(value))
    ? roleGroups.filter(value => choices.includes(value)) : defaultRoles
}

export function roleParam(roles) {
  const selected = roleGroups.filter(role => roles.includes(role))
  if (selected.length === roleGroups.length) return 'all'
  return selected.join() === defaultRoles.join() ? '' : selected.join()
}
