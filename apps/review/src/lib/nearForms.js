// The listed forms of a component that are built most like a form about to be added.
import { isNode } from './ids.js'

// How far into a component's own parts two forms are compared.
const DEPTH = 6

/**
 * Every part of `tree` at every depth, with the operators that join them, counted.
 * @param {(part: string) => unknown} describe the tree of a component's own description, or null
 */
function partsOf(tree, describe) {
  const counts = new Map()
  const walk = (part, depth) => {
    if (part == null) return
    const key = isNode(part) ? part.op : part
    counts.set(key, (counts.get(key) ?? 0) + 1)
    if (isNode(part)) for (const child of part.parts) walk(child, depth)
    else if (depth < DEPTH) {
      const inside = describe(part)
      if (isNode(inside)) walk(inside, depth + 1)
    }
  }
  walk(tree, 0)
  return counts
}

const sizeOf = counts => [...counts.values()].reduce((sum, n) => sum + n, 0)

/**
 * The `limit` forms that share most parts with `form`, the closest first.
 * @template {{ tree: unknown }} T
 * @param {unknown} form the tree of the form about to be added
 * @param {T[]} listed
 * @param {(part: string) => unknown} describe
 * @returns {T[]}
 */
export function nearestForms(form, listed, describe, limit = 5) {
  const wanted = partsOf(form, describe), size = sizeOf(wanted)
  return listed.map(item => {
    const counts = partsOf(item.tree, describe)
    let shared = 0
    for (const [key, n] of counts) shared += Math.min(n, wanted.get(key) ?? 0)
    return { item, score: 2 * shared / (size + sizeOf(counts)) }
  }).filter(({ score }) => score > 0).sort((a, b) => b.score - a.score).slice(0, limit).map(({ item }) => item)
}
