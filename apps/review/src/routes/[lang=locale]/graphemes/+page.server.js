import { graphemeCounts } from '$lib/client.js'
import { buildGraphemePage, parseGraphemeListParams } from '$lib/graphemeList.js'

// Compute only the requested page on the server so SSR HTML stays small;
// a transient failure falls back to `null` and the client retries.
export async function load({ url, fetch }) {
  const params = parseGraphemeListParams(url.searchParams)
  const counts = await graphemeCounts({ fetch }).catch(() => null)
  const initial = counts ? buildGraphemePage(counts, params) : null
  return { params, initial }
}
