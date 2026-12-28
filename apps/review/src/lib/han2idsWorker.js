// Web Worker running the han2ids int8 ONNX encoder/decoder via ONNX Runtime Web.
// Uses grammar-constrained beam search (default top-4) and supports dual-dialect checkpoints.
import * as ort from 'onnxruntime-web/webgpu'
import { DEFAULT_BEAM_SIZE, MAX_LEN, buildDecoderModel, runBeamSearch } from './han2idsBeam.js'
import { sharedProgress } from './progress.js'

// The release served at ids.mkpo.li/ocr/models/. Browser and edge caches key on it, so bump it
// after each model release is deployed there.
const MODEL_VERSION = '0.14.0'

let ready = null

/** Download `target`, telling `onProgress` the fraction read. */
async function fetchProgress(target, onProgress) {
  const response = await fetch(target)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const total = Number(response.headers.get('content-length')) || 0
  if (!response.body) {
    const bytes = new Uint8Array(await response.arrayBuffer())
    onProgress(1)
    return bytes
  }
  const reader = response.body.getReader()
  const chunks = []
  let loaded = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    chunks.push(value)
    loaded += value.length
    if (total) onProgress(loaded / total)
  }
  const bytes = new Uint8Array(loaded)
  let offset = 0
  for (const chunk of chunks) {
    bytes.set(chunk, offset)
    offset += chunk.length
  }
  onProgress(1)
  return bytes
}

async function initialize(modelBase, wasmUrl, onProgress) {
  const asset = name => new URL(`${name}?v=${MODEL_VERSION}`, modelBase).href
  const [itosRes, wasmRes] = await Promise.all([fetch(asset('itos.json')), fetch(wasmUrl)])
  if (!itosRes.ok) throw new Error(`itos.json HTTP ${itosRes.status}`)
  if (!wasmRes.ok) throw new Error(`ort wasm HTTP ${wasmRes.status}`)
  const [itos, wasmBinary] = await Promise.all([itosRes.json(), wasmRes.arrayBuffer()])

  ort.env.wasm.wasmBinary = wasmBinary
  ort.env.wasm.numThreads = 1
  ort.env.logLevel = 'error'

  const step = sharedProgress(onProgress, [0.55, 0.4])
  const [encoderBytes, decoderBytes] = await Promise.all([
    fetchProgress(asset('encoder-int8.onnx'), step(0)),
    fetchProgress(asset('decoder-int8.onnx'), step(1)),
  ])

  onProgress?.(0.95)
  const [encoder, decoder] = await Promise.all([
    ort.InferenceSession.create(encoderBytes, { executionProviders: ['wasm'] }),
    ort.InferenceSession.create(decoderBytes, { executionProviders: ['wasm'] }),
  ])
  onProgress?.(1)
  return {
    encoder,
    decoder,
    ...buildDecoderModel(itos),
  }
}

function loadModel(modelBase, wasmUrl, onProgress) {
  if (!ready) {
    ready = initialize(modelBase, wasmUrl, onProgress).catch(error => {
      ready = null
      throw error
    })
  }
  return ready
}

async function runBeam(model, input, topK = DEFAULT_BEAM_SIZE) {
  const images = new ort.Tensor('float32', input, [1, 3, 224, 224])
  const encoded = await model.encoder.run({ images })
  return runBeamSearch(
    model,
    async tokens => {
      const output = await model.decoder.run({
        memory: encoded.memory,
        tokens: new ort.Tensor('int64', tokens, [1, MAX_LEN]),
      })
      return output.logits.data
    },
    { topK },
  )
}

self.onmessage = async event => {
  const { type, requestId, input, modelBase, wasmUrl, topK } = event.data || {}
  if (type !== 'recognize') return
  try {
    const loaded = await loadModel(modelBase, wasmUrl, fraction => {
      self.postMessage({ type: 'progress', requestId, fraction })
    })
    const readings = await runBeam(loaded, new Float32Array(input), topK ?? DEFAULT_BEAM_SIZE)
    self.postMessage({ type: 'result', requestId, readings })
  } catch (error) {
    self.postMessage({
      type: 'error',
      requestId,
      message: error?.message || 'The glyph could not be read.',
    })
  }
}
