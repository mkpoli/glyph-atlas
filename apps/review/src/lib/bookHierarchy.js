/**
 * Group flat volume/copy entries into a 3-level BOOK → VERSION → VOLUME hierarchy.
 *
 * Works across both `/books` (`page_count`, `box_count`) and `Explore`'s `WorkFilter`
 * (`count` / `total`), without requiring backend schema changes:
 * - Trailing balanced `（…）` carries the edition/version label (e.g. `廣韻卷一　上平聲（宋乾道五年刻本，…）`).
 * - Mid-title `（…）` followed by a volume label splits directly (e.g. `類聚名義抄（観智院本）仏上`).
 * - Volumes sharing a document key prefix (e.g. `guangyun-jusong:1..5`) merge under one VERSION
 *   even when one replacement volume has a distinct printing note (`元刻配補本`).
 * - Standalone single-volume books stay 1-level leaves (`standalone: true`).
 */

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
const GENERIC_PREFIXES = new Set(['hl', 'hk', 'hng', 'codh', 'ws', 'ndl', 'nlk', 'eap140', 'khs'])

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
    const bookKey = isUngrouped ? `${parsed.book}::${item.id}` : parsed.book

    let bookNode = bookMap.get(bookKey)
    if (!bookNode) {
      bookNode = {
        key: bookKey,
        title: parsed.book,
        count: 0,
        pageCount: 0,
        boxCount: 0,
        volumeCount: 0,
        versionMap: new Map(),
      }
      bookMap.set(bookKey, bookNode)
    }
    bookNode.count += count
    bookNode.pageCount += pages
    bookNode.boxCount += boxes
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
        volumes: [],
      }
      bookNode.versionMap.set(vKey, verNode)
    }
    if (parsed.version) verNode.labels.push(parsed.version)
    verNode.count += count
    verNode.pageCount += pages
    verNode.boxCount += boxes
    verNode.volumes.push({
      id: item.id,
      label: parsed.volume || item.title || item.id,
      count,
      item,
    })
  }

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
      versions.push({
        key: verNode.key,
        label: majorityLabel(verNode.labels),
        count: verNode.count,
        pageCount: verNode.pageCount,
        boxCount: verNode.boxCount,
        volumes,
      })
    }
    versions.sort((a, b) => b.count - a.count || naturalCollator.compare(a.label, b.label))
    books.push({
      key: bookNode.key,
      title: bookNode.title,
      count: bookNode.count,
      pageCount: bookNode.pageCount,
      boxCount: bookNode.boxCount,
      volumeCount: bookNode.volumeCount,
      standalone: versions.length === 1 && versions[0].volumes.length === 1,
      versions,
    })
  }

  if (sortBooks) books.sort(sortBooks)
  return books
}
