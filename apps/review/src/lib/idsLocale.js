// Locale mapping and lazy message loading for ids-input/svelte components.
import idsEn from 'ids-input/messages/en.json'

const MESSAGE_LOADERS = {
  'zh-Hant': () => import('ids-input/messages/zh-Hant.json'),
  'zh-Hans': () => import('ids-input/messages/zh-Hans.json'),
  ja: () => import('ids-input/messages/ja.json'),
  ko: () => import('ids-input/messages/ko.json'),
  vi: () => import('ids-input/messages/vi.json'),
}

const messageCache = new Map([['en', idsEn]])
const pendingMessages = new Map()

/** Map a Glyph Atlas locale tag (e.g. `lzh`, `ja-x-classical`, `ko-Kore`, `vi-Hani`) to an ids-input message locale. */
export function idsLocale(tag) {
  if (!tag) return 'en'
  if (tag === 'zh-Hant' || tag === 'lzh') return 'zh-Hant'
  if (tag === 'zh-Hans') return 'zh-Hans'
  if (tag === 'ja' || tag.startsWith('ja-')) return 'ja'
  if (tag === 'ko' || tag.startsWith('ko-')) return 'ko'
  if (tag === 'vi' || tag.startsWith('vi-')) return 'vi'
  return 'en'
}

/** Synchronously return cached ids-input messages for `tag`, or English fallback while loading. */
export function cachedIdsMessages(tag) {
  return messageCache.get(idsLocale(tag)) ?? idsEn
}

/** Lazily load the ids-input message catalogue for `tag`, caching per mapped locale. */
export async function loadIdsMessages(tag) {
  const key = idsLocale(tag)
  if (messageCache.has(key)) return messageCache.get(key)
  const load = MESSAGE_LOADERS[key]
  if (!load) return idsEn
  if (!pendingMessages.has(key)) {
    pendingMessages.set(
      key,
      load()
        .then(mod => {
          const messages = mod.default ?? mod
          messageCache.set(key, messages)
          return messages
        })
        .catch(() => idsEn)
        .finally(() => { pendingMessages.delete(key) }),
    )
  }
  return pendingMessages.get(key)
}
