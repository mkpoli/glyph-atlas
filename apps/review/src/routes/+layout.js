import { delocalize, loadLocale } from '$lib/i18n.svelte.js'

// Load the active locale's catalogue before the layout renders or hydrates.
// A transient shard fetch failure falls back to bundled English instead of throwing 500.
export async function load({ data, url, fetch }) {
  const { tag } = delocalize(url.pathname)
  if (tag) {
    try { await loadLocale(tag, { fetch }) } catch { /* keep SSR page alive; retries on next visit */ }
  }
  return data
}
