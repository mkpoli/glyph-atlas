import { styleParam } from './style.js'

export const TYPESET_DEFAULT_DIRECTION = 'vertical'
export const TYPESET_MAX_CHARS = 600
export const TYPESET_URL_TEXT_LIMIT = 400
export const TYPESET_SIZES = [48, 64, 80, 96, 120]
export const TYPESET_DEFAULT_SIZE = 80
export const TYPESET_HISTORY_LIMIT = 100
export const TYPESET_POOL_LIMIT = 60
export const TYPESET_CONCURRENCY = 6

export const TYPESET_PRESETS = [
  {
    id: 'chunxiao',
    label: '春曉',
    text: '春眠不覺曉，\n處處聞啼鳥。\n夜來風雨聲，\n花落知多少。',
  },
  {
    id: 'lanting',
    label: '蘭亭集序',
    text: '永和九年，歲在癸丑，\n暮春之初，會於會稽山陰之蘭亭，\n修禊事也。',
  },
  {
    id: 'qianziwen',
    label: '千字文',
    text: '天地玄黃，宇宙洪荒。\n日月盈昃，辰宿列張。',
  },
  {
    id: 'guanquelou',
    label: '登鸛雀樓',
    text: '白日依山盡，\n黃河入海流。\n欲窮千里目，\n更上一層樓。',
  },
]

const PUNCT_RE = /^[\p{P}\p{S}]$/u
const SPACE_RE = /^\s$/u

/** Convert a single Unicode character (including astral planes) to `U+XXXX`. */
export function charToCodePoint(char) {
  const cp = char.codePointAt(0)
  if (cp == null) return ''
  return 'U+' + cp.toString(16).toUpperCase().padStart(4, '0')
}

/**
 * Tokenize a passage into lines of glyph slots, punctuation, and spaces.
 * Enforces `maxChars` on total code points so oversized pastes stay bounded.
 */
export function parsePassage(rawText, maxChars = TYPESET_MAX_CHARS) {
  const normalized = String(rawText ?? '').replace(/\r\n?/g, '\n')
  const chars = Array.from(normalized)
  const truncated = chars.length > maxChars
  const bounded = truncated ? chars.slice(0, maxChars).join('') : normalized

  const lines = []
  const slots = []
  const uniqueMap = new Map()

  for (const rawLine of bounded.split('\n')) {
    const tokens = []
    for (const ch of Array.from(rawLine)) {
      if (SPACE_RE.test(ch)) {
        tokens.push({ kind: 'space', char: ch })
      } else if (PUNCT_RE.test(ch)) {
        tokens.push({ kind: 'punct', char: ch })
      } else {
        const codePoint = charToCodePoint(ch)
        const slotIndex = slots.length
        const slot = { kind: 'glyph', char: ch, codePoint, slotIndex }
        slots.push(slot)
        tokens.push(slot)
        if (!uniqueMap.has(codePoint)) {
          uniqueMap.set(codePoint, { char: ch, codePoint })
        }
      }
    }
    lines.push(tokens)
  }

  return {
    text: bounded,
    truncated,
    lines,
    slots,
    uniqueChars: [...uniqueMap.values()],
  }
}

/** Pick a random crop from `pool`, avoiding `avoidIds` when other candidates exist. */
export function pickRandomCrop(pool, avoidIds = null, rng = Math.random) {
  if (!Array.isArray(pool) || pool.length === 0) return null
  if (pool.length === 1) return pool[0]
  const avoid = avoidIds instanceof Set
    ? avoidIds
    : typeof avoidIds === 'string' && avoidIds
      ? new Set([avoidIds])
      : null
  const eligible = avoid ? pool.filter(item => !avoid.has(item.id)) : pool
  const source = eligible.length > 0 ? eligible : pool
  const idx = Math.min(source.length - 1, Math.floor(rng() * source.length))
  return source[idx]
}

/**
 * Randomize every glyph slot that has a non-empty pool.
 * Prefers a different crop from the slot's current crop and avoids repeating the
 * immediately preceding occurrence of the same character when alternatives exist.
 */
export function randomizeAll(slots, pools, currentSelection = [], rng = Math.random) {
  const lastByChar = new Map()
  return slots.map((slot, i) => {
    const pool = pools.get(slot.codePoint)
    if (!pool || pool.length === 0) return null
    const currentId = currentSelection[i]?.id ?? null
    const prevSameCharId = lastByChar.get(slot.codePoint) ?? null
    const avoid = new Set()
    if (currentId) avoid.add(currentId)
    if (prevSameCharId) avoid.add(prevSameCharId)
    let picked = pickRandomCrop(pool, avoid, rng)
    if (!picked && currentId) picked = pickRandomCrop(pool, currentId, rng)
    if (picked) lastByChar.set(slot.codePoint, picked.id)
    return picked
  })
}

/** Randomize a single glyph slot, preferring a different crop from its current one. */
export function randomizeSlot(slotIndex, slots, pools, currentSelection = [], rng = Math.random) {
  const slot = slots[slotIndex]
  if (!slot) return currentSelection
  const pool = pools.get(slot.codePoint)
  if (!pool || pool.length === 0) return currentSelection
  const currentId = currentSelection[slotIndex]?.id ?? null
  const nextCrop = pickRandomCrop(pool, currentId, rng)
  if (!nextCrop || (pool.length === 1 && nextCrop.id === currentId)) return currentSelection
  const next = currentSelection.slice()
  next[slotIndex] = nextCrop
  return next
}

/** Reconcile a selection array when pools finish loading (fills empty slots without overwriting already-chosen slots). */
export function fillMissingSelections(slots, pools, currentSelection = [], rng = Math.random) {
  const lastByChar = new Map()
  let changed = currentSelection.length !== slots.length
  const next = slots.map((slot, i) => {
    const existing = currentSelection[i] ?? null
    const pool = pools.get(slot.codePoint)
    if (existing && pool?.some(item => item.id === existing.id)) {
      lastByChar.set(slot.codePoint, existing.id)
      return existing
    }
    if (!pool || pool.length === 0) {
      if (existing !== null) changed = true
      return null
    }
    changed = true
    const prevSameCharId = lastByChar.get(slot.codePoint) ?? null
    const picked = pickRandomCrop(pool, prevSameCharId, rng)
    if (picked) lastByChar.set(slot.codePoint, picked.id)
    return picked
  })
  return changed ? next : currentSelection
}

/** Create an empty undo/redo history state. */
export function createHistory() {
  return { past: [], future: [] }
}

/** Push `snapshot` onto the undo stack and clear redo history. */
export function pushHistory(history, snapshot, limit = TYPESET_HISTORY_LIMIT) {
  const past = history.past.length >= limit
    ? [...history.past.slice(history.past.length - limit + 1), snapshot]
    : [...history.past, snapshot]
  return { past, future: [] }
}

/** Undo: pop the latest snapshot from `past` and push `current` onto `future`. */
export function undoHistory(history, current) {
  if (!history.past.length) return { history, state: current, changed: false }
  const previous = history.past[history.past.length - 1]
  return {
    history: {
      past: history.past.slice(0, -1),
      future: [current, ...history.future].slice(0, TYPESET_HISTORY_LIMIT),
    },
    state: previous,
    changed: true,
  }
}

/** Redo: shift the next snapshot from `future` and push `current` onto `past`. */
export function redoHistory(history, current) {
  if (!history.future.length) return { history, state: current, changed: false }
  const next = history.future[0]
  return {
    history: {
      past: [...history.past, current].slice(-TYPESET_HISTORY_LIMIT),
      future: history.future.slice(1),
    },
    state: next,
    changed: true,
  }
}

/** Cache key for a character's candidate pool under the active filter settings. */
export function poolCacheKey(codePoint, { style = '', expand = 'none' } = {}) {
  return `${codePoint}|${styleParam(style)}|${expand === 'grapheme' ? 'grapheme' : 'none'}`
}

/** Build a canonical `/typeset` URL with query parameters. */
export function typesetAddress({ text = '', direction = TYPESET_DEFAULT_DIRECTION, style = '', expand = 'none' } = {}) {
  const params = new URLSearchParams()
  const trimmed = String(text ?? '')
  if (trimmed && Array.from(trimmed).length <= TYPESET_URL_TEXT_LIMIT) params.set('text', trimmed)
  if (direction === 'horizontal') params.set('dir', 'horizontal')
  const cleanStyle = styleParam(style)
  if (cleanStyle) params.set('style', cleanStyle)
  if (expand === 'grapheme') params.set('expand', 'grapheme')
  const qs = params.toString()
  return qs ? `/typeset?${qs}` : '/typeset'
}

/** Parse `/typeset` URL search params into normalized options. */
export function parseTypesetParams(searchParams) {
  const rawText = searchParams?.get('text') ?? ''
  const dir = searchParams?.get('dir') === 'horizontal' ? 'horizontal' : TYPESET_DEFAULT_DIRECTION
  const style = styleParam(searchParams?.get('style') ?? '')
  const expand = searchParams?.get('expand') === 'grapheme' ? 'grapheme' : 'none'
  return { text: rawText, direction: dir, style, expand }
}
