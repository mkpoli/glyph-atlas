#!/usr/bin/env bun
/**
 * Writes `src/lib/grassHeads.json`: each character whose Sans glyph splits a grass head in two (菄,
 * 艼 …), with its sequence written as the glyph draws it (⿱艹󠄂東). Atlas Sans and the composer's
 * Sans export draw these characters from the same Noto Sans CJK JP outline; a character the export
 * draws from a fallback font is left out, since Atlas Sans may draw it from another one.
 *
 *   bun apps/review/tools/build-grass-heads.mjs BABELSTONE_IDS_TSV_GZ
 *
 * The argument is ids-input's `data/babelstone-ids.tsv.gz`; only its characters with a grass head
 * are read from the export.
 */
import { gunzipSync } from 'node:zlib'
import { readFileSync, writeFileSync } from 'node:fs'
import { fromUrl } from 'han-compose/loader'
import { Composer } from 'han-compose/compose'
import { grassShape } from 'han-compose/variants'
import { composerBase } from '../src/lib/composer/base.js'

const SPLIT = '艹\u{E0102}'
const ids = process.argv[2]
if (!ids) { console.error('usage: bun apps/review/tools/build-grass-heads.mjs BABELSTONE_IDS_TSV_GZ'); process.exit(2) }
const chars = gunzipSync(readFileSync(ids)).toString().split('\n')
  .filter(line => line && !line.startsWith('#') && line.split('\t')[1]?.includes('艹')).map(line => line.split('\t')[0])

const source = fromUrl(composerBase())
await source.ready()
const write = node => typeof node === 'string' ? node : node[0] + node.slice(1).map(write).join('')
/** Each way of writing the plain grass heads of `node` split or joined, the plain one first. */
function* spellings(node) {
  if (typeof node === 'string') { yield node; if (node === '艹') yield SPLIT; return }
  const [op, ...parts] = node
  const each = parts.map(part => [...spellings(part)])
  const walk = function* (at, made) {
    if (at === each.length) { yield [op, ...made]; return }
    for (const option of each[at]) yield* walk(at + 1, [...made, option])
  }
  yield* walk(0, [])
}

const table = {}
const BATCH = 200
for (let at = 0; at < chars.length; at += BATCH) {
  const batch = chars.slice(at, at + BATCH)
  for (;;) {
    const store = source.store(), composer = new Composer(store, { fontStyle: 'sans' })
    const found = {}
    for (const char of batch) {
      const sequence = composer.sequenceOf(char), record = composer.glyphRecord(char)
      if (!sequence || record?.v !== 1) continue
      const node = composer.parse(sequence)
      if (!Array.isArray(node) || composer.grassAgrees(char, node)) continue
      const drawn = [...spellings(node)].slice(1).find(option => composer.grassAgrees(char, option))
      if (drawn) found[char] = write(drawn)
    }
    if (store.missing.size) { await source.load(store.missing); continue }
    Object.assign(table, found)
    break
  }
}
const sorted = Object.fromEntries(Object.entries(table).sort(([a], [b]) => a.codePointAt(0) - b.codePointAt(0)))
writeFileSync(new URL('../src/lib/grassHeads.json', import.meta.url), JSON.stringify(sorted, null, 1) + '\n')
console.log(`${Object.keys(sorted).length} characters split a grass head`)
