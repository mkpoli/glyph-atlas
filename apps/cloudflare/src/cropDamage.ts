// One indexed seek per displayed crop. An explicit zero clears even a published insect attribution.
export const DAMAGE_JOIN = `LEFT JOIN crop_damage damage ON damage.id=(
  SELECT d.id FROM crop_damage d WHERE d.crop=c.id ORDER BY d.id DESC LIMIT 1)`;
export const DAMAGE_COLUMNS = 'damage.marked AS insect_damage,damage.id AS damage_revision';
export type DamageRow = { insect_damage?: number | null; damage_revision?: number | null };
export function damageFields(row: DamageRow) {
  return row.insect_damage == null ? {} : { insect_damage: Boolean(row.insect_damage) };
}
