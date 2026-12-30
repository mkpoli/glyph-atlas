import { characterPaths, characterShardCount, index } from '$lib/sitemap.js'

export async function GET({ fetch, url }) {
  const shards = characterShardCount((await characterPaths(fetch, url.origin)).length)
  return index(url.origin, shards)
}
