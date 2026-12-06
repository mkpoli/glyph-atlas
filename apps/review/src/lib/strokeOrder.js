// Finding a component by the strokes it is written with. A part's order is one or more codes of
// the five stroke classes, a letter each (h 横, s 豎, p 撇, n 點, z 折), as
// `/palette/stroke-orders.json.gz` records them; what is typed is the start of a code.

export const STROKE_KEYS = [
  { letter: 'h', stroke: '㇐', classKey: 'h' },
  { letter: 's', stroke: '㇑', classKey: 's' },
  { letter: 'p', stroke: '㇒', classKey: 'p' },
  { letter: 'n', stroke: '㇔', classKey: 'd' },
  { letter: 'z', stroke: '㇕', classKey: 'z' },
]

/**
 * How many strokes the part is written with when one of its codes starts with `typed`: the length
 * of the shortest such code, so a part written exactly as typed gives `typed.length`. Null when no
 * code starts that way.
 */
export function strokesFrom(codes, typed) {
  let found = null
  for (const code of codes ?? []) {
    if (code.startsWith(typed) && (found === null || code.length < found)) found = code.length
  }
  return found
}

/**
 * The parts whose order starts with `typed`, fewest strokes first; parts of one count keep the
 * order they came in.
 */
export function findByStrokes(parts, orders, typed) {
  const found = []
  for (const part of parts) {
    const strokes = strokesFrom(orders.get(part.part), typed)
    if (strokes !== null) found.push({ part, strokes })
  }
  return found.sort((a, b) => a.strokes - b.strokes)
}

/** The letters some part goes on with after `typed`. */
export function nextStrokes(parts, orders, typed) {
  const next = new Set()
  for (const part of parts) {
    for (const code of orders.get(part.part) ?? []) {
      if (code.length > typed.length && code.startsWith(typed)) next.add(code[typed.length])
    }
  }
  return next
}

/** Keep each group of lookalike parts adjacent, anchored at its first existing position. */
export function adjacentGroups(parts) {
  const families = new Map()
  for (const part of parts) {
    const key = part.group ?? part.part
    const family = families.get(key)
    if (family) family.push(part)
    else families.set(key, [part])
  }
  return [...families.values()].flat()
}

/** Unpack the `{ keys, orders }` payload of `stroke-orders.json.gz` into a `Map<string, string[]>`. */
export function parseStrokeOrders(payload) {
  const map = new Map()
  const { keys = [], orders = [] } = payload ?? {}
  for (let i = 0; i < keys.length; i++) {
    const value = orders[i]
    map.set(keys[i], Array.isArray(value) ? value : [value])
  }
  return map
}

let cachedOrders = null

async function decompressGzip(response) {
  // Some dev/static servers transparently decompress `.gz` and send JSON directly.
  const bytes = new Uint8Array(await response.arrayBuffer())
  if (bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b) {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
    return new Response(stream).json()
  }
  return JSON.parse(new TextDecoder().decode(bytes))
}

/** Read `/palette/stroke-orders.json.gz` once and keep it in memory. */
export function loadStrokeOrders() {
  return (cachedOrders ??= fetch('/palette/stroke-orders.json.gz')
    .then(response => response.ok ? decompressGzip(response) : Promise.reject(new Error(`stroke-orders.json.gz: ${response.status}`)))
    .then(parseStrokeOrders)
    .catch(error => { cachedOrders = null; throw error }))
}
