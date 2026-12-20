import { error } from '@sveltejs/kit'
import { unslug } from '$lib/addresses.js'
import { familyCodes } from '$lib/forms.js'

// The page is sent at once; the browser reads the family on show, then the family list. The bare
// /forms address shows the first family once the list arrives. An address naming no family is a 404,
// checked against the family code points the edge keeps.
export async function load({ fetch, params, parent }) {
  const codePoint = params.family ? (unslug(params.family) ?? params.family) : ''
  const [{ forms }, codes] = await Promise.all([parent(), codePoint ? familyCodes(fetch) : null])
  if (!forms) error(404, 'No clustering has been published.')
  if (codePoint && !codes?.includes(codePoint)) error(404, 'This family was not clustered.')
  return { family: codePoint }
}
