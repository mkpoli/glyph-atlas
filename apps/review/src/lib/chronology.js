import { request } from './client.js'
import { graphemeOf, slug } from './addresses.js'
import { styleParam } from './style.js'
import { graphemeLabel, labelParts } from '../../../cloudflare/src/graphemeLabel.ts'

// A character's crops along its time axis (編年): the address, and the Worker's decades with a sample of
// each (`/layers/chronology`).

/** The address of a character's time axis, with what it is placed by and narrowed to. */
export function chronologyAddress(codePoint, { scope = '', axis = '', style = '', production = '', script = '' } = {}) {
  const query = new URLSearchParams(Object.entries({ scope, axis, style, production, script }).filter(([, value]) => value))
  return '/chronology/' + slug(codePoint) + (query.size ? '?' + query : '')
}

/** What an axis is named by: the grapheme's label and its head's code point, or the one character with the script
 *  its card states, which is that character's alone; `path` is the address it is kept at, whichever member's
 *  page shows the grapheme. */
export function chronologyName(card, scope) {
  if (scope !== 'grapheme') return { label: card.char, parts: { text: card.char }, code_point: card.code_point, script: card.script, path: chronologyAddress(card.code_point) }
  const { char, code_point } = graphemeOf(card)
  return { label: graphemeLabel(char), parts: labelParts(char), code_point, script: '', path: chronologyAddress(code_point, { scope }) }
}

/** The productions the axis can be narrowed to: a top node of `data/vocab/production.yaml` each. */
export const PRODUCTIONS = ['handwritten', 'printed', 'inscribed']

/** Toggle one value in a comma-separated multi-select list; picking every available value resets to `''`. */
export function toggleListParam(current, option, available = []) {
  const picked = new Set(String(current || '').split(',').map(s => s.trim()).filter(Boolean))
  if (picked.has(option)) picked.delete(option)
  else picked.add(option)
  const ordered = available.length ? available.filter(v => picked.has(v)) : [...picked]
  if (!ordered.length || (available.length > 1 && available.every(v => picked.has(v)))) return ''
  return ordered.join(',')
}

/** What an address asks for, each value one the view knows or ''. */
export function chronologyOptions(params) {
  const pick = (key, allowed) => allowed.includes(params.get(key)) ? params.get(key) : ''
  const rawProd = (params.get('production') ?? '').split(',').map(s => s.trim()).filter(v => PRODUCTIONS.includes(v))
  const orderedProd = PRODUCTIONS.filter(p => rawProd.includes(p))
  const production = orderedProd.length === PRODUCTIONS.length ? '' : orderedProd.join(',')
  const rawScripts = [...new Set((params.get('script') ?? '').split(',').map(s => s.trim()).filter(v => /^[a-z_-]{1,32}$/.test(v)))]
  return {
    scope: pick('scope', ['grapheme']),
    axis: pick('axis', ['composed']),
    style: styleParam(params.get('style') ?? ''),
    production,
    script: rawScripts.join(','),
  }
}

/** The decades of a character's crops, `chars` naming the grapheme's characters a script narrows it to. */
export const chronology = (codePoint, { scope = '', axis = '', style = '', production = '', chars = [] } = {}, options = {}) => {
  const query = new URLSearchParams(Object.entries({ code_point: codePoint, scope: scope || 'character', axis: axis || 'witness', style, production,
    chars: chars.join(',') }).filter(([, value]) => value))
  return request('/layers/chronology?' + query, undefined, options)
}
