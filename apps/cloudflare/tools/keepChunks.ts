// A deploy replaces the site's static files, and a tab opened on the build before it still asks for that
// build's chunks when it loads a page or a part lazily. This keeps recent builds' `_app/immutable` files in
// a store on the deploying machine and puts the ones the new build lacks beside it, so those tabs go on
// loading. The files are named by their content, so an old one never shadows a new one, and wrangler
// uploads only the files the account does not hold yet.
//
//   bun tools/keepChunks.ts [build directory]   (default ../review/.svelte-kit/cloudflare)
//
// The store is $GLYPH_ATLAS_CHUNKS, else $XDG_DATA_HOME/glyph-atlas/immutable-chunks. A file leaves it
// KEEP_DAYS after the last build that held it.
import { copyFileSync, existsSync, mkdirSync, readdirSync, renameSync, statSync, unlinkSync, utimesSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, relative } from 'node:path'

export const KEEP_DAYS = 7
/** Workers serves at most this many static files a version; the kept files stop short of it. */
export const MAX_FILES = 19_000

function files(root: string, dir = root, out: string[] = []): string[] {
  if (!existsSync(dir)) return out
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) files(root, path, out)
    else if (entry.isFile()) out.push(relative(root, path))
  }
  return out
}

/** Copy through a temporary name, so a deploy running beside this one never reads half a file. */
function place(from: string, to: string) {
  mkdirSync(dirname(to), { recursive: true })
  const partial = `${to}.${process.pid}.partial`
  copyFileSync(from, partial)
  renameSync(partial, to)
}

/**
 * Store the build's chunks (a chunk built again counts as seen now), drop stored chunks no build has held
 * for `keepDays`, and copy the rest into the build. `{ stored, pruned, added, total }`.
 */
export function keepChunks({ build, store, keepDays = KEEP_DAYS, now = Date.now(), maxFiles = MAX_FILES }:
  { build: string, store: string, keepDays?: number, now?: number, maxFiles?: number }) {
  const immutable = join(build, '_app', 'immutable')
  if (!existsSync(immutable)) throw new Error(`${immutable} does not exist: build the site first`)
  const built = files(immutable)
  const own = new Set(built)
  let stored = 0, pruned = 0, added = 0
  const seen = new Date(now)
  for (const path of built) {
    const target = join(store, path)
    if (!existsSync(target)) { place(join(immutable, path), target); stored++ }
    utimesSync(target, seen, seen)
  }
  const kept: { path: string, at: number }[] = []
  for (const path of files(store)) {
    const at = statSync(join(store, path)).mtimeMs
    if (path.endsWith('.partial')) continue
    if (now - at > keepDays * 86_400_000) { unlinkSync(join(store, path)); pruned++; continue }
    if (!own.has(path)) kept.push({ path, at })
  }
  // Newest first, so a build near the limit keeps the chunks the most recent tabs ask for.
  kept.sort((a, b) => b.at - a.at)
  const room = Math.max(0, maxFiles - files(build).length)
  for (const { path } of kept.slice(0, room)) { place(join(store, path), join(immutable, path)); added++ }
  return { stored, pruned, added, total: built.length + added }
}

if (import.meta.main) {
  const build = process.argv[2] ?? join(import.meta.dir, '..', '..', 'review', '.svelte-kit', 'cloudflare')
  const store = process.env.GLYPH_ATLAS_CHUNKS
    ?? join(process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share'), 'glyph-atlas', 'immutable-chunks')
  const result = keepChunks({ build, store })
  console.log(`chunks: ${result.stored} new stored, ${result.pruned} expired, ${result.added} earlier ones kept beside ${result.total - result.added}`)
}
