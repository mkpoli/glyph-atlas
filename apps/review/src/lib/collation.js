// The collation on /stemma: two printings' headwords compared one pair at a time. A reader gives each
// pair a label by its key, marks the side that is miscarved, notes a difference of style, skips,
// undoes and moves on. The Worker keeps one answer per account and pair (`src/collation.ts`).

/** The labels, in the order and with the keys the bench used. */
export const CATEGORIES = [
  { id: 'err', key: '1' }, { id: 'wrongchar', key: '2' }, { id: 'repl', key: '3' }, { id: 'diff', key: '4' },
  { id: 'ucv', key: '5' }, { id: 'stroke', key: '6' }, { id: 'carve', key: '7' }, { id: 'none', key: '8' },
  { id: 'pair', key: '9' }, { id: 'crop', key: 'q' }, { id: 'added', key: 'w' }, { id: 'unpaired', key: 'e' },
]
export const FILTERS = ['todo', 'all', 'shift', 'shape', 'added', 'mark', 'ucv', 'style', 'done']
/** Most answers fit in fifty, the most one request carries. */
export const BATCH = 50

const LABEL_KEYS = Object.fromEntries(CATEGORIES.map(c => [c.key, c.id]))
// Pairs the machine reading did not single out: read alike, added in the later printing, or marked.
const QUIET = new Set(['shape', 'add', 'grp', 'mark'])

/** Whether an answer gives the pair a label; a skip counts, as the bench counted it. */
export const answered = answer => Boolean(answer?.label)
/** Whether an answer says nothing: no label, no style, no wrong side. */
export const isEmpty = answer => !answer || (!answer.label && !answer.style && !answer.wrong)

/** Whether a pair belongs to a filter, given the reader's answer and any pairs marked `added` on the site. */
export function inFilter(filter, item, answer, addedPairs = null) {
  switch (filter) {
    case 'all': return true
    case 'todo': return !QUIET.has(item.cls) && !answered(answer)
    case 'shift': return item.shift != null
    case 'shape': return item.cls === 'shape' && !answered(answer)
    case 'added': return item.cls === 'add' || item.cls === 'grp' || answer?.label === 'added' || Boolean(addedPairs?.has(item.id))
    case 'mark': return item.cls === 'mark' && !answered(answer)
    case 'ucv': return Boolean(item.ucv?.length) || answer?.label === 'ucv'
    case 'style': return Boolean(answer?.style)
    case 'done': return answered(answer)
    default: return false
  }
}

/** How many pairs belong to each filter tab, given the reader's answers and site-wide `added` pairs. */
export function filterCounts(items, answers, addedPairs = null) {
  const counts = Object.fromEntries(FILTERS.map(f => [f, 0]))
  for (const item of items) {
    const answer = answers?.[item.id]
    for (const f of FILTERS) {
      if (inFilter(f, item, answer, addedPairs)) counts[f] += 1
    }
  }
  return counts
}

/** What a key does: a label's id, `skip`, `style`, `wrong-c`, `wrong-z`, `undo`, `prev`, `next`, or null. */
export function keyAction(key) {
  const k = key.length === 1 ? key.toLowerCase() : key
  if (LABEL_KEYS[k]) return LABEL_KEYS[k]
  if (k === '0' || k === ' ') return 'skip'
  if (k === 's') return 'style'
  if (k === 'c' || k === 'z') return 'wrong-' + k
  if (k === 'u' || k === 'Backspace') return 'undo'
  if (k === 'ArrowLeft') return 'prev'
  if (k === 'ArrowRight') return 'next'
  return null
}

/** The answer an action leaves, from the one before it (or none) at time `at`. */
export function applyAction(prev, action, pair, at) {
  const base = { pair, label: prev?.label ?? null, style: Boolean(prev?.style), wrong: prev?.wrong ?? null, at }
  if (action === 'style') return { ...base, style: !base.style }
  if (action === 'wrong-c' || action === 'wrong-z') {
    const side = action.slice(6)
    return { ...base, wrong: base.wrong === side ? null : side }
  }
  return { ...base, label: action }
}

/** How many pairs the reader labelled, skips left out, and how many with each label. */
export function progress(answers) {
  const byLabel = {}
  let done = 0
  for (const answer of Object.values(answers)) {
    if (!answer?.label) continue
    byLabel[answer.label] = (byLabel[answer.label] ?? 0) + 1
    if (answer.label !== 'skip') done += 1
  }
  return { done, byLabel }
}

/** Two sets of answers by pair, the later answer to each pair kept; `newer` lists the pairs `local` won. */
export function mergeAnswers(server, local) {
  const merged = { ...server }, newer = []
  for (const [pair, answer] of Object.entries(local ?? {})) {
    if (!answer || typeof answer.at !== 'number') continue
    if (!merged[pair] || merged[pair].at < answer.at) { merged[pair] = answer; newer.push(pair) }
  }
  return { merged, newer }
}

const pct = value => `${(value * 100).toFixed(3)}%`
const box = value => value && value.w > 0 && value.h > 0

/**
 * The column around a head, cut from the picture `area` covers (both boxes in the page's pixels): from
 * a head above it to five below, and half a head either side. Answers the picture's place and the
 * head's outline as shares of the strip, and the strip's width over its height; null without boxes.
 */
export function stripWindow(head, area) {
  if (!box(head) || !box(area)) return null
  const x0 = Math.max(area.x, head.x - head.w * 0.5), x1 = Math.min(area.x + area.w, head.x + head.w * 1.5)
  const y0 = Math.max(area.y, head.y - head.h * 1.2), y1 = Math.min(area.y + area.h, head.y + head.h * 5.5)
  const w = x1 - x0, h = y1 - y0
  if (!(w > 0 && h > 0)) return null
  return {
    aspect: w / h,
    image: `left:${pct((area.x - x0) / w)};top:${pct((area.y - y0) / h)};width:${pct(area.w / w)};height:${pct(area.h / h)}`,
    head: `left:${pct((head.x - x0) / w)};top:${pct((head.y - y0) / h)};width:${pct(head.w / w)};height:${pct(head.h / h)}`,
  }
}

/** A head's outline on a picture of `size` (`{ width, height }`, or a box the picture covers). */
export function outline(head, size) {
  const area = size && 'width' in size ? { x: 0, y: 0, w: size.width, h: size.height } : size
  if (!box(head) || !box(area)) return null
  return `left:${pct((head.x - area.x) / area.w)};top:${pct((head.y - area.y) / area.h)};width:${pct(head.w / area.w)};height:${pct(head.h / area.h)}`
}

/**
 * Align two per-edition headword streams (`{ edition, label, heads: [[id, ch, hd, loc], ...] }`)
 * into collation items compatible with `StemmaCollation.svelte`.
 */
export function alignEditions(left, right) {
  const group = (heads) => {
    const map = new Map()
    for (let rank = 0; rank < heads.length; rank++) {
      const [id, ch, hd, loc] = heads[rank]
      const key = hd || ch
      let list = map.get(key)
      if (!list) { list = []; map.set(key, list) }
      list.push({ id, ch, loc: loc || '', rank })
    }
    return map
  }
  const lHeads = left?.heads ?? [], rHeads = right?.heads ?? []
  const lMap = group(lHeads), rMap = group(rHeads)
  const lLen = Math.max(1, lHeads.length), rLen = Math.max(1, rHeads.length)
  const canShift = lHeads.length >= 20 && rHeads.length >= 20

  const diffBoth = [], leftOnly = [], same = [], added = []
  const seen = new Set()

  for (const [key, L] of lMap) {
    seen.add(key)
    const R = rMap.get(key) ?? []
    const shared = Math.min(L.length, R.length)
    for (let i = 0; i < shared; i++) {
      const l = L[i], r = R[i]
      const sameForm = l.ch === r.ch
      const item = {
        id: `${l.id}|${r.id}`,
        cls: sameForm ? 'shape' : 'diff-char',
        cr: [l.ch], zr: [r.ch],
        cl: l.loc, zl: r.loc,
        c: [l.id], z: [r.id],
        ch: [l.ch], zh: [r.ch],
      }
      if (canShift && L.length === 1 && R.length === 1) {
        const delta = Math.round(((r.rank / rLen) - (l.rank / lLen)) * 100)
        if (Math.abs(delta) >= 5) item.shift = delta
      }
      if (sameForm) same.push(item)
      else diffBoth.push(item)
    }
    for (let i = shared; i < L.length; i++) {
      const l = L[i]
      leftOnly.push({
        id: `${l.id}|`,
        cls: 'diff-char',
        cr: [l.ch], zr: [],
        cl: l.loc, zl: '',
        c: [l.id], z: [],
        ch: [l.ch], zh: [],
      })
    }
    for (let i = shared; i < R.length; i++) {
      const r = R[i]
      added.push({
        id: `|${r.id}`,
        cls: 'add',
        cr: [], zr: [r.ch],
        cl: '', zl: r.loc,
        c: [], z: [r.id],
        ch: [], zh: [r.ch],
      })
    }
  }

  for (const [key, R] of rMap) {
    if (seen.has(key)) continue
    for (const r of R) {
      added.push({
        id: `|${r.id}`,
        cls: 'add',
        cr: [], zr: [r.ch],
        cl: '', zl: r.loc,
        c: [], z: [r.id],
        ch: [], zh: [r.ch],
      })
    }
  }

  return {
    work: `${left.edition}|${right.edition}`,
    leftLabel: left.label || left.edition,
    rightLabel: right.label || right.edition,
    items: [...diffBoth, ...leftOnly, ...same, ...added],
    examples: {},
  }
}
