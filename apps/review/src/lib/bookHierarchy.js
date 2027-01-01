/**
 * Group flat volume/copy entries into a 4-level GENRE → BOOK → VERSION → VOLUME hierarchy.
 *
 * Works across both `/books` (`page_count`, `box_count`) and `Explore`'s `WorkFilter`
 * (`count` / `total`), without requiring backend schema changes:
 * - Genres follow `roadmap.js`'s `STAGES` (`dictionaries`, `glossaries`, `vulgarForms`, `calligraphy`, `collections`, `anthologies`, `criticism`,
 *   `miscellanies`, `medicine`, `agriculture`, `astronomy`, `mathematics`, `engineering`, `technical`,
 *   `classics`, `histories`, `annals`, `otherHistories`, `geography`, `gazetteers`, `institutions`) plus `other` for uncategorized books.
 * - Trailing balanced `（…）` carries the edition/version label (e.g. `廣韻卷一　上平聲（宋乾道五年刻本，…）`).
 * - Mid-title `（…）` followed by a volume label splits directly (e.g. `類聚名義抄（観智院本）仏上`).
 * - Volumes sharing a document key prefix (e.g. `guangyun-jusong:1..5`) merge under one VERSION
 *   even when one replacement volume has a distinct printing note (`元刻配補本`).
 * - Standalone single-volume books stay 1-level leaves (`standalone: true`).
 */
import { STAGES } from './roadmap.js'
import { foldCjkForSearch } from './cjkSearchFold.js'

// Volume markers at the tail of a work+volume head (after stripping trailing edition parens).
const VOLUME_SPLIT = new RegExp(
  '^(?<book>.+?)(?:[\\s　]+)?(?<volume>' +
    '卷(?:之?[一二三四五六七八九十百千\\d]+|第[一二三四五六七八九十百千\\d]+|首|末|上|中|下).*|' +
    '巻(?:之?[一二三四五六七八九十百千\\d]+|第[一二三四五六七八九十百千\\d]+|首|末|上|中|下).*|' +
    '[子丑寅卯辰巳午未申酉戌亥]集.*|' +
    '第[一二三四五六七八九十百千\\d]+[冊册卷巻輯編部].*|' +
    '[上中下][冊册卷巻]?' +
  ')$',
)

// Space-separated volume tail without a trailing edition paren (e.g. `諸士系譜　巻之59　と之部2`).
const SPACE_VOLUME_SPLIT = new RegExp(
  '^(?<book>.+?)[\\s　]+(?<volume>' +
    '(?:卷|巻|第[一二三四五六七八九十百千\\d]+|[子丑寅卯辰巳午未申酉戌亥]集).*|' +
    '[上中下][冊册卷巻]?|' +
    '[^\\s　]*[０-９\\d]+$' +
  ')$',
)

// Generic key prefixes that do NOT identify a single edition (multiple distinct works share them).
const GENERIC_PREFIXES = new Set(['hl', 'hk', 'hng', 'codh', 'ws', 'ndl', 'nlk', 'eap140', 'khs', 'dunhuang'])

/**
 * Split balanced trailing full-width parentheses `HEAD（INNER）` -> `{ head, inner }`,
 * handling nested `（…）` inside `INNER` (e.g. `清康熙五年（1666）刊本（十二冊），…`)
 * as well as an unclosed trailing `HEAD（INNER` (even if `INNER` ends with a closed inner pair).
 */
export function splitTrailingParens(text) {
  let depth = 0
  let openAt = -1
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '（') {
      if (depth === 0) openAt = i
      depth += 1
    } else if (ch === '）' && depth > 0) {
      depth -= 1
      if (depth === 0 && i < text.length - 1) openAt = -1
    }
  }
  if (openAt <= 0) return null
  if (depth === 0 && text.endsWith('）')) {
    const head = text.slice(0, openAt).trim()
    const inner = text.slice(openAt + 1, -1).trim()
    return head && inner ? { head, inner } : null
  }
  if (depth > 0) {
    const head = text.slice(0, openAt).trim()
    const inner = text.slice(openAt + 1).trim()
    return head && inner ? { head, inner } : null
  }
  return null
}

/**
 * Split mid-title balanced `BOOK（VERSION）VOLUME` (e.g. `類聚名義抄（観智院本）仏上`).
 */
export function splitMidParens(text) {
  const open = text.indexOf('（')
  if (open <= 0) return null
  let depth = 0
  for (let i = open; i < text.length; i -= -1) {
    const ch = text[i]
    if (ch === '（') depth += 1
    else if (ch === '）') {
      depth -= 1
      if (depth === 0) {
        const book = text.slice(0, open).trim()
        const version = text.slice(open + 1, i).trim()
        const volume = text.slice(i + 1).trim()
        if (book && version && volume) return { book, version, volume }
        return null
      }
    }
  }
  return null
}

/**
 * Split a `head` (before trailing edition parens) into `{ book, volume }`.
 */
function splitHeadVolume(head) {
  const match = VOLUME_SPLIT.exec(head)
  if (match?.groups?.book && match.groups.volume) {
    return { book: match.groups.book.trim(), volume: match.groups.volume.trim() }
  }
  // Pattern like `雅余 雅余１` (work name repeated with volume digit).
  const spaceMatch = /^(.+?)[\s　]+(.+)$/.exec(head)
  if (spaceMatch) {
    const [, first, rest] = spaceMatch
    if (rest.startsWith(first) && /[０-９\d一二三四五六七八九十上中下]$/.test(rest)) {
      return { book: first.trim(), volume: rest.trim() }
    }
  }
  return { book: head, volume: '' }
}

/** Extract an edition-specific key prefix (e.g. `guangyun-naj` from `guangyun-naj:1`), or `''`. */
function editionPrefix(id) {
  if (!id || typeof id !== 'string') return ''
  const colon = id.indexOf(':')
  if (colon <= 0) return ''
  const prefix = id.slice(0, colon)
  return GENERIC_PREFIXES.has(prefix) ? '' : prefix
}

/**
 * Parse a single book/work entry into `{ book, version, versionKey, volume }`.
 */
export function parseBookEntry(item) {
  const raw = String(item?.title || item?.id || '').trim()
  const prefix = editionPrefix(item?.id)

  const trailing = splitTrailingParens(raw)
  if (trailing) {
    const { book, volume } = splitHeadVolume(trailing.head)
    return {
      book,
      version: trailing.inner,
      versionKey: prefix || trailing.inner,
      volume: volume || trailing.head,
    }
  }

  const mid = splitMidParens(raw)
  if (mid) {
    return {
      book: mid.book,
      version: mid.version,
      versionKey: prefix ? `${prefix}:${mid.version}` : mid.version,
      volume: mid.volume,
    }
  }

  const volMatch = VOLUME_SPLIT.exec(raw)
  if (volMatch?.groups?.book && volMatch.groups.volume) {
    return {
      book: volMatch.groups.book.trim(),
      version: '',
      versionKey: prefix || '',
      volume: volMatch.groups.volume.trim(),
    }
  }

  const spaced = SPACE_VOLUME_SPLIT.exec(raw)
  if (spaced?.groups?.book && spaced.groups.volume) {
    return {
      book: spaced.groups.book.trim(),
      version: '',
      versionKey: prefix || '',
      volume: spaced.groups.volume.trim(),
    }
  }

  return { book: raw, version: '', versionKey: prefix || '', volume: '' }
}

const naturalCollator = new Intl.Collator('ja', { numeric: true })

/** Numeric trailing volume index for edition-scoped IDs (e.g. `guangyun-naj:4` -> `4`), else `null`. */
function numericSuffix(id) {
  if (typeof id !== 'string' || !editionPrefix(id)) return null
  const colon = id.lastIndexOf(':')
  if (colon < 0) return null
  const tail = id.slice(colon + 1)
  return /^\d+$/.test(tail) ? Number(tail) : null
}

function compareVolumes(a, b) {
  const na = numericSuffix(a.id)
  const nb = numericSuffix(b.id)
  if (na !== null && nb !== null && na !== nb) return na - nb
  return naturalCollator.compare(a.label, b.label) || naturalCollator.compare(String(a.id), String(b.id))
}

/** Pick the most frequent non-empty label among a version's volumes (handles replacement volumes). */
function majorityLabel(labels) {
  const counts = new Map()
  for (const label of labels) {
    if (!label) continue
    counts.set(label, (counts.get(label) ?? 0) + 1)
  }
  let best = ''
  let bestCount = 0
  for (const [label, n] of counts) {
    if (n > bestCount) {
      best = label
      bestCount = n
    }
  }
  return best
}

/**
 * Group a list of book/work items into `BOOK → VERSION → VOLUME` nodes.
 *
 * Each returned book node has:
 * `{ key, title, count, pageCount, boxCount, volumeCount, standalone, versions }`
 * Each version node has:
 * `{ key, label, count, pageCount, boxCount, volumes }`
 * Each volume node has:
 * `{ id, label, count, item }`
 *
 * Ordering of books follows the input order (or optional `sortBooks` comparator);
 * volumes inside each version are sorted naturally by volume label / id.
 */
export function groupBookHierarchy(items, { countOf = x => x.count ?? x.total ?? x.box_count ?? 0, sortBooks = null } = {}) {
  const bookMap = new Map()

  for (const item of items) {
    const parsed = parseBookEntry(item)
    const count = Number(countOf(item) ?? 0)
    const pages = Number(item.page_count ?? 0)
    const boxes = Number(item.box_count ?? count)

    const isUngrouped = !parsed.version && !parsed.volume
    const corpus = itemCorpus(item)
    const bookKey = isUngrouped
      ? `${parsed.book}::${item.id}`
      : (corpus ? `corpus:${corpus.key}::${parsed.book}` : parsed.book)

    let bookNode = bookMap.get(bookKey)
    if (!bookNode) {
      bookNode = {
        key: bookKey,
        title: parsed.book,
        count: 0,
        pageCount: 0,
        boxCount: 0,
        reviewed: 0,
        left: 0,
        volumeCount: 0,
        versionMap: new Map(),
      }
      bookMap.set(bookKey, bookNode)
    }
    const progress = workProgress(item)
    bookNode.count += count
    bookNode.pageCount += pages
    bookNode.boxCount += boxes
    bookNode.reviewed += progress.reviewed
    bookNode.left += progress.left
    bookNode.volumeCount += 1

    const vKey = parsed.versionKey || parsed.version || ''
    let verNode = bookNode.versionMap.get(vKey)
    if (!verNode) {
      verNode = {
        key: `${parsed.book}::${vKey}`,
        rawKey: vKey,
        labels: [],
        count: 0,
        pageCount: 0,
        boxCount: 0,
        reviewed: 0,
        left: 0,
        volumes: [],
      }
      bookNode.versionMap.set(vKey, verNode)
    }
    if (parsed.version) verNode.labels.push(parsed.version)
    verNode.count += count
    verNode.pageCount += pages
    verNode.boxCount += boxes
    verNode.reviewed += progress.reviewed
    verNode.left += progress.left
    verNode.volumes.push({
      id: item.id,
      label: parsed.volume || item.title || item.id,
      count,
      item,
    })
  }

  // Track which prefixes map exclusively to a single version node so `prefix:*` never overmatches
  // when multiple mid-title editions share one ID prefix.
  const prefixOwners = new Map()
  for (const bookNode of bookMap.values()) {
    for (const verNode of bookNode.versionMap.values()) {
      const owner = `${bookNode.key}::${verNode.rawKey}`
      for (const vol of verNode.volumes) {
        const prefix = editionPrefix(vol.id)
        if (!prefix) continue
        let set = prefixOwners.get(prefix)
        if (!set) { set = new Set(); prefixOwners.set(prefix, set) }
        set.add(owner)
      }
    }
  }
  const uniquePrefixes = new Set([...prefixOwners.entries()].filter(([, owners]) => owners.size === 1).map(([p]) => p))

  const books = []
  for (const bookNode of bookMap.values()) {
    const versions = []
    for (const verNode of bookNode.versionMap.values()) {
      verNode.volumes.sort(compareVolumes)
      // Disambiguate duplicate volume labels (e.g. 正字通 子集 #1/#2/#3) when they share one version.
      const labelCounts = new Map()
      for (const vol of verNode.volumes) {
        labelCounts.set(vol.label, (labelCounts.get(vol.label) ?? 0) + 1)
      }
      const volumes = verNode.volumes.map((vol, idx) => {
        if ((labelCounts.get(vol.label) ?? 0) <= 1) return vol
        const suffix = numericSuffix(vol.id)
        return { ...vol, label: `${vol.label} (${suffix ?? idx + 1})` }
      })
      const versionNode = {
        key: verNode.key,
        label: majorityLabel(verNode.labels),
        count: verNode.count,
        pageCount: verNode.pageCount,
        boxCount: verNode.boxCount,
        reviewed: verNode.reviewed,
        left: verNode.left,
        volumes,
        filterKey: null,
      }
      versionNode.filterKey = versionFilterKey(versionNode, uniquePrefixes)
      versions.push(versionNode)
    }
    versions.sort((a, b) => b.count - a.count || naturalCollator.compare(a.label, b.label))
    const bookOut = {
      key: bookNode.key,
      title: bookNode.title,
      count: bookNode.count,
      pageCount: bookNode.pageCount,
      boxCount: bookNode.boxCount,
      reviewed: bookNode.reviewed,
      left: bookNode.left,
      volumeCount: bookNode.volumeCount,
      standalone: versions.length === 1 && versions[0].volumes.length === 1,
      versions,
      filterKey: null,
    }
    bookOut.filterKey = bookFilterKey(bookOut, uniquePrefixes)
    books.push(bookOut)
  }

  if (sortBooks) books.sort(sortBooks)
  return books
}

/** Build an exact `/atlas?document=` filter key covering all volumes of one edition, or `null`. */
export function versionFilterKey(ver, uniquePrefixes = null) {
  const vols = ver?.volumes ?? []
  if (!vols.length) return null
  if (vols.length === 1) return vols[0].id
  const prefixes = new Set(vols.map(v => editionPrefix(v.id)))
  if (prefixes.size === 1) {
    const [prefix] = prefixes
    if (prefix && (!uniquePrefixes || uniquePrefixes.has(prefix))) return `${prefix}:*`
  }
  if (vols.length <= 16) {
    const joined = vols.map(v => v.id).join(',')
    if (joined.length <= 900) return joined
  }
  return null
}

/** Build an exact `/atlas?document=` filter key covering all volumes of a book (across all editions), or `null`. */
export function bookFilterKey(book, uniquePrefixes = null) {
  if (!book?.versions?.length) return null
  if (book.standalone) return book.versions[0].volumes[0]?.id ?? null
  const verKeys = book.versions.map(v => v.filterKey ?? versionFilterKey(v, uniquePrefixes))
  if (verKeys.every(Boolean)) {
    const tokens = [...new Set(verKeys.flatMap(k => k.split(',')))]
    const joined = tokens.join(',')
    if (tokens.length <= 32 && joined.length <= 900) return joined
  }
  return null
}

/**
 * How far review of one work has come, from the per-state counts a gallery summary gives each work:
 * crops reviewed (confirmed, reported or marked hard) and crops still left (pending, seen or skipped).
 */
export function workProgress(item) {
  if (typeof item?.reviewed === 'number' && typeof item?.left === 'number') {
    return { reviewed: item.reviewed, left: item.left }
  }
  const n = key => Number(item?.[key] ?? 0)
  return { reviewed: n('checked') + n('flagged') + n('hard'), left: n('pending') + n('seen') + n('skipped') }
}

/** Whether every crop of a work has been reviewed. */
export function workReviewed(item) {
  const { reviewed, left } = workProgress(item)
  return reviewed > 0 && left === 0
}

/** Resolve the matching book or edition node for a filter `value`, or `null`. */
export function findWorkNode(genres, value) {
  if (!value) return null
  for (const genre of genres) {
    for (const book of genre.books) {
      if (book.filterKey === value) return book
      for (const ver of book.versions) {
        if (ver.filterKey === value) return ver
      }
    }
  }
  return null
}

/** The volumes before and after volume `value` within its edition, as `{ prev, next }` items or `null`s. */
export function neighbourVolumes(genres, value) {
  if (value) {
    for (const genre of genres) {
      for (const book of genre.books) {
        for (const ver of book.versions) {
          const at = ver.volumes.findIndex(vol => vol.id === value)
          if (at >= 0) return { prev: ver.volumes[at - 1]?.item ?? null, next: ver.volumes[at + 1]?.item ?? null }
        }
      }
    }
  }
  return { prev: null, next: null }
}

/** The next unfinished volume after `value` within the same edition (`left > 0`), or `null`. */
export function nextUnfinishedVolume(genres, value) {
  if (value) {
    for (const genre of genres) {
      for (const book of genre.books) {
        for (const ver of book.versions) {
          const at = ver.volumes.findIndex(vol => vol.id === value)
          if (at >= 0) {
            for (let i = at + 1; i < ver.volumes.length; i++) {
              const item = ver.volumes[i].item
              if (workProgress(item).left > 0) return item
            }
            return null
          }
        }
      }
    }
  }
  return null
}

/** Resolve a readable label for a book-level or edition-level filter `value`, or `null`. */
export function findWorkLabel(genres, value) {
  if (!value) return null
  for (const genre of genres) {
    for (const book of genre.books) {
      if (book.filterKey === value) return book.title
      for (const ver of book.versions) {
        if (ver.filterKey === value) return ver.label ? `${book.title}（${ver.label}）` : book.title
      }
    }
  }
  return null
}

/** Canonical genre order matching `roadmap.js` `STAGES`, followed by `other`. */
export const GENRE_ORDER = [...STAGES.map(stage => stage.key), 'other']

/** i18n key for a genre heading (reuses `roadmap.stage.*` for roadmap genres). */
export const genreLabelKey = key => key === 'other' ? 'books.genre.other' : `roadmap.stage.${key}`

// Build source-key, title, roadmap-work, and corpus-provenance lookup tables directly from `roadmap.js` STAGES.
const ROADMAP_SOURCE_TO_GENRE = new Map()
const ROADMAP_TITLE_TO_GENRE = new Map()
const ROADMAP_SOURCE_TO_WORK = new Map()
const ROADMAP_TITLE_TO_WORK = new Map()
const CORPUS_BY_SOURCE = new Map()
const CORPUS_ORDER = []
for (const stage of STAGES) {
  for (const work of stage.works) {
    const workTitle = work.title?.trim() ?? ''
    if (workTitle) {
      ROADMAP_TITLE_TO_GENRE.set(workTitle, stage.key)
      ROADMAP_TITLE_TO_WORK.set(workTitle, workTitle)
    }
    let corpusMeta = null
    if (stage.key === 'corpora') {
      corpusMeta = {
        key: work.editions[0]?.source || work.title,
        title: work.title,
        lang: work.lang || 'ja',
        holder: work.editions[0]?.holder || '',
      }
      CORPUS_ORDER.push(corpusMeta.key)
    }
    for (const ed of work.editions) {
      if (ed.source) {
        ROADMAP_SOURCE_TO_GENRE.set(ed.source, stage.key)
        if (workTitle) ROADMAP_SOURCE_TO_WORK.set(ed.source, workTitle)
        if (corpusMeta) CORPUS_BY_SOURCE.set(ed.source, corpusMeta)
      }
      if (ed.book) {
        const bookTitle = ed.book.trim()
        ROADMAP_TITLE_TO_GENRE.set(bookTitle, stage.key)
        if (workTitle) ROADMAP_TITLE_TO_WORK.set(bookTitle, workTitle)
      }
    }
  }
}

// Count roadmap work title occurrences so duplicate titles (e.g. 玄應 vs 慧琳 `一切經音義`) get unique anchors.
const ROADMAP_TITLE_COUNTS = new Map()
for (const stage of STAGES) {
  for (const work of stage.works) {
    const wt = work.title?.trim() ?? ''
    if (wt) ROADMAP_TITLE_COUNTS.set(wt, (ROADMAP_TITLE_COUNTS.get(wt) ?? 0) + 1)
  }
}

/** Stable unique HTML anchor ID for a roadmap work row (appends `by` when two works share a title). */
export function roadmapWorkAnchor(title, by = '') {
  const cleanTitle = String(title ?? '').trim()
  const base = 'work-' + cleanTitle.replace(/\s+/g, '-')
  if (by && (ROADMAP_TITLE_COUNTS.get(cleanTitle) ?? 0) > 1) {
    return `${base}-${String(by).trim().replace(/\s+/g, '-')}`
  }
  return base
}

/** Resolve the matching `roadmap.js` work title for a grouped book node, or `null`. */
export function classifyRoadmapWork(bookNode) {
  for (const ver of bookNode.versions) {
    for (const vol of ver.volumes) {
      const id = String(vol.id ?? '')
      if (ROADMAP_SOURCE_TO_WORK.has(id)) return ROADMAP_SOURCE_TO_WORK.get(id)
      const colon = id.indexOf(':')
      if (colon > 0) {
        const prefix = id.slice(0, colon)
        if (ROADMAP_SOURCE_TO_WORK.has(prefix)) return ROADMAP_SOURCE_TO_WORK.get(prefix)
      }
    }
  }
  const title = String(bookNode.title ?? '').trim()
  return ROADMAP_TITLE_TO_WORK.get(title) ?? null
}

/** Resolve which roadmap corpus a book belongs to (e.g. `みんなで翻刻`, `CODH`, `HNG`), or `null`. */
export function classifyBookCorpus(bookNode) {
  for (const ver of bookNode.versions) {
    for (const vol of ver.volumes) {
      const id = String(vol.id ?? '')
      if (CORPUS_BY_SOURCE.has(id)) return CORPUS_BY_SOURCE.get(id)
      const colon = id.indexOf(':')
      if (colon > 0) {
        const prefix = id.slice(0, colon)
        if (CORPUS_BY_SOURCE.has(prefix)) return CORPUS_BY_SOURCE.get(prefix)
      }
    }
  }
  return null
}

/** Resolve corpus metadata for a single raw item (for instant search by corpus name). */
export function itemCorpus(item) {
  const id = String(item?.id ?? '')
  if (CORPUS_BY_SOURCE.has(id)) return CORPUS_BY_SOURCE.get(id)
  const colon = id.indexOf(':')
  if (colon > 0) {
    const prefix = id.slice(0, colon)
    if (CORPUS_BY_SOURCE.has(prefix)) return CORPUS_BY_SOURCE.get(prefix)
  }
  return null
}

/** Client-side search matcher across title, id, shelfmark, holder, corpus name, and dates. */
export function bookMatchesQuery(item, query) {
  const words = foldCjkForSearch(query).trim().split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const corpus = itemCorpus(item)
  const haystacks = [
    item?.title,
    item?.id,
    item?.shelfmark,
    item?.holder,
    corpus?.title,
    corpus?.holder,
    ...(Array.isArray(item?.genre) ? item.genre : []),
    ...Object.values(item?.dating ?? {}).flatMap(d => [d?.text, d?.label]),
  ].filter(Boolean).map(v => foldCjkForSearch(v))
  return words.every(word => haystacks.some(h => h.includes(word)))
}

const GENRE_TAG_MAP = new Map([
  ['dictionaries', 'dictionaries'], ['dictionary', 'dictionaries'], ['lexicon', 'dictionaries'], ['rhyme', 'dictionaries'], ['rhymes', 'dictionaries'],
  ['glossaries', 'glossaries'], ['glossary', 'glossaries'], ['soundglosses', 'glossaries'], ['sound-glosses', 'glossaries'],
  ['vulgarforms', 'vulgarForms'], ['vulgar-forms', 'vulgarForms'], ['simplified', 'vulgarForms'],
  ['calligraphy', 'calligraphy'], ['stele', 'calligraphy'], ['inscription', 'calligraphy'],
  ['collections', 'collections'], ['collection', 'collections'], ['literature', 'collections'],
  ['anthologies', 'anthologies'], ['anthology', 'anthologies'],
  ['criticism', 'criticism'], ['poetics', 'criticism'],
  ['miscellanies', 'miscellanies'], ['miscellany', 'miscellanies'],
  ['medicine', 'medicine'], ['agriculture', 'agriculture'], ['astronomy', 'astronomy'], ['calendar', 'astronomy'],
  ['mathematics', 'mathematics'], ['engineering', 'engineering'], ['crafts', 'engineering'],
  ['technical', 'technical'], ['science', 'technical'],
  ['classics', 'classics'], ['classic', 'classics'], ['jing', 'classics'],
  ['histories', 'histories'], ['history', 'histories'], ['zhengshi', 'histories'],
  ['annals', 'annals'], ['chronicle', 'annals'], ['chronicles', 'annals'],
  ['otherhistories', 'otherHistories'], ['other-histories', 'otherHistories'],
  ['geography', 'geography'], ['gazetteers', 'gazetteers'], ['gazetteer', 'gazetteers'],
  ['institutions', 'institutions'],
])

/**
 * Resolve a book node's roadmap genre key (`dictionaries`, `glossaries`, `vulgarForms`, `calligraphy`,
 * `collections`, `anthologies`, `criticism`, `miscellanies`, `medicine`, `agriculture`, `astronomy`,
 * `mathematics`, `engineering`, `technical`, `classics`, `histories`, `annals`, `otherHistories`,
 * `geography`, `gazetteers`, `institutions`, or `other`).
 */
export function classifyBookGenre(bookNode) {
  // 1. Exact or prefix match against roadmap `edition.source` keys.
  for (const ver of bookNode.versions) {
    for (const vol of ver.volumes) {
      const id = String(vol.id ?? '')
      if (ROADMAP_SOURCE_TO_GENRE.has(id)) return ROADMAP_SOURCE_TO_GENRE.get(id)
      const colon = id.indexOf(':')
      if (colon > 0) {
        const prefix = id.slice(0, colon)
        if (ROADMAP_SOURCE_TO_GENRE.has(prefix)) return ROADMAP_SOURCE_TO_GENRE.get(prefix)
      }
    }
  }
  // 2. Match book title against roadmap work titles / `edition.book`.
  const title = String(bookNode.title ?? '').trim()
  if (ROADMAP_TITLE_TO_GENRE.has(title)) return ROADMAP_TITLE_TO_GENRE.get(title)
  // 3. Explicit `genre` metadata tags on any volume item.
  for (const ver of bookNode.versions) {
    for (const vol of ver.volumes) {
      const tags = Array.isArray(vol.item?.genre) ? vol.item.genre : []
      for (const rawTag of tags) {
        const mapped = GENRE_TAG_MAP.get(String(rawTag).trim().toLowerCase())
        if (mapped) return mapped
      }
    }
  }
  return 'other'
}

/**
 * Group items into `GENRE → BOOK → VERSION → VOLUME` nodes ordered by `GENRE_ORDER`.
 * Empty genres are omitted.
 */
export function groupGenreHierarchy(items, options = {}) {
  const books = groupBookHierarchy(items, options)
  const byGenre = new Map()

  for (const book of books) {
    const key = classifyBookGenre(book)
    const corpus = classifyBookCorpus(book)
    const roadmapTitle = classifyRoadmapWork(book)
    const enrichedBook = { ...book, corpus: corpus ?? null, roadmapTitle }
    let group = byGenre.get(key)
    if (!group) {
      group = {
        key,
        count: 0,
        pageCount: 0,
        boxCount: 0,
        bookCount: 0,
        volumeCount: 0,
        books: [],
        corpora: null,
      }
      byGenre.set(key, group)
    }
    group.count += enrichedBook.count
    group.pageCount += enrichedBook.pageCount
    group.boxCount += enrichedBook.boxCount
    group.bookCount += 1
    group.volumeCount += enrichedBook.volumeCount
    group.books.push(enrichedBook)
  }

  // Sub-group `corpora` by source corpus so users can tell which dataset each book comes from.
  const corporaGenre = byGenre.get('corpora')
  if (corporaGenre) {
    const byCorpus = new Map()
    for (const book of corporaGenre.books) {
      const meta = book.corpus ?? { key: 'other', title: '', lang: undefined, holder: '' }
      let cGroup = byCorpus.get(meta.key)
      if (!cGroup) {
        cGroup = {
          key: meta.key,
          title: meta.title,
          lang: meta.lang,
          holder: meta.holder,
          count: 0,
          pageCount: 0,
          boxCount: 0,
          bookCount: 0,
          volumeCount: 0,
          books: [],
        }
        byCorpus.set(meta.key, cGroup)
      }
      cGroup.count += book.count
      cGroup.pageCount += book.pageCount
      cGroup.boxCount += book.boxCount
      cGroup.bookCount += 1
      cGroup.volumeCount += book.volumeCount
      cGroup.books.push(book)
    }
    corporaGenre.corpora = [...byCorpus.values()].sort((a, b) => {
      if (a.key === 'other') return 1
      if (b.key === 'other') return -1
      return b.count - a.count || (CORPUS_ORDER.indexOf(a.key) - CORPUS_ORDER.indexOf(b.key))
    })
  }

  return GENRE_ORDER.filter(key => byGenre.has(key)).map(key => byGenre.get(key))
}
