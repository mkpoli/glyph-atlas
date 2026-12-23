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
  return { ...tree, parts: tree.parts.map((part, i) => !isNode(part) ? part
    : alike.map(other => other.parts[i]).find(char => typeof char === 'string' && spellingsOf(char).includes(write(part))) ?? part) }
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
 * answers a component's families; one that reaches into a character by itself (幺 in 糸) is not
 * listed again for the components below it.
 * @param {any} part
 * @param {(char: string) => any} describe
 * @param {(part: any, place: string | null) => any[]} familiesOf
 */
export function nestedFamilies(part, describe, familiesOf) {
  // The foot of 糸 and a 小 of its own are one choice.
  const kindOf = family => family.occurrence?.kind === 'xiao' ? 'silk' : family.occurrence?.kind
  const kinds = families => families.map(kindOf).filter(Boolean)
  const covered = [{ path: [], kinds: new Set(kinds(familiesOf(part, null))) }]
  const out = []
  for (const item of nestedComponents(part, describe)) {
    const above = covered.filter(entry => entry.path.every((step, i) => item.path[i] === step))
    const all = familiesOf(item.part, item.place)
    const families = all.filter(family => !above.some(entry => entry.kinds.has(kindOf(family))))
    covered.push({ path: item.path, kinds: new Set(kinds(all)) })
    if (families.length) out.push({ ...item, text: write(item.part), families })
  }
  return out
}
