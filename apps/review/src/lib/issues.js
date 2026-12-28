import { t } from './i18n.svelte.js'

// Ids, examples and keys are data; the title and hint shown for each are looked up at render time so a
// language switch is reflected without rebuilding this list. The keys are letters, because the
// number keys choose a crop's form.
export const issues = [
  {
    id: 'character', example: 'ア → カ', key: 'w',
    examples: [
      { image: 'character-kana.jpg', case: 'kana' },
      { image: 'character-kanji.jpg', case: 'kanji' },
    ],
  },
  {
    id: 'merged', example: 'アカ', key: 'm',
    examples: [
      { image: 'merged-vertical.jpg', case: 'vertical' },
      { image: 'merged-columns.jpg', case: 'columns' },
    ],
  },
  {
    id: 'crop', example: 'ア', key: 'b',
    examples: [
      { image: 'crop-cut.jpg', case: 'cut' },
      { image: 'crop-edge.jpg', case: 'edge' },
    ],
  },
  {
    id: 'blank', example: '', key: 'x',
    examples: [
      { image: 'blank-paper.jpg', case: 'paper' },
      { image: 'blank-mark.jpg', case: 'mark' },
    ],
  },
]
/** The issue a key chooses, or null. */
export const issueForKey = key => issues.find(issue => issue.key === key.toLowerCase())?.id ?? null
/** The key that skips a crop. */
export const SKIP_KEY = 's'
/** The key that says none of the suggestions fits. */
export const NONE_KEY = 'n'
/**
 * The cards chosen once `id` is pressed, the main problem first. Pressing a chosen card takes it back.
 *
 * A wrong character, joined characters and a blank each say what the crop holds, so one replaces
 * another. A bad crop says where its box lies, which can be true beside the first two; a blank has no
 * character to cut well or badly.
 */
export function toggleIssue(chosen, id) {
  if (chosen.includes(id)) return chosen.filter(other => other !== id)
  if (id === 'crop') return chosen.includes('blank') ? ['crop'] : [...chosen, 'crop']
  return id === 'blank' ? ['blank'] : [id, ...chosen.filter(other => other === 'crop')]
}
/** Whether pressing a card adds to the cards chosen rather than replacing them. */
export const addsIssue = (chosen, id) => toggleIssue(chosen, id).length > Math.max(chosen.length, 1)
/** What a save says of the cards chosen: the main problem, and a bad crop beside it. */
export const issueFields = chosen => ({ issue: chosen[0] ?? null, ...(chosen.length > 1 ? { bad_crop: true } : {}) })
export const issueTitle = id => issues.some(i => i.id === id) ? t(`issue.${id}.title`) : t('issue.selected')
/** The cards a flagged crop stands flagged for, the main problem first; one no card names gives none. */
export const flaggedIssues = record => record?.state !== 'flagged' ? []
  : (record.flag?.issues ?? [record.issue]).filter(id => issues.some(i => i.id === id))
/** What a flagged crop's badge says: its problems, or only that it needs fixing. */
export const flaggedText = record => flaggedIssues(record).map(issueTitle).join(' · ') || t('state.flagged')
/** The decision a flagged crop holds, as the cards show it chosen; null when no person has made one. */
export function flaggedChoices(record) {
  const chosen = flaggedIssues(record)
  if (!chosen.length || record.flag?.proposed) return null
  return { issues: chosen, correction: record.flag?.correction ?? null, noneSelected: false, written: null }
}
export const issueHint = id => t(`issue.${id}.hint`)
export const issueNote = id => t(`issue.${id}.note`)
export const decision = issue => ({ verdict: 'wrong', issue, correction: null })
export const isSingle = text => [...new Intl.Segmenter('ja', { granularity: 'grapheme' }).segment(text)].length === 1
const inRange = (c, ...ranges) => ranges.some(([lo, hi]) => c >= lo && c <= hi)
/** An old-Hangul syllable Unicode has no precomposed code point for, checked in NFD so that 셰 + ᇰ
 * (the NFC spelling of U+1109 U+1168 U+11F0) is one. */
export function isJamoSyllable(text) {
  if (!text || !isSingle(text) || [...text].length < 2 || text.normalize('NFC') !== text) return false
  const points = [...text.normalize('NFD')].map(c => c.codePointAt(0))
  if (points.every(c => c === 0x115F || c === 0x1160)) return false
  let i = 0
  while (i < points.length && inRange(points[i], [0x1100, 0x115F], [0xA960, 0xA97F])) i++
  if (!i) return false
  const vowels = i
  while (i < points.length && inRange(points[i], [0x1160, 0x11A7], [0xD7B0, 0xD7C6])) i++
  if (i === vowels) return false
  while (i < points.length && inRange(points[i], [0x11A8, 0x11FF], [0xD7CB, 0xD7FF])) i++
  if (i < points.length && (points[i] === 0x302E || points[i] === 0x302F)) i++
  return i === points.length
}
/** Whether a character has a page of its own: one code point, or an old-Hangul syllable. */
export const hasCharacterPage = text => [...(text ?? '')].length === 1 || isJamoSyllable(text)
/** The code point key of a character, `U+1112 U+119E` for one spelt with conjoining jamo. */
export const pointOf = char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')

/** What the controls call the action that is not a decision. */
export const skipLabel = () => t('common.skip')

/** The hint shown on every Skip control: it is also the honest answer for a crop nobody can judge. */
export const skipHint = () => t('common.skip.hint')

/** Whether the reader asked for no motion; scrolling and focus jumps follow their choice. */
export const prefersReducedMotion = () =>
  typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

/** Whether choosing this issue offers suggestions, so the next action has somewhere to go: the
 * character that was written, or the characters a joined crop holds. */
export const offersSuggestions = issue => ['character', 'merged'].includes(issue)

/**
 * Bring the suggestion area into sight, and in the reviewer put the keyboard in it.
 *
 * `focus` is false where several characters are being marked at once: the round shows a suggestion
 * area under every tile it applies to, and pulling focus into one of them would decide for the
 * reader which character they are working on. The area is a target even while the candidates are
 * still being read, so the next action is available before the model answers, and nothing moves
 * later when it does.
 */
export function greetSuggestions(node, { focus = false } = {}) {
  if (!node) return false
  if (!focus) {
    node.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    return false
  }
  // A sticky footer covers the bottom of the scroll box without being part of its geometry, so the
  // browser's own reveal of a focused element puts the candidate underneath the save bar on a narrow
  // screen: the focus lands correctly and the reader cannot see it. The bar and the header are
  // measured and kept clear with scroll margins, which is what the browser uses when it brings the
  // focused element into view, so the heading and the candidate it belongs to stay visible between
  // them. The motion follows the reader's setting, as everywhere else.
  //
  // The bar is a sibling of `.inspector` under the dialog, and the dialog is the element that
  // scrolls, so both are looked up from the dialog rather than from the suggestion block's parent.
  const dialog = node.closest('.character-dialog, dialog')
  const footer = dialog?.querySelector('.inspector-savebar')
  const header = dialog?.querySelector('.inspector-header')
  const clearance = 12
  const bottom = footer ? Math.round(footer.getBoundingClientRect().height) + clearance : clearance
  const top = header ? Math.round(header.getBoundingClientRect().height) + clearance : clearance
  node.style.scrollMarginTop = `${top}px`
  node.style.scrollMarginBottom = `${bottom}px`
  const target = node.querySelector('.suggestion-options button') || node
  target.focus({ preventScroll: true })
  const box = target.getBoundingClientRect()
  if (box.bottom > window.innerHeight - bottom || box.top < top) {
    // The block carries the margins, so revealing the candidate reveals the heading above it.
    node.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  }
  return true
}
