import { fullFormFamilies } from 'han-compose/full-forms'

/** The radical and full form of each component by its place: the composer's own table, and the left radicals it
 *  leaves out. */
export const fullForms = [...fullFormFamilies, ...[['心', '忄'], ['阜', '阝']].map(([component, radical]) => ({ id: `left/${component}`,
  place: 'L', subjects: [component], forms: [{ kind: 'character', text: radical }] }))]
