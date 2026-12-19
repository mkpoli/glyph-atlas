#!/usr/bin/env bun
/**
 * Cross-checks the interface strings against the locale catalogues.
 *
 * Static analysis only: it reads every `.js`/`.svelte` file under `src`, finds each `t(...)` call
 * and pulls out the literal keys inside it — including both branches of a ternary such as
 * `t(ok ? 'a.b' : 'a.c')`. A template-literal key such as `` t(`script.${key}`) `` cannot be resolved
 * statically; those are turned into a wildcard pattern (`script.*`) instead, and any catalogue key the
 * pattern matches counts as used.
 *
 * Fails the run if:
 *   - a literal key the source calls is missing from en.json (a plural key counts as present when
 *     either the bare key or both `.one` and `.other` exist);
 *   - en.json holds a key that no source file's literal or wildcard use reaches;
 *   - a non-English locale holds a key that is not in en.json, other than a `.zero` form of one;
 *   - a catalogue lacks the `@locale` entry that names it and gives its `base` language;
 *   - a non-English locale lacks an en.json key, other than a plural form its base language never
 *     selects (`.one` in Japanese), since the interface would show that string in English; a
 *     catalogue that a script builds from another (`GENERATED`) is only reported.
 *
 * Run with: bun tools/i18n-check.mjs
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, extname } from 'node:path'

const ROOT = join(import.meta.dir, '..')
const SRC = join(ROOT, 'src')
const LOCALES_DIR = join(ROOT, 'src/locales')
/** Catalogues written by a script from another catalogue: their gaps close once the script's inputs cover them. */
const GENERATED = new Map([['vi-Hani', 'scripts/build_vi_hani.py']])
const PLURAL_SUFFIXES = ['zero', 'one', 'two', 'few', 'many', 'other']

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry)
    const info = statSync(path)
    if (info.isDirectory()) walk(path, out)
    else if (['.js', '.svelte'].includes(extname(entry))) out.push(path)
  }
  return out
}

/** Every balanced `t(...)`, `around(...)` or `withText(...)` call's key expression — up to the top-level comma before `params`. */
function tCalls(text) {
  const calls = []
  const re = /\b(?:t|around|withText)\(/g
  let match
  while ((match = re.exec(text))) {
    let depth = 1, i = match.index + match[0].length
    const start = i
    let keyEnd = -1
    while (i < text.length && depth > 0) {
      const ch = text[i]
      if (ch === '(' || ch === '{' || ch === '[') depth++
      else if (ch === ')' || ch === '}' || ch === ']') depth--
      else if (ch === ',' && depth === 1 && keyEnd < 0) keyEnd = i
      else if (ch === "'" || ch === '"' || ch === '`') {
        // Skip over a whole string so a comma or bracket inside it is never mistaken for structure.
        i++
        while (i < text.length && text[i] !== ch) { if (text[i] === '\\') i++; i++ }
      }
      i++
    }
    calls.push(text.slice(start, keyEnd >= 0 ? keyEnd : i - 1))
  }
  return calls
}

const KEY = '[a-zA-Z0-9_.-]+'
const literalRe = new RegExp(`['"\`](${KEY})['"\`]`, 'g')
// A template literal key with one or more `${...}` holes, e.g. `script.${key}` or `issue.${id}.title`.
const templateRe = /`([a-zA-Z0-9_.-]*(?:\$\{[^}]*\}[a-zA-Z0-9_.-]*)+)`/g
// Strip comparison literals inside ternary conditions (e.g. `selected === 'streak' ? ...`).
const comparisonRe = /(?:===?|!==?)\s*['"`][^'"`]*['"`]|['"`][^'"`]*['"`]\s*(?:===?|!==?)/g

const usedLiteral = new Set()
const usedPatterns = []

/** Extract string values from top-level object literals (e.g. `const PREDICATE_KEYS = { ... }`) indexed in `t(...)`. */
function lookupTables(text) {
  const tables = new Map()
  const re = /\bconst\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\{([^}]*)\}/g
  let m
  while ((m = re.exec(text))) {
    const values = []
    for (const entry of m[2].matchAll(/:\s*['"`]([a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+)['"`]/g)) values.push(entry[1])
    if (values.length) tables.set(m[1], values)
  }
  return tables
}

for (const file of walk(SRC)) {
  const text = readFileSync(file, 'utf8')
  const tables = lookupTables(text)
  for (const call of tCalls(text)) {
    // Literal keys: every quoted, non-templated token that looks like a key. This also picks up
    // both sides of a ternary passed as the first argument, while ignoring comparison operands.
    // A template's keys are its pattern's, below: what its `${...}` hole compares or chooses between is no key.
    const cleaned = call.replace(/`[^`]*\$\{[^`]*`/g, '').replace(comparisonRe, '')
    for (const m of cleaned.matchAll(literalRe)) usedLiteral.add(m[1])
    for (const m of call.matchAll(templateRe)) {
      const pattern = '^' + m[1].replace(/\$\{[^}]*\}/g, '[a-zA-Z0-9_-]+').replace(/\./g, '\\.') + '$'
      usedPatterns.push(new RegExp(pattern))
    }
    for (const [name, values] of tables) {
      if (new RegExp(`\\b${name}\\s*\\[`).test(call)) {
        for (const v of values) usedLiteral.add(v)
      }
    }
  }
}

function isUsed(key) {
  if (usedLiteral.has(key)) return true
  const dot = key.lastIndexOf('.')
  const suffix = dot >= 0 ? key.slice(dot + 1) : ''
  const base = PLURAL_SUFFIXES.includes(suffix) ? key.slice(0, dot) : null
  if (base && usedLiteral.has(base)) return true
  return usedPatterns.some(p => p.test(key) || (base && p.test(base)))
}

let failed = false

/** A catalogue's messages, without the `@locale` entry that describes it. */
function catalogue(file) {
  const { '@locale': about, ...messages } = JSON.parse(readFileSync(join(LOCALES_DIR, file), 'utf8'))
  if (typeof about?.name !== 'string' || typeof about?.base !== 'string') {
    failed = true
    console.error(`${file} lacks an @locale entry with a name and a base language.`)
  }
  return messages
}

const en = catalogue('en.json')
const enKeys = Object.keys(en)
const enKeySet = new Set(enKeys)

// 1. Every literal key the source calls must resolve in en.json (bare, or a complete plural pair).
const missing = []
for (const key of usedLiteral) {
  if (enKeySet.has(key)) continue
  if (enKeySet.has(`${key}.one`) && enKeySet.has(`${key}.other`)) continue
  missing.push(key)
}
if (missing.length) {
  failed = true
  console.error(`Missing from en.json (${missing.length}):`)
  for (const key of missing.sort()) console.error(`  ${key}`)
}

// 2. Every en.json key must be reachable from some literal or wildcard use in the source.
const unused = enKeys.filter(key => !isUsed(key))
if (unused.length) {
  failed = true
  console.error(`In en.json but unused by any src/ call (${unused.length}):`)
  for (const key of unused.sort()) console.error(`  ${key}`)
}

// 3. A translated locale may lag behind en.json (informational), but never invent its own keys.
for (const file of readdirSync(LOCALES_DIR)) {
  if (file === 'en.json') continue
  const tag = file.replace(/\.json$/, '')
  const messages = catalogue(file)
  const localeKeys = Object.keys(messages)
  const foreign = localeKeys.filter(key => !enKeySet.has(key) && !(key.endsWith('.zero') && enKeySet.has(key.slice(0, -5))))
  if (foreign.length) {
    failed = true
    console.error(`${tag}.json has keys not in en.json (${foreign.length}):`)
    for (const key of foreign.sort()) console.error(`  ${key}`)
  }
  // A plural form the language never selects (`.one` in Japanese) needs no entry.
  const { base } = JSON.parse(readFileSync(join(LOCALES_DIR, file), 'utf8'))['@locale'] ?? {}
  const categories = new Set(new Intl.PluralRules(base).resolvedOptions().pluralCategories)
  const unselected = key => {
    const suffix = key.slice(key.lastIndexOf('.') + 1)
    return PLURAL_SUFFIXES.includes(suffix) && !categories.has(suffix) && enKeySet.has(`${key.slice(0, -suffix.length)}other`)
  }
  const lacking = enKeys.filter(key => !(key in messages) && !unselected(key))
  if (lacking.length && GENERATED.has(tag)) {
    console.log(`${tag}: lacks ${lacking.length} en.json keys; add the words its table lacks and rebuild it with ${GENERATED.get(tag)}`)
  } else if (lacking.length) {
    failed = true
    console.error(`${tag}.json lacks ${lacking.length} en.json keys, shown in English:`)
    for (const key of lacking.sort()) console.error(`  ${key}`)
  }
}

if (failed) { console.error('i18n-check failed.'); process.exit(1) }
console.log(`i18n-check passed. en.json has ${enKeys.length} keys.`)
