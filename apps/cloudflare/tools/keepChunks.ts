// A deploy replaces the site's static files, and a tab opened on the build before it still asks for that
// build's chunks when it loads a page or a part lazily. This keeps recent builds' `_app/immutable` files in
// a store on the deploying machine and puts the ones the new build lacks beside it, so those tabs go on
// loading. The files are named by their content, so an old one never shadows a new one, and wrangler
// uploads only the files the account does not hold yet.
//
//   bun tools/keepChunks.ts [build directory]   (default ../review/.svelte-kit/cloudflare)
//
// The store is $GLYPH_ATLAS_CHUNKS, else $XDG_DATA_HOME/glyph-atlas/immutable-chunks. A file leaves it
// KEEP_DAYS after the last build that held it, and never while it belongs to the build deployed before.
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, renameSync, statSync, unlinkSync, utimesSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, relative } from 'node:path'

export const KEEP_DAYS = 7
/** Workers serves at most this many static files a version; the kept files stop short of it. */
export const MAX_FILES = 19_000
/** The list of the last build's chunks, kept beside the chunks. */
const LAST_BUILD = 'last-build.txt'
/** A copy left half-written by a run that stopped is removed after this long. */
const PARTIAL_MS = 3_600_000

/** Run `act`, taking a file that another deploy removed meanwhile as already gone. */
function unlessGone<T>(act: () => T): T | undefined {
  try { return act() } catch (error) { if ((error as { code?: string }).code !== 'ENOENT') throw error }
}

function files(root: string, dir = root, out: string[] = []): string[] {
  const entries = unlessGone(() => readdirSync(dir, { withFileTypes: true })) ?? []
  for (const entry of entries) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) files(root, path, out)
    else if (entry.isFile() && (dir !== root || entry.name !== LAST_BUILD)) out.push(relative(root, path))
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
  mkdirSync(store, { recursive: true })
  // The build live until this deploy: its tabs are the ones most likely open, however long ago it was built.
  const previous = new Set((unlessGone(() => readFileSync(join(store, LAST_BUILD), 'utf8')) ?? '').split('\n').filter(Boolean))
  for (const path of built) {
    const target = join(store, path)
    if (!existsSync(target)) stored++
    // Placed again when another deploy expired it after the check above, and dated now either way.
    if (!existsSync(target) || unlessGone(() => (utimesSync(target, seen, seen), true)) === undefined) {
      place(join(immutable, path), target)
      unlessGone(() => utimesSync(target, seen, seen))
    }
  }
  const kept: { path: string, at: number }[] = []
  for (const path of files(store)) {
    const at = unlessGone(() => statSync(join(store, path)).mtimeMs)
    if (at === undefined) continue
    if (path.endsWith('.partial')) { if (now - at > PARTIAL_MS) unlessGone(() => unlinkSync(join(store, path))); continue }
    if (now - at > keepDays * 86_400_000 && !previous.has(path)) { unlessGone(() => unlinkSync(join(store, path))); pruned++; continue }
    if (!own.has(path)) kept.push({ path, at: previous.has(path) ? now : at })
  }
  // Newest first, so a build near the limit keeps the chunks the most recent tabs ask for.
  kept.sort((a, b) => b.at - a.at)
  const room = Math.max(0, maxFiles - files(build).length)
  for (const { path } of kept.slice(0, room)) {
    unlessGone(() => place(join(store, path), join(immutable, path)))
    if (existsSync(join(immutable, path))) added++
  }
  writeFileSync(join(store, `${LAST_BUILD}.${process.pid}.partial`), built.join('\n') + '\n')
  renameSync(join(store, `${LAST_BUILD}.${process.pid}.partial`), join(store, LAST_BUILD))
  return { stored, pruned, added, total: built.length + added }
}

if (import.meta.main) {
  const build = process.argv[2] ?? join(import.meta.dir, '..', '..', 'review', '.svelte-kit', 'cloudflare')
  const store = process.env.GLYPH_ATLAS_CHUNKS
    ?? join(process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share'), 'glyph-atlas', 'immutable-chunks')
  const result = keepChunks({ build, store })
  console.log(`chunks: ${result.stored} new stored, ${result.pruned} expired, ${result.added} earlier ones kept beside ${result.total - result.added}`)
}
