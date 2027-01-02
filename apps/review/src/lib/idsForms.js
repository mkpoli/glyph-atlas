// The forms a component is offered as itself, gathered from every table that lists them: its
// variation sequences, its registered figures, the UCV and NUCV entries it stands in, and the forms
// the frame around it allows. The dropdown on a part and the list under the tree both show this family.

import { WALK_BENT_FIGURE, WALK_FORMS } from './idsVariations.js'

/**
 * @param {string} bare the component without a selector, or the text of a part of several
 * @param {object} from
 * @param {{ forms: { text: string }[] }[]} [from.families] families shown beside it, whose forms it leaves out
 * @param {{ char: string, mj?: string | null }[]} [from.sequences] the variation sequences the preview draws, `bare` among them
 * @param {{ char: string, mj?: string | null }[]} [from.figures] the registered figures
 * @param {{ char: string, entry: string, unifiable: boolean }[]} [from.entries] the UCV and NUCV forms
 * @param {{ to: string, entry: string }[]} [from.frame] the forms the frame around it allows
 * @param {{ char: string, base?: string }[]} [from.added] the forms readers added, and without `base` the component one was added to
 * @param {string} [from.written] the part as it stands, `bare` or one of its forms
 * @returns {{ id: 'forms', label: string, own: true, forms: { id: string, text: string, tag?: string, mj?: string, added?: true }[] } | null}
 *   null where it has no form but the one it stands in
 */
export function ownFamily(bare, { families = [], sequences = [], figures = [], entries = [], frame = [], added = [], written = bare } = {}) {
  const listed = new Set(families.flatMap(family => family.forms.map(form => form.text)))
  const forms = new Map()
  const add = (text, tag, mj) => {
    if (listed.has(text)) return
    const had = forms.get(text)
    forms.set(text, { id: text, text, ...((had?.tag ?? tag) ? { tag: had?.tag ?? tag } : {}), ...((had?.mj ?? mj) ? { mj: had?.mj ?? mj } : {}) })
  }
  add(bare)
  for (const form of [...sequences, ...figures]) add(form.char, undefined, form.mj)
  for (const form of entries) add(form.char, `${form.unifiable ? 'UCV' : 'NUCV'} ${form.entry}`)
  for (const form of frame) add(form.to, `UCV ${form.entry}`)
  for (const form of added) if (!forms.has(form.char) && !listed.has(form.char)) forms.set(form.char, { id: form.char, text: form.char, ...(form.base ? { added: true } : {}) })
  return [...forms.keys()].some(text => text !== written) ? { id: 'forms', label: bare, own: true, forms: [...forms.values()] } : null
}

/** The forms of the walking radical, each once: one dot, two dots and bent, then what else is listed for it. 辶 itself,
 *  drawn as one of them, is what the chosen form goes back to when it is pressed again. */
export function walkFamily(own) {
  const plain = text => /^[辶\uFA66][\uFE00-\uFE0F\u{E0100}-\u{E01EF}]?$/u.test(text)
  const forms = WALK_FORMS.map(text => ({ id: text, text }))
  return { id: 'forms', label: '辶', own: true, reset: '辶', forms: [...forms, ...(own?.forms ?? []).filter(form => !plain(form.text) && ![WALK_BENT_FIGURE, ...WALK_FORMS].includes(form.text))] }
}
