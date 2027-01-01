// Cuts pages off the main thread: ONNX Runtime Web runs the detector and the classifier, and glyph-cutter's
// Rust code, compiled to WebAssembly, finds the page's layout and decides the boxes.
import * as ort from 'onnxruntime-web/webgpu'
import init, { Page } from './glyph_cutter.js'
import cutterUrl from './glyph_cutter_bg.wasm?url'
import frame from './frame.json?raw'
import { CACHE } from './models.js'

let cutter = null, ready = null

const start = () => cutter ??= init({ module_or_path: cutterUrl }).catch(error => { cutter = null; throw error })

const bytesOf = async url => {
  const kept = await (await caches.open(CACHE)).match(url)
  if (!kept) throw new Error(`${url} is not in this browser`)
  return kept.arrayBuffer()
}

async function load({ files }) {
  const url = name => files.find(file => file.name === name).url
  await start()
  ort.env.wasm.wasmBinary = await bytesOf(url('runtime.wasm'))
  // More threads need a cross-origin isolated page.
  ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(8, Math.max(1, navigator.hardwareConcurrency >> 1)) : 1
  ort.env.logLevel = 'error'
  const adapter = await navigator.gpu?.requestAdapter().catch(() => null)
  const gpu = Boolean(adapter && !adapter.info?.isFallbackAdapter)
  const create = async (name, provider) => ort.InferenceSession.create(await bytesOf(url(name)), { executionProviders: [provider] })
  const both = async provider => {
    const detector = await create('detector.onnx', provider)
    try { return { provider, detector, classifier: await create('classifier.onnx', provider) } }
    catch (error) { await detector.release(); throw error }
  }
  const models = gpu ? await both('webgpu').catch(() => both('wasm')) : await both('wasm')
  return { ...models, threads: ort.env.wasm.numThreads }
}

/** A function the Rust code calls to run `session` on `count` inputs of `shape`. */
const runner = (session, shape, names) => async (input, count) => {
  const output = await session.run({ [session.inputNames[0]]: new ort.Tensor('float32', input, [count, ...shape]) }, names)
  return Promise.all(names.map(async name => ({ name, dims: [...output[name].dims], data: await output[name].getData(true) })))
}

/** The pixels of a page, without colour conversion, so that every browser cuts the same values. */
async function pageOf(bitmap) {
  await start()
  const { width, height } = bitmap
  const context = new OffscreenCanvas(width, height).getContext('2d', { willReadFrequently: true })
  context.drawImage(bitmap, 0, 0)
  bitmap.close()
  const { data } = context.getImageData(0, 0, width, height)
  return new Page(width, height, new Uint8Array(data.buffer))
}

const CLASSES = 3429, SIDE = 128

const jobs = {
  async load(message) {
    ready ??= load(message).catch(error => { ready = null; throw error })
    const { provider, threads } = await ready
    return { provider, threads }
  },
  /** The text areas inside the page's frames, `[x, y, w, h]` each. No model is needed. */
  async areas({ bitmap }) {
    const page = await pageOf(bitmap)
    try { return JSON.parse(page.areas()) } finally { page.free() }
  },
  async cut({ bitmap, rtl }) {
    const { detector, classifier } = await ready
    const page = await pageOf(bitmap)
    try {
      const detect = runner(detector, [3, 1024, 1024], detector.outputNames)
      const classify = runner(classifier, [3, SIDE, SIDE], ['probs'])
      return JSON.parse(await page.cut(detect, classify, frame, CLASSES, SIDE, rtl))
    } finally { page.free() }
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
// Each further thread of ONNX Runtime starts from this same file under this name, and answers to it alone.
if (!self.name.startsWith('em-pthread')) self.onmessage = ({ data: { id, job, ...message } }) => {
  last = last.then(async () => {
    try { self.postMessage({ id, value: await jobs[job](message) }) }
    catch (error) { self.postMessage({ id, error: error?.message || String(error) }) }
  })
}
