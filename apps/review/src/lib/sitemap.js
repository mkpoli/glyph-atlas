import { HREFLANG, LOCALES, localize } from './i18n.svelte.js'
import { familyCodes } from './forms.js'
import { graphemeCounts } from './client.js'
import { hasCharacterPage, pointOf } from './issues.js'
import { characterAddress, graphemeAddress, slug } from './addresses.js'
import { keyText } from './codePoints.js'
import { BLOG_POSTS } from './blog/posts.js'

const escape = value => value.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
const xml = body => new Response(`<?xml version="1.0" encoding="UTF-8"?>\n${body}\n`, {
  headers: { 'content-type': 'application/xml; charset=utf-8', 'cache-control': 'public, max-age=86400' },
})

export const CHARACTER_SHARD_SIZE = 5000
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
 * code for. A language without such a code is listed on its own, outside that set.
 */
export function urlset(origin, paths, tags) {
  const address = (path, tag) => escape(origin + localize(path, tag))
  const entry = path => {
    const links = [...HREFLANG.map(locale => `<xhtml:link rel="alternate" hreflang="${locale.tag}" href="${address(path, locale.tag)}"/>`),
      `<xhtml:link rel="alternate" hreflang="x-default" href="${escape(origin + path)}"/>`].join('')
    return tags.map(tag => `  <url><loc>${address(path, tag)}</loc>${HREFLANG.some(locale => locale.tag === tag) ? links : ''}</url>`).join('\n')
  }
  return xml(`<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">
${paths.map(entry).join('\n')}
</urlset>`)
}

/** Public landing pages and each character's forms; /forms itself redirects to a family. */
export async function pagePaths(fetch) {
  const paths = ['/', '/about', '/blog', ...BLOG_POSTS.map(post => `/blog/${post.slug}`), '/changelog', '/contact', '/datasets', '/graphemes', '/hierarchy', '/privacy', '/ranking', '/roadmap', '/stemma', '/style-space', '/timeline', '/typeset', '/unencoded']
  paths.push(...((await familyCodes(fetch)) ?? []).map(code => '/forms/' + slug(code)))
  return paths
}

/** A page for every single form and every grapheme the collection holds crops of. In the
 *  order of their addresses as text, so the same collection is the same file. */
export async function characterPaths(fetch) {
  const rows = (await graphemeCounts({ fetch })).map(([label, grapheme, collected, corpus, claimed]) => ({ label, grapheme, collected, corpus, claimed: claimed ? true : undefined }))
  const held = rows.filter(row => row.collected > 0)
  return [...new Set([
    ...held.filter(({ grapheme }) => hasCharacterPage(keyText(grapheme) ?? '')).map(({ grapheme }) => graphemeAddress(grapheme, keyText(grapheme))),
    ...held.filter(({ label }) => hasCharacterPage(label)).map(({ label }) => characterAddress(pointOf(label))),
  ])].sort()
}
