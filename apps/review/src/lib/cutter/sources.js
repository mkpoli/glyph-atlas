// The pages of what a person drops: pictures, folders of pictures and PDFs, opened in this browser. A page is
// `{ source, origin, number, open }`, where `origin` tells two files of one name apart and `open()` decodes it anew, so that a long book never lies decoded in memory.
const IMAGE = /\.(jpe?g|png|webp|bmp|gif|avif)$/i, PDF = /\.pdf$/i
/** Browsers other than Safari cannot decode TIFF. */
const TIFF = /\.tiff?$/i
/** The dots an inch a PDF page is drawn at, as in the command line, and the longest side drawn. */
const DPI = 300, LONGEST = 5000

const natural = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

const decode = blob => createImageBitmap(blob, { imageOrientation: 'from-image', colorSpaceConversion: 'none', premultiplyAlpha: 'none' })

let pdf = null
const pdfjs = () => pdf ??= Promise.all([import('pdfjs-dist'), import('pdfjs-dist/build/pdf.worker.min.mjs?url')]).then(([library, worker]) => {
  library.GlobalWorkerOptions.workerSrc = worker.default
  return library
})

// pdf.js reads JBIG2 and JPEG 2000 pictures, the usual ones in scanned books, with these.
const pdfWasm = import.meta.glob('/node_modules/pdfjs-dist/wasm/{jbig2,openjpeg,qcms_bg}.wasm', { query: '?url', import: 'default' })
async function wasmFiles() {
  const urls = {}
  for (const [path, load] of Object.entries(pdfWasm)) urls[path.split('/').pop()] = await load()
  return urls
}

// Every open PDF holds a worker and the whole file.
const books = new Set()
export function closeBooks() { for (const book of books) book.destroy(); books.clear() }

async function pdfPages(file) {
  const library = await pdfjs(), urls = await wasmFiles()
  class WasmFiles {
    async fetch({ filename }) {
      if (!urls[filename]) throw new Error(`${filename} is not served`)
      return new Uint8Array(await (await fetch(urls[filename])).arrayBuffer())
    }
  }
  const task = library.getDocument({ data: new Uint8Array(await file.arrayBuffer()), BinaryDataFactory: WasmFiles, useWorkerFetch: false })
  books.add(task)
  const book = await task.promise.catch(error => { books.delete(task); task.destroy(); throw error })
  return Array.from({ length: book.numPages }, (_, at) => ({
    source: file.name, origin: file, number: at + 1,
    async open() {
      const page = await book.getPage(at + 1)
      const points = page.getViewport({ scale: 1 })
      const scale = Math.min(DPI / 72, LONGEST / Math.max(points.width, points.height))
      const viewport = page.getViewport({ scale })
      const canvas = new OffscreenCanvas(Math.round(viewport.width), Math.round(viewport.height))
      const canvasContext = canvas.getContext('2d', { willReadFrequently: true })
      await page.render({ canvas: null, canvasContext, viewport, background: '#fff' }).promise
      page.cleanup()
      return canvas.transferToImageBitmap()
    },
  }))
}

/** The files of a drop, those inside folders too. */
export async function droppedFiles(transfer) {
  const entries = [...transfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean)
  if (!entries.length) return [...transfer.files]
  const files = []
  async function walk(entry, folder) {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject))
      files.push(Object.assign(file, { place: folder + file.name }))
      return
    }
    const reader = entry.createReader()
    // A reader gives at most a hundred entries at a time.
    for (;;) {
      const some = await new Promise((resolve, reject) => reader.readEntries(resolve, reject))
      if (!some.length) return
      for (const child of some) await walk(child, `${folder}${entry.name}/`)
    }
  }
  for (const entry of entries) await walk(entry, '')
  return files
}

export const placeOf = file => file.place || file.webkitRelativePath || file.name

/** The pages of one file, or null for a file of another kind. */
export async function pagesIn(file) {
  if (PDF.test(file.name) || file.type === 'application/pdf') return pdfPages(file)
  if (IMAGE.test(file.name) || file.type.startsWith('image/') && !TIFF.test(file.name)) return [{ source: placeOf(file), origin: file, number: 1, open: () => decode(file) }]
  return null
}

/** Every page of the files in the order of their names, and the names of files that hold none. */
export async function pagesOf(files) {
  const pages = [], refused = []
  for (const file of [...files].sort((a, b) => natural.compare(placeOf(a), placeOf(b)))) {
    try {
      const found = await pagesIn(file)
      if (found) pages.push(...found)
      else if (!file.name.startsWith('.')) refused.push(file.name)
    } catch { refused.push(file.name) }
  }
  return { pages, refused }
}
