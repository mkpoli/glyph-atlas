/**
 * The progress of steps that run side by side, as one fraction that only grows. `weights` are the steps'
 * shares of the whole; `step(i)` takes step `i`'s own fraction (0 to 1).
 * @param {(fraction: number) => void} [onProgress]
 * @param {number[]} weights
 */
export function sharedProgress(onProgress, weights) {
  const done = weights.map(() => 0)
  let shown = 0
  return i => fraction => {
    done[i] = Math.max(done[i], Math.min(1, fraction))
    const whole = weights.reduce((sum, weight, at) => sum + weight * done[at], 0)
    if (whole > shown) { shown = whole; onProgress?.(whole) }
  }
}
