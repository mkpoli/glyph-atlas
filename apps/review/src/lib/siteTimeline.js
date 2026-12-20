// Attested project milestones of Glyph Atlas, verified against git history and public PRs, and the
// arithmetic the /timeline page draws its growth chart and corpus ranking with.
// Categories: 'corpora' (data & cutting), 'site' (web & tools), 'community' (chat & bridges).
// `major` marks a founding or turning point, set larger in the chronicle and named first on the chart.

import { STAGES } from './roadmap.js'

export const FOUNDED = '2026-09-11'
export const TIMELINE_CATEGORIES = ['all', 'corpora', 'site', 'community']

/** @typedef {{ id: string, date: string, category: 'corpora' | 'site' | 'community', major?: boolean, ref?: string, href?: string, route?: string }} SiteMilestone */

/** @type {SiteMilestone[]} */
export const MILESTONES = [
  { id: 'founded', date: FOUNDED, category: 'site', major: true, ref: '262a668ee', href: 'https://github.com/mkpoli/glyph-atlas/commit/262a668ee' },
  { id: 'ainu_cutting', date: '2026-09-13', category: 'corpora', major: true, ref: 'e1a4257e3', href: 'https://github.com/mkpoli/glyph-atlas/commit/e1a4257e3' },
  { id: 'hng_import', date: '2026-09-25', category: 'corpora', ref: '6165216e1', href: 'https://github.com/mkpoli/glyph-atlas/commit/6165216e1' },
  { id: 'web_launch', date: '2026-09-26', category: 'site', major: true, ref: '8a4204f9e', href: 'https://github.com/mkpoli/glyph-atlas/commit/8a4204f9e', route: '/' },
  { id: 'accounts_krm', date: '2026-10-01', category: 'site', ref: '0c313d25e', href: 'https://github.com/mkpoli/glyph-atlas/commit/0c313d25e', route: '/account' },
  { id: 'visual_search', date: '2026-10-03', category: 'site', ref: '7e10c3c18', href: 'https://github.com/mkpoli/glyph-atlas/commit/7e10c3c18' },
  { id: 'reviews_1000', date: '2026-10-04', category: 'community', route: '/ranking' },
  { id: 'chat_bridges', date: '2026-10-25', category: 'community', major: true, ref: '3b02453e6', href: 'https://github.com/mkpoli/glyph-atlas/commit/3b02453e6', route: '/contact' },
  { id: 'qq_mirror', date: '2026-11-01', category: 'community', ref: '04b49bc12', href: 'https://github.com/mkpoli/glyph-atlas/commit/04b49bc12', route: '/contact' },
  { id: 'ids_workshop', date: '2026-11-07', category: 'community', ref: '15a319027', href: 'https://github.com/mkpoli/glyph-atlas/commit/15a319027' },
  { id: 'tangut_tongyin', date: '2026-11-16', category: 'corpora', ref: '1b9e61c1a', href: 'https://github.com/mkpoli/glyph-atlas/commit/1b9e61c1a' },
  { id: 'fish_bot', date: '2026-11-17', category: 'community', ref: '1ccfe4971', href: 'https://github.com/mkpoli/glyph-atlas/commit/1ccfe4971' },
  { id: 'roadmap_guangyun', date: '2026-11-20', category: 'corpora', ref: '32b954eb3', href: 'https://github.com/mkpoli/glyph-atlas/commit/32b954eb3', route: '/roadmap' },
  { id: 'accounts_50', date: '2026-11-25', category: 'community', route: '/ranking' },
  { id: 'dictionary_wave', date: '2026-12-02', category: 'corpora', major: true, ref: '#1443', href: 'https://github.com/mkpoli/glyph-atlas/pull/1443', route: '/roadmap' },
  { id: 'gamification', date: '2026-12-03', category: 'site', ref: '#1501', href: 'https://github.com/mkpoli/glyph-atlas/pull/1501', route: '/ranking' },
  { id: 'reviews_5000', date: '2026-12-04', category: 'community', route: '/ranking' },
  { id: 'roadmap_iiif', date: '2026-12-05', category: 'community', ref: '#1604', href: 'https://github.com/mkpoli/glyph-atlas/pull/1604', route: '/roadmap' },
  { id: 'publications_100', date: '2026-12-06', category: 'corpora', major: true, route: '/roadmap' },
  { id: 'stemma_launch', date: '2026-12-07', category: 'site', major: true, ref: '#1790', href: 'https://github.com/mkpoli/glyph-atlas/pull/1790', route: '/stemma' },
  { id: 'atlas_exports', date: '2026-12-08', category: 'corpora', ref: '#1813', href: 'https://github.com/mkpoli/glyph-atlas/pull/1813', route: '/datasets' },
  { id: 'live_page_cutting', date: '2026-12-09', category: 'site', ref: '#1802', href: 'https://github.com/mkpoli/glyph-atlas/pull/1802', route: '/books' },
  { id: 'public_release_x', date: '2026-12-09', category: 'community', major: true, ref: 'X', href: 'https://x.com/mkpoli/status/2130578996866019580', route: '/' },
  { id: 'accounts_100', date: '2026-12-10', category: 'community', route: '/ranking' },
  { id: 'reviews_10000', date: '2026-12-12', category: 'community', route: '/ranking' },
  { id: 'changelog_launch', date: '2026-12-15', category: 'site', ref: '#2198', href: 'https://github.com/mkpoli/glyph-atlas/pull/2198', route: '/changelog' },
  { id: 'rare_irg_nom', date: '2026-12-15', category: 'corpora', ref: '#2386', href: 'https://github.com/mkpoli/glyph-atlas/pull/2386', route: '/' },
  { id: 'api_v1', date: '2026-12-17', category: 'site', ref: '#2525', href: 'https://github.com/mkpoli/glyph-atlas/pull/2525', route: '/graphemes' },
  { id: 'publications_200', date: '2026-12-17', category: 'corpora', major: true, route: '/roadmap' },
  { id: 'blog_launch', date: '2026-12-18', category: 'community', major: true, ref: '#2703', href: 'https://github.com/mkpoli/glyph-atlas/pull/2703', route: '/blog' },
  { id: 'crops_5m', date: '2026-12-20', category: 'corpora', major: true, route: '/' },
  { id: 'chronicle_collation', date: '2026-12-20', category: 'site', major: true, ref: '#3019', href: 'https://github.com/mkpoli/glyph-atlas/pull/3019', route: '/about' },
  { id: 'day_100', date: '2026-12-20', category: 'community', major: true, route: '/about' },
]

const DAY = 864e5

/** A `YYYY-MM-DD` day as a count of days, and back. Days are UTC, as the API groups them. */
export const dayNumber = day => Math.round(Date.parse(`${day}T00:00:00Z`) / DAY)
export const dayOf = n => new Date(n * DAY).toISOString().slice(0, 10)

/** Milestones under their months, in the order given: `[{ key: '2026-09', items }]`. */
export function monthGroups(items) {
  const groups = []
  for (const item of items) {
    const key = item.date.slice(0, 7)
    if (groups.at(-1)?.key !== key) groups.push({ key, items: [] })
    groups.at(-1).items.push(item)
  }
  return groups
}

/**
 * A cumulative series with one point for every day from its first record to `until` (or its last
 * record, whichever is later): the running total at the end of the day and what that day added.
 * @param {{ day: string, value: number, delta: number }[]} points
 */
export function dailySeries(points, until = null) {
  const rows = points.filter(point => point?.day && Number.isFinite(point.value)).sort((a, b) => a.day.localeCompare(b.day))
  if (!rows.length) return []
  const first = dayNumber(rows[0].day)
  const last = Math.max(dayNumber(rows.at(-1).day), until ? dayNumber(until) : first)
  const series = []
  let at = 0, value = 0
  for (let n = first; n <= last; n++) {
    let delta = 0
    for (; at < rows.length && dayNumber(rows[at].day) === n; at++) {
      delta += Number.isFinite(rows[at].delta) ? rows[at].delta : 0
      value = rows[at].value
    }
    series.push({ day: dayOf(n), n, value, delta })
  }
  return series
}

/** A count axis from zero: whole-number steps of 1, 2, 2.5 or 5 by a power of ten, covering `most`. */
export function niceScale(most, intervals = 4) {
  const top = Math.max(1, most)
  const raw = top / intervals
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = raw <= 1 ? 1 : [1, 2, 2.5, 5, 10].map(m => m * magnitude).find(s => s >= raw && Number.isInteger(s))
  const count = Math.ceil(top / step)
  return { max: count * step, ticks: Array.from({ length: count + 1 }, (_, i) => i * step) }
}

/**
 * The days a date axis labels: both ends, then month starts, then mid-months and quarter-months,
 * each kept only where its label stands `gap` pixels clear of those already chosen.
 */
export function axisDays(first, last, width, gap = 76) {
  const span = Math.max(1, last - first)
  const x = n => (n - first) / span * width
  const kept = [first, last]
  for (const date of [1, 15, 8, 22]) {
    for (let n = first + 1; n < last; n++) {
      if (new Date(n * DAY).getUTCDate() === date && kept.every(other => Math.abs(x(other) - x(n)) >= gap)) kept.push(n)
    }
  }
  return kept.sort((a, b) => a - b)
}

/**
 * Places the chart's milestone labels in `lanes` rows above the plot (lane 0 highest), each beside the
 * stem that drops from it to its point on the curve. Major milestones are placed first. A label goes
 * where it hangs over the fewest other milestones' points, then nearest the curve; one that would run
 * over another label or stand on another's stem is left out.
 * @param {{ id: string, x: number, width: number, major?: boolean }[]} flags
 * @returns {Map<string, { lane: number, side: 'right' | 'left', from: number, to: number }>}
 */
export function layoutFlags(flags, { lanes, min, max, pad = 6, gap = 10 }) {
  const placed = []
  const order = [...flags].sort((a, b) => Number(Boolean(b.major)) - Number(Boolean(a.major)) || a.x - b.x)
  for (const flag of order) {
    const options = []
    for (let lane = lanes - 1; lane >= 0; lane--) {
      for (const side of ['right', 'left']) {
        const from = side === 'right' ? flag.x + pad : flag.x - pad - flag.width
        const to = from + flag.width
        if (from < min || to > max) continue
        const clash = placed.some(other =>
          (other.lane === lane && from < other.to + gap && to > other.from - gap)
          || (other.lane < lane && other.x > from - 4 && other.x < to + 4)
          || (other.lane > lane && flag.x > other.from - 4 && flag.x < other.to + 4))
        if (clash) continue
        const over = flags.filter(other => other.id !== flag.id && other.x > from - 4 && other.x < to + 4).length
        options.push({ id: flag.id, x: flag.x, lane, side, from, to, over })
      }
    }
    // The sort is stable, so equal options keep the order they were tried in.
    const best = options.sort((a, b) => a.over - b.over)[0]
    if (best) placed.push(best)
  }
  return new Map(placed.map(({ id, x: _x, over: _over, ...place }) => [id, place]))
}

/**
 * The roadmap's name for each published source key: the work's title, the edition statement and its
 * holder, as their catalogues give them. A key the roadmap does not list has no entry.
 * @returns {Map<string, { title: string, lang: string, edition?: string, holder?: string }>}
 */
export function corpusIndex(stages = STAGES) {
  const index = new Map()
  for (const stage of stages) {
    for (const work of stage.works) {
      const lang = work.lang ?? 'zh-Hant'
      for (const edition of work.editions) {
        if (!edition.source) continue
        index.set(edition.source, { title: work.title, lang, edition: edition.edition, holder: edition.holder || undefined })
        // A source named down to one book (`prefix:book`) also names its prefix, by the work alone.
        const prefix = edition.source.split(':')[0]
        if (prefix !== edition.source && !index.has(prefix)) index.set(prefix, { title: work.title, lang })
      }
    }
  }
  return index
}

/**
 * The largest corpora with their share of all published crops, and the remainder as one last row.
 * @param {{ key: string, crops: number, pages: number, books: number }[]} corpora sorted by crops, largest first
 */
export function corpusRanking(corpora, totalCrops, sourceCount, limit = 8) {
  const top = corpora.slice(0, limit)
  const total = Math.max(totalCrops, top.reduce((sum, corpus) => sum + corpus.crops, 0), 1)
  const most = Math.max(1, top[0]?.crops ?? 1)
  const rows = top.map((corpus, i) => ({ ...corpus, rank: i + 1, share: corpus.crops / total, width: corpus.crops / most }))
  const restCrops = total - top.reduce((sum, corpus) => sum + corpus.crops, 0)
  const restCount = Math.max(0, sourceCount - top.length)
  const rest = restCount > 0 && restCrops > 0 ? { count: restCount, crops: restCrops, share: restCrops / total, width: Math.min(1, restCrops / most) } : null
  return { rows, rest }
}
