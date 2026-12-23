// Builds the Worker's IDS search from a checkout of ids-input at COMMIT:
//
//   bun scripts/build_ids_search.mjs ../ids-input
//
// - `apps/cloudflare/src/idsStructural.generated.js`: ids-input's whole-character structural search
//   (`src/core/structural-search.js`), bundled with what it imports.
// - `apps/review/static/data/ids-search.json.gz`: the descriptions it reads (`ids`, a line a character: the
//   character, then its descriptions, by tabs) and the component forms it takes as equal (`forms`).
//   The descriptions are the rows of `data/ids-corpus.json.gz` that come from SOURCES; CHISE's rows are GPL and left out.
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { gunzipSync, gzipSync } from 'node:zlib'

const COMMIT = 'cf096455b70dfca7c926f9c31943d5b8b663f2e5'
const SOURCES = ['babelstone', 'yibai-lv1', 'ids-project', 'tangut-layers']
const root = resolve(import.meta.dir, '..')
const from = resolve(process.argv[2] ?? join(root, '../ids-input'))
const head = execFileSync('git', ['-C', from, 'rev-parse', 'HEAD']).toString().trim()
if (head !== COMMIT) throw new Error(`${from} is at ${head}, not ${COMMIT}`)
if (execFileSync('git', ['-C', from, 'status', '--porcelain', '--', 'src', 'data']).toString().trim()) throw new Error(`${from} has changes in src or data`)

const built = await Bun.build({ entrypoints: [join(from, 'src/core/structural-search.js')], target: 'browser', format: 'esm', minify: { whitespace: true, syntax: true } })
if (!built.success) throw new AggregateError(built.logs, 'the search did not bundle')
writeFileSync(join(root, 'apps/cloudflare/src/idsStructural.generated.js'),
  `// @ts-nocheck\n// Written by scripts/build_ids_search.mjs from ids-input (MIT) at ${COMMIT}; do not edit.\n${await built.outputs[0].text()}`)
writeFileSync(join(root, 'apps/cloudflare/src/idsStructural.generated.d.ts'), `// Written by scripts/build_ids_search.mjs; do not edit.
export function createStructuralSearch(table: { get(char: string): string[] | undefined; keys(): Iterable<string> }, options?: { forms?: Map<string, string> }): {
  search(query: string, options?: { limit?: number }): { hits: { char: string }[]; total: number; problem?: 'empty' | 'pattern' };
};
`)

const { readStructuralForms } = await import(join(from, 'src/core/search.js'))
const { parse } = await import(join(from, 'src/core/ids.js'))
const corpus = JSON.parse(gunzipSync(readFileSync(join(from, 'data/ids-corpus.json.gz'))).toString())
const wanted = new Set(SOURCES.map(id => {
  const at = corpus.sources.findIndex(source => source.id === id)
  if (at < 0 || /GPL/.test(corpus.provenance[at].licence)) throw new Error(`the corpus has no source ${id} to use`)
  return at
}))
const table = new Map()
for (const [subject, text, , provenance, , , status] of corpus.descriptions.rows) {
  if (status !== 'ready' || !subject.startsWith('ucs:') || !provenance.some(at => wanted.has(at))) continue
  // A row's regions stand in brackets at its end and a note on its shape in braces before it; neither is part of the description.
  const written = text.replace(/\([^)]*\)$/u, '').replace(/^\{[^}]*\}(?=[⿰-⿿㇯〾])/u, ''), { tree, problem } = parse(written)
  if (problem || !tree || typeof tree === 'string') continue
  const char = String.fromCodePoint(parseInt(subject.slice(4), 16)), held = table.get(char)
  if (!held) table.set(char, [written])
  else if (!held.includes(written)) held.push(written)
}
const ids = [...table].sort(([a], [b]) => a.codePointAt(0) - b.codePointAt(0)).map(([char, texts]) => [char, ...texts].join('\t')).join('\n')
const forms = Object.fromEntries([...readStructuralForms(readFileSync(join(from, 'data/component-forms.tsv'), 'utf8'))].sort(([a], [b]) => a < b ? -1 : 1))
const packed = gzipSync(JSON.stringify({ source: `mkpoli/ids-input@${COMMIT}`, sources: SOURCES, forms, ids }), { level: 9 })
writeFileSync(join(root, 'apps/review/static/data/ids-search.json.gz'), packed)
console.log(`${table.size} characters, ${Object.keys(forms).length} forms, ${packed.length} bytes`)
