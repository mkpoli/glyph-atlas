// On-demand crop character detection via han2ids (int8 ONNX in a Web Worker).
// Preprocesses the crop image with border polarity detection, percentile auto-contrast, and
// Otsu auto-binarization, reads its IDS, and resolves matching encoded characters through
// Glyph Atlas's component search (`/layers/suggest`).
import { suggest } from './layers.js'
import { isSingle } from './issues.js'
import { MODEL_SIZE, idsComponents, preprocessCropPixels } from './han2idsPreprocess.js'

const MODEL_BASE = '/atlas/han2ids/models/'
const RUNTIME_WASM = () => `/atlas/similar/files/runtime/onnxruntime-web-${__ORT_VERSION__}/ort-wasm-simd-threaded.asyncify.wasm`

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
    if (msg.type === 'result') item.resolve(msg.reading)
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

async function imageToTensor(imageUrl, options) {
  const img = new Image()
  img.crossOrigin = 'anonymous'
  img.src = imageUrl
  await img.decode()
  const sw = img.naturalWidth
  const sh = img.naturalHeight
  if (!sw || !sh) throw new Error('Empty crop image.')
  const inner = Math.round(MODEL_SIZE * 0.96)
  const scale = inner / Math.max(sw, sh)
  const w = Math.max(1, Math.round(sw * scale))
  const h = Math.max(1, Math.round(sh * scale))
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, w, h)
  ctx.drawImage(img, 0, 0, sw, sh, 0, 0, w, h)
  const pixels = ctx.getImageData(0, 0, w, h).data
  return preprocessCropPixels(pixels, w, h, options)
}

/**
 * Run han2ids on a crop image URL and resolve matching encoded characters via `/layers/suggest`.
 * @param {string} imageUrl
 * @param {{ onProgress?: (fraction: number) => void, binarize?: boolean }} [options]
 * @returns {Promise<{ ids: string, confidence: number, valid: boolean, candidates: { text: string, script?: string }[] }>}
 */
export async function detectCropCharacter(imageUrl, { onProgress, binarize = true } = {}) {
  const input = await imageToTensor(imageUrl, { binarize })
  const active = startWorker()
  const requestId = ++sequence
  const modelBase = new URL(MODEL_BASE, location.href).href
  const wasmUrl = new URL(RUNTIME_WASM(), location.href).href
  const reading = await new Promise((resolve, reject) => {
    pending.set(requestId, { resolve, reject, onProgress })
    active.postMessage({ type: 'recognize', requestId, input: input.buffer, modelBase, wasmUrl }, [input.buffer])
  })

  const parts = idsComponents(reading.ids)
  let candidates = []
  if ([...parts].length >= 2) {
    try {
      const found = await suggest(parts, 8)
      const items = found?.items ?? []
      candidates = items
        .filter(item => item?.char && isSingle(item.char))
        .map(item => ({ text: item.char, script: item.script || 'han' }))
    } catch { /* IDS reading still returned even if lookup fails */ }
  }
  return { ...reading, candidates }
}
