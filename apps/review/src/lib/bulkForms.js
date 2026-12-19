// The forms the bulk bar offers off a character's page: those of the grapheme the selected crops share,
// or of the character last found in its search, each with the 構形 its card files them under.
import { cardTargets } from './cardTiers.js'
import { afterWrite } from './client.js'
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
const cards = new Map()
afterWrite(() => cards.clear())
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
  return formsOf(point)
}

function formsOf(codePoint) {
  if (!cards.has(codePoint)) {
    const found = galleryCard(codePoint).then(async card => {
      const targets = cardTargets(card)
      if (!targets.length) return null
      const names = targets.map(v => v.char).filter(char => HAN.test(char) || isDescription(char) || isFigure(char)).slice(0, 48).join('')
      const structures = names ? await cardStructures(card.char, names, card.grapheme?.char || card.char).catch(() => NONE) : NONE
      return { char: card.char, targets, structures }
    }, error => error?.status === 404 ? null : Promise.reject(error))
    // A failed read is asked again next time rather than kept.
    cards.set(codePoint, found.catch(error => { cards.delete(codePoint); throw error }))
  }
  return cards.get(codePoint)
}
