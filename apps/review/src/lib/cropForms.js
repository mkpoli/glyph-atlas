import { request, character as readCrop } from './client.js'
import { character as readCard, graphemeForms as readGrapheme, ids as readIds } from './layers.js'
import { drawFigure, figuresOf } from './mjFigures.js'
import { sealsLast } from './cardTiers.js'
import { sortForms } from './formOffers.js'
import { graphemeChips, langOf } from './graphemeBar.js'
import { isUnassigned } from './identity.js'
import { formNames } from './formState.js'
export { formNames, builtAs, structureState, formOf, isCheckedCrop, hasSelectedForm } from './formState.js'
import { compatibility } from '../../../cloudflare/src/representation.ts'

/**
 * What a crop is written as, read and set through the calls the interface uses and nothing else:
 * `listForms` for the forms a crop may be marked as, `setForm` to mark one crop, and `markForms` and
 * `unmarkForms` to claim a form on many crops and take it back. A form is a claim in the site's ledger
 * (docs/design/form-model.md): the reader names a value (a character, a character with a variation
 * selector, or an ideographic description sequence), the site files it under that value's form, and
 * the claim rests on the evidence version the reader saw (`crop_version`). A crop's record carries the forms that hold on it now, as `form`.
 */

/** `U+3042` for あ, `U+1B09E U+3099` for 𛂞 with a voicing mark: the key of the character's card. */
const pointOf = char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')
const entry = item => ({
  char: item.char,
  code_point: item.code_point ?? pointOf(item.char),
  script: item.script ?? '',
  ...(item.count != null ? { count: item.count } : {}),
  ...(item.corpus_count != null ? { corpus_count: item.corpus_count } : {}),
})
// A derived form keeps whether it is encoded and how it was made, which the picker shows.
const derivedEntry = item => ({ ...entry(item), code_point: item.code_point ?? null, encoded: item.encoded, routes: item.routes })
const ucvEntry = form => ({ char: form.text, code_point: null, script: '', lang: '', encoded: false, ucv: form.ucv,
  routes: form.was || form.became ? [[{ was: form.was, became: form.became }]] : [] })
// A form the grapheme's crops carry has no character of its own: its value, an IDS or a figure, is its
// name, and no character page can be linked.
const carriedEntry = item => ({ char: item.char, code_point: null, script: 'han', lang: '', form: item.form, count: item.count, corpus_count: item.corpus_count })

const HAN = /^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u
const cards = new Map(), derivedCards = new Map()
// A description or a figure claimed on a crop, or taken back, changes its grapheme's forms, so the cards
// read here are read again. A character of its own is on its cards whatever is claimed.
const formClaimed = (...values) => { if (values.some(value => [...value ?? ''].length > 1)) { cards.clear(); derivedCards.clear() } }
/** Derived forms of `char` and its UCV forms, read on demand when the form picker opens (avoids downloading large derived lists on initial crop open). */
export function listDerivedForms(char) {
  if (!char) return Promise.resolve([])
  if (!derivedCards.has(char)) {
    const card = readCard(pointOf(char)).then(card => (card?.variants?.derived ?? []).map(derivedEntry), error => error?.status === 404 ? [] : Promise.reject(error))
    // Its UCV forms follow: the character written with a shape the IRG unifies (儻 with 黒). A failed
    // read leaves them out of this answer, which is not kept.
    let partial = false
    const ucv = HAN.test(char) ? readIds(char).then(found => (found.ucv ?? []).map(ucvEntry), () => { partial = true; return [] }) : Promise.resolve([])
    const read = Promise.all([card, ucv]).then(([derived, unified]) => [...derived, ...unified.filter(form => !derived.some(item => item.char === form.char))])
    derivedCards.set(char, read.then(found => (partial && derivedCards.delete(char), found), error => { derivedCards.delete(char); throw error }))
  }
  return derivedCards.get(char)
}
const grids = new Map()
/** The UCV grid of `char` (曾 曽, 會 㑹), read when the form picker opens: `{ ucv, rows, cols, cells }`,
 *  each cell `{ row, col, forms }` and a form `{ text, kind, mj }`, its figures' font loaded first; null
 *  for a character with none. A failed read answers undefined, is not kept, and is asked again next time. */
export function listGrid(char) {
  if (!char || !HAN.test(char)) return Promise.resolve(null)
  if (!grids.has(char)) {
    const read = readIds(char).then(async found => {
      const grid = found?.grid ?? null
      const bases = new Set((grid?.cells ?? []).flatMap(cell => cell.forms.filter(form => form.kind === 'figure').map(form => form.text)))
      await Promise.all([...bases].map(text => drawFigure(text).catch(() => null)))
      return grid
    })
    grids.set(char, read.catch(() => { grids.delete(char); return undefined }))
  }
  return grids.get(char)
}
/** A save claimed `values` on `crop`, or took them back: the form it had then may be no one's now. */
export const formSaved = (crop, ...values) => formClaimed(...values, ...formNames(crop.form))
/**
 * The forms offered for a crop written as `char`: the members of its grapheme (は, ハ, 𛂞…) but one
 * drawn as `char` itself (𨓜, 逸 encoded again as its J shape), a kanji's small seal characters last
 * among them, then its
 * other forms, as the character's card lists them: the figures the IVD registers for `char` when it
 * registers more than one (所󠄂 and 所󠄃), each named by its MJ figure; the shapes BabelStone gives
 * `char` by region when it gives more than one (所 as ⿰戶斤 in GHTKPV and ⿰戸斤 in J); and the
 * variants the sources attest that a gallery widens to or that one is written for the other. The
 * characters related otherwise (a loan, a homograph, a grapheme this form also writes) follow as
 * `related`, the derived shapes last, and the described forms and figures the grapheme's crops
 * carry with the variants. A character the layer does not know offers itself alone.
 * A compatibility ideograph (說 U+F96F) is offered nowhere but for a crop written as it: its figure
 * is one of the registered sequences of the character it stands for. `alike` are the forms left out
 * because another stands for them (`sortForms`), and `family` every encoded member of the grapheme.
 */
export function listForms(char) {
  if (!char) return Promise.resolve({ members: [], variants: [], related: [], derived: [], alike: [], family: [] })
  if (!cards.has(char)) {
    // A sequence the table has no card for (ツ + U+309A) offers itself alone.
    const card = readCard(pointOf(char), 'none', { derived: false }).catch(error => error?.status === 404 ? null : Promise.reject(error))
    // Figures are offered once their font is loaded, since without it they all look like `char`. Only
    // a Han character has regional shapes. A failed read leaves its forms out of this answer, which is
    // not kept, and the card's forms still come.
    let partial = false
    const registered = figuresOf(char).then(async figures => (figures.length && await drawFigure(figures[0].char), figures))
      .catch(() => { partial = true; return [] })
    const described = HAN.test(char) ? readIds(char).then(found => found, () => { partial = true; return {} }) : Promise.resolve({})
    const loaded = Promise.all([card, registered, described]).then(([card, allFigures, { shapes: allShapes = [], ucv = [] }]) => {
      const offered = v => !compatibility(v.char) || v.char === char
      const { figures, shapes: regional, alike } = sortForms(char, allFigures, allShapes)
      // A character drawn as the bare character (𦤀, 臭 encoded again as its J shape) is set apart.
      const twins = new Set(alike.chars)
      const twin = v => twins.has(v.char)
      const family = sealsLast(card?.grapheme?.members ?? [{ char }]).filter(offered)
      const members = family.filter(v => !twin(v)).map(entry)
      const figureEntry = figure => ({ ...entry(figure), mj: figure.mj, ...(figure.ids ? { ids: figure.ids } : {}) })
      const shapeEntry = ({ text, regions }) => ({ char: text, code_point: null, script: '', encoded: false, regions, lang: langOf(regions) })
      const shapes = regional.map(shapeEntry)
      const found = card?.variants ?? {}
      const writers = new Set((found.writers ?? []).map(v => v.char)), writes = new Set((found.writes ?? []).map(v => v.char))
      // One drawn as the bare character or already described by an offered figure is among the forms set apart.
      const apart = new Set([...alike.figures.map(figure => figure.char), ...alike.shapes.map(shape => shape.text), ...alike.described ?? []])
      const forms = [...found.items ?? [], ...(found.related ?? []).filter(v => v.written || writers.has(v.char))].filter(v => !writes.has(v.char) && offered(v) && !twin(v) && !apart.has(v.char))
        .sort((a, b) => writers.has(b.char) - writers.has(a.char))
      const carried = (found.forms ?? []).filter(form => !apart.has(form.char)).map(carriedEntry)
      const variants = [...figures.map(figureEntry), ...shapes, ...forms.map(entry), ...carried]
      const related = [...found.items ?? [], ...found.related ?? []].filter(v => !forms.includes(v) && offered(v) && !twin(v)).map(entry)
      // Its UCV forms follow the derived ones, as `listDerivedForms` gives them to the picker.
      const derived = [...(found.derived ?? []).filter(form => !apart.has(form.char)).map(derivedEntry),
        ...ucv.filter(form => !apart.has(form.text)).map(ucvEntry)]
      const seen = new Set(members.map(m => m.char))
      const fresh = list => list.filter(item => !seen.has(item.char) && seen.add(item.char))
      return { members, variants: fresh(variants), related: fresh(related), derived: fresh(derived),
        head: card?.grapheme?.char ?? null, apart: [...apart],
        family: family.map(v => v.char),
        alike: [...alike.figures.map(figureEntry), ...alike.shapes.map(shapeEntry),
          ...[...family, ...found.items ?? [], ...found.related ?? []].filter(twin)
            .filter((v, i, all) => all.findIndex(other => other.char === v.char) === i).map(entry)] }
    })
    // A failed read is asked again next time rather than kept.
    cards.set(char, loaded.then(found => (partial && cards.delete(char), found), error => { cards.delete(char); throw error }))
  }
  return cards.get(char)
}

const loneGrapheme = char => ({ head: char, members: [{ char, code_point: pointOf(char), script: '', shapes: [] }], variants: [], related: [], derived: [], forms: [] })
// What the site answers of a grapheme, with each member's figures once their font is loaded; one whose font
// or figures could not be read is offered without them, and that answer is not kept.
function readWhole(char) {
  const key = 'grapheme ' + char
  if (!cards.has(key)) {
    let partial = false
    const loaded = readGrapheme(pointOf(char)).catch(error => error?.status === 404 ? loneGrapheme(char) : Promise.reject(error))
      .then(async found => {
        const figures = new Map(await Promise.all(found.members.filter(member => HAN.test(member.char)).map(async ({ char }) =>
          [char, await figuresOf(char).then(async figures => (figures.length && await drawFigure(figures[0].char), figures)).catch(() => { partial = true; return [] })])))
        return { found, figures, partial }
      })
    cards.set(key, loaded.then(whole => (whole.partial && cards.delete(key), whole), error => { cards.delete(key); throw error }))
  }
  return cards.get(key)
}
/** The forms offered for a crop of the grapheme `char` is of, where its own character is not known or is another's:
 *  those of the whole grapheme (`graphemeChips`), the 構形 of the characters named (`focal`) first. A character the
 *  site does not hold offers itself alone. */
export async function listGrapheme(char, focal = []) {
  const { found, figures, partial } = await readWhole(char)
  // Every member with shapes is offered as a shape owner for 構形 lookups, so a shape shared by two
  // members is still known to be shared where it is not among the bar's chips.
  const owners = found.members.filter(member => (member.shapes ?? []).length).map(member => member.char)
  return { members: [], variants: [], retry: partial, owners, ...graphemeChips(found, figures, focal) }
}

/** The forms of a card's grapheme that the form bar offers, with the characters whose regional shapes
 *  they include: `{ chips, shaped, owners, retry }`. A failed read answers no chips and asks to be retried. */
export async function cardBarForms(card) {
  const head = card?.grapheme?.char ?? card?.char
  if (!head) return { chips: [], shaped: [], owners: [], retry: false }
  try {
    const found = await listGrapheme(head, [card.char])
    return { chips: found.chips ?? [], shaped: found.shaped ?? [], owners: found.owners ?? [], retry: Boolean(found.retry) }
  } catch { return { chips: [], shaped: [], owners: [], retry: true } }
}

/** The character choosing a form names: on a grapheme's bar the chip's own `base`, and on a character's
 *  (`listForms`) a member of its grapheme (仮 and 假, は and 𛂞). Null for a form that names no character. */
export const baseOf = (form, { family = [], bases = null }) => bases ? bases.get(form) ?? null : family.includes(form) ? form : null

// Pure form/structure state helpers are re-exported from `./formState.js`.

const reread = async crop => {
  const record = await readCrop(crop.id)
  return crop.origin ? { ...record, origin: crop.origin } : record
}

// One submission id per crop, version and value, so a retry after a lost answer is the same write. It is
// dropped once the site has answered, since the version stays the same across renames and reviews and the
// same value chosen again later is a new claim.
const submissions = new Map()
const submission = parts => {
  const key = parts.join('\u0000')
  if (!submissions.has(key)) submissions.set(key, crypto.randomUUID())
  return { id: submissions.get(key), answered: () => submissions.delete(key) }
}

/** Claim `form` as the crop's, on the version the reader has; with `form` null take back the reader's
 *  own claim. The crop keeps its character, review and revision. Answers the crop with its form now,
 *  and `replaced`, the value of the reader's own claim the save took back (null for none). */
async function claimForm(crop, form) {
  const { id, answered } = submission(['form', crop.id, crop.crop_version, form ?? ''])
  let result
  try {
    result = await request(`/atlas/characters/${encodeURIComponent(crop.id)}/form`, { id, crop_version: crop.crop_version, form })
  } catch (error) { if (error.status) answered(); throw error }
  answered()
  formSaved(crop, form, result.replaced)
  return { crop: { ...crop, form: result.form }, replaced: result.replaced ?? null }
}

/**
 * Mark `crop` as `form`, a claim alone: the crop keeps its character (a variant, a derived shape, an IDS,
 * its own character, which is a confirmation of it). A claim replaces the reader's earlier one on the
 * crop. A form of another character is claimed by the review that names that character instead
 * (`baseOf`). Answers `{ crop, replaced }`: the crop as it now stands, and the value of the reader's own
 * form claim it replaced (null for none). `{ target }` gives the crop's structure and no form
 * (`setCropStructure`).
 */
export const setForm = (crop, form) => form !== null && typeof form === 'object' ? setCropStructure(crop, form.target) : claimForm(crop, form)

/**
 * Say what 構形 `crop` is built as, its form left for later, or with `target` null take back the reader's
 * own word. `target` names the 構形 as `setStructure` does. The reader's own form on the crop is taken
 * back with it. Answers the crop as it now stands.
 */
async function setCropStructure(crop, target) {
  const { id, answered } = submission(['structure', crop.id, crop.crop_version, JSON.stringify(target)])
  let result
  try {
    result = await request(`/atlas/characters/${encodeURIComponent(crop.id)}/structure`, { id, crop_version: crop.crop_version, ...target ?? {} })
  } catch (error) { if (error.status) answered(); throw error }
  answered()
  formClaimed(result.replaced_form)
  return { crop: { ...crop, structure: result.structure, form: result.form }, replaced: result.replaced ?? null, replaced_form: result.replaced_form ?? null }
}

// A form claimed on many crops at once is a batch of form picks, each 48 crops: a claim on each crop and
// no review, as `claimForm` makes on one. The batch names the version of each crop the reader saw, read again for a record that lacks it.
export const FORM_BATCH = 48
const picksOf = async (crops, form) => Promise.all(crops.map(async crop => ({ crop: crop.crop_version ? crop : { ...crop, ...await reread(crop) }, form })))
async function sendPicks(picks) {
  const batches = []
  for (let from = 0; from < picks.length; from += FORM_BATCH) batches.push(picks.slice(from, from + FORM_BATCH))
  // A batch answered gives `{ crop, replaced }` for each crop it changed; one kept while writes are
  // paused goes once they resume.
  const marked = [], kept = []
  for (const part of batches) {
    const { id, answered } = submission(['forms', ...part.map(({ crop, form }) => `${crop.id}@${crop.crop_version}@${form ?? ''}`)])
    let result
    try {
      result = await request('/atlas/forms', { id, crops: part.map(({ crop, form }) => ({ id: crop.id, crop_version: crop.crop_version, form })) })
    } catch (error) {
      // A kept batch carries its id in the outbox; the same picks made again later are a new submission.
      if (error?.kept) { answered(); kept.push(...part.map(pick => pick.crop)); continue }
      if (error?.status) answered()
      throw Object.assign(error ?? new Error(), { marked, kept })
    }
    answered()
    formClaimed(...part.map(pick => pick.form), ...(result.crops ?? []).map(crop => crop.replaced))
    const byId = new Map(part.map(({ crop }) => [crop.id, crop]))
    for (const { id: target, form, replaced } of result.crops ?? []) if (byId.has(target)) marked.push({ crop: { ...byId.get(target), form }, replaced: replaced ?? null })
  }
  return { marked, kept }
}
/** Mark `crops` as `form`, a batch of picks at a time. Answers `{ marked, kept }`: each crop changed as
 *  it now stands with the value of the reader's own claim the marking replaced, and the crops kept while
 *  writes are paused. A failure carries the same two for the batches sent before it. */
export const markForms = async (crops, form) => sendPicks(await picksOf(crops, form))
/** Take back `markForms`: each crop's replaced value is claimed again, or the reader's claim taken back. */
export const unmarkForms = marked => sendPicks(marked.map(({ crop, replaced }) => ({ crop, form: replaced })))

// One submission id per form, target and direction, so a retry after a lost answer is the same write.
// A save the site answered drops every id kept for its form: the same filing made again later is a
// new write, whatever became of an earlier one whose answer was lost.
const filed = new Map()
/**
 * File the form written as `form` (a character, a figure or a description, whether or not anyone has
 * chosen it yet) under a 構形, or with `remove` take back the reader's own claim. `target` names the
 * 構形: `{ char }` by a character or description that has it, `{ char, of }` by a regional shape of the
 * character `of`, `{ char, head: true }` by a layout of it, or `{ structure }` by its id. Filing moves the form: the reader's claims of its
 * other 構形 are taken back in the same save. Answers `{ structures, replaced }`: the 構形 the form
 * stands under now with who says so, and those of the claims taken back.
 */
export async function setStructure(form, target, { remove = false, dissociate = false } = {}) {
  const key = [form, JSON.stringify(target), remove, dissociate].join('\u0000')
  if (!filed.has(key)) filed.set(key, crypto.randomUUID())
  try {
    const result = await request(`/atlas/forms/${encodeURIComponent(form)}/structure`, { id: filed.get(key), ...(target ?? {}),
      ...(dissociate ? { dissociate: true } : remove ? { remove: true } : { replace: true }) })
    for (const kept of [...filed.keys()]) if (kept.startsWith(form + '\u0000')) filed.delete(kept)
    return result
  } catch (error) { if (error.status) filed.delete(key); throw error }
}

const STRUCTURE_BATCH = 48
const structureBatches = new Map()
/**
 * Move or clear the reader's `has_structure` claims on many forms in atomic batches (used when
 * renaming or dissolving a 構形 folder). Each move is `{ form, ...target }` or
 * `{ form, structure, remove: true }`.
 */
export async function setStructuresBatch(moves) {
  let moved = 0, removed = 0
  for (let from = 0; from < moves.length; from += STRUCTURE_BATCH) {
    const part = moves.slice(from, from + STRUCTURE_BATCH)
    const key = JSON.stringify(part)
    if (!structureBatches.has(key)) structureBatches.set(key, crypto.randomUUID())
    try {
      const result = await request('/atlas/structures/batch', { id: structureBatches.get(key), moves: part })
      structureBatches.delete(key)
      moved += result.moved ?? 0
      removed += result.removed ?? 0
    } catch (error) {
      if (error.status) structureBatches.delete(key)
      throw error
    }
  }
  return { moved, removed }
}

// One submission id per fold, so a retry after a lost answer is the same write.
const folds = new Map()
/**
 * Fold the 構形 `from` into the 構形 `into`, so the forms of both stand under `into`, or with `into`
 * null take back the reader's own fold of `from`. Each is named as `setStructure` names one. A
 * reader's new fold of a 構形 replaces their earlier one. Answers `{ structure, folds_into }`: where
 * `from` stands now, null for nowhere.
 */
export async function setFold(from, into) {
  const key = JSON.stringify([from, into])
  if (!folds.has(key)) folds.set(key, crypto.randomUUID())
  try {
    const result = await request('/atlas/structures/folds', { id: folds.get(key), from, ...(into ? { into } : { remove: true }) })
    folds.delete(key)
    return result
  } catch (error) { if (error.status) folds.delete(key); throw error }
}

/**
 * Persists the display order of 構形 trays for a grapheme (`order` is an array of `st:...` ids).
 */
export async function setStructureOrder(grapheme, order) {
  return await request('/atlas/structures/order', { grapheme, order })
}

/**
 * Links or unlinks two written forms (e.g. IDS variants) as an equivalent pair.
 */
export async function setFormLink(a, b, { grapheme = '', remove = false } = {}) {
  return await request('/atlas/forms/links', { a, b, ...(grapheme ? { grapheme } : {}), ...(remove ? { remove: true } : {}) })
}

/**
 * Adds or removes an extra form persisted on a grapheme's 構形 arrangement board.
 */
export async function setStructureBoardForm(grapheme, form, { remove = false } = {}) {
  return await request('/atlas/structures/forms', { grapheme, form, ...(remove ? { remove: true } : {}) })
}

/**
 * Reads versioned 構形 arrangement history for a grapheme (`{ grapheme, items }`).
 */
export async function getStructureHistory(grapheme, limit = 50) {
  const query = new URLSearchParams({ grapheme, limit: String(limit) })
  const response = await fetch(`/atlas/structures/history?${query}`, { headers: { accept: 'application/json' } })
  const value = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : 'Could not load history.')
  return value
}

/**
 * Appends a versioned board snapshot (and optional initial baseline) to `structure_history`.
 */
export async function recordStructureHistory(grapheme, { action, summary = '', snapshot, baseline = null }) {
  return await request('/atlas/structures/history', { grapheme, action, summary, snapshot, ...(baseline ? { baseline } : {}) })
}

/**
 * Restores a grapheme's 構形 board to a previously recorded history version.
 */
export async function restoreStructureHistory(grapheme, version, { action = 'restore', summary = '' } = {}) {
  return await request('/atlas/structures/restore', { grapheme, version, action, ...(summary ? { summary } : {}) })
}
