// A deploy replaces the site's static files, and a tab opened on the build before it still asks for that
// build's chunks when it loads a page or a part lazily. This copies the chunks of recent builds from the
// live site into the build about to replace it, so those tabs go on loading. The live site is the one
// place every deploying machine can read. The files are named by their content, so an old one never
// shadows a new one, and wrangler uploads only the files the account does not hold yet.
//
// `wrangler deploy` runs this through `build.command` in wrangler.jsonc, so every way of deploying does.
//
// Each build carries a list of its chunks at `/_app/chunks.json`. A chunk leaves KEEP_DAYS after the last
// build that held it was replaced.
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'

export const KEEP_DAYS = 7
/** Every deploy downloads the kept files again, so their number bounds the time a deploy takes. */
export const MAX_KEPT = 3_000
export const LIST = '_app/chunks.json'
const SITE = 'https://glyphatlas.org'
const AT_ONCE = 32
const TIMEOUT_MS = 20_000
const TRIES = 3
/** Copying stops here, well inside the 20 minutes Workers Builds gives a build, and the deploy goes on. */
const BUDGET_MS = 180_000

/** The chunks a deployed build made itself, and those it kept, each with when its last build was replaced. */
export type ChunkList = { built: string[], kept: Record<string, number> }

/** A chunk's path below `_app/immutable/`, with nothing that leads out of it. */
const CHUNK = /^(?:[\w-][\w.-]*\/)*[\w-][\w.-]*$/

function files(root: string, dir = root, out: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) files(root, path, out)
    else if (entry.isFile()) out.push(relative(root, path))
  }
  return out
}

function chunkList(value: unknown): ChunkList {
  const { built, kept } = (value ?? {}) as Partial<ChunkList>
  if (!Array.isArray(built) || !kept || typeof kept !== 'object') throw new Error(`${LIST} is no chunk list`)
  return {
    built: built.filter(path => typeof path === 'string' && CHUNK.test(path)),
    kept: Object.fromEntries(Object.entries(kept).filter(([path, at]) => CHUNK.test(path) && Number.isFinite(at))),
  }
}

/** The file's whole content, asked for again when the connection or the server fails; undefined when the file is not there. */
async function read(url: string, get: typeof fetch, budget: AbortSignal): Promise<Uint8Array | undefined> {
  for (let attempt = 1; ; attempt++) {
    try {
      const response = await get(url, { signal: AbortSignal.any([budget, AbortSignal.timeout(TIMEOUT_MS)]), cache: 'no-store' })
      if (response.status === 404) return undefined
      if (!response.ok) throw new Error(`${url} answered ${response.status}`)
      return new Uint8Array(await response.arrayBuffer())
    } catch (error) {
      if (attempt === TRIES || budget.aborted) throw error
      await new Promise(done => setTimeout(done, attempt * 500))
    }
  }
}

/**
 * Copy the live site's chunks that the build lacks into the build, newest first, and write the build's list.
 * A chunk that cannot be read is left out and counted in `missed`.
 */
export async function keepChunks({ build, site = SITE, keepDays = KEEP_DAYS, maxKept = MAX_KEPT, now = Date.now(), get = fetch, budgetMs = BUDGET_MS }:
  { build: string, site?: string, keepDays?: number, maxKept?: number, now?: number, get?: typeof fetch, budgetMs?: number }) {
  const immutable = join(build, '_app', 'immutable')
  if (!existsSync(immutable)) throw new Error(`${immutable} does not exist: build the site first`)
  const listPath = join(build, LIST)
  // A second run on one build finds the chunks the first one added, which are not the build's own.
  const earlier = existsSync(listPath) ? chunkList(JSON.parse(readFileSync(listPath, 'utf8'))).kept : {}
  const built = files(immutable).filter(path => !(path in earlier)).sort()
  const own = new Set(built)

  const budget = AbortSignal.timeout(budgetMs)
  // A site that cannot be read must not hold back the deploy that may repair it, and this build's own list
  // is written either way, for the next deploy to read.
  let live: ChunkList = { built: [], kept: {} }, unread: string | undefined
  try {
    const text = await read(`${site}/${LIST}?at=${now}`, get, budget)
    if (text) live = chunkList(JSON.parse(new TextDecoder().decode(text)))
  } catch (error) { unread = error instanceof Error ? error.message : String(error) }
  // The live build is replaced now, so its own chunks count from now.
  const wanted = Object.entries({ ...live.kept, ...Object.fromEntries(live.built.map(path => [path, now])) })
    .filter(([path, at]) => !own.has(path) && now - at <= keepDays * 86_400_000)
    .sort((a, b) => b[1] - a[1])
    .slice(0, maxKept)

  const kept: Record<string, number> = { ...earlier }
  let missed = 0
  const queue = wanted.values()
  await Promise.all(Array.from({ length: AT_ONCE }, async () => {
    for (const [path, at] of queue) {
      const target = join(immutable, path)
      if (!existsSync(target)) {
        if (budget.aborted) { missed++; continue }
        const file = await read(`${site}/_app/immutable/${path}`, get, budget).catch(() => undefined)
        if (!file) { missed++; continue }
        mkdirSync(dirname(target), { recursive: true })
        writeFileSync(`${target}.partial`, file)
        renameSync(`${target}.partial`, target)
      }
      kept[path] = at
    }
  }))
  writeFileSync(listPath, JSON.stringify({ built, kept } satisfies ChunkList))
  return { built: built.length, kept: Object.keys(kept).length, missed, ...(unread && { unread }) }
}

if (import.meta.main && (process.env.WRANGLER_COMMAND ?? 'deploy') === 'deploy') {
  const build = process.argv[2] ?? join(import.meta.dir, '..', '..', 'review', '.svelte-kit', 'cloudflare')
  const { built, kept, missed, unread } = await keepChunks({ build })
  console.log(`chunks: ${kept} earlier ones kept beside ${built}${missed ? `, ${missed} not readable` : ''}${unread ? `; no list from the live site: ${unread}` : ''}`)
}
