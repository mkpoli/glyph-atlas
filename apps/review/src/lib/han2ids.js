// On-demand crop & image-search character detection via han2ids (int8 ONNX in a Web Worker).
// Preprocesses the glyph pixels with border polarity detection, percentile auto-contrast, and
// Otsu auto-binarization, reads top-K IDS beams, and resolves matching encoded characters through
// Glyph Atlas's search (`/layers/suggest`).
import { windowPixels } from './cropPaint.js'
import { suggest } from './layers.js'
import { MODEL_SIZE, lookupReadingsCandidates, preprocessCropPixels } from './han2idsPreprocess.js'

const MODEL_BASE = '/atlas/han2ids/models/'
const RUNTIME_WASM = () => `/atlas/similar/files/runtime/onnxruntime-web-${__ORT_VERSION__}/ort-wasm-simd-threaded.asyncify.wasm`
const EMPTY_READING = { ids: '', confidence: 0, valid: false }

let worker = null
let sequence = 0
const pending = new Map()

function startWorker() {
  if (worker) return worker
  worker = new Worker(new URL('./han2idsWorker.js', import.meta.url), { type: 'module' })
  worker.onmessage = event => {
    const msg = event.data || {}
    const item = pending.get(msg.requestId)
    if (!item) return
    if (msg.type === 'progress') {
      item.onProgress?.(msg.fraction)
      return
    }
    pending.delete(msg.requestId)
    if (msg.type === 'result') item.resolve(msg.readings)
    else item.reject(new Error(msg.message || 'The glyph could not be read.'))
  }
  worker.onerror = event => {
    for (const item of pending.values()) item.reject(new Error('The han2ids worker failed.'))
    pending.clear()
    worker?.terminate()
    worker = null
    event.preventDefault?.()
  }
  return worker
}

function drawResized(source, sw, sh, options, sx = 0, sy = 0) {
  if (!sw || !sh) throw new Error('Empty crop image.')
  const inner = Math.round(MODEL_SIZE * 0.96)
  const scale = inner / Math.max(sw, sh)
  const w = Math.max(1, Math.round(sw * scale))
  const h = Math.max(1, Math.round(sh * scale))
  const canvas = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(w, h) : Object.assign(document.createElement('canvas'), { width: w, height: h })
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, w, h)
  ctx.drawImage(source, sx, sy, sw, sh, 0, 0, w, h)
  const pixels = ctx.getImageData(0, 0, w, h).data
  return preprocessCropPixels(pixels, w, h, options)
}

async function imageToTensor(imageUrl, { cropWindow = null, ...options }) {
  const img = new Image()
  img.crossOrigin = 'anonymous'
  img.src = cropWindow?.src ?? imageUrl
  await img.decode()
  if (cropWindow) {
    const part = windowPixels(cropWindow, img.naturalWidth, img.naturalHeight)
    return drawResized(img, part.w, part.h, options, part.x, part.y)
  }
  return drawResized(img, img.naturalWidth, img.naturalHeight, options)
}

function pixelsToTensor(pixels, width, height, options) {
  if (!width || !height) throw new Error('Empty crop image.')
  const src = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(width, height) : Object.assign(document.createElement('canvas'), { width, height })
  const sctx = src.getContext('2d', { willReadFrequently: true })
  sctx.putImageData(new ImageData(new Uint8ClampedArray(pixels), width, height), 0, 0)
  return drawResized(src, width, height, options)
}

async function recognizeTensor(input, { onProgress, topK = 4 } = {}) {
  const active = startWorker()
  const requestId = ++sequence
  const modelBase = new URL(MODEL_BASE, location.href).href
  const wasmUrl = new URL(RUNTIME_WASM(), location.href).href
  return new Promise((resolve, reject) => {
    pending.set(requestId, { resolve, reject, onProgress })
    active.postMessage({ type: 'recognize', requestId, input: input.buffer, modelBase, wasmUrl, topK }, [input.buffer])
  })
}

/**
 * Run han2ids on a crop image URL and resolve matching encoded characters via `/layers/suggest`.
 * @param {string} imageUrl
 * @param {{ onProgress?: (fraction: number) => void, binarize?: boolean, topK?: number, cropWindow?: any }} [options]
 *   `cropWindow` (`pendingCropWindow`) reads a box redrawn and not cut again yet in place of the image.
 * @returns {Promise<{ ids: string, confidence: number, valid: boolean, readings: { ids: string, confidence: number, valid: boolean }[], candidates: { text: string, script?: string, item?: any }[], items: any[] }>}
 */
export async function detectCropCharacter(imageUrl, { onProgress, binarize = true, topK = 4, cropWindow = null } = {}) {
  const input = await imageToTensor(imageUrl, { binarize, cropWindow })
  const readings = await recognizeTensor(input, { onProgress, topK })
  const best = readings[0] || EMPTY_READING
  const { items, candidates } = await lookupReadingsCandidates(readings, 8, suggest)
  return { ...best, readings, candidates, items }
}

/**
 * Run han2ids on raw RGBA pixels (e.g. a boxed crop from ImageSearch) and resolve matching
 * characters and graphemes via `/layers/suggest`.
 * @param {Uint8ClampedArray} pixels
 * @param {number} width
 * @param {number} height
 * @param {{ onProgress?: (fraction: number) => void, binarize?: boolean, topK?: number }} [options]
 */
export async function detectBoxedPixels(pixels, width, height, { onProgress, binarize = true, topK = 4 } = {}) {
  const input = pixelsToTensor(pixels, width, height, { binarize })
  const readings = await recognizeTensor(input, { onProgress, topK })
  const best = readings[0] || EMPTY_READING
  const { items, candidates } = await lookupReadingsCandidates(readings, 12, suggest)
  return { ...best, readings, candidates, items }
}
