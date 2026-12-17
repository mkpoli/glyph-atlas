import { error, redirect } from '@sveltejs/kit'
import { characterAddress, unslug } from '$lib/addresses.js'
import { localize } from '$lib/i18n.svelte.js'

// Legacy `/character/[code]` route: permanently redirect to `/form/[slug]`, preserving query params.
export function load({ params, url }) {
  const codePoint = unslug(params.code)
  if (!codePoint) error(404, 'Not a character address.')
  redirect(301, localize(characterAddress(codePoint), params.lang) + url.search)
}
