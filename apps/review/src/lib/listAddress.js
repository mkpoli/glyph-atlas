import { replaceState } from '$app/navigation'
import { page } from '$app/state'

/**
 * Rewrite the address of the list on show. While a crop is open over it the history entry is the crop's:
 * rewriting it would close the crop and lose its place in the list, and the list's own entry beneath keeps
 * the address it had.
 */
export function rewriteAddress(target, state = page.state) {
  if (page.state.inspect) return false
  replaceState(target, state)
  return true
}
