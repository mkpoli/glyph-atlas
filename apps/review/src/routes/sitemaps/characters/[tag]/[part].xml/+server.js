import { error } from '@sveltejs/kit'
import { isLocale } from '$lib/i18n.svelte.js'
import { CHARACTER_SHARD_SIZE, characterPaths, characterShardCount, urlset } from '$lib/sitemap.js'

// Sharded character and grapheme sitemaps (~5,000 URLs / ~5 MB per file) so every locale stays well inside
// Cloudflare Worker memory and Sitemaps protocol limits.
export async function GET({ fetch, params, url }) {
  if (!isLocale(params.tag)) error(404, 'No such language.')
  if (!/^[1-9]\d*$/.test(params.part ?? '')) error(404, 'No such sitemap shard.')
  const part = Number.parseInt(params.part, 10)
  const paths = await characterPaths(fetch, url.origin)
  const totalShards = characterShardCount(paths.length)
  if (part > totalShards) error(404, 'No such sitemap shard.')
  const start = (part - 1) * CHARACTER_SHARD_SIZE
  return urlset(url.origin, paths.slice(start, start + CHARACTER_SHARD_SIZE), [params.tag])
}
