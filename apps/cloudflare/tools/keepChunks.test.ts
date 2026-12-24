import { describe, expect, it } from 'bun:test'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { keepChunks, LIST } from './keepChunks'

const DAY = 86_400_000
const SITE = 'https://site.test'
function write(path: string, text: string | Uint8Array) { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text) }
function build(chunks: Record<string, string | Uint8Array>) {
  const root = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
  write(join(root, '_app', 'version.json'), '{}')
  for (const [path, content] of Object.entries(chunks)) write(join(root, '_app', 'immutable', path), content)
  return root
}
/** A site serving the files of one build, or none; `failing` paths answer 503. */
function serving(root?: string, failing: string[] = []) {
  const asked: string[] = []
  const get = (async (input: string) => {
    const path = new URL(input).pathname.slice(1)
    asked.push(path)
    if (failing.includes(path)) return new Response('busy', { status: 503 })
    return root && existsSync(join(root, path)) ? new Response(new Uint8Array(readFileSync(join(root, path)))) : new Response('', { status: 404 })
  }) as unknown as typeof fetch
  return { get, asked }
}
const has = (root: string, path: string) => existsSync(join(root, '_app/immutable', path))
const list = (root: string) => JSON.parse(readFileSync(join(root, LIST), 'utf8'))

describe('keepChunks', () => {
  it('lists the build and keeps nothing where the live site has no list', async () => {
    const first = build({ 'nodes/1.js': 'one' })
    expect(await keepChunks({ build: first, site: SITE, now: 0, ...serving() })).toEqual({ built: 1, kept: 0, missed: 0 })
    expect(list(first)).toEqual({ built: ['nodes/1.js'], kept: {} })
  })

  it('puts the live build\'s chunks beside the next one, byte for byte, and leaves shared ones alone', async () => {
    const bytes = new Uint8Array([0, 255, 128, 10, 13])
    const live = build({ 'assets/old.woff2': bytes, 'chunks/shared.js': 'shared' })
    await keepChunks({ build: live, site: SITE, now: 0, ...serving() })
    const next = build({ 'nodes/new.js': 'new', 'chunks/shared.js': 'shared' })
    const { get, asked } = serving(live)
    expect(await keepChunks({ build: next, site: SITE, now: DAY, get })).toEqual({ built: 2, kept: 1, missed: 0 })
    expect(new Uint8Array(readFileSync(join(next, '_app/immutable/assets/old.woff2')))).toEqual(bytes)
    expect(asked).not.toContain('_app/immutable/chunks/shared.js')
    expect(list(next)).toEqual({ built: ['chunks/shared.js', 'nodes/new.js'], kept: { 'assets/old.woff2': DAY } })
  })

  it('counts a chunk from when its last build was replaced, and drops it after the keeping time', async () => {
    const a = build({ 'a.js': 'a' }), b = build({ 'b.js': 'b' }), c = build({ 'c.js': 'c' }), d = build({ 'd.js': 'd' })
    await keepChunks({ build: a, site: SITE, now: 0, ...serving() })
    // Live for thirty days before it is replaced, and still kept then.
    await keepChunks({ build: b, site: SITE, now: 30 * DAY, get: serving(a).get })
    await keepChunks({ build: c, site: SITE, now: 36 * DAY, get: serving(b).get })
    expect([has(c, 'a.js'), has(c, 'b.js')]).toEqual([true, true])
    await keepChunks({ build: d, site: SITE, now: 38 * DAY, get: serving(c).get })
    expect([has(d, 'a.js'), has(d, 'b.js'), has(d, 'c.js')]).toEqual([false, true, true])
  })

  it('keeps the most recently replaced chunks when there are too many', async () => {
    const a = build({ 'a.js': 'a' }), b = build({ 'b.js': 'b' }), c = build({ 'c.js': 'c' })
    await keepChunks({ build: a, site: SITE, now: 0, ...serving() })
    await keepChunks({ build: b, site: SITE, now: DAY, get: serving(a).get })
    await keepChunks({ build: c, site: SITE, now: 2 * DAY, maxKept: 1, get: serving(b).get })
    expect([has(c, 'a.js'), has(c, 'b.js')]).toEqual([false, true])
  })

  it('gives the same result when run twice on one build', async () => {
    const live = build({ 'old.js': 'old' }), next = build({ 'new.js': 'new' })
    await keepChunks({ build: live, site: SITE, now: 0, ...serving() })
    await keepChunks({ build: next, site: SITE, now: DAY, get: serving(live).get })
    const once = list(next)
    await keepChunks({ build: next, site: SITE, now: DAY, get: serving(live).get })
    expect(list(next)).toEqual(once)
  })

  it('leaves out a chunk it cannot read, and does not list it', async () => {
    const live = build({ 'good.js': 'g', 'bad.js': 'b' }), next = build({ 'new.js': 'n' })
    await keepChunks({ build: live, site: SITE, now: 0, ...serving() })
    const { get } = serving(live, ['_app/immutable/bad.js'])
    expect(await keepChunks({ build: next, site: SITE, now: DAY, get })).toEqual({ built: 1, kept: 1, missed: 1 })
    expect(list(next).kept).toEqual({ 'good.js': DAY })
    expect(has(next, 'bad.js')).toBe(false)
  })

  it('asks again for a chunk whose connection drops part way', async () => {
    const live = build({ 'old.js': 'old' }), next = build({ 'new.js': 'n' })
    await keepChunks({ build: live, site: SITE, now: 0, ...serving() })
    const { get, asked } = serving(live)
    const dropping = (async (input: string) => {
      const response = await get(input)
      if (!input.endsWith('old.js') || asked.filter(path => path.endsWith('old.js')).length > 1) return response
      return new Response(new ReadableStream({ start: controller => controller.error(new Error('reset')) }))
    }) as unknown as typeof fetch
    expect(await keepChunks({ build: next, site: SITE, now: DAY, get: dropping })).toEqual({ built: 1, kept: 1, missed: 0 })
  })

  it('stops copying from a site that stalls once its time is used up', async () => {
    const chunks = Object.fromEntries(Array.from({ length: 100 }, (_, i) => [`old${i}.js`, 'old']))
    const live = build(chunks), next = build({ 'new.js': 'n' })
    await keepChunks({ build: live, site: SITE, now: 0, ...serving() })
    const { get } = serving(live)
    const stalling = ((input: string, init: RequestInit) => input.includes(LIST) ? get(input)
      : new Promise((_, fail) => init.signal!.addEventListener('abort', () => fail(new Error('aborted'))))) as unknown as typeof fetch
    expect(await keepChunks({ build: next, site: SITE, now: DAY, get: stalling, budgetMs: 100 })).toEqual({ built: 1, kept: 0, missed: 100 })
  })

  it('still lists its own chunks when the live site cannot be read', async () => {
    const next = build({ 'new.js': 'n' })
    const result = await keepChunks({ build: next, site: SITE, now: 0, get: serving(undefined, [LIST]).get })
    expect(result).toMatchObject({ built: 1, kept: 0, unread: expect.stringContaining('503') })
    expect(list(next)).toEqual({ built: ['new.js'], kept: {} })
  })

  it('takes no path that leads out of the chunk directory', async () => {
    const live = build({ 'x.js': 'x' }), next = build({ 'new.js': 'n' })
    write(join(live, LIST), JSON.stringify({ built: ['../../evil.js', '/etc/x', 'a/../../b.js', 'x.js'], kept: { '../y.js': DAY } }))
    const { get, asked } = serving(live)
    expect((await keepChunks({ build: next, site: SITE, now: DAY, get })).kept).toBe(1)
    expect(asked).toEqual([LIST, '_app/immutable/x.js'])
  })

  it('refuses a directory with no build in it', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    expect(keepChunks({ build: dir, ...serving() })).rejects.toThrow('build the site first')
  })
})
