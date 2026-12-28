// All variation families and occurrence pickers for the IDS composer, matching
// ids-input's `src/core/variation-families.js`, `src/core/positional.js`, and `src/core/crossed.js`,
// backed by han-compose's full variation catalogues.
import { yaoOccurrences, selectYao } from 'han-compose/yao-occurrences'
import { yaoFamily } from 'han-compose/yao-catalogue'
import { silkOccurrences, selectSilkBottom } from 'han-compose/silk-occurrences'
import { silkBottomFamily } from 'han-compose/silk-catalogue'
import { siOccurrences, selectSi } from 'han-compose/si-occurrences'
import { siFamily } from 'han-compose/si-catalogue'
import { suiOccurrences, selectSui } from 'han-compose/sui-occurrences'
import { suiFamily } from 'han-compose/sui-catalogue'
import { rateFormsFor } from 'han-compose/rate-forms'
import { fullFormFamilies } from 'han-compose/full-forms'
import { assimilationFamiliesFor } from 'han-compose/assimilation-forms'
import { compatibilityIdeograph, grassIVS, grassShape, partKey } from 'han-compose/variants'
import silkBottomIcons from './silkBottomIcons.json'
import shiTopIcons from './shiTopIcons.json'
import yiTopIcons from './yiTopIcons.json'
import youIcons from './youIcons.json'
import suiIcons from './suiIcons.json'
import gaoIcons from './gaoIcons.json'
import zheHostsData from './zheHosts.json'
import gaoHostsData from './gaoHosts.json'
import { YOU_HOOKED } from '../../../cloudflare/src/idsOperators.ts'
import { isNode, leaves, parse, partAt, replaceAt, write } from './ids.js'

const PLACE_NAMES = { L: 'left', R: 'right', T: 'top', B: 'bottom' }
const OP_PLACES = { '⿰': ['left', 'right'], '⿲': ['left', 'right'], '⿱': ['top', 'bottom'], '⿳': ['top', 'bottom'] }
const COMPATIBILITY = /[\uF900-\uFAFF\u{2F800}-\u{2FA1F}]/u

/** The positional place (`left`/`right`/`top`/`bottom`) of `path` inside `tree`, or null. */
export function placeAt(tree, path) {
  if (!path?.length) return null
  const parent = partAt(tree, path.slice(0, -1))
  if (!isNode(parent)) return null
  const places = OP_PLACES[parent.op]
  if (!places) return null
  const index = path[path.length - 1]
  return index === 0 ? places[0] : index === parent.parts.length - 1 ? places[1] : null
}

const GRASS_FORMS = [
  { id: 'connected', text: grassIVS.connected, glyph: '艹' },
  { id: 'split', text: grassIVS.split, glyph: '⺿' },
  { id: 'inward', text: grassIVS.inward, glyph: '⻀' },
]
const GRASS_FORM_TEXT = {
  connected: grassIVS.connected,
  split: grassIVS.split,
  inward: grassIVS.inward,
}
const GRASS_SHAPE_ID = { '艹': 'connected', '⺿': 'split', '⻀': 'inward' }

/** The walking radical with one dot and with two, as the Unicode chart shows U+2ECC and U+2ECD. The bent one (⻎,
 *  U+2ECE) is offered with the variation sequences of 辶. */
const WALK_FORMS = [
  { id: 'one', text: '⻌', glyph: '⻌' },
  { id: 'two', text: '⻍', glyph: '⻍' },
]
const WALK_LEAF_FORM = { '辶': null, '⻌': 'one', '⻍': 'two', '⻎': null }

const XIAO_FORMS = [
  { id: 'small', text: '小', glyph: '小', outline: silkBottomIcons.small },
  { id: 'straight', text: '𡭔', glyph: '𡭔', outline: silkBottomIcons.straight },
]

const SHI_FORMS = [
  { id: 'dot', text: '&VR-793B-01;', outline: shiTopIcons.dot },
  { id: 'vertical', text: '&VR-793B-03;', outline: shiTopIcons.vertical },
  { id: 'bar', text: '&VR-793B-02;', outline: shiTopIcons.bar },
]
const YI_FORMS = [
  { id: 'dot', text: '&VR-8864-01;', outline: yiTopIcons.dot },
  { id: 'vertical', text: '&VR-8864-03;', outline: yiTopIcons.vertical },
  { id: 'bar', text: '&VR-8864-02;', outline: yiTopIcons.bar },
]
const SHI_FORM_TEXT = { dot: '&VR-793B-01;', vertical: '&VR-793B-03;', bar: '&VR-793B-02;' }
const YI_FORM_TEXT = { dot: '&VR-8864-01;', vertical: '&VR-8864-03;', bar: '&VR-8864-02;' }

const YOU_PLAIN = '又'
const YOU_HOOKED_ALIASES = new Set([YOU_HOOKED, '#(㇝㇇^,0x1)', '&X-01992;'])
const YOU_FORMS = [
  { id: 'plain', text: YOU_PLAIN, glyph: '又', outline: youIcons.plain },
  { id: 'hooked', text: YOU_HOOKED, outline: youIcons.hooked },
]

const ZHE_PLAIN = '者'
const ZHE_DOTTED = '者\u{E0101}'
const ZHE_FORMS = [
  { id: 'plain', text: ZHE_PLAIN, glyph: '者' },
  { id: 'dotted', text: ZHE_DOTTED, glyph: '者' },
]
const ZHE_LEAF_FORM = {
  '者': 'plain',
  '者\u{E0100}': 'plain',
  '者\u{E0102}': 'plain',
  '者': 'plain',
  '者': 'dotted',
  '\u{2F97A}': 'dotted',
  '者\u{E0101}': 'dotted',
  '者\u{E0103}': 'dotted',
}
const ZHE_HOSTS = zheHostsData.descriptions ?? {}
const ZHE_PLAIN_NODES = new Set(['⿱耂日'])
const ZHE_DOTTED_NODES = new Set(['⿻者丶', '⿱⿸耂丶日', '⿻⿱耂日丶'])

const CROSSED = ['㐅', '乂', 'X', 'ㄨ', 'メ']
const CROSSED_ABSORBED = [...new Set(CROSSED.flatMap(shape => assimilationFamiliesFor(shape).map(f => f.id)))]
const crossedFamily = {
  id: 'crossed/㐅',
  subjects: ['㐅'],
  label: '㐅・乂',
  forms: [...new Set([
    ...CROSSED,
    ...CROSSED.flatMap(shape => assimilationFamiliesFor(shape).flatMap(f => f.forms.map(form => form.text))),
  ])].map(text => ({ id: text, text })),
}

/** 夂, 夊, 攵, 文 and 攴; the hooked 夊 and 文 have no code point and show by outline. */
/** The UCV entries listing each form of the families whose forms come from several. */
const FORM_ENTRIES = {
  夂: '92, 194', 夊: '92', 攵: '194, 405', 文: '194', 攴: '405',
  巳: '121, 123', 己: '120, 121, 122', 已: '122', 㔾: '120, 123',
}
const entriesOf = text => FORM_ENTRIES[text] ? { ucv: FORM_ENTRIES[text] } : {}
const SUI_FORMS = suiFamily.forms.map(({ id, text }) => ({ id, text, ...entriesOf(text), ...(text.startsWith('&') ? {} : { glyph: text }), outline: suiIcons[id] }))

/** 告 with its stem on the bar, clear of 口 or joined to it, and with 龴 for 口. UCV 70 lists all but the joined one. */
const GAO_FORMS = [
  { id: 'plain', text: '&VR-544A-01;', outline: gaoIcons.plain },
  { id: 'gap', text: '&VR-544A-02;', outline: gaoIcons.gap },
  { id: 'joined', text: '&VR-544A-03;', outline: gaoIcons.joined },
  { id: 'u9fb4', text: '⿱𠂒龴', outline: gaoIcons.u9fb4 },
]
const GAO_HOSTS = gaoHostsData.descriptions

/** SVG outline map for custom variation entities rendered inside tree boxes. */
export const variationOutlines = new Map([
  ...yaoFamily.forms.flatMap(form => [form.text, ...(form.aliases ?? [])].map(text => [text, form.outline])),
  [YOU_HOOKED, youIcons.hooked],
  ['#(㇝㇇^,0x1)', youIcons.hooked],
  ['&X-01992;', youIcons.hooked],
  ['&VR-793B-01;', shiTopIcons.dot],
  ['&VR-793B-02;', shiTopIcons.bar],
  ['&VR-793B-03;', shiTopIcons.vertical],
  ['&VR-8864-01;', yiTopIcons.dot],
  ['&VR-8864-02;', yiTopIcons.bar],
  ['&VR-8864-03;', yiTopIcons.vertical],
  ...[...SUI_FORMS, ...GAO_FORMS].filter(form => form.text.startsWith('&')).map(form => [form.text, form.outline]),
  ['&VR-7CF9-01;', silkBottomIcons.small],
  ['&VR-7CF9-02;', silkBottomIcons.straight],
  ['&VR-7CF9-03;', silkBottomIcons.dots],
])

/** The UCV entries whose shapes each family offers itself. */
const FAMILY_ENTRIES = {
  silk: ['46'], yao: ['129'], si: ['120', '121', '122', '123'], sui: ['92', '194', '405'], zhe: ['241'], gao: ['70'], grass: ['152'],
}

/** The UCV entries `families` cover, which a list of forms beside them leaves out. */
export const coveredEntries = families => new Set(families.flatMap(family => FAMILY_ENTRIES[family.occurrence?.kind] ?? []))

/** The character a named form is a form of, which its name gives by code point: 告 for &VR-544A-02;. '' for any other part. */
export const namedCharacter = part => {
  const code = typeof part === 'string' && part.match(/^&VR-([0-9A-F]{4,5})-\d+;$/)?.[1]
  return code ? String.fromCodePoint(parseInt(code, 16)) : ''
}

export const variationOutline = part => (typeof part === 'string' ? variationOutlines.get(part) ?? null : null)

const hostKey = leaf => compatibilityIdeograph(leaf) ?? leaf

export function zheOccurrences(part) {
  if (part == null) return []
  const sites = []
  const walk = (node, path, depth) => {
    if (node == null || depth > 8) return
    if (typeof node === 'string') {
      const key = hostKey(node)
      const direct = ZHE_LEAF_FORM[key]
      if (direct) { sites.push({ path, form: direct }); return }
      if (Object.hasOwn(ZHE_HOSTS, key)) {
        const sub = parse(ZHE_HOSTS[key], { open: true }).tree
        if (sub != null) walk(sub, path, depth + 1)
      }
      return
    }
    if (isNode(node)) {
      const text = write(node)
      if (ZHE_PLAIN_NODES.has(text)) { sites.push({ path, form: 'plain' }); return }
      if (ZHE_DOTTED_NODES.has(text)) { sites.push({ path, form: 'dotted' }); return }
      node.parts.forEach((child, i) => walk(child, [...path, i], depth))
    }
  }
  walk(part, [], 0)
  return sites
}

/** Put `target` at `path` of `node`, spelling out each character of `hosts` on the way. */
function replaceInHost(node, path, target, hosts) {
  if (!path.length) {
    if (typeof node === 'string') {
      const key = hostKey(node)
      if (Object.hasOwn(hosts, key)) {
        const sub = parse(hosts[key], { open: true }).tree
        return sub == null ? null : replaceInHost(sub, [], target, hosts)
      }
    }
    return target
  }
  if (typeof node === 'string') {
    const key = hostKey(node)
    if (!Object.hasOwn(hosts, key)) return null
    const sub = parse(hosts[key], { open: true }).tree
    return sub == null ? null : replaceInHost(sub, path, target, hosts)
  }
  if (!isNode(node)) return null
  const [head, ...rest] = path
  const child = node.parts[head]
  if (child == null) return null
  const nextChild = replaceInHost(child, rest, target, hosts)
  if (nextChild == null) return null
  const parts = [...node.parts]
  parts[head] = nextChild
  return { ...node, parts }
}

/** Every 告, 吿 and named stem in `part` and in the characters written with 告. `form` is the named
 * stem, null for 告 and `encoded` for 吿, whose stem each face draws its own way. */
export function gaoOccurrences(part) {
  const sites = []
  const walk = (node, path) => {
    if (node == null) return
    const named = GAO_FORMS.find(form => form.text === write(node))
    if (named) { sites.push({ path, form: named.id }); return }
    if (isNode(node)) { node.parts.forEach((child, i) => walk(child, [...path, i])); return }
    const key = hostKey(node)
    if (key === '告' || key === '吿') sites.push({ path, form: key === '告' ? null : 'encoded' })
    else if (Object.hasOwn(GAO_HOSTS, key)) walk(parse(GAO_HOSTS[key], { open: true }).tree, path)
  }
  walk(part, [])
  return sites
}

function grassLeafForm(leaf) {
  const shape = grassShape(leaf) ?? grassShape(partKey(leaf))
  return shape ? GRASS_SHAPE_ID[shape] ?? null : null
}

export function grassOccurrences(part, place) {
  if (part == null) return []
  const sites = []
  const walk = (node, path, atTop) => {
    if (node == null) return
    if (typeof node === 'string') {
      const form = grassLeafForm(node)
      if (form) sites.push({ path, form })
      return
    }
    if (isNode(node)) {
      if (atTop && write(node) === '⿰十十') {
        sites.push({ path, form: 'split' })
        return
      }
      const topChild = node.op === '⿱' || node.op === '⿳'
      node.parts.forEach((child, i) => walk(child, [...path, i], topChild && i === 0))
    }
  }
  walk(part, [], place === 'top')
  return sites
}

/** Every walking radical in `part`; `form` is null for 辶, which each typeface draws its own way. */
export function walkOccurrences(part) {
  return leaves(part ?? null).filter(leaf => typeof leaf.char === 'string' && Object.hasOwn(WALK_LEAF_FORM, hostKey(leaf.char)))
    .map(leaf => ({ path: leaf.path, form: WALK_LEAF_FORM[hostKey(leaf.char)] }))
}

export function xiaoOccurrences(part) {
  if (part == null) return []
  const sites = []
  const walk = (node, path) => {
    if (node == null) return
    if (typeof node === 'string') {
      if (node === '小') sites.push({ path, form: 'small' })
      else if (node === '𡭔') sites.push({ path, form: 'straight' })
      return
    }
    if (isNode(node)) node.parts.forEach((child, i) => walk(child, [...path, i]))
  }
  walk(part, [])
  return sites
}

export function shiOccurrences(part) {
  if (part == null) return []
  const sites = []
  const walk = (node, path) => {
    if (node == null) return
    if (typeof node === 'string') {
      if (node === '礻' || node === '⺭') sites.push({ path, radical: '礻', form: null })
      else if (node === '&VR-793B-01;') sites.push({ path, radical: '礻', form: 'dot' })
      else if (node === '&VR-793B-03;') sites.push({ path, radical: '礻', form: 'vertical' })
      else if (node === '&VR-793B-02;') sites.push({ path, radical: '礻', form: 'bar' })
      else if (node === '衤') sites.push({ path, radical: '衤', form: null })
      else if (node === '&VR-8864-01;') sites.push({ path, radical: '衤', form: 'dot' })
      else if (node === '&VR-8864-03;') sites.push({ path, radical: '衤', form: 'vertical' })
      else if (node === '&VR-8864-02;') sites.push({ path, radical: '衤', form: 'bar' })
      return
    }
    if (isNode(node)) {
      const text = write(node)
      if (text === '⿱丶⿸㇇卜') { sites.push({ path, radical: '礻', form: 'dot' }); return }
      if (text === '⿱丨⿸㇇卜') { sites.push({ path, radical: '礻', form: 'vertical' }); return }
      if (text === '⿱一⿸㇇卜') { sites.push({ path, radical: '礻', form: 'bar' }); return }
      node.parts.forEach((child, i) => walk(child, [...path, i]))
    }
  }
  walk(part, [])
  return sites
}

export function youOccurrences(part) {
  if (part == null) return []
  const sites = []
  const walk = (node, path) => {
    if (node == null) return
    if (typeof node === 'string') {
      if (node === YOU_PLAIN) sites.push({ path, form: 'plain' })
      else if (YOU_HOOKED_ALIASES.has(node)) sites.push({ path, form: 'hooked' })
      return
    }
    if (isNode(node)) node.parts.forEach((child, i) => walk(child, [...path, i]))
  }
  walk(part, [])
  return sites
}

const withinPath = (path, prefix) => prefix.length <= path.length && prefix.every((step, i) => path[i] === step)

/** Radicals whose full form the composer's own table leaves out for their place. */
const MORE_FULL_FORMS = [['心', '忄'], ['阜', '阝']].map(([component, radical]) => ({ place: 'L', subjects: [component],
  forms: [{ kind: 'character', text: radical }] }))

const positionalIndex = (() => {
  const index = new Map()
  for (const family of [...fullFormFamilies, ...MORE_FULL_FORMS]) {
    const place = PLACE_NAMES[family.place]
    const component = family.subjects[0]
    if (!place || !component) continue
    const positionalForms = family.forms
      .filter(form => form.kind === 'character' && form.text !== component && !COMPATIBILITY.test(form.text))
      .map(form => form.text)
    if (!positionalForms.length) continue
    if (component === '艸' && positionalForms.includes('艹')) {
      positionalForms.sort((a, b) => (a === '艹' ? -1 : b === '艹' ? 1 : 0))
    }
    const members = [...positionalForms, component]
    const projected = {
      id: `position/${place}/${component}`,
      label: component,
      subjects: [component, ...positionalForms],
      forms: members.map(text => ({ id: text, text, glyph: text })),
    }
    for (const member of members) {
      const key = `${place}\t${member}`
      const list = index.get(key)
      if (list) list.push(projected)
      else index.set(key, [projected])
    }
  }
  return index
})()

export function positionalFamiliesOfPart(part, place) {
  if (!place || part == null) return []
  const text = write(part)
  return text ? positionalIndex.get(`${place}\t${text}`) ?? [] : []
}

const isHanChar = text => /^\p{Script=Han}$/u.test(text)
const assimilatedScript = text =>
  assimilationFamiliesFor(text)[0]?.forms.find(form => form.text === text)?.traits?.script ?? (isHanChar(text) ? 'han' : 'other')

/**
 * All selectable variation families for `part` (root or chosen subtree/leaf), matching
 * `ids-input/src/core/variation-families.js`.
 * @param {any} part
 * @param {{ place?: 'left' | 'right' | 'top' | 'bottom' | null }} [context]
 */
export function variationFamiliesOfPart(part, context = {}) {
  if (part == null) return []
  const text = write(part)
  if (!text) return []
  const available = []

  const rateForms = rateFormsFor(text)
  if (rateForms.length) {
    const host = rateForms[0].host
    available.push({ id: `rate/${host}`, label: host, subjects: [host], forms: rateForms, kind: 'rate' })
  }

  for (const positional of positionalFamiliesOfPart(part, context.place)) {
    if (!available.some(group => group.id === positional.id)) available.push(positional)
  }

  const crossed = crossedFamily.forms.some(form => form.text === text)
  for (const assimilation of assimilationFamiliesFor(text)) {
    if (crossed && CROSSED_ABSORBED.includes(assimilation.id)) continue
    if (assimilatedScript(text) !== 'han' && !available.some(group => group.id === assimilation.id)) {
      available.push({ ...assimilation, label: assimilation.subjects?.[0] ?? text })
    }
  }
  if (crossed && !available.some(group => group.id === crossedFamily.id)) available.push(crossedFamily)

  const yaoSites = yaoOccurrences(text)
  const yaoUcv = yaoFamily.related?.find(item => item.name === 'UCV')?.id
  const yaoForms = [...yaoFamily.forms, { id: 'u4e48', text: '么', glyph: '么' }]
  const meSites = leaves(part).filter(leaf => leaf.char === '么').map(leaf => ({ path: leaf.path, text: '么', form: 'u4e48' }))
  const allYaoSites = [...yaoSites, ...meSites].sort((a, b) => {
    for (let i = 0; i < Math.min(a.path.length, b.path.length); i++) {
      if (a.path[i] !== b.path[i]) return a.path[i] - b.path[i]
    }
    return a.path.length - b.path.length
  })
  for (const [index, site] of allYaoSites.entries()) {
    available.push({
      id: `${yaoFamily.id}@${site.path.join('.')}`,
      label: yaoUcv ? `幺 · UCV ${yaoUcv}` : '幺',
      ...(yaoUcv ? { ucv: yaoUcv } : {}),
      subjects: yaoFamily.subjects,
      forms: yaoForms,
      occurrence: { kind: 'yao', path: site.path, form: site.form, index, count: allYaoSites.length },
    })
  }

  const silkSites = silkOccurrences(text)
  const silkForms = silkBottomFamily.forms.map(form =>
    form.id in silkBottomIcons ? { ...form, outline: silkBottomIcons[form.id] } : form
  )
  for (const [index, site] of silkSites.entries()) {
    const subject = site.defaultBottom === '⿲丶丶丶' || site.defaultBottom === '{86}' ? '糹' : '糸'
    available.push({
      id: `${silkBottomFamily.id}@${site.path.join('.')}`,
      label: '小 · UCV 46',
      ucv: '46',
      subjects: [subject],
      forms: silkForms,
      occurrence: { kind: 'silk', path: site.path, form: site.form, index, count: silkSites.length },
    })
  }

  const xiaoSites = xiaoOccurrences(part).filter(site => !silkSites.some(silk => withinPath(site.path, silk.path)))
  for (const [index, site] of xiaoSites.entries()) {
    available.push({
      id: `xiao/hook@${site.path.join('.')}`,
      label: '小',
      subjects: ['小'],
      forms: XIAO_FORMS,
      occurrence: { kind: 'xiao', path: site.path, form: site.form, index, count: xiaoSites.length },
    })
  }

  const shiSites = shiOccurrences(part)
  for (const [index, site] of shiSites.entries()) {
    const isYi = site.radical === '衤'
    available.push({
      id: `${isYi ? 'yi/top@' : 'shi/top@'}${site.path.join('.')}`,
      label: site.radical,
      subjects: [site.radical],
      forms: isYi ? YI_FORMS : SHI_FORMS,
      occurrence: { kind: 'shi', path: site.path, form: site.form, index, count: shiSites.length },
    })
  }

  const youSites = youOccurrences(part)
  for (const [index, site] of youSites.entries()) {
    available.push({
      id: `you/hook@${site.path.join('.')}`,
      label: '又',
      subjects: ['又'],
      forms: YOU_FORMS,
      occurrence: { kind: 'you', path: site.path, form: site.form, index, count: youSites.length },
    })
  }

  const grassSites = grassOccurrences(part, context.place)
  for (const [index, site] of grassSites.entries()) {
    available.push({
      id: `grass/head@${site.path.join('.')}`,
      label: '艹 · UCV 152',
      ucv: '152',
      subjects: ['艹'],
      forms: GRASS_FORMS,
      occurrence: { kind: 'grass', path: site.path, form: site.form, index, count: grassSites.length },
    })
  }

  const walkSites = walkOccurrences(part)
  for (const [index, site] of walkSites.entries()) {
    available.push({
      id: `walk/dots@${site.path.join('.')}`,
      label: '⻌・⻍',
      subjects: ['辶'],
      forms: WALK_FORMS,
      occurrence: { kind: 'walk', path: site.path, form: site.form, index, count: walkSites.length },
    })
  }

  const zheSites = zheOccurrences(part)
  for (const [index, site] of zheSites.entries()) {
    available.push({
      id: `zhe/dot@${site.path.join('.')}`,
      label: '者 · UCV 241',
      ucv: '241',
      subjects: ['者'],
      forms: ZHE_FORMS,
      occurrence: { kind: 'zhe', path: site.path, form: site.form, index, count: zheSites.length },
    })
  }

  const gaoSites = gaoOccurrences(part)
  for (const [index, site] of gaoSites.entries()) {
    available.push({
      id: `gao/stem@${site.path.join('.')}`,
      label: '告 · UCV 70',
      ucv: '70',
      subjects: ['告'],
      forms: GAO_FORMS,
      occurrence: { kind: 'gao', path: site.path, form: site.form, index, count: gaoSites.length },
    })
  }

  const suiSites = suiOccurrences(text)
  for (const [index, site] of suiSites.entries()) {
    available.push({
      id: `${suiFamily.id}@${site.path.join('.')}`,
      label: '夂',
      subjects: suiFamily.subjects,
      forms: SUI_FORMS,
      occurrence: { kind: 'sui', path: site.path, form: site.form, index, count: suiSites.length },
    })
  }

  const siSites = siOccurrences(text)
  const siForms = siFamily.forms.map(form => ({ id: form.id, text: form.text, glyph: form.text, ...entriesOf(form.text) }))
  for (const [index, site] of siSites.entries()) {
    available.push({
      id: `${siFamily.id}@${site.path.join('.')}`,
      label: '巳',
      subjects: siFamily.subjects,
      forms: siForms,
      occurrence: { kind: 'si', path: site.path, form: site.form, index, count: siSites.length },
    })
  }

  return available
}

function readReplacement(part, text) {
  if (part == null || write(part) === text) return null
  const result = parse(text, { open: true })
  return result.problem || result.tree == null ? null : result.tree
}

/**
 * Apply a variation choice from `family` to `part`, returning the replacement Part or null if unchanged.
 */
export function chooseVariation(part, family, form) {
  if (part == null) return null
  if (family.occurrence) {
    if (form === family.occurrence.form) return null
    const { kind, path } = family.occurrence
    if (kind === 'grass') {
      const target = form === null ? '艹' : GRASS_FORM_TEXT[form]
      if (!target) return null
      if (!path.length) return write(part) === target ? null : target
      return replaceAt(part, [...path], target)
    }
    if (kind === 'walk') {
      const target = form === null ? '辶' : WALK_FORMS.find(item => item.id === form)?.text
      if (!target) return null
      return path.length ? replaceAt(part, [...path], target) : target
    }
    if (kind === 'zhe') {
      const target = form === 'dotted' ? ZHE_DOTTED : ZHE_PLAIN
      const updated = replaceInHost(part, path, target, ZHE_HOSTS)
      return updated == null || write(updated) === write(part) ? null : updated
    }
    if (kind === 'silk') {
      return readReplacement(part, selectSilkBottom(write(part), [...path], form))
    }
    if (kind === 'sui') {
      const next = selectSui(write(part), [...path], form)
      return next ? readReplacement(part, next) : null
    }
    if (kind === 'gao') {
      const target = form === null ? '告' : GAO_FORMS.find(choice => choice.id === form)?.text
      const written = target ? parse(target, { open: true }).tree : null
      return written == null ? null : replaceInHost(part, path, written, GAO_HOSTS)
    }
    if (kind === 'si') {
      const next = selectSi(write(part), [...path], form)
      return next ? readReplacement(part, next) : null
    }
    if (kind === 'xiao') {
      const target = form === 'straight' ? '𡭔' : '小'
      if (!path.length) return write(part) === target ? null : target
      return replaceAt(part, [...path], target)
    }
    if (kind === 'shi') {
      const isYi = family.subjects[0] === '衤'
      const target = form === null ? (isYi ? '衤' : '礻') : (isYi ? YI_FORM_TEXT[form] : SHI_FORM_TEXT[form])
      if (!target) return null
      if (!path.length) return write(part) === target ? null : target
      return replaceAt(part, [...path], target)
    }
    if (kind === 'you') {
      const target = form === 'hooked' ? YOU_HOOKED : YOU_PLAIN
      if (!path.length) return write(part) === target ? null : target
      return replaceAt(part, [...path], target)
    }
    if (kind === 'yao') {
      if (form === 'u4e48') {
        const expanded = selectYao(write(part), [...path], family.occurrence.form === 'detached' ? 'folded' : 'detached')
        const parsed = parse(expanded, { open: true }).tree
        return parsed == null ? null : replaceAt(parsed, [...path], '么')
      }
      if (family.occurrence.form === 'u4e48') {
        const restored = replaceAt(part, [...path], '幺')
        if (restored == null) return null
        return readReplacement(part, selectYao(write(restored), [...path], form))
      }
      return readReplacement(part, selectYao(write(part), [...path], form))
    }
  }
  const text = family.forms.find(choice => choice.id === form)?.text ?? (form == null ? family.subjects[0] : null)
  return text ? readReplacement(part, text) : null
}

/** Whether `text` has any reviewed variation family that should stay intact when loaded as a start character. */
export function hasReviewedForms(text) {
  if (!text) return false
  const parsed = parse(text, { open: true })
  if (parsed.problem || parsed.tree == null) return false
  return Boolean(
    rateFormsFor(text).length ||
    yaoOccurrences(text).length ||
    silkOccurrences(text).length ||
    siOccurrences(text).length ||
    suiOccurrences(text).length ||
    gaoOccurrences(parsed.tree).length ||
    shiOccurrences(parsed.tree).length ||
    youOccurrences(parsed.tree).length ||
    zheOccurrences(parsed.tree).length
  )
}
