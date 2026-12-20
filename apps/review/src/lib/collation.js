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

/** Longest increasing subsequence on `pairs[i][1]` (given `pairs` sorted by `pairs[i][0]`). */
function lisPairs(pairs) {
  const n = pairs.length
  if (!n) return []
  const tails = [], tailIdx = [], prev = new Int32Array(n).fill(-1)
  for (let i = 0; i < n; i++) {
    const r = pairs[i][1]
    let lo = 0, hi = tails.length
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (tails[mid] < r) lo = mid + 1
      else hi = mid
    }
    tails[lo] = r
    tailIdx[lo] = i
    if (lo > 0) prev[i] = tailIdx[lo - 1]
  }
  const out = []
  for (let k = tailIdx[tails.length - 1]; k >= 0; k = prev[k]) out.push(pairs[k])
  return out.reverse()
}

/** Unique monotonic anchors in `[l0, l1)` × `[r0, r1)` under `keyFn`. */
function patienceAnchors(lHeads, rHeads, l0, l1, r0, r1, keyFn) {
  const lCount = new Map(), rCount = new Map()
  for (let i = l0; i < l1; i++) { const k = keyFn(lHeads[i]); lCount.set(k, (lCount.get(k) ?? 0) + 1) }
  for (let j = r0; j < r1; j++) { const k = keyFn(rHeads[j]); rCount.set(k, (rCount.get(k) ?? 0) + 1) }
  const rPos = new Map()
  for (let j = r0; j < r1; j++) {
    const k = keyFn(rHeads[j])
    if (rCount.get(k) === 1 && lCount.get(k) === 1) rPos.set(k, j)
  }
  const pairs = []
  for (let i = l0; i < l1; i++) {
    const j = rPos.get(keyFn(lHeads[i]))
    if (j !== undefined) pairs.push([i, j])
  }
  return lisPairs(pairs)
}

/** Small-gap monotonic LCS matching exact `ch` (+4) and local grapheme head `hd||ch` (+2). */
function dpMatchGap(lHeads, rHeads, l0, l1, r0, r1) {
  const m = l1 - l0, n = r1 - r0
  if (m <= 0 || n <= 0 || m * n > 4096) return []
  const w = n + 1
  const dp = new Int32Array((m + 1) * w)
  for (let i = 1; i <= m; i++) {
    const lh = lHeads[l0 + i - 1], lch = lh[1], lhd = lh[2] || lch
    const row = i * w, prev = (i - 1) * w
    for (let j = 1; j <= n; j++) {
      const rh = rHeads[r0 + j - 1], rch = rh[1], rhd = rh[2] || rch
      let best = dp[prev + j]
      if (dp[row + j - 1] > best) best = dp[row + j - 1]
      const score = lch === rch ? 4 : (lhd === rhd ? 2 : 0)
      if (score > 0 && dp[prev + j - 1] + score > best) best = dp[prev + j - 1] + score
      dp[row + j] = best
    }
  }
  const out = []
  let i = m, j = n
  while (i > 0 && j > 0) {
    const lh = lHeads[l0 + i - 1], lch = lh[1], lhd = lh[2] || lch
    const rh = rHeads[r0 + j - 1], rch = rh[1], rhd = rh[2] || rch
    const score = lch === rch ? 4 : (lhd === rhd ? 2 : 0)
    if (score > 0 && dp[i * w + j] === dp[(i - 1) * w + j - 1] + score) {
      out.push([l0 + i - 1, r0 + j - 1])
      i -= 1; j -= 1
    } else if (dp[(i - 1) * w + j] >= dp[i * w + j - 1]) {
      i -= 1
    } else {
      j -= 1
    }
  }
  return out.reverse()
}

/**
 * Align two per-edition headword streams (`{ edition, label, heads: [[id, ch, hd, loc], ...] }`)
 * by character order (monotonic patience LIS on exact headwords, recursive gap alignment with
 * local grapheme-head & slot matching, and exact-headword transposition fallback for `shift`).
 */
export function alignEditions(left, right) {
  const lHeads = left?.heads ?? [], rHeads = right?.heads ?? []
  const lLen = Math.max(1, lHeads.length), rLen = Math.max(1, rHeads.length)
  const canShift = lHeads.length >= 20 && rHeads.length >= 20
  const matched = []

  const exactKey = h => h[1]
  const headKey = h => h[2] || h[1]

  const recurse = (l0, l1, r0, r1, hasLeftAnchor, hasRightAnchor) => {
    if (l0 >= l1 || r0 >= r1) return
    let anchors = patienceAnchors(lHeads, rHeads, l0, l1, r0, r1, exactKey)
    if (!anchors.length) anchors = patienceAnchors(lHeads, rHeads, l0, l1, r0, r1, headKey)
    if (anchors.length) {
      let pl = l0, pr = r0, leftBounded = hasLeftAnchor
      for (const [li, ri] of anchors) {
        recurse(pl, li, pr, ri, leftBounded, true)
        matched.push([li, ri])
        pl = li + 1; pr = ri + 1; leftBounded = true
      }
      recurse(pl, l1, pr, r1, true, hasRightAnchor)
      return
    }
    const local = dpMatchGap(lHeads, rHeads, l0, l1, r0, r1)
    if (local.length) {
      let pl = l0, pr = r0, leftBounded = hasLeftAnchor
      for (const [li, ri] of local) {
        recurse(pl, li, pr, ri, leftBounded, true)
        matched.push([li, ri])
        pl = li + 1; pr = ri + 1; leftBounded = true
      }
      recurse(pl, l1, pr, r1, true, hasRightAnchor)
      return
    }
    // Tiny equal-length slot directly bounded by confirmed neighbors on both sides: same book slot
    // with an OCR or variant difference (never across missing leaves or unbounded ends).
    const dl = l1 - l0, dr = r1 - r0
    if (hasLeftAnchor && hasRightAnchor && dl === dr && dl <= 3) {
      for (let k = 0; k < dl; k++) matched.push([l0 + k, r0 + k])
    }
  }

  recurse(0, lHeads.length, 0, rHeads.length, false, false)

  const usedL = new Uint8Array(lHeads.length), usedR = new Uint8Array(rHeads.length)
  for (const [li, ri] of matched) { usedL[li] = 1; usedR[ri] = 1 }

  // Remaining unmatched exact headwords (relocated across sections/fascicles): pair by exact `ch`
  // only (never cross-volume grapheme-head merges) and mark relative rank `shift`.
  const remR = new Map()
  for (let j = 0; j < rHeads.length; j++) {
    if (usedR[j]) continue
    const ch = rHeads[j][1]
    let list = remR.get(ch)
    if (!list) { list = []; remR.set(ch, list) }
    list.push(j)
  }
  for (let i = 0; i < lHeads.length; i++) {
    if (usedL[i]) continue
    const list = remR.get(lHeads[i][1])
    if (!list?.length) continue
    const j = list.shift()
    usedL[i] = 1; usedR[j] = 1
    matched.push([i, j])
  }

  matched.sort((a, b) => a[0] - b[0])
  const diffBoth = [], leftOnly = [], same = [], added = []

  for (const [li, ri] of matched) {
    const [lid, lch, , lloc] = lHeads[li]
    const [rid, rch, , rloc] = rHeads[ri]
    const sameForm = lch === rch
    const item = {
      id: `${lid}|${rid}`,
      cls: sameForm ? 'shape' : 'diff-char',
      cr: [lch], zr: [rch],
      cl: lloc || '', zl: rloc || '',
      c: [lid], z: [rid],
      ch: [lch], zh: [rch],
    }
    if (canShift) {
      const delta = Math.round(((ri / rLen) - (li / lLen)) * 100)
      if (Math.abs(delta) >= 5) item.shift = delta
    }
    if (sameForm) same.push(item)
    else diffBoth.push(item)
  }

  for (let i = 0; i < lHeads.length; i++) {
    if (usedL[i]) continue
    const [lid, lch, , lloc] = lHeads[i]
    leftOnly.push({
      id: `${lid}|`,
      cls: 'diff-char',
      cr: [lch], zr: [],
      cl: lloc || '', zl: '',
      c: [lid], z: [],
      ch: [lch], zh: [],
    })
  }

  for (let j = 0; j < rHeads.length; j++) {
    if (usedR[j]) continue
    const [rid, rch, , rloc] = rHeads[j]
    added.push({
      id: `|${rid}`,
      cls: 'add',
      cr: [], zr: [rch],
      cl: '', zl: rloc || '',
      c: [], z: [rid],
      ch: [], zh: [rch],
    })
  }

  return {
    work: `${left.edition}|${right.edition}`,
    leftLabel: left.label || left.edition,
    rightLabel: right.label || right.edition,
    items: [...diffBoth, ...leftOnly, ...same, ...added],
    examples: {},
  }
}
