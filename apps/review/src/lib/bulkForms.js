// The forms the bulk bar offers off a character's page: those of the grapheme the selected crops share,
// or of the character last found in its search, each with the 構形 its card files them under. Beside the
// card's own targets (with their crop counts) are the figures and shapes the form bar offers that no
// code point of the card names: the registered figures of the IVD and the regional descriptions.
import { cardTargets } from './cardTiers.js'
import { afterWrite } from './client.js'
import { cardBarForms } from './cropForms.js'
import { graphemeOf } from './cropGraphemes.js'
import { galleryCard } from './gallery.js'
import { isDescription } from './ids.js'
import { isFigure } from './mjFigures.js'
import { cardStructures } from './structures.js'

const NONE = { items: [], twins: [] }
const HAN = /^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u

// A selection of more characters than this is taken as mixed unread: Select all on a dealt page holds
// hundreds, and each would cost a card read.
const MOST = 12
const cards = new Map(), headCards = new Map()
afterWrite(() => { cards.clear(); headCards.clear() })

/** The forms a card's grapheme offers in the bulk bar: its card targets, then every other form of the
 *  grapheme's bar (registered figures and regional shapes, with the characters those shapes belong
 *  to), each once. */
async function barForms(card) {
  const base = cardTargets(card)
  if (!card?.char) return { targets: base, of: '', retry: false }
  const bar = await cardBarForms(card)
  const seen = new Set(base.map(target => target.char))
  const extra = bar.chips.filter(chip => chip?.char && !seen.has(chip.char)).map(chip => ({
    char: chip.char, code_point: chip.code_point ?? null, script: chip.script ?? '',
    count: chip.count ?? 0, corpus_count: chip.corpus_count ?? 0,
  }))
  const owners = new Set([...bar.owners, ...(HAN.test(card.char) ? [card.char] : [])])
  return { targets: [...base, ...extra], of: [...owners].join(''), retry: bar.retry }
}

function readForms(card) {
  return barForms(card).then(async ({ targets, of, retry }) => {
    if (!targets.length) return null
    const names = targets.map(v => v.char).filter(char => HAN.test(char) || isDescription(char) || isFigure(char)).slice(0, 48).join('')
    const structures = names ? await cardStructures(card.char, names, card.grapheme?.char || card.char, of).catch(() => NONE) : NONE
    if (retry) cards.delete(card.code_point)
    return { char: card.char, targets, structures, retry }
  }).catch(error => { cards.delete(card.code_point); throw error })
}

/** The forms of `card`'s grapheme as `{ char, targets, structures }`, or null without a card. Read
 *  once per card and again after a write; a bar that failed to be read is asked again next time. */
export function cardForms(card) {
  const key = card?.code_point
  if (!key) return Promise.resolve(null)
  if (!cards.has(key)) cards.set(key, readForms(card))
  return cards.get(key)
}

function headCard(codePoint) {
  if (!headCards.has(codePoint)) {
    const card = galleryCard(codePoint).then(found => found, error => error?.status === 404 ? null : Promise.reject(error))
    headCards.set(codePoint, card.catch(error => { headCards.delete(codePoint); throw error }))
  }
  return headCards.get(codePoint)
}

/** The forms of the grapheme `chars` all belong to, as `{ char, targets, structures }`, or null when
 *  they belong to more than one, or to none the site knows. Heads are read one by one, and the first
 *  that differs ends the reading. */
export async function sharedForms(chars) {
  if (!chars.length || chars.length > MOST || chars.some(char => !char || isDescription(char) || isFigure(char))) return null
  let point = null
  for (const char of chars) {
    const head = await graphemeOf({ char })
    if (point && head.code_point !== point) return null
    point = head.code_point
  }
  if (!point) return null
  const card = await headCard(point)
  return card ? cardForms(card) : null
}

/** The bar's choices with the character of the last save among them, at the end when it is not one already. */
export const withLastChoice = (choices, last) => !last || choices.some(choice => choice.char === last) ? choices
  : [...choices, { char: last, ...([...last].length === 1 ? { code_point: `U+${last.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}` } : {}) }]
