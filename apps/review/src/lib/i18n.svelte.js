import { SHARDS as localeShards } from 'locale-shards'
import enFile from '../locales/en.json'

/**
 * The interface languages: every catalogue in `src/locales`, named after its BCP 47 tag. Its
 * `@locale` entry gives the language's own name, the `base` language the number and plural rules
 * come from, and the browser languages it `matches` on a first visit. `"numerals": "hanzi"` writes
 * its numbers, dates and times in Chinese numerals (一千零五, 二〇二六年九月二十六日); `"classical"` in the
 * classical way, a gap as 有 and zero as 無 (一千有五, 二千有二十六年九月二十六日).
 *
 * English is bundled eagerly as the fallback; every other catalogue loads on demand as its own chunk
 * via `loadLocale(tag)` (called by `+layout.js` before hydration and `hooks.server.js` on SSR).
 */
const { '@locale': enAbout, ...en } = enFile
const localeMeta = [
  { tag: 'en', ...enAbout, messages: en },
  { tag: 'ja', name: '日本語', base: 'ja', matches: ['ja'], messages: null },
  { tag: 'ja-x-classical', name: '日本語（文語）', base: 'ja', matches: ['ja-x-classical'], messages: null },
  { tag: 'ko', name: '한국어', base: 'ko', matches: ['ko'], messages: null },
  { tag: 'ko-Kore', name: '韓國語（國漢文）', base: 'ko', matches: ['ko-kore'], messages: null },
  { tag: 'lzh', name: '文言', base: 'zh-Hant', matches: ['lzh'], numerals: 'classical', messages: null },
  { tag: 'vi', name: 'Tiếng Việt', base: 'vi', matches: ['vi'], messages: null },
  { tag: 'vi-Hani', name: '㗂越（𡨸漢喃）', base: 'vi', matches: ['vi-hani'], numerals: 'hanzi', messages: null },
  { tag: 'zh-Hans', name: '简体中文', base: 'zh-Hans', matches: ['zh', 'zh-hans', 'zh-cn', 'zh-sg'], messages: null },
  { tag: 'zh-Hant', name: '繁體中文', base: 'zh-Hant', matches: ['zh-hant', 'zh-tw', 'zh-hk', 'zh-mo'], messages: null },
]
export const LOCALES = localeMeta.sort((a, b) => a.tag.localeCompare(b.tag))
const byTag = Object.assign(Object.create(null), Object.fromEntries(LOCALES.map(locale => [locale.tag, locale])))
const localeLoaders = import.meta.glob('../locales/*.json', { import: 'default' })
let catalogVersion = $state(0)
const pendingLocales = new Map()
const SHARD_RETRY_DELAYS = [250, 750]

async function fetchLocaleShard(url, send) {
  let last
  for (let attempt = 0; attempt <= SHARD_RETRY_DELAYS.length; attempt++) {
    if (attempt > 0) await new Promise(resolve => setTimeout(resolve, SHARD_RETRY_DELAYS[attempt - 1]))
    try {
      const response = await send(url, { headers: { accept: 'application/json' } })
      if (response.ok) return await response.json()
      last = new Error(`${url}: ${response.status}`)
      if (response.status >= 400 && response.status < 500) break
    } catch (err) {
      last = err
    }
  }
  throw last
}

/** Load a locale's message catalogue on demand; resolves immediately for English or an already-loaded locale. */
export async function loadLocale(tag, { fetch: send = globalThis.fetch } = {}) {
  const entry = byTag[tag]
  if (!entry || entry.messages) return
  if (!pendingLocales.has(tag)) {
    const shards = typeof window !== 'undefined' ? localeShards[tag] : null
    let req
    if (shards?.length) {
      req = Promise.all(shards.map(url => fetchLocaleShard(url, send))).then(parts => {
        entry.messages = Object.assign({}, ...parts)
        catalogVersion++
      })
    } else {
      const loader = localeLoaders[`../locales/${tag}.json`]
      if (!loader) return
      req = loader().then(mod => {
        const { '@locale': _about, ...messages } = mod
        entry.messages = messages
        catalogVersion++
      })
    }
    const tracked = req.finally(() => { if (pendingLocales.get(tag) === tracked) pendingLocales.delete(tag) })
    pendingLocales.set(tag, tracked)
  }
  await pendingLocales.get(tag)
}

/**
 * The interface language for a list of preferred language tags, most wanted first: an exact tag first,
 * then the language whose `matches` holds the longest prefix of a wanted tag, then English.
 */
export function negotiate(tags) {
  for (const tag of tags.map(tag => tag.toLowerCase())) {
    const exact = LOCALES.find(locale => locale.tag.toLowerCase() === tag)
    if (exact) return exact.tag
    let best = null, length = 0
    for (const locale of LOCALES) {
      for (const prefix of locale.matches ?? []) {
        if ((tag === prefix || tag.startsWith(`${prefix}-`)) && prefix.length > length) { best = locale.tag; length = prefix.length }
      }
    }
    if (best) return best
  }
  return 'en'
}

/** The cookie that carries a reader's chosen language to the server. */
export const LOCALE_COOKIE = 'atlas.locale'

// The server renders one request at a time and sets this at the start of each render, from the language
// the request negotiated; the browser starts from the same value, so hydration sees the same words.
let current = $state('en')

export const locale = () => current
export const base = () => byTag[current].base
export const isLocale = tag => Object.hasOwn(byTag, tag)

/** `path` in language `tag`: every language under its own prefix. */
export const localize = (path, tag = current) => `/${tag}${path === '/' ? '' : path}`

/**
 * The languages search engines can name in `hreflang`: a two-letter language with an optional script.
 * Literary Chinese (`lzh`) and classical Japanese (`ja-x-classical`) have their pages but no such code.
 */
export const HREFLANG = LOCALES.filter(locale => /^[a-z]{2}(-[A-Z][a-z]{3})?$/.test(locale.tag))

/** The language an address is in (null for an unprefixed one), and the address without its prefix. */
export function delocalize(pathname) {
  const [, first, ...rest] = pathname.split('/')
  if (byTag[first]) return { tag: first, path: '/' + rest.join('/') }
  return { tag: null, path: pathname }
}

/** Render in `tag`: the language of the address, set before anything is rendered. */
export function useLocale(tag) {
  if (byTag[tag]) {
    current = tag
    if (!byTag[tag].messages) loadLocale(tag).catch(() => {})
  }
}

/** Remember `tag` as the reader's language; the caller moves to the address in that language. */
export function setLocale(tag) {
  if (!byTag[tag]) return
  current = tag
  document.cookie = `${LOCALE_COOKIE}=${encodeURIComponent(tag)}; path=/; max-age=31536000; samesite=lax`
}

const plurals = {}
const pluralOf = count => (plurals[base()] ??= new Intl.PluralRules(base())).select(count)

/**
 * The message for `key` in the current language, English where a translation is missing.
 *
 * `{name}` is replaced by `params.name`. A key with `.one` and `.other` forms is a plural, chosen by
 * `params.count`; the count itself is written in the language's own number format. A language may
 * give a key a `.zero` form of its own, used when `params.count` is 0.
 */
export function t(key, params = {}) {
  void catalogVersion
  const messages = byTag[current].messages ?? en
  let text = (params.count === 0 ? messages[`${key}.zero`] : undefined) ?? messages[key] ?? en[key]
  if (text === undefined && 'count' in params) {
    const form = `${key}.${pluralOf(Number(params.count))}`
    text = messages[form] ?? messages[`${key}.other`] ?? en[form] ?? en[`${key}.other`]
  }
  if (text === undefined) return key
  return text.replace(/\{(\w+)\}/g, (whole, name) => name in params
    ? (name === 'count' || typeof params[name] === 'number' ? formatNumber(params[name]) : String(params[name]))
    : whole)
}

const numerals = () => byTag[current].numerals
const hanzi = () => numerals() === 'hanzi' || numerals() === 'classical'
const DIGITS = '〇一二三四五六七八九'

/** 1–9999 with its 千百十 places, a gap written as `gapWord`: 105 is 一百零五, or 一百有五. */
function hanziGroup(value, gapWord) {
  let text = '', gap = false
  for (const [place, unit] of [[1000, '千'], [100, '百'], [10, '十'], [1, '']]) {
    const digit = Math.floor(value / place) % 10
    if (!digit) { gap = text !== ''; continue }
    if (gap) { text += gapWord; gap = false }
    text += DIGITS[digit] + unit
  }
  return text
}

/**
 * A whole number below 10¹⁶ in Chinese numerals, grouped by 萬, 億 and 兆: 12345 is 一萬二千三百四十五,
 * 15 is 十五. The modern form writes 零 for zero and for a gap (10005 is 一萬零五); the classical form
 * joins a gap with 有 and writes zero as 無 (10005 is 一萬有五).
 */
function hanziNumber(value) {
  const classical = numerals() === 'classical'
  const gapWord = classical ? '有' : '零'
  let n = Math.round(Math.abs(value))
  if (!n) return classical ? '無' : '零'
  const groups = []
  for (; n; n = Math.floor(n / 10000)) groups.push(n % 10000)
  let text = '', gap = false
  for (let g = groups.length - 1; g >= 0; g--) {
    if (!groups[g]) { gap = text !== ''; continue }
    if (text && (gap || groups[g] < 1000)) text += gapWord
    text += hanziGroup(groups[g], gapWord) + ['', '萬', '億', '兆'][g]
    gap = false
  }
  return (value < 0 ? '負' : '') + text.replace(/^一十/, '十')
}

/** A number in the current language's format; ∞, NaN and numbers past 兆 keep the base language's digits. */
export function formatNumber(value) {
  const n = Number(value ?? 0)
  return hanzi() && Number.isFinite(n) && Math.abs(n) < 1e16 ? hanziNumber(n) : n.toLocaleString(base())
}

const compactFormats = {}
/** A compact number for tight spaces (tab badges): exact below 10,000, compact above. */
export function formatCompactNumber(value) {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n) || Math.abs(n) < 10000) return formatNumber(n)
  if (hanzi() && Math.abs(n) < 1e16) {
    const sign = n < 0 ? '負' : '', abs = Math.abs(n)
    return sign + (abs >= 1e8 ? hanziNumber(Math.round(abs / 1e8)) + '億' : hanziNumber(Math.round(abs / 1e4)) + '萬')
  }
  const key = base()
  compactFormats[key] ??= new Intl.NumberFormat(key, { notation: 'compact', maximumFractionDigits: 1 })
  return compactFormats[key].format(n)
}


/**
 * A time of day by the twelve double hours, each split into 初 and 正, then 刻 of fifteen minutes and
 * 分: 00:05 is 子正五分, 13:37 is 未初二刻七分.
 */
function doubleHour(at) {
  const hour = at.getHours(), minute = at.getMinutes()
  const quarter = Math.floor(minute / 15), rest = minute % 15
  return '子丑寅卯辰巳午未申酉戌亥'[Math.floor((hour + 1) / 2) % 12] + (hour % 2 ? '初' : '正')
    + (quarter ? `${hanziNumber(quarter)}刻` : '') + (rest ? `${hanziNumber(rest)}分` : '')
}

/**
 * A year as the language writes one: 1791 in digits, with no grouping; 一七九一 digit by digit in Chinese
 * numerals; 一千七百九十一 in the classical way. A count (a century, 18) is `formatNumber`'s.
 */
export function formatYear(value) {
  const n = Number(value)
  if (!hanzi() || !Number.isInteger(n) || n < 0) return String(value)
  return numerals() === 'classical' ? hanziNumber(n) : [...String(n)].map(digit => DIGITS[digit]).join('')
}

const dateFormats = {}

/** A moment in the current language: date and time, or with `{ date: false }` the time alone. Throws on an invalid date. */
export function formatDateTime(value, { date = true } = {}) {
  const at = new Date(value)
  if (Number.isNaN(at.getTime())) throw new RangeError(`Invalid time value: ${value}`)
  if (hanzi()) {
    const time = numerals() === 'classical' ? doubleHour(at) : `${hanziNumber(at.getHours())}時${at.getMinutes() ? `${hanziNumber(at.getMinutes())}分` : ''}`
    if (!date) return time
    const year = formatYear(at.getFullYear())
    return `${year}年${hanziNumber(at.getMonth() + 1)}月${hanziNumber(at.getDate())}日 ${time}`
  }
  const key = `${base()} ${date}`
  dateFormats[key] ??= new Intl.DateTimeFormat(base(), date ? { dateStyle: 'medium', timeStyle: 'short' } : { hour: '2-digit', minute: '2-digit' })
  return dateFormats[key].format(at)
}

/** A day in the current language: 5 October 2026, 2026年10月5日, 二〇二六年十月五日. Throws on an invalid date. */
export function formatDate(value) {
  const at = new Date(value)
  if (Number.isNaN(at.getTime())) throw new RangeError(`Invalid time value: ${value}`)
  if (hanzi()) return `${formatYear(at.getFullYear())}年${hanziNumber(at.getMonth() + 1)}月${hanziNumber(at.getDate())}日`
  const key = `${base()} day`
  // English is written the British way, the day before the month.
  dateFormats[key] ??= new Intl.DateTimeFormat(base() === 'en' ? 'en-GB' : base(), { dateStyle: 'long' })
  return dateFormats[key].format(at)
}

/**
 * A message split around one of its placeholders, for text that sets that part apart (a bold reading,
 * a glyph): the words before it and after it, in the order the language puts them.
 */
export function around(key, name, params = {}) {
  const text = t(key, params)
  const at = text.indexOf(`{${name}}`)
  return at < 0 ? [text, ''] : [text.slice(0, at), text.slice(at + name.length + 2)]
}

/**
 * A message with one character in it set apart, as `{ before, text, after }`: the character a
 * placeholder names, and the words around it. `ScriptLine` draws the character in its script's colour.
 */
export function withText(key, name, params) {
  const { [name]: text, ...rest } = params
  const [before, after] = around(key, name, rest)
  return { before, text, after }
}

/** The project's name in the interface language, or null where that language uses the English wordmark. */
export function localName() {
  void catalogVersion
  const name = byTag[current].messages?.['app.name']
  return current !== 'en' && name && name !== en['app.name'] ? name : null
}
