import { describe, expect, it, mock } from 'bun:test'
import { plugin } from 'bun'
import { readFile } from 'node:fs/promises'
import { compileModule } from 'svelte/compiler'

plugin({
  name: 'locale-shards-svelte-loader',
  setup(build) {
    build.onLoad({ filter: /\.svelte\.js$/ }, async ({ path }) => {
      let source = await readFile(path, 'utf8')
      if (source.includes("import.meta.glob('../locales/*.json'")) {
        source = source.replace(
          "import.meta.glob('../locales/*.json', { import: 'default' })",
          '{}',
        )
      }
      const { js } = compileModule(source, { filename: path, generate: 'server' })
      return { contents: js.code, loader: 'js' }
    })
  },
})

mock.module('locale-shards', () => ({
  SHARDS: {
    'zh-Hans': ['/locale-shards/zh-Hans.0.aaaa1111.json', '/locale-shards/zh-Hans.1.bbbb2222.json'],
    ko: ['/locale-shards/ko.0.cccc3333.json', '/locale-shards/ko.1.dddd4444.json'],
  },
}))

const i18n = await import('../src/lib/i18n.svelte.js')
mock.module('$lib/i18n.svelte.js', () => i18n)
const { load: layoutLoad } = await import('../src/routes/+layout.js')

describe('sharded locale loading', () => {
  it('merges parallel shards and retries transient shard failures', async () => {
    const prevWindow = globalThis.window
    globalThis.window = {}
    try {
      const hits = new Map()
      const fakeFetch = async url => {
        const n = (hits.get(url) ?? 0) + 1
        hits.set(url, n)
        if (url.includes('.1.') && n === 1) throw new TypeError('ConnectionReset')
        if (url.includes('.0.')) return Response.json({ 'nav.explore': '探索' })
        return Response.json({ 'nav.books': '书籍' })
      }
      await i18n.loadLocale('zh-Hans', { fetch: fakeFetch })
      i18n.useLocale('zh-Hans')
      expect(i18n.t('nav.explore')).toBe('探索')
      expect(i18n.t('nav.books')).toBe('书籍')
      expect(hits.get('/locale-shards/zh-Hans.0.aaaa1111.json')).toBe(1)
      expect(hits.get('/locale-shards/zh-Hans.1.bbbb2222.json')).toBe(2)
    } finally {
      if (prevWindow === undefined) delete globalThis.window
      else globalThis.window = prevWindow
    }
  })

  it('never throws 500 from +layout.js when all shard retries fail', async () => {
    const prevWindow = globalThis.window
    globalThis.window = {}
    try {
      let attempts = 0
      const failingFetch = async () => { attempts++; throw new TypeError('Failed to fetch') }
      const data = { forms: true, books: true }
      const result = await layoutLoad({ data, url: new URL('https://glyphatlas.org/ko/crop/3dh00000'), fetch: failingFetch })
      expect(result).toBe(data)
      expect(attempts).toBeGreaterThanOrEqual(4)
    } finally {
      if (prevWindow === undefined) delete globalThis.window
      else globalThis.window = prevWindow
    }
  })
})
