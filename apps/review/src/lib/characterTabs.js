export const MAX_CHARACTER_TABS = 12
export const CHARACTER_TABS_KEY = 'atlas.characterTabs'

/** Normalize a character/grapheme tab entry, or return null if invalid. */
export function normalizeTab(raw) {
  if (!raw || typeof raw !== 'object') return null
  const codePoint = String(raw.codePoint ?? raw.code_point ?? '').trim()
  const char = String(raw.char ?? '').trim()
  if (!codePoint || !char) return null
  const of = raw.of === 'grapheme' ? 'grapheme' : 'character'
  return { codePoint, char, of }
}

/**
 * Add `rawNext` to `tabs`, ensuring `rawCurrent` is present first.
 * Deduplicates by `codePoint` so opening an already-open character switches to its tab.
 */
export function addCharacterTab(tabs, rawCurrent, rawNext, max = MAX_CHARACTER_TABS) {
  const current = normalizeTab(rawCurrent)
  const next = normalizeTab(rawNext)
  if (!next) return { tabs: Array.isArray(tabs) ? tabs : [], active: current, added: false }

  const list = []
  const seen = new Set()
  const pushUnique = (entry) => {
    const norm = normalizeTab(entry)
    if (!norm || seen.has(norm.codePoint)) return
    seen.add(norm.codePoint)
    list.push(norm)
  }

  for (const item of Array.isArray(tabs) ? tabs : []) pushUnique(item)
  if (current && !seen.has(current.codePoint)) {
    // Keep the current character first when creating the first tab pair.
    seen.add(current.codePoint)
    list.unshift(current)
  }

  const existing = list.find(item => item.codePoint === next.codePoint)
  if (existing) {
    return { tabs: list, active: existing, added: false }
  }

  while (list.length >= max) {
    const dropIdx = list.findIndex(item => !current || item.codePoint !== current.codePoint)
    list.splice(dropIdx >= 0 ? dropIdx : 0, 1)
  }
  list.push(next)
  return { tabs: list, active: next, added: true }
}

/**
 * Remove a tab by `codePoint`. When closing the active tab, selects the next adjacent tab
 * (or the previous tab if the closed tab was last).
 */
export function removeCharacterTab(tabs, targetCodePoint, activeCodePoint) {
  const list = Array.isArray(tabs) ? tabs.slice() : []
  const idx = list.findIndex(item => item.codePoint === targetCodePoint)
  if (idx < 0) return { tabs: list, nextActive: list.find(item => item.codePoint === activeCodePoint) ?? null }
  list.splice(idx, 1)
  if (targetCodePoint !== activeCodePoint) {
    return { tabs: list, nextActive: list.find(item => item.codePoint === activeCodePoint) ?? list[0] ?? null }
  }
  const nextActive = list[idx] ?? list[idx - 1] ?? null
  return { tabs: list, nextActive }
}

/** Read stored character tabs from sessionStorage (safe in SSR and restricted contexts). */
export function readStoredTabs() {
  if (typeof sessionStorage === 'undefined') return []
  try {
    const parsed = JSON.parse(sessionStorage.getItem(CHARACTER_TABS_KEY) || '[]')
    if (!Array.isArray(parsed)) return []
    const out = []
    const seen = new Set()
    for (const raw of parsed) {
      const norm = normalizeTab(raw)
      if (norm && !seen.has(norm.codePoint)) {
        seen.add(norm.codePoint)
        out.push(norm)
      }
    }
    return out.slice(0, MAX_CHARACTER_TABS)
  } catch {
    return []
  }
}

/** Persist character tabs to sessionStorage (clears when <= 1 tab). */
export function writeStoredTabs(tabs) {
  if (typeof sessionStorage === 'undefined') return
  try {
    if (!Array.isArray(tabs) || tabs.length <= 1) sessionStorage.removeItem(CHARACTER_TABS_KEY)
    else sessionStorage.setItem(CHARACTER_TABS_KEY, JSON.stringify(tabs.slice(0, MAX_CHARACTER_TABS)))
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}
