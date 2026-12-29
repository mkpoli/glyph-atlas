// The characters a crop's look-alikes are filed under, offered beside the recognisers' suggestions,
// and the forms of its grapheme those look-alikes point to when a crop has no form of its own yet.
// It holds no interface strings, so tests import it bare.
import { graphemeChar, isUnassigned } from './identity.js'
import { outgrewCut } from './cropPaint.js'

// The crops of a `/similar` answer, both lists in turn and each once. One whose box was redrawn onto something else
// was matched by its old picture, so its character and its form say nothing here.
export function neighbours(result) {
  const seen = new Set()
  return [...(result?.similar ?? []), ...(result?.filed_differently ?? [])]
    .filter(item => item?.id && !seen.has(item.id) && seen.add(item.id) && !outgrewCut(item))
}

const graphemes = new Intl.Segmenter('ja', { granularity: 'grapheme' })

/** The characters of a `/similar` answer other than `label`, most alike first: each scores the sum of
 *  its crops' scores over both lists, so a character several neighbours share outranks one close crop. */
export function lookAlikeLabels(result, label, limit = 4) {
  const totals = new Map()
  for (const item of neighbours(result)) {
    const text = item.label
    if (!text || text === label || isUnassigned(item) || [...graphemes.segment(text)].length !== 1) continue
    totals.set(text, (totals.get(text) ?? 0) + item.score)
  }
  return [...totals].sort((a, b) => b[1] - a[1]).slice(0, limit).map(([text]) => text)
}

/** Whether `crop` has no specific form of its grapheme yet: unassigned with a grapheme, read as
 *  another grapheme with none of its forms (`unformed`), or carrying only the canonical grapheme
 *  lemma with no explicit form or structure claim. */
export function needsFormHint(crop, head = null, { unformed = false } = {}) {
  if (!crop?.id) return false
  const lemma = head || graphemeChar(crop)
  if (!lemma) return false
  if (unformed || isUnassigned(crop)) return true
  if (crop.form?.status === 'disputed') return true
  const claimed = (crop.form?.values ?? []).some(value => value.text)
  if (claimed || (crop.structure?.values ?? []).length) return false
  const char = crop.written_character ?? crop.label ?? ''
  return char === lemma
}

/**
 * The offered forms of a crop's grapheme that its `/similar` neighbours match, most alike first:
 * each scores the sum of its neighbours' scores across `similar` and `filed_differently`.
 * A neighbour's non-disputed form claim takes precedence over its character label; forms set apart
 * in `alike` (e.g. a default IVD figure or J shape drawn as its base character) fold to their base
 * when that base is offered. Unassigned neighbours without an explicit form claim are skipped.
 * Returns `{ char, count, total, topScore, sumScore }[]`.
 */
export function similarForms(result, offered, { alike = [], limit = 3, minScore = 0.78, singleMinScore = 0.85 } = {}) {
  const allowed = new Set(offered)
  if (!allowed.size || !result) return []
  const alikeBase = new Map()
  for (const form of alike) {
    const base = form.base ?? form.of ?? (form.mj ? [...form.char][0] : null)
    if (base && allowed.has(base)) alikeBase.set(form.char, base)
  }
  const resolve = text => !text ? null : allowed.has(text) ? text : alikeBase.get(text) ?? null
  const stats = new Map()
  let total = 0
  for (const item of neighbours(result)) {
    if (typeof item.score !== 'number' || item.score < minScore) continue
    const claimed = item.form?.status !== 'disputed' ? (item.form?.values ?? []).find(v => v.text)?.text ?? null : null
    const label = isUnassigned(item) ? null : (item.written_character ?? item.label ?? null)
    const matched = resolve(claimed) ?? resolve(label)
    if (!matched) continue
    total++
    const prev = stats.get(matched) ?? { char: matched, count: 0, topScore: 0, sumScore: 0 }
    prev.count++
    prev.sumScore += item.score
    if (item.score > prev.topScore) prev.topScore = item.score
    stats.set(matched, prev)
  }
  return [...stats.values()]
    .filter(entry => entry.count >= 2 || entry.topScore >= singleMinScore)
    .sort((a, b) => b.sumScore - a.sumScore || b.count - a.count || b.topScore - a.topScore)
    .slice(0, limit)
    .map(entry => ({ ...entry, total }))
}

/**
 * The top form to preselect when similarity evidence is strong: at least 2 matching neighbours
 * forming a majority (> 50% of grapheme-matched neighbours), or a top score >= 0.85 with a strict
 * count lead over any runner-up. Returns the form string or null.
 */
export function preselectForm(likely) {
  const top = likely?.[0]
  if (!top) return null
  const second = likely[1]
  if (second && top.count <= second.count && top.sumScore <= second.sumScore) return null
  if (top.count >= 2 && top.count * 2 > top.total) return top.char
  if (top.topScore >= 0.85 && (!second || top.count > second.count)) return top.char
  return null
}
