#!/usr/bin/env bun
/**
 * Fails when a component's markup uses a component that nothing in the file brings in.
 *
 * Svelte compiles such a tag without a warning, and the page throws a ReferenceError only when the
 * branch that holds the tag renders. A name counts as brought in when the script block mentions it or
 * the markup binds it, as in `{#await import('./A.svelte') then { default: A }}`.
 *
 * Run with: bun tools/components-check.mjs
 */
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(import.meta.dir, '..', 'src')

export function undefinedComponents(source) {
  const scripts = [...source.matchAll(/<script\b[\s\S]*?<\/script>/g)].map(m => m[0].replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '')).join('\n')
  const markup = source.replace(/<(script|style)\b[\s\S]*?<\/\1>|<!--[\s\S]*?-->/g, '')
  const blocks = [...markup.matchAll(/\{(?:#await|:then|#each|#snippet|@const)[^<]*/g)].map(m => m[0]).join('\n')
  const names = new Set([...markup.matchAll(/<([A-Z]\w*)(?=[\s/>])/g)].map(m => m[1]))
  return [...names].filter(name => !new RegExp(`\\b${name}\\b`).test(scripts + '\n' + blocks)).sort()
}

if (import.meta.main) {
  const files = readdirSync(SRC, { recursive: true }).filter(file => file.endsWith('.svelte')).sort()
  const faults = files.flatMap(file => undefinedComponents(readFileSync(join(SRC, file), 'utf8')).map(name => `src/${file}: <${name}> is not imported`))
  if (faults.length) { console.error(faults.join('\n')); process.exit(1) }
  console.log(`components: ${files.length} files, every component imported`)
}
