// The forms the bulk bar offers off a character's page: those of the grapheme the selected crops share,
// or of the character last found in its search, each with the 構形 its card files them under.
import { cardTargets } from './cardTiers.js'
import { graphemeOf } from './cropGraphemes.js'
import { galleryCard } from './gallery.js'
import { isDescription } from './ids.js'
import { isFigure } from './mjFigures.js'
import { cardStructures } from './structures.js'

const NONE = { items: [], twins: [] }
const HAN = /^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u

const cards = new Map()
/** The forms of the grapheme `chars` all belong to, as `{ char, targets, structures }`, or null when
 *  they belong to more than one, or to none the site knows. */
export function sharedForms(chars) {
  if (!chars.length || chars.some(char => !char || isDescription(char) || isFigure(char))) return Promise.resolve(null)
  return Promise.all(chars.map(char => graphemeOf({ char }))).then(heads => {
    const points = new Set(heads.map(head => head.code_point))
    return points.size === 1 ? formsOf(heads[0].code_point) : null
  })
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
