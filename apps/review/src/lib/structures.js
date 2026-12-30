import { character as readCard, ids as readIds, structures as readStructures } from './layers.js'
import { isComponent, isDescription, unalias } from './ids.js'
import { decomposable } from './decompose.js'
import { isFigure } from './mjFigures.js'
import { cardTiers, isSeal, structureForms } from './cardTiers.js'
import { sortForms } from './formOffers.js'
import { isForm, standsFor } from '../../../cloudflare/src/representation.ts'
import { spelt, unknownParts } from '../../../cloudflare/src/customParts.ts'

const SELECTORS = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu
const UNSTRUCTURED = /[〾㇯]/u
const CUSTOM_SCHEME = 'custom-ids'
const CUSTOM_POLICY = 'custom-v1'
/** Validates a reader-written 構形 label and answers the canonical structure the site derives from
 *  it, matching the Worker's `namedStructure`; a description the tables cannot read keeps the
 *  custom-ids identity. Answers `{ id, label }` or `{ problem }`. */
export async function customStructure(raw) {
  const cleaned = unalias(raw ?? '').trim().normalize('NFC').replace(SELECTORS, '')
  if (!cleaned || unknownParts(cleaned).length) return { problem: 'invalid' }
  const label = spelt(standsFor(cleaned))
  if (!isDescription(label)) return { problem: 'invalid' }
  if (UNSTRUCTURED.test(label)) return { problem: 'unstructured' }
  const found = await readStructures(label, '', '', true)
  const group = (found?.items ?? []).find(item => (item.chars ?? []).includes(label)) ?? found?.items?.[0]
  if (group) return { id: group.id, label: group.label }
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`structure\n${label}\n${CUSTOM_SCHEME}\n${CUSTOM_POLICY}`)))
  const id = 'st:' + [...bytes].map(byte => byte.toString(16).padStart(2, '0')).join('').slice(0, 32)
  return { id, label }
}

/**
 * Builds the 構形 group list (`[{ id, label, chars, claimed, folded }]`) directly from a live
 * `known` map (`Map<char, { id, label, by, part }>`) for instant realtime UI reflection without
 * waiting for a round-trip to `/layers/structures`.
 */
export function groupsFromStanding(known, names, orderedIds = null) {
  const groups = new Map()
  const foldMeta = new Map((known?.folds ?? []).map(item => [item.id, item]))
  const ensurePart = (group, id, label, by, parent) => {
    group.folded ??= []
    let part = group.folded.find(one => one.id === id)
    if (!part) {
      part = { id, label, by: by ?? [], chars: [], ...(parent && parent !== group.id ? { parent } : {}) }
      group.folded.push(part)
    }
    return part
  }
  for (const char of names) {
    const stands = known.get(char)
    if (!stands) continue
    let group = groups.get(stands.id)
    if (!group) groups.set(stands.id, group = { id: stands.id, label: stands.label, chars: [] })
    if (!group.chars.includes(char)) group.chars.push(char)
    if (stands.by?.length) group.claimed = { ...group.claimed, [char]: stands.by }
    if (stands.part) {
      // Seed intermediate ancestors from known.folds (outermost first) so multi-layer chains stay intact.
      const chain = []
      const seen = new Set([stands.part.id])
      for (let p = stands.part.parent ?? foldMeta.get(stands.part.id)?.head; p && p !== stands.id && !seen.has(p);) {
        seen.add(p)
        const meta = foldMeta.get(p)
        if (!meta) break
        chain.unshift(meta)
        p = meta.head
      }
      for (const anc of chain) ensurePart(group, anc.id, anc.label, anc.by, anc.head)
      const parent = stands.part.parent ?? foldMeta.get(stands.part.id)?.head
      const part = ensurePart(group, stands.part.id, stands.part.label, stands.part.by, parent)
      if (!part.chars.includes(char)) part.chars.push(char)
    }
  }
  const values = [...groups.values()]
  if (!orderedIds?.length) return values
  const rank = new Map(orderedIds.map((id, i) => [id, i]))
  return values
    .map((item, idx) => ({ item, idx, pos: rank.get(item.id) ?? Infinity }))
    .sort((a, b) => a.pos - b.pos || a.idx - b.idx)
    .map(({ item }) => item)
}
/** How many written values one reading asks for. */
export const NAMES = 48
/** A written value that can have a 構形: any form, whatever its script or scheme. */
export const composable = isForm
/** The forms among `forms` a description can start from, once each: `start` is what the composer opens with, and
 *  `ids` the description shown beside the form. `structureOf` names the 構形 of each. */
export function composerTemplates(forms, structureOf = new Map()) {
  const seen = new Set(), out = []
  for (const form of forms) {
    if (!composable(form.char) || seen.has(form.char)) continue
    seen.add(form.char)
    const stands = structureOf.get(form.char)
    const useGroupLabel = !isFigure(form.char) && (isSeal(form.char) || !decomposable(form.char))
    const ids = isDescription(form.char) ? form.char : form.ids || (useGroupLabel ? (stands?.part ?? stands)?.label || '' : '')
    const start = isDescription(ids) ? ids : form.char
    // A description can start only from one, or from a character it may hold as a part.
    if (!isDescription(start) && !isComponent([...start][0])) continue
    out.push({ key: form.char, char: form.char, script: form.script ?? '', lang: form.lang ?? '', ids: isDescription(ids) ? ids : '', start, title: ids && ids !== form.char ? `${form.char} · ${ids}` : form.char })
  }
  return out
}
/** Whether a form stands under its 構形 as a proposal: a small seal character has that of its modern
 *  CJK equivalent until a reader files it (decision 0012). `by` is who filed it there. */
export const proposed = (char, by) => isSeal(char) && !by
/** The label of the 構形 another layout of the same parts stands under (⿰辵禺 and ⿺辵禺 under ⿺辶禺), or
 *  null; the Worker's `headOf` answers the same. */
const headLabel = label => /^[⿰⿺]辵/u.test(label) ? '⿺辶' + label.slice(2) : label.startsWith('⿲辵') ? '⿺辶⿰' + label.slice(2) : null
/** How a save names the 構形 a form stands under, by that form (`target`) and as its layout, or null
 *  where that is not it: a reader folded the layout, or the 構形 it is a layout of, into this one. */
export const headTarget = (stands, target) =>
  stands.part && !stands.part.by?.length && stands.label === headLabel(stands.part.label) ? { ...target, head: true } : null
/** What names a block's 構形 of the form bar in a save: an encoded character its description puts there, else
 *  a described form, a small seal character, a regional shape of `of`, or a layout that stands under it, else
 *  its id where a reader's claim has named it. Null where nothing names it. */
export function structureTarget(group, block, structureOf, of) {
  const ranked = [], standing = group.blocks.flatMap(each => each.forms.map(form => [form, structureOf.get(form.char)])).filter(([, stands]) => stands)
  for (const [form, stands] of standing) {
    if (stands.by) continue
    const [rank, target] = form.regions ? [1, { char: form.char, of: form.of ?? of }] : isSeal(form.char) ? [2, { char: form.char }] : isDescription(form.char) ? [3, { char: form.char }] : [4, { char: form.char }]
    const head = headTarget(stands, target)
    if ((stands.part ?? stands).id === block.id) ranked.push([rank, target])
    else if (stands.id === block.id && head) ranked.push([rank / 10, head])
  }
  if (ranked.length) return ranked.sort((a, b) => b[0] - a[0])[0][1]
  const claimed = standing.some(([, stands]) => stands.by && (stands.part ?? stands).id === block.id || stands.part?.by?.length && [stands.id, stands.part.id].includes(block.id))
  return claimed ? { structure: block.id } : null
}
/** A 構形 group's names as they stand: those built as its own, then each 構形 that stands under it
 *  (`folded`, ⿰辵禺 under ⿺辶禺, with nested `children` for multi-layer folds) with the names built as that. */
export const layouts = group => {
  const raw = (group.folded ?? []).map(part => ({ ...part, chars: part.chars.filter(char => group.chars.includes(char)) }))
  const byId = new Map(raw.map(part => [part.id, part]))
  const childrenOf = new Map()
  const roots = []
  for (const part of raw) {
    const parentId = part.parent && part.parent !== group.id && part.parent !== part.id && byId.has(part.parent) ? part.parent : null
    if (parentId) {
      if (!childrenOf.has(parentId)) childrenOf.set(parentId, [])
      childrenOf.get(parentId).push(part)
    } else {
      roots.push(part)
    }
  }
  const taken = new Set()
  const build = (part, seen) => {
    const nextSeen = new Set([...seen, part.id])
    const kids = (childrenOf.get(part.id) ?? []).filter(child => !nextSeen.has(child.id)).map(child => build(child, nextSeen)).filter(Boolean)
    if (!part.chars.length && !kids.length) return null
    for (const c of part.chars) taken.add(c)
    return kids.length ? { ...part, children: kids } : part
  }
  const folded = roots.map(part => build(part, new Set())).filter(Boolean)
  return { own: group.chars.filter(char => !taken.has(char)), folded }
}

/**
 * The 構形 groups of the names on a character's card, `{ id, label, chars, claimed, folded }` each, and
 * the `twins`: the characters of the group of `char` drawn as `char` itself (𦤀, 臭 encoded again as its
 * J shape). The group leaves out those built as its own; one a reader filed elsewhere stands there.
 */
/**
 * Groups `list` of form objects into standalone entries (`{ kind: 'single', key, form }`) and
 * connected linked groups (`{ kind: 'group', key, forms, edges }`) using `links` (`[{ a, b }]`),
 * preserving the first-appearance order of forms in `list`.
 */
export function formLinkGroups(list, links = []) {
  if (!links?.length || list.length < 2) return list.map(form => ({ kind: 'single', key: form.char, form }))
  const byChar = new Map(list.map(form => [form.char, form]))
  const adj = new Map()
  for (const link of links) {
    if (!byChar.has(link.a) || !byChar.has(link.b) || link.a === link.b) continue
    if (!adj.has(link.a)) adj.set(link.a, new Set())
    if (!adj.has(link.b)) adj.set(link.b, new Set())
    adj.get(link.a).add(link.b)
    adj.get(link.b).add(link.a)
  }
  const visited = new Set(), out = []
  for (const form of list) {
    if (visited.has(form.char)) continue
    if (!adj.has(form.char)) {
      visited.add(form.char)
      out.push({ kind: 'single', key: form.char, form })
      continue
    }
    const comp = new Set(), queue = [form.char]
    visited.add(form.char); comp.add(form.char)
    while (queue.length) {
      const cur = queue.shift()
      for (const nxt of adj.get(cur) ?? []) {
        if (!visited.has(nxt)) { visited.add(nxt); comp.add(nxt); queue.push(nxt) }
      }
    }
    const members = list.filter(item => comp.has(item.char))
    const edges = links.filter(link => comp.has(link.a) && comp.has(link.b))
    out.push({ kind: 'group', key: 'link:' + members.map(m => m.char).sort().join('\0'), forms: members, edges })
  }
  return out
}

export async function cardStructures(char, names, grapheme = '', of = '') {
  const items = (await readStructures(names, of, grapheme || char)).items ?? []
  const own = items.find(group => group.chars.includes(char))
  if (!own?.chars.some(name => name !== char && /^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u.test(name))) return { items, twins: [] }
  const alike = await readIds(char).then(found => sortForms(char, [], found.shapes ?? []).alike.chars, () => [])
  const twins = own.chars.filter(name => alike.includes(name))
  return { items: items.map(group => group === own ? { ...group, chars: group.chars.filter(name => !twins.includes(name) || !layouts(group).own.includes(name)) } : group), twins }
}

/**
 * The 構形 each written value stands under, by its text: `{ id, label, by, others, part }`, `by` who
 * filed it there (none for one its description gives), `others` the other 構形 readers filed it under
 * (each with the `head` it is folded into) and `part` the 構形 it is built as when that
 * one stands under this. `of` are the characters whose regional shapes are among the names. Requests ask
 * at most NAMES values at a time; a value the site knows no structure of has none here. What is asked
 * again replaces what was `known` of those names.
 */
export async function standing(names, known = new Map(), of = '', grapheme = '') {
  const wanted = [...new Set(names)].filter(composable)
  if (!wanted.length) return known
  const chunks = []
  for (let from = 0; from < wanted.length; from += NAMES) chunks.push(wanted.slice(from, from + NAMES))
  const settled = await Promise.allSettled(chunks.map(chunk => readStructures(chunk.join(''), of, grapheme)))
  if (settled.every(answer => answer.status === 'rejected')) throw settled[0].reason
  // A chunk that failed keeps what was known of its names.
  const asked = new Set(chunks.filter((_, i) => settled[i].status === 'fulfilled').flat())
  const found = settled.filter(answer => answer.status === 'fulfilled').map(answer => answer.value)
  const map = new Map([
    ...[...known].filter(([char]) => !asked.has(char)),
    ...found.flatMap(answer => (answer.items ?? []).flatMap(group => group.chars.map(char =>
      [char, { id: group.id, label: group.label, by: group.claimed?.[char] ?? null, others: answer.filed?.[char] ?? [],
        part: (group.folded ?? []).find(part => part.chars.includes(char)) ?? null }]))),
  ])
  const seenFolds = new Map()
  for (const item of known?.folds ?? []) seenFolds.set(item.id, item)
  for (const answer of found) {
    for (const group of answer.items ?? []) {
      for (const part of group.folded ?? []) {
        seenFolds.set(part.id, { id: part.id, label: part.label, head: part.parent ?? group.id, root: group.id, rootLabel: group.label, by: part.by ?? [] })
      }
    }
  }
  if (seenFolds.size) map.folds = [...seenFolds.values()]
  const seenLinks = new Map()
  for (const link of known?.links ?? []) seenLinks.set(`${link.a}\0${link.b}`, link)
  for (const answer of found) for (const link of answer.links ?? []) seenLinks.set(`${link.a}\0${link.b}`, link)
  map.links = [...seenLinks.values()]
  const order = found.find(answer => answer.order?.length)?.order ?? known?.order ?? []
  if (order.length) map.order = order
  const seenAdded = new Set([
    ...(grapheme && found.length ? [] : known?.added ?? []),
    ...found.flatMap(answer => answer.added ?? []),
  ])
  if (seenAdded.size) map.added = [...seenAdded]
  return map
}

export { mergeStanding } from './formState.js'

const pointOf = char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')
/** A form the 構形 board lists: any form, as for `composable`. */
export const arrangeable = isForm

/**
 * Canonical form list and grapheme head for `StructureDialog`, shared by both the character/grapheme
 * page (`CharacterChips`) and the crop inspector (`CropForm`) so both open the exact same board.
 */
export function arrangeFormsOfCard(card, extras = [], { apart = [] } = {}) {
  // An extra is a character or a bar's chip, whose regions, language and character it keeps; a form the
  // bar sets apart as drawn like another of its chips is left off.
  const extra = new Map(extras.map(form => typeof form === 'string' ? { char: form } : form).filter(form => form?.char).map(form => [form.char, form]))
  const away = new Set(apart)
  const shown = ({ char, script, lang, regions, of }) => ({ char, ...(script ? { script } : {}), ...(lang ? { lang } : {}), ...(regions ? { regions, of } : {}) })
  const listed = chars => {
    const seen = new Set()
    return chars.filter(char => arrangeable(char) && !(away.has(char) && !extra.has(char)) && !seen.has(char) && seen.add(char)).map(char => shown(extra.get(char) ?? { char }))
  }
  if (!card) return { grapheme: '', forms: listed([...extra.keys()]) }
  const { members, written, figures, described, seals, related, grapheme } = cardTiers(card)
  const base = structureForms({ members, written, figures, described, seals, related })
  return { grapheme: grapheme?.char || card.char || '', forms: listed([...base, ...related].map(v => v?.char).concat([...extra.keys()])) }
}

/**
 * Loads the canonical grapheme card, form list, standing structure map, and saved tray order for
 * opening `StructureDialog` from any character or crop belonging to that grapheme; `of` as for `standing`,
 * `extras` and `apart` as for `arrangeFormsOfCard`.
 */
export async function loadArrangeBoard(char, extras = [], of = '', apart = []) {
  const code = char ? pointOf(char) : ''
  let card = code ? await readCard(code, 'none', { derived: false }).catch(() => null) : null
  const headCode = card?.grapheme?.code_point
  if (headCode && headCode !== card?.code_point) {
    const headCard = await readCard(headCode, 'none', { derived: false }).catch(() => null)
    if (headCard) card = headCard
  }
  const { grapheme, forms } = arrangeFormsOfCard(card, extras, { apart })
  const graphemeKey = grapheme || char || ''
  const known = await standing(forms.map(f => f.char), new Map(), of, graphemeKey)
  return { grapheme: graphemeKey, forms, known, order: known.order ?? [] }
}
