import { HENTAIGANA } from './hentaigana.js'

// Modern hiragana and katakana source kanji from `data/vocab/kana-origins.tsv` (Wikipedia Japanese
// kana articles), plus the four archaic/alternate kana carrying a 字母 in `data/vocab/characters.tsv`.
// Shinjitai entries that match a hentaigana's kyūjitai 字母 (曽/曾, 祢/禰, 与/與, 礼/禮, 為/爲, 衛/衞)
// are unified under the kyūjitai form so modern kana and hentaigana from the same kanji group together.
const KANA_ORIGIN = [
  'あ安ア阿い以イ伊う宇ウ宇え衣エ江お於オ於',
  'か加カ加き幾キ幾く久ク久け計ケ介こ己コ己',
  'さ左サ散し之シ之す寸ス須せ世セ世そ曾ソ曾',
  'た太タ多ち知チ千つ州ツ州て天テ天と止ト止',
  'な奈ナ奈に仁ニ二ぬ奴ヌ奴ね禰ネ禰の乃ノ乃',
  'は波ハ八ひ比ヒ比ふ不フ不へ部ヘ部ほ保ホ保',
  'ま末マ万み美ミ三む武ム牟め女メ女も毛モ毛',
  'や也ヤ也ゆ由ユ弓よ與ヨ與',
  'ら良ラ良り利リ利る留ル流れ禮レ礼ろ呂ロ呂',
  'わ和ゐ爲ヰ井ゑ惠ヱ衞を遠ヲ乎ん无',
  // Archaic / alternate kana with explicit jibo in data/vocab/characters.tsv
  '𛀁江𛄟汙𛄧子𛄨井',
].join('')

const SMALL_TO_BASE = new Map([
  ['ぁ', 'あ'], ['ぃ', 'い'], ['ぅ', 'う'], ['ぇ', 'え'], ['ぉ', 'お'],
  ['っ', 'つ'], ['ゃ', 'や'], ['ゅ', 'ゆ'], ['ょ', 'よ'], ['ゎ', 'わ'],
  ['ァ', 'ア'], ['ィ', 'イ'], ['ゥ', 'ウ'], ['ェ', 'エ'], ['ォ', 'オ'],
  ['ッ', 'ツ'], ['ャ', 'ヤ'], ['ュ', 'ユ'], ['ョ', 'ヨ'], ['ヮ', 'ワ'],
])

const CANONICAL_JIBO = new Map([
  ['曽', '曾'], ['祢', '禰'], ['与', '與'], ['礼', '禮'], ['為', '爲'], ['衛', '衞'],
])

const canonical = kanji => CANONICAL_JIBO.get(kanji) ?? kanji

/** Map from base kana character to its attested 字母 / 字源 kanji. */
export const JIBO_OF = new Map([
  ...[...KANA_ORIGIN].flatMap((ch, i, all) => (i % 2 ? [] : [[ch, canonical(all[i + 1])]])),
  ...[...HENTAIGANA.values()].flatMap(letters => letters.map(({ letter, jibo }) => [letter, canonical(jibo)])),
])

/**
 * The attested 字母 / 字源 kanji of a kana character (hiragana, katakana, hentaigana, voiced/semi-voiced,
 * or small kana), or null when the character is not a kana with a known source kanji.
 */
export function jiboOf(char) {
  if (typeof char !== 'string' || !char) return null
  const stripped = char.normalize('NFD').replace(/\p{M}+/gu, '')
  if ([...stripped].length !== 1) return null
  const base = SMALL_TO_BASE.get(stripped) ?? stripped
  return JIBO_OF.get(base) ?? null
}

/**
 * Build a `structureOf`-compatible map (`char -> { id: 'jibo:' + kanji, label: kanji, jibo: true }`)
 * for kana forms that have no Han 構形, so `groupForms` groups kana chips under their 字母.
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
 * Returns null when the list has fewer than two items or no entry has a known kana 字母
 * (leaving Han, Hangul, Tangut, and single-chip lists flat).
 */
export function groupByJibo(items) {
  if (!Array.isArray(items) || items.length < 2) return null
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
