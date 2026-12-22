import { compareOptions } from '$lib/compare.js'
import { loadCompareSide } from '$lib/compareLoad.js'

/** Server loader for `/compare`: loads either or both requested characters in parallel. */
export async function load({ fetch, url }) {
  const options = compareOptions(url.searchParams)
  const loadSide = async codePoint => {
    if (!codePoint) return { side: null, error: '' }
    try {
      return { side: await loadCompareSide(codePoint, options, { fetch }), error: '' }
    } catch (e) {
      return { side: null, error: e.message || 'Failed to load character.' }
    }
  }
  const [first, second] = await Promise.all([loadSide(options.a), loadSide(options.b)])
  return {
    options,
    left: first.side,
    leftError: first.error,
    right: second.side,
    rightError: second.error,
  }
}
