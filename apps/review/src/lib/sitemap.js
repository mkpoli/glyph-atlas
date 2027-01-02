import { HREFLANG, LOCALES, localize } from './i18n.svelte.js'
import { familyCodes } from './forms.js'
import { graphemeCounts } from './client.js'
import { hasCharacterPage, pointOf } from './issues.js'
import { characterAddress, graphemeAddress, slug } from './addresses.js'
import { keyText } from './codePoints.js'
import { BLOG_POSTS } from './blog/posts.js'

const escape = value => value.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
const DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>\n'
const file = body => new Response(body, {
  headers: { 'content-type': 'application/xml; charset=utf-8', 'cache-control': 'public, max-age=86400' },
})
const xml = body => file(`${DECLARATION}${body}\n`)

export const CHARACTER_SHARD_SIZE = 5000
const CHUNK = 250
export const characterShardCount = total => Math.max(1, Math.ceil(total / CHARACTER_SHARD_SIZE))

/** The sitemap files the index names: each language's collection pages, and sharded character/grapheme sitemaps. */
export const index = (origin, characterShards = 1) => {
  const parts = Array.from({ length: Math.max(1, characterShards) }, (_, i) => i + 1)
  const paths = [
    ...LOCALES.map(locale => `/sitemaps/pages/${locale.tag}.xml`),
    ...LOCALES.flatMap(locale => parts.map(part => `/sitemaps/characters/${locale.tag}/${part}.xml`)),
  ]
  return xml(`<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${paths.map(path => `  <sitemap><loc>${escape(origin + path)}</loc></sitemap>`).join('\n')}
</sitemapindex>`)
}

/**
 * `paths` in the languages `tags`, each entry naming the page in every language search engines have a
 * code for. A language without such a code is listed on its own, outside that set. The file is written as
 * it is sent, a few hundred entries at a time: crawlers ask for many files at once, and a whole one is 5 MB.
 */
export function urlset(origin, paths, tags) {
  const address = (path, tag) => escape(origin + localize(path, tag))
  const entry = path => {
    const links = [...HREFLANG.map(locale => `<xhtml:link rel="alternate" hreflang="${locale.tag}" href="${address(path, locale.tag)}"/>`),
      `<xhtml:link rel="alternate" hreflang="x-default" href="${escape(origin + path)}"/>`].join('')
    return tags.map(tag => `  <url><loc>${address(path, tag)}</loc>${HREFLANG.some(locale => locale.tag === tag) ? links : ''}</url>`).join('\n')
  }
  const encoder = new TextEncoder()
  let at = 0
  return file(new ReadableStream({
    start(out) { out.enqueue(encoder.encode(`${DECLARATION}<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n`)) },
    pull(out) {
      if (at < paths.length) out.enqueue(encoder.encode(paths.slice(at, at += CHUNK).map(entry).join('\n') + '\n'))
      else { out.enqueue(encoder.encode('</urlset>\n')); out.close() }
    },
  }, { highWaterMark: 1 }))
}

/** Public landing pages and each character's forms; /forms itself redirects to a family. */
export async function pagePaths(fetch) {
  const paths = ['/', '/about', '/blog', ...BLOG_POSTS.map(post => `/blog/${post.slug}`), '/changelog', '/contact', '/datasets', '/graphemes', '/hierarchy', '/privacy', '/ranking', '/roadmap', '/stemma', '/style-space', '/timeline', '/typeset', '/unencoded']
  paths.push(...((await familyCodes(fetch)) ?? []).map(code => '/forms/' + slug(code)))
  return paths
}

/** How long the list of character pages is kept, in seconds. */
const LIST_KEPT = 21600
/** When this instance began to read the counts, or 0, and how often it has finished. A request may not wait on
 *  another's promise in a Worker, so the others look for the kept list again every `LOOK` ms. When a reader takes
 *  longer than `PATIENCE`, one of them reads in its place; none waits more than `PATIENCE` three times. */
let reading = 0, finished = 0
const LOOK = 250, PATIENCE = 20000

/** A page for every single form and every grapheme the collection holds crops of. In the
 *  order of their addresses as text, so the same collection is the same file. The counts they come from
 *  take tens of megabytes to read, so the list is kept at the edge as text, one address to a line. */
export async function characterPaths(fetch, origin) {
  const edge = globalThis.caches?.default, key = edge && new Request(`${origin}/__sitemap/characters?v=1`)
  const from = Date.now()
  for (;;) {
    const before = finished
    const kept = await edge?.match(key).catch(() => null)
    if (kept) return (await kept.text()).split('\n')
    if (!edge) break
    // A reader that finished while this request looked may have kept the list just after.
    if ((!reading || Date.now() - reading > PATIENCE) && finished === before) break
    if (Date.now() - from > 3 * PATIENCE) throw new Error('The list of characters is still being read.')
    await new Promise(done => setTimeout(done, LOOK))
  }
  const mine = reading = Date.now()
  try { return await readPaths(fetch, edge, key) } finally { finished++; if (reading === mine) reading = 0 }
}

async function readPaths(fetch, edge, key) {
  const paths = new Set()
  for (const [label, grapheme, collected] of await graphemeCounts({ fetch })) {
    if (!(collected > 0)) continue
    const text = keyText(grapheme)
    if (hasCharacterPage(text ?? '')) paths.add(graphemeAddress(grapheme, text))
    if (hasCharacterPage(label)) paths.add(characterAddress(pointOf(label)))
  }
  const list = [...paths].sort()
  if (list.length) await edge?.put(key, new Response(list.join('\n'), { headers: { 'cache-control': `public, max-age=${LIST_KEPT}` } })).catch(() => {})
  return list
}
