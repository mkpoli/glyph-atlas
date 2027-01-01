// The cutter's models, kept in this browser: downloaded only when the reader asks, each file checked against its
// digest, and a file that has arrived is not fetched again when a later one fails.
export const CACHE = 'glyph-atlas-cutter'
export const VERSION = '63c2fa29058f45d4'
const FILES = `/atlas/similar/files/cutter/${VERSION}/`
const RUNTIME = `/atlas/similar/files/runtime/onnxruntime-web-${__ORT_VERSION__}/ort-wasm-simd-threaded.asyncify.wasm`

/** glyph-cutter's detector and classifier in half precision, and the ONNX Runtime that runs them. */
export const MODELS = [
  { name: 'detector.onnx', url: FILES + 'detector.onnx', bytes: 40740703, sha256: '83d761fad2233941b0a7b1d271ea974613f86689b95ac0b45cea37a63fc75397' },
  { name: 'classifier.onnx', url: FILES + 'classifier.onnx', bytes: 62934455, sha256: '8d0b58b01deb078c5b0b8d34aca206d9807d0f43f5f725144b3d51a69ac1d18f' },
  { name: 'runtime.wasm', url: RUNTIME, bytes: 26781914, sha256: '39f9f0894d478800487ed9f7dbe92618498db320cf55c8e3d89adff8dce658da' },
]

/** Whom the models are from: their makers ask to be named wherever they are used. */
export const CREDITS = [
  { text: 'glyph-cutter FP16（CC BY-SA 4.0）', href: 'https://github.com/mkpoli/glyph-cutter/blob/main/MODELS.md' },
  { text: '『日本古典籍くずし字データセット』（ROIS-DS CODH）', href: 'https://doi.org/10.20676/00000340' },
  { text: '「くずし字データセット」（東京大学史料編纂所）', href: 'https://doi.org/10.57459/hi.34.kuzushiji' },
]

export const supported = () => typeof window !== 'undefined' && 'caches' in window && typeof WebAssembly === 'object'
  && typeof OffscreenCanvas !== 'undefined' && typeof Worker !== 'undefined'

/**
 * Whether this device may lack the gigabyte of memory that cutting takes. Only some browsers tell their memory;
 * of the others, those held in the hand are doubted.
 */
export const short = (memory = navigator.deviceMemory, touch = matchMedia('(pointer: coarse) and (hover: none)').matches) => memory === undefined ? touch : memory <= 4

export const SIZE = MODELS.reduce((sum, file) => sum + file.bytes, 0)

/** Whether every file is in this browser. */
export async function installed() {
  const cache = await caches.open(CACHE)
  for (const file of MODELS) if (!await cache.match(file.url)) return false
  return true
}

const hex = buffer => [...new Uint8Array(buffer)].map(b => b.toString(16).padStart(2, '0')).join('')

/** Downloads what is missing, reporting the bytes that have arrived. */
export async function download(onprogress, signal) {
  const cache = await caches.open(CACHE)
  const wanted = new Set(MODELS.map(file => new URL(file.url, location.href).href))
  let before = 0
  for (const file of MODELS) {
    if (!await cache.match(file.url)) {
      const response = await fetch(file.url, { signal, cache: 'no-store' })
      if (!response.ok || !response.body) throw new Error(`${file.name}: HTTP ${response.status}`)
      const parts = []
      let received = 0
      for (const reader = response.body.getReader(); ;) {
        const { done, value } = await reader.read()
        if (done) break
        parts.push(value); received += value.length
        onprogress(before + received)
      }
      const bytes = await new Blob(parts).arrayBuffer()
      if (hex(await crypto.subtle.digest('SHA-256', bytes)) !== file.sha256) throw new Error(`${file.name} did not arrive intact`)
      signal?.throwIfAborted()
      await cache.put(file.url, new Response(bytes))
    }
    before += file.bytes
    onprogress(before)
  }
  // A former version's files go once the new ones are in place.
  for (const request of await cache.keys()) if (!wanted.has(request.url)) await cache.delete(request)
  await navigator.storage?.persist?.().catch(() => false)
}
