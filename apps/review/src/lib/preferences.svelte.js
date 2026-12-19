import { isPaused } from './busy.svelte.js'
import { t } from './i18n.svelte.js'

const STORAGE_KEY = 'glyph-atlas:preferences'

export const DEFAULT_PREFERENCES = {
  gamification_ui: true,
  public_ranking: true,
  public_badges: false,
  notify_awards: true,
  notify_work: true,
  notify_toasts: false,
  email_digest: false,
  timezone: 'UTC',
  seen_at: null,
  featured_badge: null,
}

const state = $state({
  values: { ...DEFAULT_PREFERENCES },
  user: null,
  loaded: false,
})
let revision = 0

export const preferences = () => state.values
export const preferencesLoaded = () => state.loaded
export const preferencesRevision = () => revision

/** Apply preferences returned by `/api/account/bootstrap` without overwriting a newer save or forced read. */
export function hydratePreferences(user, values, before = revision) {
  if (revision !== before) return state.values
  const key = user && !user.anonymous ? user.id : 'guest'
  state.user = key
  state.values = key === 'guest' ? readLocal() : { ...DEFAULT_PREFERENCES, ...(values ?? {}) }
  state.loaded = true
  return state.values
}

export function browserTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

export function availableTimezones() {
  try {
    if (typeof Intl.supportedValuesOf === 'function') {
      const list = Intl.supportedValuesOf('timeZone')
      return list.includes('UTC') ? list : ['UTC', ...list]
    }
  } catch { /* Fall back to common zones below. */ }
  return [
    'UTC', 'Asia/Tokyo', 'Asia/Seoul', 'Asia/Shanghai', 'Asia/Taipei', 'Asia/Hong_Kong',
    'Asia/Ho_Chi_Minh', 'Asia/Singapore', 'Europe/London', 'Europe/Paris', 'Europe/Berlin',
    'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles', 'Australia/Sydney',
  ]
}

function readLocal() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULT_PREFERENCES, timezone: browserTimezone() }
    const parsed = JSON.parse(raw)
    return { ...DEFAULT_PREFERENCES, ...parsed }
  } catch {
    return { ...DEFAULT_PREFERENCES, timezone: browserTimezone() }
  }
}

function writeLocal(values) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(values)) } catch { /* Ignore storage errors. */ }
}

/** Load preferences from ACCOUNTS for signed-in users, or localStorage for guests. */
export async function loadPreferences(user, force = false) {
  const key = user && !user.anonymous ? user.id : 'guest'
  if (!force && state.loaded && state.user === key) return state.values
  state.user = key
  if (key === 'guest') {
    state.values = readLocal()
    state.loaded = true
    return state.values
  }
  try {
    const response = await fetch('/api/account/preferences')
    if (!response.ok || state.user !== key) return state.values
    state.values = { ...DEFAULT_PREFERENCES, ...(await response.json()) }
    state.loaded = true
    revision++
  } catch { /* Keep current values until next read. */ }
  return state.values
}

/** Persist a partial preference update to ACCOUNTS (signed-in) or localStorage (guest). */
export async function savePreferences(user, patch) {
  const key = user && !user.anonymous ? user.id : 'guest'
  if (key === 'guest') {
    const next = { ...state.values, ...patch }
    state.values = next
    state.loaded = true
    revision++
    writeLocal(next)
    return next
  }
  const response = await fetch('/api/account/preferences', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(patch),
  })
  const value = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(isPaused(response, value) ? t('client.paused') : value.detail ?? response.statusText)
  }
  state.values = { ...DEFAULT_PREFERENCES, ...value }
  state.loaded = true
  revision++
  return state.values
}
