// IRG UCV/NUCV component forms and frame-specific part choices for the IDS composer,
// matching ids-input's `src/core/ucv.js`, `src/core/forms.js`, and `src/core/ucv-parts.js`.
import { fullForms } from './fullForms.js'
import { compatibilityIdeograph } from 'han-compose/variants'
import ucvPartsTable from './ucvParts.json'
import spellings from './ucvSpellings.json'
import { arity, isComponent, isNode, parse, partAt, replaceAt, write } from './ids.js'
import { isUcvPart, normaliseParts } from '../../../cloudflare/src/customParts.ts'

const SELECTOR_RE = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu
const bare = text => String(text ?? '').replace(SELECTOR_RE, '')

function descriptionEnd(chars, at) {
  if (at >= chars.length) return at
  const n = arity(chars[at])
  let end = at + 1
  for (let i = 0; i < n; i++) {
    if (end >= chars.length) return end
    end = descriptionEnd(chars, end)
  }
  return end
}

/**
 * Build a fast component → UCV/NUCV entry index from `ucv.json` data.
 * @param {{ entries: Array<{ id: string, kind: string, level?: number, components?: string, forms: Array<{ glyph: string, text?: string, of?: string }> }> }} data
 */
export function createUcvIndex(data) {
  const entries = data?.entries ?? []
  /** @type {Map<string, number[]>} */
  const byForm = new Map()
  entries.forEach((entry, index) => {
    const keys = new Set()
    for (const form of entry.forms ?? []) {
      if (form.text) {
        const clean = bare(form.text)
        keys.add(clean)
        const compat = compatibilityIdeograph(form.text)
        if (compat) keys.add(bare(compat))
      }
      if (form.of) keys.add(bare(form.of))
      if (!form.text) keys.add(`&GW-${form.glyph};`)
    }
    const chars = [...(entry.components ?? '')]
    const countable = chars.map(ch => (ch === '⬚' ? '木' : ch))
    for (let at = 0; at < chars.length;) {
      const end = descriptionEnd(countable, at)
      if (end <= at) break
      keys.add(bare(chars.slice(at, end).join('')))
      at = end
    }
    for (const key of keys) {
      if (!key) continue
      const list = byForm.get(key)
      if (list) list.push(index)
      else byForm.set(key, [index])
    }
  })
  return {
    entries,
    formsOf: char => (byForm.get(bare(char)) ?? []).map(i => entries[i]),
  }
}

let cachedUcv = null

/** Lazy-load the UCV/NUCV component index from `/palette/ucv.json`. */
export function loadUcvIndex() {
  if (!cachedUcv) {
    cachedUcv = fetch('/palette/ucv.json')
      .then(res => (res.ok ? res.json() : Promise.reject(new Error(`UCV load failed (${res.status})`))))
      .then(createUcvIndex)
      .catch(err => {
        cachedUcv = null
        throw err
      })
  }
  return cachedUcv
}

/**
 * UCV/NUCV sibling and sequence forms for a single component `char` (e.g. `户` → `戶`, `户`, `戸`
 * under UCV 7), also for a shape written by its GlyphWiki name (`&GW-u58ec-t;` → `壬`). Excludes template entries with `⬚` and forms that Glyph Atlas cannot write.
 * @param {string} char
 * @param {ReturnType<typeof createUcvIndex> | null | undefined} ucv
 * @returns {Array<{ char: string, entry: string, unifiable: boolean, kind: 'sequence' | 'sibling', glyph: string }>}
 */
export function ucvComponentForms(char, ucv) {
  if (!ucv || typeof char !== 'string') return []
  const base = bare(char)
  if ([...base].length !== 1 && !isUcvPart(base)) return []
  const seen = new Set([base])
  const out = []
  for (const entry of ucv.formsOf(base)) {
    const unifiable = entry.kind === 'unifiable'
    // The character a shape is a form of comes first where the entry gives it no form of its own.
    const of = isUcvPart(base) ? entry.forms.filter(form => form.of && `&GW-${form.glyph};` === base).map(form => ({ glyph: '', text: form.of })) : []
    for (const form of [...of, ...entry.forms ?? []]) {
      // A shape without a character is written as its registered variation sequence, or by its
      // GlyphWiki name where the name is a known part.
      const named = `&GW-${form.glyph};`
      const spelling = form.text || spellings[form.glyph] || (isUcvPart(named) ? named : '')
      if (!spelling || spelling.includes('⬚')) continue
      const written = normaliseParts(spelling)
      if (seen.has(written)) continue
      // Keep only single valid components or valid IDS descriptions.
      const parsed = parse(written, { open: true })
      if (parsed.problem || parsed.tree == null) continue
      if (typeof parsed.tree === 'string' && !isComponent(parsed.tree)) continue
      seen.add(written)
      out.push({
        char: written,
        entry: entry.id,
        unifiable,
        kind: bare(written) === base ? 'sequence' : 'sibling',
        glyph: form.glyph,
      })
    }
  }
  return out
}

// --- Frame-specific UCV part choices (ids-input `src/core/ucv-parts.js`) ---

const ucvPartNames = ucvPartsTable.names ?? {}
const ucvPartListed = new Map(
  Object.entries(ucvPartsTable.listed ?? {}).map(([entry, chars]) => [entry, new Set([...chars])])
)
const namedPartText = text => normaliseParts(String(text).replace(/\{\d+\}/g, name => ucvPartNames[name] ?? name))
const SPREAD = 2

function holeOf(tree, path = []) {
  if (tree === null) return path
  if (!isNode(tree)) return null
  for (let i = 0; i < tree.parts.length; i++) {
    const found = holeOf(tree.parts[i], [...path, i])
    if (found) return found
  }
  return null
}

const ucvPartRows = (ucvPartsTable.parts ?? []).flatMap(([entry, a, b, frame]) => {
  const tree = parse(frame, { open: true }).tree
  const hole = tree === undefined ? null : holeOf(tree)
  return tree === undefined || hole === null ? [] : [{ entry, a: namedPartText(a), b: namedPartText(b), frame, tree, hole }]
})

const bySide = new Map()
const sidesByEntry = new Map()
for (const row of ucvPartRows) {
  for (const side of [row.a, row.b]) {
    const list = bySide.get(side)
    if (list) list.push(row)
    else bySide.set(side, [row])
    let set = sidesByEntry.get(row.entry)
    if (!set) { set = new Set(); sidesByEntry.set(row.entry, set) }
    set.add(side)
  }
}

const FRAME_PLACES = { '⿰': ['L', 'R'], '⿲': ['L', '', 'R'], '⿱': ['T', 'B'], '⿳': ['T', '', 'B'] }
const positionalGroup = new Map(
  fullForms.flatMap(group =>
    [...group.subjects, ...group.forms.filter(form => form.kind === 'character').map(form => form.text)]
      .map(member => [`${group.place}\t${member}`, group.id])
  )
)

// 辶 in its form of one dot or two stands in a frame as 辶 does.
const inFrame = part => namedPartText(part).replace(/[⻌⻍]/g, '辶')
const alikeInPlace = (a, b, place) =>
  inFrame(a) === inFrame(b) ||
  (place !== '' && positionalGroup.get(`${place}\t${a}`) !== undefined &&
    positionalGroup.get(`${place}\t${a}`) === positionalGroup.get(`${place}\t${b}`))

function fitsFrame(frame, part, place = '') {
  if (frame === null) return part !== null
  if (!isNode(frame)) return part !== null && !isNode(part) && alikeInPlace(frame, part, place)
  if (!isNode(part) || part.op !== frame.op || part.parts.length !== frame.parts.length) return false
  return frame.parts.every((child, i) => fitsFrame(child, part.parts[i], FRAME_PLACES[frame.op]?.[i] ?? ''))
}

/**
 * Frame-specific UCV part choices at `path` inside `tree` (e.g. `里` ↔ `&X-00067;` above `灬` in
 * `黑`/`黙`), matching `ids-input/src/core/ucv-parts.js`.
 * @param {any} tree
 * @param {number[]} path
 * @param {string | null} [host]
 * @returns {Array<{ entry: string, from: string, to: string, path: number[], tree: any }>}
 */
export function partChoices(tree, path, host = null) {
  if (!tree || !path?.length) return []
  const part = partAt(tree, path)
  if (part == null) return []
  const from = namedPartText(write(part))
  const found = []
  const seen = new Set()
  for (const row of bySide.get(from) ?? []) {
    const only = ucvPartListed.get(row.entry)
    if (only && (!host || !only.has(host))) continue
    const to = from === row.a ? row.b : row.a
    const parsedTo = parse(to, { open: true })
    if (parsedTo.problem || parsedTo.tree == null) continue
    if (typeof parsedTo.tree === 'string' && !isComponent(parsedTo.tree)) continue
    const holeLen = row.hole.length
    for (let spread = 0; spread <= SPREAD; spread++) {
      const depth = holeLen + spread
      if (path.length < depth) break
      const rootPath = path.slice(0, path.length - depth)
      const rel = path.slice(rootPath.length)
      if (!row.hole.every((step, i) => rel[i] === step)) continue
      const candidate = partAt(tree, rootPath)
      if (!fitsFrame(row.tree, candidate)) continue
      if (spread > 0) {
        const atHole = partAt(tree, [...rootPath, ...row.hole])
        if (atHole != null && sidesByEntry.get(row.entry)?.has(namedPartText(write(atHole)))) continue
      }
      const key = `${row.entry}\t${to}`
      if (seen.has(key)) continue
      seen.add(key)
      const next = replaceAt(tree, path, parsedTo.tree)
      if (next) found.push({ entry: row.entry, from, to, path, tree: next })
      break
    }
  }
  return found
}
