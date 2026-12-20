// A reader may correct the cause. Source loss and the cited reading stand independently.
export function damageCause(item) {
  if (item.insect_damage === true) return 'insect'
  if (!item.source_damage) return null
  return item.insect_damage === false ? 'unknown' : item.source_damage.cause
}
