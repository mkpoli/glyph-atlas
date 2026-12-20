// The registered figures a part of a description can be written with: the variation sequences the
// current composer export draws and those supplied by the bundled outlines.
import { grassIVS, grassShape, variationSequences } from 'han-compose/variants'
import { isNode, partAt, write } from './ids.js'
import { composerBase } from './composer/base.js'
import { figuresOf, isFigure } from './mjFigures.js'
import { shortTian, longTian } from './tian.js'

export { grassIVS, grassShape }
const SELECTOR = /^[\u{E0100}-\u{E01EF}]$/u

/** What a part became, as a title names it: a figure by its sequence, since a title draws it as the bare
 *  character. */
export const partName = part => isFigure(part) ? [...part].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase()).join(' ') : part

/** Every character in the current export with the variation sequences it draws. */
export const variationSequenceMap = () => variationSequences(composerBase())

/** The figures of `char` among the `selectors` (or full sequences) an export lists for it, as
 *  `{ char, mj }`, with the MJ figure of the sequence or null. A standardized sequence (U+FE00) is
 *  no registered figure. */
export function drawnFigures(char, selectors, registered = []) {
  const list = Array.isArray(selectors)
    ? selectors.map(sequence => [...sequence].slice(1).join(''))
    : [...selectors ?? '']
  if (char === shortTian) {
    const selector = longTian.slice(shortTian.length)
    if (!list.includes(selector)) list.unshift(selector)
  }
  return list.filter(selector => SELECTOR.test(selector))
    .map(selector => {
      const match = registered.find(figure => figure.char === char + selector)
      return { char: char + selector, mj: match?.mj ?? null, ...(match?.ids ? { ids: match.ids } : {}) }
    })
}

/** All selectable forms of a component `char` (the plain character followed by its drawn IVS
 *  figures), or an empty list when the export draws no IVS for it. */
export function componentVariantForms(char, sequences, registered = []) {
  if ([...char ?? ''].length !== 1) return []
  const ivs = drawnFigures(char, sequences, registered)
  return ivs.length ? [{ char, mj: null }, ...ivs] : []
}

/** The active grass radical shape (`艹`, `⺿`, or `⻀`) for the chosen part of `tree`, or null when
 *  the chosen part is not a grass radical (including `⿰十十` at the top of `⿱`/`⿳`). */
export function grassForm(picked, chosen, tree) {
  if (typeof picked === 'string') return grassShape(picked) ?? null
  if (!isNode(picked) || write(picked) !== '⿰十十' || chosen?.at(-1) !== 0) return null
  const parent = partAt(tree, chosen.slice(0, -1))
  return isNode(parent) && ['⿱', '⿳'].includes(parent.op) ? '⺿' : null
}

/** The figures the part `char` can be written with. */
export async function figuresFor(char) {
  if ([...char].length !== 1) return []
  const registration = figuresOf(char).catch(() => [])
  if (char === shortTian) return drawnFigures(char, [], await registration)
  const [variants, registered] = await Promise.all([variationSequenceMap(), registration])
  return drawnFigures(char, variants.get(char) ?? [], registered)
}
