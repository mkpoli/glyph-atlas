// What a person does to the boxes of a page: joining, dividing and naming them. Every function gives a new
// list and leaves the old one as it was, so that a step can be undone.
import { guessInsertIndex, sortUnitsByReadingOrder } from '../readingOrder.js'

const boxOf = unit => unit.box
export const orderFor = rtl => rtl ? 'vertical-rl' : 'horizontal-tb'

export const makeUnit = (box, extra = {}) => ({ id: crypto.randomUUID(), box, text: '', kind: 'drawn', probability: null, ...extra })

/** Boxes found on a page, `[x, y, w, h]` each, as units. */
export const unitsOf = boxes => boxes.map(({ box: [x, y, w, h], kind, probability }) => makeUnit({ x, y, w, h }, { kind, probability }))

/** A drawn box put where it falls in the reading order. */
export function insert(units, unit, rtl) {
  const at = guessInsertIndex(units, unit, boxOf, orderFor(rtl))
  return [...units.slice(0, at), unit, ...units.slice(at)]
}

/**
 * The found units beside those of a person, which stand: a found box whose middle lies in one of them, or that they
 * cover by half, as the halves of a divided one do, is left out.
 */
export function beside(units, found, rtl) {
  const shared = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y))
  const taken = ({ x, y, w, h }) => units.some(({ box }) => x + w / 2 > box.x && x + w / 2 < box.x + box.w && y + h / 2 > box.y && y + h / 2 < box.y + box.h)
    || units.reduce((sum, { box }) => sum + shared({ x, y, w, h }, box), 0) > w * h / 2
  const fresh = found.filter(unit => !taken(unit.box))
  return units.length ? fresh.reduce((all, unit) => insert(all, unit, rtl), units) : sorted(fresh, rtl)
}

/** The chosen boxes as one box about them all, in the first one's place. */
export function join(units, ids) {
  const chosen = units.filter(unit => ids.includes(unit.id))
  if (chosen.length < 2) return { units, made: null }
  const x = Math.min(...chosen.map(u => u.box.x)), y = Math.min(...chosen.map(u => u.box.y))
  const right = Math.max(...chosen.map(u => u.box.x + u.box.w)), bottom = Math.max(...chosen.map(u => u.box.y + u.box.h))
  const made = makeUnit({ x, y, w: right - x, h: bottom - y }, { text: chosen.map(u => u.text).join('') })
  return { units: units.filter(unit => unit === chosen[0] || !ids.includes(unit.id)).map(unit => unit === chosen[0] ? made : unit), made }
}

/** A box cut in two across its longer side. The halves share its letters, the first taking the odd one. */
export function divide(units, id, rtl) {
  const at = units.findIndex(unit => unit.id === id)
  if (at < 0) return { units, made: [] }
  const { box, text } = units[at], letters = lettersOf(text), half = Math.ceil(letters.length / 2)
  const tall = box.h >= box.w, size = Math.round((tall ? box.h : box.w) / 2)
  if (size < 2) return { units, made: [] }
  let halves = tall
    ? [{ ...box, h: size }, { ...box, y: box.y + size, h: box.h - size }]
    : [{ ...box, w: size }, { ...box, x: box.x + size, w: box.w - size }]
  // Of two small characters side by side in an old book, the right one is read first.
  if (!tall && rtl) halves = halves.reverse()
  const made = halves.map((part, n) => makeUnit(part, { text: (n ? letters.slice(half) : letters.slice(0, half)).join('') }))
  return { units: [...units.slice(0, at), ...made, ...units.slice(at + 1)], made }
}

export const sorted = (units, rtl) => sortUnitsByReadingOrder(units, boxOf, orderFor(rtl))

const segmenter = typeof Intl !== 'undefined' && Intl.Segmenter ? new Intl.Segmenter('und', { granularity: 'grapheme' }) : null
const OPERATORS = { '⿲': 3, '⿳': 3, '⿾': 1, '⿿': 1 }
const arity = char => OPERATORS[char] ?? (char >= '⿰' && char <= '⿽' || char === '㇯' ? 2 : 0)

/** The characters of a text without its spaces and line ends. An ideographic description counts as one. */
export function lettersOf(text) {
  const all = segmenter ? [...segmenter.segment(text)].map(part => part.segment) : [...text]
  const signs = all.filter(sign => !/^\s+$/u.test(sign)), letters = []
  for (let at = 0; at < signs.length;) {
    let need = 1, end = at
    while (need > 0 && end < signs.length) need += arity(signs[end++]) - 1
    letters.push(signs.slice(at, end).join('')); at = end
  }
  return letters
}

/** The page's text laid on its boxes in their order; boxes past its end keep no text. */
export function nameAll(units, text) {
  const letters = lettersOf(text)
  return units.map((unit, at) => ({ ...unit, text: letters[at] ?? '' }))
}
