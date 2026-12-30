import { describe, expect, it, mock } from 'bun:test'
import { plugin } from 'bun'
import { readFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { compile } from 'svelte/compiler'
import { render } from 'svelte/server'
import * as seo from '../src/lib/seo.js'
import { BLOG_POSTS } from '../src/lib/blog/posts.js'
const { bookDescription, cropMeta, indexCollection, ogCardPath, pageDescription } = seo
mock.module('$lib/seo.js', () => seo)
mock.module('$lib/citation.js', () => ({ galleryName: shown => shown.char, galleryTitle: shown => shown.char }))

const LOCALES = ['en', 'ja', 'zh-Hant', 'lzh', 'ja-x-classical'].map(tag => ({ tag }))
const HREFLANG = LOCALES.slice(0, 3)
const localize = (path, tag) => `/${tag}${path === '/' ? '' : path}`
const delocalize = pathname => {
  const [, tag, ...rest] = pathname.split('/')
  return { tag, path: '/' + rest.join('/') }
}
const language = { isLocale: tag => LOCALES.some(locale => locale.tag === tag), LOCALES, HREFLANG, localize, delocalize, t: key => key, locale: () => delocalize(page.url.pathname).tag }
mock.module('../src/lib/i18n.svelte.js', () => language)
mock.module('$lib/i18n.svelte.js', () => language)
const page = { url: new URL('https://atlas.test/en') }
mock.module('$app/state', () => ({ page }))
mock.module('../src/lib/forms.js', () => ({ familyCodes: async () => ['U+304B'] }))
let counts = []
mock.module('../src/lib/client.js', () => ({ graphemeCounts: async () => counts }))
mock.module('$lib/client.js', () => ({ graphemeCounts: async () => counts, HOME_FIRST_LIMIT: 24, HOME_SAMPLE_LIMIT: 48 }))
mock.module('../src/lib/issues.js', () => ({ hasCharacterPage: text => [...text].length === 1,
  pointOf: char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ') }))
plugin({ name: 'seo-server-render', setup(build) {
  build.onLoad({ filter: /\.svelte$/ }, async ({ path }) => ({
    contents: compile(await readFile(path, 'utf8'), { filename: path, generate: 'server' }).js.code,
    loader: 'js',
  }))
} })
const { default: Seo } = await import('../src/components/Seo.svelte')
mock.module('$components/Seo.svelte', () => ({ default: Seo }))
mock.module('$views/Explore.svelte', () => ({ default: () => {} }))
mock.module('$lib/inspector.svelte.js', () => ({ useInspector: () => ({ inspect() {} }) }))
mock.module('$lib/session.svelte.js', () => ({ useSession: () => ({ state: { ink: 'original' }, setInk() {} }) }))
mock.module('$lib/style.js', () => ({ styleGroupsOf: () => [] }))
const { default: Collection } = await import('../src/routes/[lang=locale]/+page.svelte')
const { characterPaths, characterShardCount, CHARACTER_SHARD_SIZE, pagePaths, urlset } = await import('../src/lib/sitemap.js')
const { GET: robots } = await import('../src/routes/robots.txt/+server.js')
const sitemap = await import('../src/lib/sitemap.js')
const { index } = sitemap
mock.module('$lib/sitemap.js', () => sitemap)
const { GET: charactersShardSitemap } = await import('../src/routes/sitemaps/characters/[tag]/[part].xml/+server.js')
const { GET: pagesSitemap } = await import('../src/routes/sitemaps/pages/[tag].xml/+server.js')

describe('search indexing', () => {
  it('indexes the collection and tracking links, excluding search and filter results', () => {
    for (const query of ['', 'utm_source=news', 'group=all', 'q=%20']) expect(indexCollection(new URLSearchParams(query))).toBe(true)
    for (const query of ['q=two+words', 'grapheme=U%2B304B', 'work=book', 'group=kana']) expect(indexCollection(new URLSearchParams(query))).toBe(false)
  })
  it('wires collection query parameters into rendered page metadata', () => {
    for (const [query, indexed] of [['?utm_source=news', true], ['?q=two+words', false]]) {
      page.url = new URL(`https://atlas.test/en${query}`)
      const { head } = render(Collection, { props: { data: { explore: {} } } })
      expect(head.includes('rel="canonical"')).toBe(indexed)
      expect(head.includes('noindex, follow')).toBe(!indexed)
    }
  })
  it('renders canonical and reciprocal language links without query parameters', () => {
    page.url = new URL('https://atlas.test/ja/character/U+304B?order=year')
    const { head } = render(Seo)
    expect(head).toContain('rel="canonical" href="https://atlas.test/ja/character/U+304B"')
    expect(head).toContain('hreflang="ja"')
    expect(head).toContain('hreflang="en"')
    expect(head).toContain('hreflang="x-default"')
    expect(head).not.toContain('?order=')
  })
  it('names the page kept for a gallery that another page shows, in every language', () => {
    page.url = new URL('https://atlas.test/ja/grapheme/U+9047')
    const { head } = render(Seo, { props: { path: '/character/U+9047' } })
    for (const tag of ['en', 'ja', 'zh-Hant']) expect(head).toContain(`hreflang="${tag}" href="https://atlas.test/${tag}/character/U+9047"`)
    expect(head).toContain('rel="canonical" href="https://atlas.test/ja/character/U+9047"')
    expect(head).not.toContain('/grapheme/')
  })
  it('lists each form held and each grapheme held', async () => {
    // 仮's second form is the corpus's, crops with no character name は, and a claim filed か under 加.
    counts = [['仮', 'U+4EEE', 1, 0], ['假', 'U+4EEE', 0, 2], ['遇', 'U+9047', 1, 1], ['は', 'U+306F', 3, 0], ['', 'U+306F', 0, 2], ['加', 'U+52A0', 1, 0],
      ['か', 'U+52A0', 1, 0, 1], ['か゚', 'U+304B U+309A', 1, 0], ['が゚', 'U+304B U+309A', 1, 0], ['債', 'U+50B5', 0, 4]]
    const paths = [
      '/form/%E3%81%8B', '/form/%E3%81%AF', '/form/%E4%BB%AE', '/form/%E5%8A%A0', '/form/%E9%81%87',
      '/grapheme/%E3%81%AF', '/grapheme/%E4%BB%AE', '/grapheme/%E5%8A%A0', '/grapheme/%E9%81%87',
    ]
    expect(await characterPaths(() => {})).toEqual(paths)
    counts = [...counts].reverse()
    expect(await characterPaths(() => {})).toEqual(paths)
  })
  it('keeps unsupported hreflang languages indexable outside the alternate cluster', () => {
    for (const tag of ['lzh', 'ja-x-classical']) {
      page.url = new URL(`https://atlas.test/${tag}`)
      const { head } = render(Seo)
      expect(head).toContain(`rel="canonical" href="https://atlas.test/${tag}"`)
      expect(head).not.toContain('hreflang=')
      expect(head).not.toContain('noindex')
    }
  })
  it('renders noindex without conflicting canonical or alternate links', () => {
    page.url = new URL('https://atlas.test/en?q=two+words')
    const { head } = render(Seo, { props: { index: indexCollection(page.url.searchParams) } })
    expect(head).toContain('content="noindex, follow"')
    expect(head).not.toContain('rel="canonical"')
    expect(head).not.toContain('hreflang=')
  })
  it('uses the default OG card image unless a page supplies its own image', () => {
    page.url = new URL('https://atlas.test/en')
    const defaultHead = render(Seo).head
    expect(defaultHead).toContain('property="og:locale" content="en_US"')
    expect(defaultHead).toContain('property="og:locale:alternate" content="ja_JP"')
    expect(defaultHead).toContain('property="og:image" content="https://atlas.test/og-image.png"')
    expect(defaultHead).toContain('property="og:image:type" content="image/png"')
    expect(defaultHead).toContain('property="og:image:width" content="1344"')
    expect(defaultHead).toContain('property="og:image:height" content="756"')
    expect(defaultHead).toContain('property="og:image:alt" content="app.name"')
    expect(defaultHead).toContain('name="twitter:card" content="summary_large_image"')
    expect(defaultHead).toContain('name="twitter:image" content="https://atlas.test/og-image.png"')

    const customHead = render(Seo, { props: { image: '/atlas/media/example.webp' } }).head
    expect(customHead).toContain('property="og:image" content="https://atlas.test/atlas/media/example.webp"')
    expect(customHead).toContain('name="twitter:image" content="https://atlas.test/atlas/media/example.webp"')
    expect(customHead).not.toContain('property="og:image:width"')
    expect(customHead).not.toContain('property="og:image:height"')
    expect(customHead).toContain('name="twitter:card" content="summary_large_image"')

    page.url = new URL('https://atlas.test/zh-Hant/roadmap')
    const roadmapHead = render(Seo, { props: { title: '收錄計畫' } }).head
    expect(roadmapHead).toContain('property="og:image" content="https://atlas.test/og/zh-Hant/roadmap.jpg"')
    expect(roadmapHead).toContain('property="og:image:type" content="image/jpeg"')
    expect(roadmapHead).toContain('property="og:image:width" content="1200"')
    expect(roadmapHead).toContain('property="og:image:height" content="630"')
    expect(roadmapHead).toContain('name="twitter:image" content="https://atlas.test/og/zh-Hant/roadmap.jpg"')

    page.url = new URL('https://atlas.test/en/books/couvreur-1911%3Amain')
    const dynamicHead = render(Seo, { props: { title: 'Couvreur', image: ogCardPath('book', 'couvreur-1911:main', 'en') } }).head
    expect(dynamicHead).toContain('property="og:image" content="https://atlas.test/og/v1/book/couvreur-1911%3Amain.png?lang=en"')
    expect(dynamicHead).toContain('property="og:image:type" content="image/png"')
    expect(dynamicHead).toContain('property="og:image:width" content="1200"')
    expect(dynamicHead).toContain('property="og:image:height" content="630"')
    expect(dynamicHead).toContain('name="twitter:image:alt" content="Couvreur · app.name"')
  })
  it('has a generated static OG card on disk for every page in OG_PAGES', () => {
    for (const slug of ['about', 'blog', 'books', 'changelog', 'contact', 'crop-counts', 'datasets', 'graphemes', 'hierarchy', 'ranking', 'roadmap', 'stemma', 'style-space', 'timeline']) {
      const file = new URL(`../static/og/en/${slug}.jpg`, import.meta.url).pathname
      expect(existsSync(file)).toBe(true)
    }
  })
  it('formats book and page OG descriptions from published metadata', () => {
    const t = (key, params = {}) => key === 'books.pages.other' ? `${params.count} pages`
      : key === 'forms.glyphs.count' ? `${params.count} crops`
      : key === 'pages.pageNumber' ? `Page ${params.number}`
      : key
    expect(bookDescription({ dating: { witness: { start: 1911 } }, page_count: 1053, box_count: 42810, holder: 'BnF', licence: 'PD' }, t))
      .toBe('1911 · 1053 pages · 42810 crops · BnF · PD')
    expect(pageDescription({ document_title: 'Couvreur', seq: 0, units: [{}, {}], holder: 'BnF' }, t))
      .toBe('Couvreur · Page 1 · 2 crops · BnF')
  })
  it('lists public landing pages and form families in each language', async () => {
    const paths = await pagePaths(() => {})
    expect(BLOG_POSTS.length).toBeGreaterThan(0)
    expect(paths).toEqual(['/', '/about', '/blog', ...BLOG_POSTS.map(post => `/blog/${post.slug}`), '/changelog', '/contact', '/datasets', '/graphemes', '/hierarchy', '/privacy', '/ranking', '/roadmap',
      '/stemma', '/style-space', '/timeline', '/typeset', '/unencoded', '/forms/%E3%81%8B'])
    const body = await urlset('https://atlas.test', paths, LOCALES.map(locale => locale.tag)).text()
    for (const tag of LOCALES.map(locale => locale.tag)) {
      for (const path of paths) expect(body).toContain(`<loc>https://atlas.test${localize(path, tag)}</loc>`)
    }
    expect(body).not.toContain('hreflang="lzh"')
    expect(body).not.toContain('/review</loc>')
  })
  it('sends a file in pieces, whole once put together', async () => {
    const paths = Array.from({ length: 1000 }, (_, i) => `/form/${i}`)
    const pieces = []
    for await (const piece of urlset('https://atlas.test', paths, ['en']).body) pieces.push(piece)
    expect(pieces.length).toBeGreaterThan(3)
    const body = Buffer.concat(pieces).toString()
    expect(body.match(/<url>/g)).toHaveLength(1000)
    expect(body.startsWith('<?xml')).toBe(true)
    expect(body.endsWith('</url>\n</urlset>\n')).toBe(true)
  })

  it('reads the character pages once and keeps their list at the edge', async () => {
    const edge = new Map(), had = globalThis.caches, was = counts
    globalThis.caches = { default: { match: async key => edge.get(key.url)?.clone(), put: async (key, value) => { edge.set(key.url, value) } } }
    try {
      counts = [['か', 'U+304B', 2, 0], ['き', 'U+304D', 0, 3]]
      const first = await characterPaths(() => {}, 'https://atlas.test')
      expect(first.length).toBeGreaterThan(0)
      counts = null
      expect(await characterPaths(() => {}, 'https://atlas.test')).toEqual(first)
      // A burst that finds no list reads the counts once; the others take the list it keeps.
      edge.clear()
      let reads = 0
      counts = { [Symbol.iterator]: () => { reads++; return [['か', 'U+304B', 2, 0]][Symbol.iterator]() } }
      const burst = await Promise.all(Array.from({ length: 8 }, () => characterPaths(() => {}, 'https://atlas.test')))
      expect(reads).toBe(1)
      for (const list of burst) expect(list).toEqual(first)
      // One whose look at the edge began before the list was kept, and ended after, takes the list too.
      edge.clear(); reads = 0
      const { match } = caches.default
      let release, held = true
      const gate = new Promise(done => { release = done })
      caches.default.match = async request => { const found = await match(request); if (held) { held = false; await gate } return found }
      const late = characterPaths(() => {}, 'https://atlas.test')
      await new Promise(done => setTimeout(done, 5))
      await characterPaths(() => {}, 'https://atlas.test')
      release()
      expect(await late).toEqual(first)
      expect(reads).toBe(1)
    } finally { globalThis.caches = had; counts = was }
  })

  it('lists each language\'s pages and sharded character pages as separate sitemap files', async () => {
    const body = await index('https://atlas.test', 2).text()
    for (const { tag } of LOCALES) {
      expect(body).toContain(`<loc>https://atlas.test/sitemaps/pages/${tag}.xml</loc>`)
      expect(body).toContain(`<loc>https://atlas.test/sitemaps/characters/${tag}/1.xml</loc>`)
      expect(body).toContain(`<loc>https://atlas.test/sitemaps/characters/${tag}/2.xml</loc>`)
      expect(body).not.toContain(`/sitemaps/characters/${tag}.xml`)
    }
    expect(body).not.toContain('/sitemaps/pages.xml')
    expect(characterShardCount(0)).toBe(1)
    expect(characterShardCount(CHARACTER_SHARD_SIZE)).toBe(1)
    expect(characterShardCount(CHARACTER_SHARD_SIZE + 1)).toBe(2)

    const file = await pagesSitemap({ fetch: () => {}, params: { tag: 'ja' }, url: new URL('https://atlas.test/sitemaps/pages/ja.xml') }).then(response => response.text())
    expect(file).toContain('<loc>https://atlas.test/ja/contact</loc>')
    expect(file).not.toContain('<loc>https://atlas.test/en/contact</loc>')

    counts = [['あ', 'U+3042', 3, 0, false], ['い', 'U+3044', 2, 0, false]]
    const shard1 = await charactersShardSitemap({
      fetch: () => {},
      params: { tag: 'ja', part: '1' },
      url: new URL('https://atlas.test/sitemaps/characters/ja/1.xml'),
    }).then(response => response.text())
    expect(shard1).toContain('<loc>https://atlas.test/ja/form/%E3%81%82</loc>')
    expect(shard1).toContain('<loc>https://atlas.test/ja/form/%E3%81%84</loc>')
    expect(shard1).toContain('<loc>https://atlas.test/ja/grapheme/%E3%81%82</loc>')
    expect(shard1).not.toContain('<loc>https://atlas.test/en/form/%E3%81%82</loc>')

    await expect(charactersShardSitemap({
      fetch: () => {},
      params: { tag: 'ja', part: '2' },
      url: new URL('https://atlas.test/sitemaps/characters/ja/2.xml'),
    })).rejects.toMatchObject({ status: 404 })
    await expect(charactersShardSitemap({
      fetch: () => {},
      params: { tag: 'ja', part: '0' },
      url: new URL('https://atlas.test/sitemaps/characters/ja/0.xml'),
    })).rejects.toMatchObject({ status: 404 })
    counts = []
  })
  it('keeps crawlers out of run pages in every language', async () => {
    const body = await robots({ url: new URL('https://atlas.test/robots.txt') }).text()
    expect(body).toContain('Disallow: /sequence/\n')
    expect(body).toContain('Disallow: /*/sequence/\n')
    expect(body).not.toContain('character')
  })
  it('keeps crop images crawlable while excluding the account API', async () => {
    const body = await robots({ url: new URL('https://atlas.test/robots.txt') }).text()
    expect(body).toContain('Allow: /atlas/media/')
    for (const path of ['auth', 'account', 'admin', 'favourites']) expect(body).toContain(`Disallow: /api/${path}`)
    const blocked = body.split('\n').filter(line => line.startsWith('Disallow: ')).map(line => line.slice(10))
    for (const path of ['/api/ranking', '/api/community', '/api/avatars/example']) {
      expect(blocked.some(prefix => path.startsWith(prefix))).toBe(false)
    }
    expect(body).toContain('Sitemap: https://atlas.test/sitemap.xml')
  })
  it('keeps SEO link crawlers out of crop media while preserving all other disallows', async () => {
    const body = await robots({ url: new URL('https://atlas.test/robots.txt') }).text()
    const [seoGroup] = body.split('\n\n')
    for (const bot of ['AhrefsBot', 'SemrushBot', 'MJ12bot']) {
      expect(seoGroup).toContain(`User-agent: ${bot}`)
    }
    expect(seoGroup).toContain('Disallow: /atlas/media/')
    expect(seoGroup).toContain('Disallow: /atlas\n')
    expect(seoGroup).toContain('Disallow: /sequence/\n')
    expect(seoGroup).toContain('Disallow: /*/sequence/')
    expect(seoGroup).not.toContain('Allow: /atlas/media/')
  })
})

describe('crop page metadata', async () => {
  const en = JSON.parse(await readFile(new URL('../src/locales/en.json', import.meta.url), 'utf8'))
  const ja = JSON.parse(await readFile(new URL('../src/locales/ja.json', import.meta.url), 'utf8'))
  const fmt = catalogue => (key, params = {}) =>
    catalogue[key].replace(/\{(\w+)\}/g, (_, name) => params[name])

  it('uses the character and source for an assigned crop', () => {
    const record = { label: 'あ', written_character: 'あ', source: { title: '源氏物語', holder: '国文学研究資料館' }, licence: 'CC BY-SA 4.0' }
    expect(cropMeta(record, fmt(en))).toEqual({
      title: 'あ · 源氏物語',
      description: 'あ in 源氏物語 · 国文学研究資料館 · CC BY-SA 4.0',
    })
    expect(cropMeta(record, fmt(ja))).toEqual({
      title: 'あ · 源氏物語',
      description: '源氏物語の「あ」 · 国文学研究資料館 · CC BY-SA 4.0',
    })
  })

  it('names the grapheme without quoting the unassigned status when an unassigned crop has a grapheme', () => {
    // A title names a grapheme by its label: its head, then the member shapes its label adds.
    const ha = 'は𛂞𛂦'
    const record = { id: 'codh:1', label: 'は', written_character: null, identity_status: 'unassigned', grapheme: 'U+306F',
      source: { title: '源氏物語', holder: '国文学研究資料館' }, licence: 'CC BY-SA 4.0' }
    expect(cropMeta(record, fmt(en))).toEqual({
      title: `Unassigned crop of ${ha} · 源氏物語`,
      description: `Unassigned crop of ${ha} in 源氏物語 · 国文学研究資料館 · CC BY-SA 4.0`,
    })
    expect(cropMeta(record, fmt(ja))).toEqual({
      title: `「${ha}」の未割り当ての切り出し · 源氏物語`,
      description: `源氏物語にある「${ha}」の未割り当ての切り出し · 国文学研究資料館 · CC BY-SA 4.0`,
    })
    expect(cropMeta({ ...record, source: null, holder: null, licence: 'unknown' }, fmt(en))).toEqual({
      title: `Unassigned crop of ${ha}`,
      description: `Unassigned crop of ${ha}`,
    })
  })

  it('uses unassigned-crop wording without a character when an unassigned crop has no grapheme, and omits unknown licence', () => {
    const record = { id: 'krm:1', label: '〓', written_character: null, identity_status: 'unassigned',
      source: { title: '大蔵経', holder: '国立国会図書館' }, licence: 'unknown' }
    expect(cropMeta(record, fmt(en))).toEqual({
      title: 'Unassigned crop · 大蔵経',
      description: 'Unassigned crop in 大蔵経 · 国立国会図書館',
    })
    expect(cropMeta(record, fmt(ja))).toEqual({
      title: '未割り当ての切り出し · 大蔵経',
      description: '大蔵経の未割り当ての切り出し · 国立国会図書館',
    })
    expect(cropMeta({ id: 'krm:2', label: '〓', written_character: null, identity_status: 'unassigned' }, fmt(en))).toEqual({
      title: 'Unassigned crop',
      description: 'Unassigned crop',
    })
  })
})
