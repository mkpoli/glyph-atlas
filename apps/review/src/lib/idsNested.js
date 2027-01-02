// The components inside a part at every depth, through the descriptions of the characters it holds:
// 煽 is ⿰火扇 and 扇 is ⿸戸羽, so 煽 holds 扇, 戸 and 羽. Choosing a form of one respells the part
// only as deep as that component: 戶 for the 戸 of 煽 writes ⿰火⿸戶羽.
import { isNode, write } from './ids.js'
import { placeAt } from './idsVariations.js'

/** How many characters deep a part is opened. */
export const NESTED_DEPTH = 8

/**
 * Every component strictly inside `part`, in reading order: `{ path, part, place, trail }`, `path`
 * through the opened descriptions and `trail` the characters opened on the way.
 * @param {any} part
 * @param {(char: string) => any} describe the tree a character is described with, or null
 */
export function nestedComponents(part, describe) {
  const found = []
  const walk = (node, path, place, trail) => {
    if (node == null) return
    if (path.length) found.push({ path, part: node, place, trail })
    let tree = node, opened = trail
    if (!isNode(node)) {
      if (trail.length >= NESTED_DEPTH || trail.includes(node)) return
      tree = describe(node)
      if (!isNode(tree)) return
      opened = [...trail, node]
    }
    tree.parts.forEach((child, i) => walk(child, [...path, i], placeAt(tree, [i]), opened))
  }
  walk(part, [], null, [])
  return found
}

/**
 * A character's description with each part it spells out written as the character another of its
 * descriptions has there, where that character is itself described so: 扇 ⿸戸⿰习习 beside ⿸户羽
 * is ⿸戸羽, 羽 being ⿰习习.
 * @param {any} tree
 * @param {any[]} others the character's other descriptions
 * @param {(char: string) => string[]} spellingsOf the descriptions of a character, as text
 */
export function foldParts(tree, others, spellingsOf) {
  if (!isNode(tree)) return tree
  const alike = others.filter(other => isNode(other) && other.op === tree.op)
  return { ...tree, parts: tree.parts.map((part, i) => {
    if (!isNode(part)) return part
    const there = alike.map(other => other.parts[i])
    return there.find(char => typeof char === 'string' && spellingsOf(char).includes(write(part))) ?? foldParts(part, there, spellingsOf)
  }) }
}

/** `part` with the component at `path` of `nestedComponents` replaced, or null where the path is gone. */
export function replaceNested(part, path, replacement, describe) {
  if (!path.length) return replacement
  const tree = isNode(part) ? part : describe(part)
  if (!isNode(tree) || tree.parts[path[0]] == null) return null
  const next = replaceNested(tree.parts[path[0]], path.slice(1), replacement, describe)
  if (next == null) return null
  return { ...tree, parts: tree.parts.map((child, i) => i === path[0] ? next : child) }
}

/**
 * The components inside `part` that have forms to choose, each with its `families`. `familiesOf`
 * answers a component's families; one that reaches to an occurrence (幺 in 糸) is listed
 * once, where it is first met.
 * @param {any} part
 * @param {(char: string) => any} describe
 * @param {(part: any, place: string | null) => any[]} familiesOf
 */
export function nestedFamilies(part, describe, familiesOf) {
  // The foot of 糸 and a 小 of its own are one choice.
  const kindOf = family => family.occurrence?.kind === 'xiao' ? 'silk' : family.occurrence?.kind
  const sites = (families, path) => families.filter(family => family.occurrence)
    .map(family => ({ kind: kindOf(family), path: [...path, ...family.occurrence.path] }))
  const along = (a, b) => a.every((step, i) => i >= b.length || b[i] === step)
  const met = sites(familiesOf(part, null), [])
  const out = []
  for (const item of nestedComponents(part, describe)) {
    const all = familiesOf(item.part, item.place)
    const families = all.filter(family => {
      const [site] = sites([family], item.path)
      return !site || !met.some(other => other.kind === site.kind && along(other.path, site.path))
    })
    met.push(...sites(all, item.path))
    if (families.length) out.push({ ...item, text: write(item.part), families })
  }
  return out
}

const STROKE = /^(?:[\u31C0-\u31EF一丨丶丿亅乀乁乙乚]|[\u{200CA}-\u{200D3}]|[\u{2010C}-\u{2010E}])$/u

/**
 * The components a form can be added to from `part`: itself, then those inside it at every depth in
 * reading order, each once. A single stroke inside is left out.
 * @param {any} part
 * @param {(char: string) => any} describe
 * @param {(part: any) => string} baseOf the component a part's forms are kept under, or '' for none
 */
export function formBases(part, describe, baseOf) {
  const inside = nestedComponents(part, describe).map(item => baseOf(item.part)).filter(base => !STROKE.test(base))
  return [...new Set([baseOf(part), ...inside])].filter(Boolean)
}

function treesMatch(a, b, describe, depth = 0) {
  if (a == null || b == null) return a === b
  const wa = typeof a === 'string' ? a : write(a)
  const wb = typeof b === 'string' ? b : write(b)
  if (wa === wb) return true
  if (depth >= NESTED_DEPTH) return false
  if (isNode(a) && isNode(b)) {
    return a.op === b.op && a.parts.length === b.parts.length
      && a.parts.every((part, i) => treesMatch(part, b.parts[i], describe, depth + 1))
  }
  if (isNode(a) && typeof b === 'string') {
    const db = describe(b)
    return db != null && treesMatch(a, db, describe, depth + 1)
  }
  if (typeof a === 'string' && isNode(b)) {
    const da = describe(a)
    return da != null && treesMatch(da, b, describe, depth + 1)
  }
  return false
}

/**
 * The first existing big form whose structural description matches `combined` (e.g. `⿸戶犬` → `戾`,
 * or `⿰火⿸戸羽` → `煽` when `扇` is `⿸戸羽`), or null where no big form matches the selected
 * combination of small forms.
 * @param {any} combined
 * @param {{ id: string, text: string, combined?: boolean }[]} bigForms
 * @param {(part: any) => any} describe
 */
export function matchBigForm(combined, bigForms, describe) {
  if (combined == null || !bigForms?.length) return null
  const target = typeof combined === 'string' ? combined : write(combined)
  if (!target) return null
  for (const form of bigForms) {
    if (form.combined) continue
    if (form.text === target) return form
    const desc = describe(form.text)
    if (desc != null && treesMatch(combined, desc, describe)) return form
  }
  return null
}

/**
 * Append a synthesized combination option to a big component's own form family when the selected
 * small forms do not match any existing big form.
 * @param {{ id: string, label: string, own: true, forms: any[] } | null} own
 * @param {string} combinedText
 */
export function withCombinedForm(own, combinedText) {
  if (!own || !combinedText || own.forms.some(form => form.text === combinedText)) return own
  return { ...own, forms: [...own.forms, { id: combinedText, text: combinedText, combined: true }] }
}
