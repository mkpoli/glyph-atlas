// The books of the cutter, kept in this browser: their files and their boxes. A change writes its own page
// only, so a long book costs no more than a short one.
import { pagesIn, placeOf } from './sources.js'
import { samplePage } from './sample.js'
import { nameOf } from './names.js'

const NAME = 'glyph-atlas-cutter'
const asked = request => new Promise((resolve, reject) => { request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error) })
const done = transaction => new Promise((resolve, reject) => { transaction.oncomplete = () => resolve(); transaction.onabort = transaction.onerror = () => reject(transaction.error) })
const all = id => IDBKeyRange.bound([id], [id, []])

let database = null
function open() {
  return database ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(NAME, 1)
    request.onupgradeneeded = () => {
      request.result.createObjectStore('books', { keyPath: 'id' })
      request.result.createObjectStore('files', { keyPath: ['book', 'file'] })
      request.result.createObjectStore('pages', { keyPath: ['book', 'page'] })
    }
    request.onsuccess = () => { request.result.onversionchange = () => { request.result.close(); database = null }; request.result.onclose = () => { database = null }; resolve(request.result) }
    request.onerror = () => reject(request.error)
  }).catch(error => { database = null; throw error })
}

/** The kept books, the last one worked on first: `{ id, name, pages, boxes, rtl, at, changed }`. */
export async function keptBooks() {
  const books = await asked((await open()).transaction('books').objectStore('books').getAll())
  return books.sort((a, b) => b.changed - a.changed)
}

/** A book is open in one tab at a time. Gives what releases it, or null while another tab has it. */
export function hold(id) {
  if (!navigator.locks) return Promise.resolve(() => {})
  return new Promise((resolve, reject) => {
    navigator.locks.request(`${NAME}:${id}`, { ifAvailable: true }, lock => lock ? new Promise(release => resolve(release)) : resolve(null)).catch(reject)
  })
}

export async function forget(id) {
  const transaction = (await open()).transaction(['books', 'files', 'pages'], 'readwrite')
  transaction.objectStore('books').delete(id)
  for (const store of ['files', 'pages']) transaction.objectStore(store).delete(all(id))
  await done(transaction)
}

const plain = ({ id, box: { x, y, w, h }, text, kind, probability }) => ({ id, box: { x, y, w, h }, text, kind, probability })

/** What writes one book. `files` names those already kept, by their origin. */
export function keeper(id, files = new Map()) {
  /** Writes the changed pages, the files not yet kept and the book's own line, all or nothing. */
  return async function write(pages, changed, { rtl, at }) {
    const transaction = (await open()).transaction(['books', 'files', 'pages'], 'readwrite'), finished = done(transaction), fresh = new Map()
    try {
      for (const record of changed) {
        const { origin } = record
        let file = files.get(origin) ?? fresh.get(origin)
        if (file === undefined) {
          file = files.size + fresh.size; fresh.set(origin, file)
          transaction.objectStore('files').put({ book: id, file, ...(origin instanceof Blob ? { blob: origin, place: placeOf(origin) } : { sample: true }) })
        }
        const { source, number, width, height, units, found = false } = record
        transaction.objectStore('pages').put({ book: id, page: pages.indexOf(record), file, source, number, width, height, found, units: units.map(plain) })
      }
      transaction.objectStore('books').put({ id, name: nameOf(pages[0].origin instanceof Blob ? placeOf(pages[0].origin) : pages[0].source), pages: pages.length, boxes: pages.reduce((sum, p) => sum + p.units.length, 0), rtl, at, changed: Date.now() })
    } catch (error) { finished.catch(() => {}); transaction.abort(); throw error }
    await finished
    for (const [origin, file] of fresh) files.set(origin, file)
  }
}

/** A kept book opened again: its pages as they were left, and what goes on writing them. */
export async function reopen(id) {
  const transaction = (await open()).transaction(['files', 'pages'])
  const [files, rows] = await Promise.all(['files', 'pages'].map(store => asked(transaction.objectStore(store).getAll(all(id)))))
  const opened = new Map(), origins = new Map()
  for (const { file, blob, place, sample } of files) {
    const origin = sample ? null : Object.assign(blob, { place })
    const pages = sample ? [samplePage()] : await pagesIn(origin).catch(() => null) ?? []
    opened.set(file, { origin: pages[0]?.origin ?? origin, pages }); origins.set(opened.get(file).origin, file)
  }
  const pages = rows.map(({ book, page, file, ...row }) => {
    const { origin, pages } = opened.get(file)
    const found = pages[row.number - 1]
    // A file that cannot be read this time keeps its pages and their boxes.
    if (!found) return { open: () => Promise.reject(new Error(`${row.source} cannot be read`)), ...row, origin }
    return { ...found, ...row, origin }
  })
  return { pages, write: keeper(id, origins) }
}
