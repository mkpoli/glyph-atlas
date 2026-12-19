// Regenerate data/vocab/han-component-ucv-ids.json.gz with ids-input's UCV engine.
// Usage: bun scripts/build_ucv_forms_ids_input.mjs <sequences.json> <ids-input checkout> <out.json.gz>
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { gzipSync } from 'node:zlib'

const [sequenceFile, idsInput, output] = process.argv.slice(2)
if (!sequenceFile || !idsInput || !output) throw new Error('usage: sequences.json ids-input out.json.gz')
const module = path => import(pathToFileURL(join(idsInput, path)).href)
const data = JSON.parse(readFileSync(join(idsInput, 'data/ucv.json'), 'utf8'))
const { createUcvIndex } = await module('src/core/ucv.js')
const { occurrenceChoices } = await module('src/core/ucv-choice.js')
const sequences = JSON.parse(readFileSync(sequenceFile, 'utf8'))
const index = createUcvIndex(data)
let commit = process.env.IDS_INPUT_COMMIT ?? null
if (!commit) {
  try { commit = execFileSync('git', ['-C', idsInput, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim() } catch { /* source not a checkout */ }
}
const forms = {}
let count = 0
for (const [char, splits] of Object.entries(sequences)) {
  const seen = new Set(), rows = []
  for (const group of occurrenceChoices(index, char, splits)) {
    for (const form of group.forms) {
      if (!form.write || seen.has(form.write)) continue
      seen.add(form.write)
      rows.push([group.id, form.write])
    }
  }
  if (rows.length) { forms[char] = rows; count += rows.length }
}
const payload = {
  source: {
    project: 'ids-input',
    commit,
    data: 'data/ucv.json at 8302302d615ff1c1f60ae335b118b10060be0ed4 (IWDS UCV/NUCV list)',
    engine: 'src/core/ucv-choice.js occurrenceChoices',
  },
  forms,
}
writeFileSync(output, gzipSync(Buffer.from(JSON.stringify(payload))))
console.log(`${Object.keys(forms).length} characters, ${count} forms -> ${output}`)
