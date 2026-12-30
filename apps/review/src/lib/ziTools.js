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

// zi.tools reads no variation selector inside a description ("Invalid IDS" for ⿱羽隹 with one).
const SELECTORS = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu

/**
 * Build the zi.tools lookup URL for any supported text:
 * - IDS sequences open the IDS search (`?secondary=ids&seq=...`), each part as its plain character
 * - Characters, alphabets, symbols, and combining/IVS sequences open `/zi/...`
 */
export function ziToolsUrl(value) {
  const target = ziToolsTarget(value)
  if (!target) return ''
  if (isDescription(target)) return `https://zi.tools/?secondary=ids&seq=${encodeURIComponent(target.replace(SELECTORS, ''))}`
  return `https://zi.tools/zi/${encodeURIComponent(target)}`
}
