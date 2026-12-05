import { delocalize, loadLocale } from '$lib/i18n.svelte.js'

// Load the active locale's catalogue chunk before the layout renders or hydrates.
export async function load({ data, url }) {
  const { tag } = delocalize(url.pathname)
  if (tag) await loadLocale(tag)
  return data
}
