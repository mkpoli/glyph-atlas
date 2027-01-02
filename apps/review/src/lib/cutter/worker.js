// Page work off the main thread, by glyph-cutter's Rust code compiled to WebAssembly.
import init, { Page } from './glyph_cutter.js'
import cutterUrl from './glyph_cutter_bg.wasm?url'
import { charactersIn, ready as network } from './find.js'

let ready = null

/** The pixels of a page, without colour conversion, so that every browser cuts the same values. */
async function pageOf(bitmap) {
  await (ready ??= init({ module_or_path: cutterUrl }).catch(error => { ready = null; throw error }))
  const { width, height } = bitmap
  const context = new OffscreenCanvas(width, height).getContext('2d', { willReadFrequently: true })
  context.drawImage(bitmap, 0, 0)
  bitmap.close()
  const { data } = context.getImageData(0, 0, width, height)
  return new Page(width, height, new Uint8Array(data.buffer))
}

/** A page is brought to this long side before it is looked at, which spares a phone the memory of a large scan. */
const LOOK = 3072

/** The grey values of a page, and how much smaller than the page they are. */
function greyOf(bitmap) {
  const scale = Math.min(1, LOOK / Math.max(bitmap.width, bitmap.height))
  const width = Math.round(bitmap.width * scale), height = Math.round(bitmap.height * scale)
  const context = new OffscreenCanvas(width, height).getContext('2d', { willReadFrequently: true })
  context.imageSmoothingQuality = 'high'
  // Ink on a clear ground is ink on white paper.
  context.fillStyle = '#fff'
  context.fillRect(0, 0, width, height)
  context.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()
  const { data } = context.getImageData(0, 0, width, height), grey = new Uint8Array(width * height)
  for (let i = 0; i < grey.length; i++) grey[i] = .299 * data[i * 4] + .587 * data[i * 4 + 1] + .114 * data[i * 4 + 2] + .5
  return { grey, width, height, scale }
}

const jobs = {
  /** The characters of a page, `{ box: [x, y, w, h], probability }` each, in whole pixels of the page. */
  async find({ bitmap }) {
    const run = await network().catch(error => { bitmap.close(); throw error })
    const { grey, width, height, scale } = greyOf(bitmap)
    return charactersIn(run, grey, width, height).map(([x, y, w, h, probability]) => {
      const left = Math.round(x / scale), top = Math.round(y / scale)
      return { box: [left, top, Math.round((x + w) / scale) - left, Math.round((y + h) / scale) - top], kind: 'box', probability: Math.round(probability * 1e4) / 1e4 }
    })
  },
  /** The text areas inside the page's frames, `[x, y, w, h]` each. */
  async areas({ bitmap }) {
    const page = await pageOf(bitmap)
    try { return JSON.parse(page.areas()) } finally { page.free() }
  },
  /** The square crops of a page as PNG files, each with the square it was cut from. */
  async crops({ bitmap, boxes, size, padding }) {
    const page = await pageOf(bitmap)
    try {
      const paper = page.paper(), out = []
      for (const { x, y, w, h } of boxes) {
        const crop = page.crop(x, y, w, h, padding, size, paper)
        const canvas = new OffscreenCanvas(crop.width, crop.width)
        canvas.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(crop.rgba), crop.width, crop.width), 0, 0)
        const blob = await canvas.convertToBlob({ type: 'image/png' })
        out.push({ data: new Uint8Array(await blob.arrayBuffer()), crop: [crop.x, crop.y, crop.side], width: crop.width })
        crop.free()
      }
      return out
    } finally { page.free() }
  },
}

// One job at a time: two pages at once would hold twice the memory.
let last = Promise.resolve()
self.onmessage = ({ data: { id, job, ...message } }) => {
  last = last.then(async () => {
    try { self.postMessage({ id, value: await jobs[job](message) }) }
    catch (error) { self.postMessage({ id, error: error?.message || String(error) }) }
  })
}
