import { describe, expect, it } from 'bun:test'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, utimesSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { keepChunks } from './keepChunks'

const DAY = 86_400_000
function write(path: string, text: string) { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, text) }
function build(root: string, chunks: Record<string, string>) {
  write(join(root, '_app', 'version.json'), '{}')
  for (const [path, text] of Object.entries(chunks)) write(join(root, '_app', 'immutable', path), text)
  return root
}

describe('keepChunks', () => {
  it('puts the previous build\'s chunks beside the next one and leaves the new ones as built', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    const store = join(dir, 'store')
    const first = build(join(dir, 'a'), { 'nodes/1.old.js': 'old node', 'chunks/shared.js': 'shared' })
    expect(keepChunks({ build: first, store, now: 10 * DAY })).toEqual({ stored: 2, pruned: 0, added: 0, total: 2 })
    const second = build(join(dir, 'b'), { 'nodes/1.new.js': 'new node', 'chunks/shared.js': 'shared' })
    expect(keepChunks({ build: second, store, now: 11 * DAY })).toEqual({ stored: 1, pruned: 0, added: 1, total: 3 })
    expect(readFileSync(join(second, '_app/immutable/nodes/1.old.js'), 'utf8')).toBe('old node')
    expect(readFileSync(join(second, '_app/immutable/nodes/1.new.js'), 'utf8')).toBe('new node')
  })

  it('drops a chunk no build has held for the keeping time, and keeps one a later build held again', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    const store = join(dir, 'store')
    keepChunks({ build: build(join(dir, 'a'), { 'chunks/gone.js': 'g', 'chunks/again.js': 'a' }), store, now: 1 * DAY })
    keepChunks({ build: build(join(dir, 'b'), { 'chunks/again.js': 'a' }), store, now: 6 * DAY })
    const late = build(join(dir, 'c'), { 'chunks/new.js': 'n' })
    expect(keepChunks({ build: late, store, now: 9 * DAY, keepDays: 7 })).toEqual({ stored: 1, pruned: 1, added: 1, total: 2 })
    expect(existsSync(join(late, '_app/immutable/chunks/gone.js'))).toBe(false)
    expect(existsSync(join(store, 'chunks/gone.js'))).toBe(false)
    expect(existsSync(join(late, '_app/immutable/chunks/again.js'))).toBe(true)
  })

  it('stops short of the file limit, keeping the most recently built chunks', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    const store = join(dir, 'store')
    write(join(store, 'chunks/older.js'), 'o'); utimesSync(join(store, 'chunks/older.js'), new Date(DAY), new Date(DAY))
    write(join(store, 'chunks/newer.js'), 'n'); utimesSync(join(store, 'chunks/newer.js'), new Date(2 * DAY), new Date(2 * DAY))
    const next = build(join(dir, 'b'), { 'chunks/now.js': 'x' })
    // The build holds version.json and now.js; room for one more.
    expect(keepChunks({ build: next, store, now: 3 * DAY, maxFiles: 3 }).added).toBe(1)
    expect(existsSync(join(next, '_app/immutable/chunks/newer.js'))).toBe(true)
    expect(existsSync(join(next, '_app/immutable/chunks/older.js'))).toBe(false)
  })

  it('refuses a directory with no build in it', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    expect(() => keepChunks({ build: dir, store: join(dir, 'store') })).toThrow('build the site first')
  })
})

describe('keepChunks across a long gap', () => {
  it('keeps the build deployed before, however long ago it was built', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    const store = join(dir, 'store')
    keepChunks({ build: build(join(dir, 'a'), { 'nodes/1.live.js': 'live' }), store, now: 0 })
    const next = build(join(dir, 'b'), { 'nodes/1.next.js': 'next' })
    expect(keepChunks({ build: next, store, now: 30 * DAY, keepDays: 7 })).toEqual({ stored: 1, pruned: 0, added: 1, total: 2 })
    expect(existsSync(join(next, '_app/immutable/nodes/1.live.js'))).toBe(true)
    // A build later, the one replaced two deploys ago is dropped by its own date; the previous one stays.
    const third = build(join(dir, 'c'), { 'nodes/1.third.js': 'third' })
    expect(keepChunks({ build: third, store, now: 31 * DAY, keepDays: 7 }).pruned).toBe(1)
    expect(existsSync(join(third, '_app/immutable/nodes/1.next.js'))).toBe(true)
  })

  it('removes a copy a stopped run left half-written once it is an hour old', () => {
    const dir = mkdtempSync(join(tmpdir(), 'keep-chunks-'))
    const store = join(dir, 'store')
    write(join(store, 'chunks/x.js.123.partial'), 'half'); utimesSync(join(store, 'chunks/x.js.123.partial'), new Date(0), new Date(0))
    const next = build(join(dir, 'b'), { 'chunks/now.js': 'x' })
    expect(keepChunks({ build: next, store, now: DAY }).added).toBe(0)
    expect(existsSync(join(store, 'chunks/x.js.123.partial'))).toBe(false)
  })
})
