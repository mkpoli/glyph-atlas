import { isStrokeChain, yaoSpelling } from '../../../cloudflare/src/idsOperators.ts'
import { drawnForm } from './drawnForms.js'
import { arity, descriptionEnd, isDescription, isPart, isSingle, isTianComponent, units } from './ids.js'
import { graphemeText } from './reviewRounds.js'

/** A transcription bucket cannot identify the character written in its image. */
export const isUnassigned = item => item?.identity_status === 'unassigned'
  || (item?.written_character === null && item?.identity_basis === 'normalized_transcription')

const PLACEHOLDER_CHARS = new Set(['■', '□', '〓', '\uFFFD'])
/** Transcription placeholder symbols for unreadable, missing, or unencoded characters — never real graphemes. */
export const isPlaceholderChar = char => typeof char === 'string' && PLACEHOLDER_CHARS.has(char.trim())

/** The grapheme a crop belongs to, as a character ('U+3042' → 'あ'), or null when it is not known.
 * A crop can know its grapheme while its written form is still unassigned. */
export function graphemeChar(item) {
  const point = item?.grapheme?.code_point ?? item?.grapheme
  return typeof point === 'string' && /^U\+[0-9A-F]{4,6}( U\+[0-9A-F]{4,6})*$/i.test(point) ? graphemeText(point) : null
}
/** `text` with its katakana written as hiragana (ハ → は). A katakana form shares its hiragana's grapheme,
 *  yet is written apart, so a caption needs no grapheme beside it. */
export const kanaFolded = text => text.replace(/[\u30A1-\u30F6]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60))
export const writtenLabel = item => isUnassigned(item) ? 'Unassigned'
  : item?.written_character ?? item?.label ?? item?.char ?? ''

/** The characters selected crops are filed under or written as, one per crop: the grapheme a crop
 *  claims, else its written character. A crop with neither reads as '' and leaves the selection unshared. */
export const selectionChars = items => [...new Set(items.map(item => graphemeChar(item) ?? (isUnassigned(item) ? '' : writtenLabel(item))))]

export function visualGroup(item) {
  if (item?.visual_group?.id) return { id: item.visual_group.id,
    label: item.visual_group.label ?? 'Similar forms' }
  if (isUnassigned(item)) return { id: 'unassigned', label: 'Unassigned' }
  // A crop no shape analysis placed is in no group; its tile already shows the character it is written as.
  return { id: 'ungrouped', label: null }
}

export function matchesVisualGroup(item, group) {
  if (!group) return true
  return group === 'unassigned' ? isUnassigned(item) : item?.visual_group?.id === group
}


const SCRIPT_NAMES = { hiragana: 'Hiragana', hentaigana: 'Hiragana', katakana: 'Katakana',
  kana: 'Kana', han: 'Sinograph', kanji: 'Sinograph', hangul: 'Hangul', gugyeol: 'Gugyeol', tangut: 'Tangut', seal: 'Small seal', latin: 'Latin', symbol: 'Symbol', mixed: 'Mixed', unknown: 'Unknown' }

// ー belongs to Unicode's Common script and to `symbol` in the character table; it is coloured as katakana.
const KATAKANA_MARKS = new Set(['ー'])
// An iteration mark names the script it shows as. In a word it takes the word's script instead.
const ITERATION_MARK_KINDS = new Map([
  ...[...'ゝゞ'].map(char => [char, 'hiragana']),
  ...[...'ヽヾ'].map(char => [char, 'katakana']),
  ...[...'〱〲〳〴〵'].map(char => [char, 'kana']),
  ...[...'々〻〃\u{16FE3}'].map(char => [char, 'kanji']),
  ['\u{16FE0}', 'tangut'],
  ['\u{16FE1}', 'unknown'],
])
export function scriptInfo(text, stated = '') {
  if (text && [...text].every(char => KATAKANA_MARKS.has(char))) return { key: 'katakana', label: SCRIPT_NAMES.katakana }
  if (isDescription(text) || isPart(text) || isTianComponent(text)) return { key: 'kanji', label: SCRIPT_NAMES.kanji }
  // A drawn form is of the script its table gives it; its private-use code point says nothing.
  if (drawnForm(text)) stated = drawnForm(text).script
  if (stated && stated !== 'unknown' && SCRIPT_NAMES[stated]) {
    const key = stated === 'han' ? 'kanji' : stated === 'hentaigana' ? 'hiragana' : stated
    return { key, label: SCRIPT_NAMES[stated] }
  }
  const kinds = new Set(), markKinds = new Set()
  for (const char of [...text ?? '']) {
    const cp = char.codePointAt(0)
    if (/[\p{Mark}\s]/u.test(char) || (cp >= 0xE0100 && cp <= 0xE01EF)) continue
    const mark = ITERATION_MARK_KINDS.get(char)
    if (mark) { markKinds.add(mark); continue }
    let kind = 'unknown'
    if (KATAKANA_MARKS.has(char)) kind = 'katakana'
    else if (/\p{Script=Hiragana}/u.test(char) || (cp >= 0x1B001 && cp <= 0x1B11F) || cp === 0x1B123) kind = 'hiragana'
    else if (/\p{Script=Katakana}/u.test(char) || cp === 0x2A708 || cp === 0x1B000 || (cp >= 0x1B120 && cp <= 0x1B122)
      || (cp >= 0x1B124 && cp <= 0x1B128) || cp === 0x1B168 || (cp >= 0x1AFF0 && cp <= 0x1AFFF)) kind = 'katakana'
    else if (/\p{Script=Han}/u.test(char) || (cp >= 0x20000 && cp <= 0x2FFFF) || (cp >= 0x30000 && cp <= 0x3347F)) kind = 'kanji'
    else if (/\p{Script=Hangul}/u.test(char)) kind = 'hangul'
    else if (cp >= 0xF67E && cp <= 0xF77C) kind = 'gugyeol'
    else if (/\p{Script=Tangut}/u.test(char)) kind = 'tangut'
    else if (cp >= 0x3D000 && cp <= 0x3FC3F) kind = 'seal'
    else if (/\p{Script=Latin}/u.test(char)) kind = 'latin'
    else if (/[\p{Symbol}\p{Punctuation}]/u.test(char)) kind = 'symbol'
    kinds.add(kind)
  }
  const all = kinds.size ? kinds : markKinds
  const key = all.size > 1 ? 'mixed' : [...all][0] ?? 'unknown'
  return { key, label: SCRIPT_NAMES[key] }
}

const graphemes = new Intl.Segmenter('ja', { granularity: 'grapheme' })

// The text's characters as shown: a well-formed description sequence that ends where a grapheme ends
// is one part, the rest one per grapheme.
function segments(text) {
  const all = [...graphemes.segment(text ?? '')]
  const parts = []
  for (let k = 0; k < all.length;) {
    const { segment, index } = all[k]
    const named = segment === '&' && text.slice(index, index + 48).match(/^&[^;]+;/u)?.[0]
    if (named && (isPart(named) || isTianComponent(named))) {
      const next = all.findIndex(item => item.index >= index + named.length)
      parts.push(named)
      k = next === -1 ? all.length : next
      continue
    }
    const chain = segment === '#' && text.slice(index).match(/^#\([^)]+\)/u)?.[0]
    const chars = arity(segment) || (chain && isStrokeChain(chain)) || (named && yaoSpelling(named)) ? [...text.slice(index)] : []
    const end = chars.length ? descriptionEnd(chars, 0) : -1
    const described = end > 0 ? chars.slice(0, end).join('') : ''
    const length = units(described).length <= 64 ? described.length : 0
    const next = length ? all.findIndex(item => item.index >= index + length) : -1
    const boundary = length && (next === -1 ? index + length === text.length : all[next].index === index + length)
    if (boundary) {
      parts.push(text.slice(index, index + length))
      k = next === -1 ? all.length : next
    } else {
      parts.push(segment)
      k++
    }
  }
  return parts
}

export function scriptParts(text, stated = '') {
  const parts = segments(text)
  return parts.map(part => ({ text: part, ...scriptInfo(part, parts.length === 1 ? stated : '') }))
}

// The statuses of a grapheme slot that file its crop, as the site's galleries read them.
const FILING = new Set(['asserted', 'accepted', 'adjudicated'])
/** The value a slot holds when the reader examined the crop and could not determine it. */
export const UNRESOLVED = 'unresolved'
/** The grapheme a claim files the crop under (`U+5F8C`), or null while none holds. */
export const claimedGrapheme = item => FILING.has(item?.grapheme_claim?.status) ? item.grapheme_claim.values.find(v => v.grapheme)?.grapheme ?? null : null
/** The state a holding grapheme claim records (`unresolved`), or null while a grapheme or none holds. */
export const graphemeState = item => FILING.has(item?.grapheme_claim?.status) ? item.grapheme_claim.values.find(v => v.state)?.state ?? null : null
/** Whether a holding claim marks the crop's grapheme itself as unknown. */
export const isGraphemeUnknown = item => graphemeState(item) === UNRESOLVED
/**
 * Determine which grapheme chip (or the unknown `？` chip) should be highlighted as current in the
 * crop grapheme picker. While disputed, highlights the signed-in reviewer's own standing choice so
 * they can see their active selection and toggle it; if they have not claimed one, highlights none.
 */
export function graphemeSelection(claim, ownCodePoint = null, me = null) {
  const values = claim?.values ?? []
  const disputed = claim?.status === 'disputed'
  const actorIds = typeof me === 'string' ? [me] : me ? [...me].filter(Boolean) : []
  const byMe = by => Boolean(actorIds.length && by?.some(id => actorIds.includes(id)))
  const mineUnknown = Boolean(values.some(v => v.state === UNRESOLVED && byMe(v.by)))
  const myGrapheme = values.find(v => v.grapheme && byMe(v.by))?.grapheme ?? null
  if (disputed) {
    if (mineUnknown) return { current: null, unknownCurrent: true }
    if (myGrapheme) return { current: myGrapheme, unknownCurrent: false }
    return { current: null, unknownCurrent: false }
  }
  const unknownCurrent = values.length === 1 && values[0].state === UNRESOLVED
  const current = unknownCurrent ? null : values.length ? values[0].grapheme ?? ownCodePoint ?? null : ownCodePoint ?? null
  return { current, unknownCurrent }
}
/** `crop` with its grapheme slot `claim`, filed under the grapheme the claim holds, or `own`, its
 *  character's, once none does. */
export function withGraphemeClaim(crop, claim, own = null) {
  const saved = { ...crop, grapheme_claim: claim }, character = own ?? crop.own_grapheme ?? crop.grapheme
  return { ...saved, grapheme: claimedGrapheme(saved) ?? character, own_grapheme: character }
}
/** The grapheme a holding claim reads the crop as, `{ grapheme, char }`, where it is another than its
 *  character's own; null where none is. */
export function readAs(item) {
  const filed = claimedGrapheme(item)
  if (!filed || isUnassigned(item)) return null
  const own = item.own_grapheme?.code_point ?? item.own_grapheme, value = item.grapheme_claim.values.find(each => each.grapheme === filed)
  return filed === own || value.char === (item.written_character ?? item.label) ? null : value
}

export { cropPixels } from './cropPixels.js'

/**
 * Single-character wrong-character candidates to offer inside the top grapheme picker,
 * deduplicated and excluding the crop's own label and any characters already shown as grapheme chips.
 */
export function graphemeSuggestions({ result = null, contextResult = null, label = '', exclude = [], script = '' } = {}) {
  const skip = new Set([label, ...exclude].filter(Boolean))
  const seen = new Set()
  const out = []
  const tangut = script === 'tangut' || ((!script || script === 'unknown') && Boolean(label) && scriptInfo(label).key === 'tangut')
  for (const cand of [...(result?.candidates ?? []), ...(contextResult?.candidates ?? [])]) {
    const text = cand?.text
    if (!text || !isSingle(text) || skip.has(text) || seen.has(text)) continue
    if (tangut && scriptInfo(text, cand.script ?? '').key !== 'tangut') continue
    seen.add(text)
    out.push({ text, script: cand.script ?? '' })
  }
  return out
}

const codePointKey = text => [...(text ?? '')].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')

/**
 * Collapse inline grapheme suggestion candidates so two variants of the same grapheme (e.g. 総 and 總)
 * never appear side by side, and exclude any grapheme already shown in `chips`.
 */
export function dedupeGraphemeSuggestions(suggestions, { chips = [], written = '', resolved = {}, knownHead = char => char } = {}) {
  const seen = new Set()
  for (const chip of chips) {
    if (chip?.code_point) seen.add(chip.code_point)
    if (chip?.char) seen.add(codePointKey(knownHead(chip.char)))
  }
  const out = []
  for (const cand of suggestions ?? []) {
    const text = cand?.text
    if (!text || text === written) continue
    const head = resolved[text]
    const headChar = head?.char ?? knownHead(text)
    const key = head?.code_point ?? codePointKey(headChar)
    if (!key || seen.has(key)) continue
    seen.add(key)
    out.push({ text, script: cand.script ?? '', headChar, code_point: key })
  }
  return out
}

/**
 * Deduplicate character search candidates to one representative row per grapheme, preserving
 * first-seen order so variants of one grapheme (e.g. 総 and 總) never appear as separate choices.
 */
export function dedupeGraphemeItems(items) {
  const seen = new Set()
  const out = []
  for (const item of items ?? []) {
    const key = item?.grapheme?.code_point ?? item?.code_point
    if (!key || seen.has(key)) continue
    seen.add(key)
    out.push(item)
  }
  return out
}

/**
 * Default character/form to preselect immediately after a grapheme claim is saved:
 * prefers the exact character the reviewer typed or picked, falling back to the claimed grapheme's head.
 */
export function defaultFormForGraphemeClaim(chosenChar, claim, currentChar = '') {
  if (!claim) return null
  const picked = (chosenChar && isSingle(chosenChar) ? chosenChar : null) ?? claim.char ?? null
  if (!picked || picked === currentChar) return null
  return picked
}
