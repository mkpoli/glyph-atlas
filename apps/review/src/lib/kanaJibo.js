import { JIBO_OF, canonicalJibo, jiboOf, kanaForJibo } from '../../../cloudflare/src/kanaJibo.ts'

export { JIBO_OF, canonicalJibo, jiboOf, kanaForJibo }

/**
 * Build a `structureOf`-compatible map (`char -> { id: 'jibo:' + kanji, label: kanji, jibo: true }`)
 * for kana forms that have no Han 構形, so `groupForms` and `groupCropsByStructure` group kana
 * chips and crops under their 字母.
 */
export function jiboStructureMap(forms, existing = new Map()) {
  const merged = new Map(existing)
  let added = 0
  for (const form of forms ?? []) {
    const char = typeof form === 'string' ? form : form?.char
    if (!char || merged.has(char)) continue
    const jibo = jiboOf(char)
    if (!jibo) continue
    merged.set(char, { id: 'jibo:' + jibo, label: jibo, jibo: true })
    added += 1
  }
  return added ? merged : existing
}

/**
 * Group a list of character/form entries by 字母 in order of first appearance.
 * Returns null when the list has fewer than `min` items or no entry has a known kana 字母
 * (leaving Han, Hangul, Tangut, and single-chip lists flat).
 */
export function groupByJibo(items, { min = 2 } = {}) {
  if (!Array.isArray(items) || items.length < min) return null
  const byJibo = new Map()
  const groups = []
  const loose = []
  for (const item of items) {
    const char = typeof item === 'string' ? item : item?.char
    const jibo = jiboOf(char)
    if (!jibo) { loose.push(item); continue }
    let group = byJibo.get(jibo)
    if (!group) {
      group = { id: 'jibo:' + jibo, label: jibo, items: [] }
      byJibo.set(jibo, group)
      groups.push(group)
    }
    group.items.push(item)
  }
  if (!groups.length) return null
  if (loose.length) groups.push({ id: '', label: '', items: loose })
  return groups
}
