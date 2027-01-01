// A cut book as a ZIP, laid out as the glyph-cutter command line writes it: `manifest.jsonl`, `run.json` and one
// picture for each box.
import { buildZip } from '../bookZip.js'
import { cropPage } from './client.js'

const SIZE = 384, PADDING = .08
const encoder = new TextEncoder()
const digits = (value, length) => String(value).padStart(length, '0')
/** A file name's stem, kept in its own script: only what a file system refuses is replaced. */
const stem = name => name.replace(/\.[^./]+$/, '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, '_').replace(/^\.+/, '_') || 'page'

/** A folder name for each file. Two names that a file system may take for one get a number. */
export function foldersOf(pages) {
  const folders = new Map(), taken = new Set()
  for (const { source, origin } of pages) {
    if (folders.has(origin)) continue
    const base = stem(source)
    let name = base
    for (let n = 2; taken.has(name.normalize('NFC').toLowerCase()); n++) name = `${base}-${n}`
    taken.add(name.normalize('NFC').toLowerCase()); folders.set(origin, name)
  }
  return folders
}

/** Makes the ZIP of the pages that hold boxes, as they are now. `onprogress` hears how many pages are done. */
export async function bookZip(pages, { rtl, model, onprogress = () => {} } = {}) {
  // A copy: the pages may be edited while the ZIP is made. A page's boxes are replaced, never changed.
  const chosen = pages.filter(page => page.units?.length).map(page => ({ ...page })), entries = [], rows = []
  const folders = foldersOf(pages)
  for (const [done, page] of chosen.entries()) {
    const crops = await cropPage(await page.open(), page.units.map(unit => ({ ...unit.box })), { size: SIZE, padding: PADDING })
    const id = folders.get(page.origin)
    crops.forEach(({ data, crop, width }, at) => {
      const unit = page.units[at], file = `crops/${id}/p${digits(page.number, 4)}/${digits(at + 1, 4)}.png`
      entries.push({ name: file, data })
      rows.push({
        mode: 'page', source: page.source, source_id: id, page: page.number, page_size: [page.width, page.height], file, crop, size: [width, width],
        index: at + 1, box: [unit.box.x, unit.box.y, unit.box.w, unit.box.h], probability: unit.probability, kind: unit.kind, ...(unit.text ? { text: unit.text } : {}),
      })
    })
    onprogress(done + 1, chosen.length)
  }
  const run = { tool: 'glyph-atlas/cutter', ...(model ? { model } : {}), reading: rtl ? 'rtl' : 'ltr', size: SIZE, padding: PADDING, pages: chosen.length, crops: rows.length }
  return buildZip([
    { name: 'manifest.jsonl', data: encoder.encode(rows.map(row => JSON.stringify(row)).join('\n') + '\n') },
    { name: 'run.json', data: encoder.encode(JSON.stringify(run, null, 2) + '\n') },
    ...entries,
  ])
}
