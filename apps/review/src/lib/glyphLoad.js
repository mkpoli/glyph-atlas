// Pure load-settlement and transient-retry policy for `Glyph.svelte`.

export const RETRY_DELAY_MS = 350

/**
 * Classify a mounted `<img>` element's synchronous state on hydration/mount.
 * Lazy images may report `complete && naturalWidth === 0` before their deferred fetch runs,
 * so only eager images with a non-empty `src` are treated as already broken without `onerror`.
 */
export function settledOutcome(image) {
  if (!image?.complete) return 'pending'
  if (image.naturalWidth > 0) return 'arrived'
  const src = image.getAttribute?.('src') ?? image.src ?? ''
  if (!src) return 'pending'
  const loading = image.getAttribute?.('loading') ?? image.loading ?? ''
  if (loading === 'lazy') return 'pending'
  return 'broken'
}

/**
 * Decide how `Glyph.svelte` should handle a load error for `srcAttr`:
 * fall back from a cropped page-window URL to the direct crop image, retry a direct image once
 * after a short delay while still on the initial attempt (`attempt === 0`), or mark it failed
 * once the retry attempt (`attempt > 0`) also fails.
 */
export function nextErrorAction({ srcAttr, rawWinSrc = null, attempt = 0 }) {
  if (rawWinSrc && srcAttr === rawWinSrc) return { kind: 'fallback-window', src: srcAttr }
  if (srcAttr && attempt === 0) return { kind: 'retry', src: srcAttr }
  return { kind: 'failed', src: srcAttr }
}
