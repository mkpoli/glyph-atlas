#!/usr/bin/env bun
/**
 * Writes `src/lib/slotHints.json`: the components that most often fill each operator's slots, for the
 * IDS editor to offer while a part is edited, most characters first with how many use each there.
 *
 *   bun apps/review/tools/build-slot-hints.mjs PATH/TO/ids-input/src/core/slot-hints.json
 *
 * The argument is ids-input's own count over BabelStone IDS and Yi Bai's IDS; its sources are kept in
 * the output. The counts describe those descriptions, and are no measure of how often a text uses a part.
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { arity, isComponent } from '../src/lib/ids.js'

/** How many components a slot offers: three rows of eight. */
const SHOWN = 24
const { operators, sources } = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const slots = Object.fromEntries(operators.filter(({ op }) => arity(op)).map(({ op, slots }) =>
  [op, slots.map(({ hints }) => hints.filter(([part]) => isComponent(part)).slice(0, SHOWN))]))
const from = sources.map(({ id, url, version }) => ({ id, url, version }))
writeFileSync(new URL('../src/lib/slotHints.json', import.meta.url), JSON.stringify({ sources: from, slots }) + '\n')
