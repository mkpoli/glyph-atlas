/**
 * Structured book tag vocabulary and tag derivation for `/books`.
 *
 * Tags capture cross-cutting facets that `genre`, `style`, `production`, and `period`
 * do not separate cleanly: linguistic/regional tradition, reference book kind, and
 * major edition/collection series. Explicit `item.tags` are always preserved alongside
 * attested derived tags so backend or YAML-defined tags work without code changes.
 */
import { STAGES } from './roadmap.js'

/** Ordered tag groups shown in the `/books` tag filter popover. */
export const BOOK_TAG_GROUPS = [
  {
    key: 'tradition',
    tags: ['chinese', 'japanese', 'korean', 'vietnamese', 'tangut'],
  },
  {
    key: 'category',
    tags: ['character-book', 'rhyme-book', 'rubbing'],
  },
  {
    key: 'series',
    tags: ['siku-quanshu', 'siku-huiyao', 'zhsy', 'wakokubon', 'imperial'],
  },
]

/** Flat canonical order of all built-in book tags. */
export const BOOK_TAGS = BOOK_TAG_GROUPS.flatMap(group => group.tags)
export const KNOWN_BOOK_TAGS = new Set(BOOK_TAGS)

const TAG_RANK = new Map(BOOK_TAGS.map((tag, idx) => [tag, idx]))
const TAG_GROUP_OF = new Map(BOOK_TAG_GROUPS.flatMap(group => group.tags.map(tag => [tag, group.key])))

// Index roadmap works & editions by their `source` key (e.g. `guangyun-jusong`, `zihui-edo`)
// so published books inherit roadmap `lang`, `edition`, and explicit `tags` when present.
const ROADMAP_BY_SOURCE = new Map()
for (const stage of STAGES) {
  for (const work of stage.works) {
    for (const ed of work.editions ?? []) {
      if (ed.source && !ROADMAP_BY_SOURCE.has(ed.source)) {
        ROADMAP_BY_SOURCE.set(ed.source, { stage: stage.key, work, edition: ed })
      }
    }
  }
}

const JAPANESE_PREFIXES = /^(?:hl|codh|hng|ndl|ruijumyogisho|setsuyoshu|wagokuhen|jikyoshu|daio-kokushi-goroku|gunjin-chokuyu|daijiten|codh-)(?:$|:|-)/i
const KOREAN_PREFIXES = /^(?:longkan-goryeo|hangeul-museum|hunmong|dongguk|jeongun|khs)(?:$|:|-)/i
const VIETNAMESE_PREFIXES = /^(?:dainam-quac-am-tu-vi|vi-|nom-)/i
const TANGUT_PREFIXES = /^(?:eap140|ecang-heishuicheng|tangut|babelstone-tangut)(?:$|:|-)/i
const CHINESE_PREFIXES = /^(?:guangyun|yupian|zihui|zihuibu|zhengzitong|kangxi-zidian|leipian|yunhui|shuowen|longkan|haipian|pianhai|wuyin|ganlu|guwen-sishengyun|sanguozhi|liushutong)(?:$|:|-)/i

const RHYME_BOOK_RE = /廣韻|广韵|集韻|集韵|韻會|韵会|五音集韻|禮部韻略|聚分韻略|洪武正韻|切韻|唐韻|中原音韻|古文四聲韻|東國正韻|韻府|韻略/
const CHARACTER_BOOK_RE = /說文|说文|玉篇|龍龕手鏡|龍龕手鑑|龙龛手镜|龙龛手鉴|類篇|类篇|字彙|字汇|正字通|康熙字典|篇海|海篇|干祿字書|五經文字|九經字樣|佩觿|類聚名義抄|倭玉篇|新撰字鏡|篆隷萬象名義|字鏡集|大南國音字彙|節用集|下學集|字林|字學|直音|字貫|六書/
const RUBBING_RE = /拓本|宋拓|唐拓|碑拓|墓誌|石刻|碑銘/
const SIKU_HUIYAO_RE = /薈要|荟要|摛藻堂/
const SIKU_QUANSHU_RE = /四庫全書|四库全书|文淵閣|文渊阁|文津閣|文津阁/
const ZHSY_RE = /再造善本/
const ZHSY_ID_RE = /-zhsy(?:$|:)/i
const WAKOKUBON_ID_RE = /-(?:edo|kanbun|tenmei|genna|keicho)(?:$|:)/i
const WAKOKUBON_RE = /和刻本|和刻|天明.{0,4}刊|寛文.{0,4}刊|元和.{0,4}古活字/
const IMPERIAL_RE = /武英殿|內府|内府|殿本/
const KOREAN_TEXT_RE = /高麗本|朝鮮刊|朝鮮刻|朝鮮寫|訓蒙字會|東國正韻|全韻玉篇|新字典|字典釋要/
const VIETNAMESE_TEXT_RE = /大南國音字彙|國音字彙|喃字/
const TANGUT_TEXT_RE = /西夏|番漢合時掌中珠|\btangut\b/i

export const VALID_TAG_RE = /^[\p{L}\p{N}][\p{L}\p{N}_-]{0,47}$/u

const TAG_CACHE = new WeakMap()

/** Extract the source prefix before `:` (e.g. `guangyun-jusong` from `guangyun-jusong:1`). */
function sourceKeyOf(id) {
  if (typeof id !== 'string' || !id) return ''
  const colon = id.indexOf(':')
  return colon > 0 ? id.slice(0, colon) : id
}

/** Normalize an explicit tag token; returns `''` for invalid/empty values. */
export function normalizeTag(raw) {
  if (typeof raw !== 'string') return ''
  const norm = raw.trim().toLowerCase()
  return VALID_TAG_RE.test(norm) ? norm : ''
}

/** Sort tags in canonical vocabulary order, placing custom tags alphabetically after built-ins. */
export function sortBookTags(tags) {
  return [...tags].sort((a, b) => {
    const ra = TAG_RANK.get(a)
    const rb = TAG_RANK.get(b)
    if (ra !== undefined && rb !== undefined) return ra - rb
    if (ra !== undefined) return -1
    if (rb !== undefined) return 1
    return a.localeCompare(b)
  })
}

/** Group a list of tag IDs into `{ key, tags }` sections for display in the tag popover. */
export function groupBookTags(tags) {
  const byGroup = new Map()
  for (const tag of sortBookTags(tags)) {
    const groupKey = TAG_GROUP_OF.get(tag) ?? 'custom'
    if (!byGroup.has(groupKey)) byGroup.set(groupKey, [])
    byGroup.get(groupKey).push(tag)
  }
  const ordered = []
  for (const group of BOOK_TAG_GROUPS) {
    const list = byGroup.get(group.key)
    if (list?.length) ordered.push({ key: group.key, tags: list })
  }
  const custom = byGroup.get('custom')
  if (custom?.length) ordered.push({ key: 'custom', tags: custom })
  return ordered
}

/**
 * Resolve all tags for a book item, combining explicit `item.tags` with attested
 * metadata-derived tags from its ID, title, production medium, and roadmap record.
 */
export function bookTags(item) {
  if (item && typeof item === 'object' && TAG_CACHE.has(item)) {
    return TAG_CACHE.get(item)
  }

  const out = new Set()
  const add = tag => {
    const norm = normalizeTag(tag)
    if (norm) out.add(norm)
  }

  // 1. Explicit tags on the book item itself (API / YAML / tests).
  if (Array.isArray(item?.tags)) {
    for (const tag of item.tags) add(tag)
  }

  const id = typeof item?.id === 'string' ? item.id : ''
  const title = typeof item?.title === 'string' ? item.title : ''
  const production = typeof item?.production === 'string' ? item.production : ''
  const rm = ROADMAP_BY_SOURCE.get(id) ?? ROADMAP_BY_SOURCE.get(sourceKeyOf(id))
  const workTitle = rm?.work?.title ?? ''
  const editionText = rm?.edition?.edition ?? ''
  const titleAndWork = `${title} ${workTitle}`
  const combined = `${title} ${workTitle} ${editionText}`

  // 2. Explicit tags carried on a matching roadmap work or edition.
  if (Array.isArray(rm?.work?.tags)) {
    for (const tag of rm.work.tags) add(tag)
  }
  if (Array.isArray(rm?.edition?.tags)) {
    for (const tag of rm.edition.tags) add(tag)
  }

  // 3. Edition / collection series.
  if (SIKU_HUIYAO_RE.test(combined)) {
    add('siku-huiyao')
  } else if (SIKU_QUANSHU_RE.test(combined)) {
    // Exact 四庫全書 tag excludes 薈要 (#1636).
    add('siku-quanshu')
  }
  if (ZHSY_ID_RE.test(id) || ZHSY_RE.test(combined)) add('zhsy')
  if (WAKOKUBON_ID_RE.test(id) || WAKOKUBON_RE.test(combined)) add('wakokubon')
  if (IMPERIAL_RE.test(combined)) add('imperial')

  // 4. Linguistic / regional tradition.
  const rmLang = rm?.work?.lang
  const isJapanese = (JAPANESE_PREFIXES.test(id) && rmLang !== 'zh' && rmLang !== 'lzh' && (!rm || rmLang === 'ja'))
    || rmLang === 'ja'
    || out.has('wakokubon')
  const isKorean = KOREAN_PREFIXES.test(id) || rmLang === 'ko' || KOREAN_TEXT_RE.test(combined)
  const isVietnamese = VIETNAMESE_PREFIXES.test(id) || rmLang === 'vi' || VIETNAMESE_TEXT_RE.test(combined)
  const isTangut = TANGUT_PREFIXES.test(id) || TANGUT_TEXT_RE.test(combined)

  if (isJapanese) add('japanese')
  if (isKorean) add('korean')
  if (isVietnamese) add('vietnamese')
  if (isTangut) add('tangut')
  const rmIsChinese = Boolean(rm) && (!rmLang || rmLang === 'zh' || rmLang === 'lzh') && !isVietnamese && !isTangut
  if (CHINESE_PREFIXES.test(id) || rmIsChinese) {
    add('chinese')
  }

  // 5. Reference book kind / format.
  if (RHYME_BOOK_RE.test(titleAndWork) && !/玉篇/.test(titleAndWork)) add('rhyme-book')
  if (CHARACTER_BOOK_RE.test(titleAndWork)) add('character-book')
  if (production === 'inscribed' || production.startsWith('inscribed/') || RUBBING_RE.test(titleAndWork)) add('rubbing')

  const result = sortBookTags(out)
  if (item && typeof item === 'object') TAG_CACHE.set(item, result)
  return result
}
