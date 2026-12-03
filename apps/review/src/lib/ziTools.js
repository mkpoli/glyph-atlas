import { drawnForm } from './drawnForms.js'
import { isDescription } from './ids.js'

/**
 * Normalise a character, alphabet, symbol, IVS/combining sequence, or IDS string for zi.tools.
 * Only site-internal private-use drawn forms have no external zi.tools entry.
 */
export function ziToolsTarget(value) {
  if (typeof value !== 'string') return ''
  const text = value.trim()
  if (!text || drawnForm(text)) return ''
  return text
}

/**
 * Build the zi.tools lookup URL for any supported text:
 * - IDS sequences open the IDS search (`?secondary=ids&seq=...`)
 * - Characters, alphabets, symbols, and combining/IVS sequences open `/zi/...`
 */
export function ziToolsUrl(value) {
  const target = ziToolsTarget(value)
  if (!target) return ''
  if (isDescription(target)) return `https://zi.tools/?secondary=ids&seq=${encodeURIComponent(target)}`
  return `https://zi.tools/zi/${encodeURIComponent(target)}`
}
