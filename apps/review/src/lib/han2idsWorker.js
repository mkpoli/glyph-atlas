// Web Worker running the han2ids int8 ONNX encoder/decoder via ONNX Runtime Web.
// Fetches the WASM binary from Glyph Atlas's published runtime path and the model weights
// lazily from `/atlas/han2ids/models/`.
import * as ort from 'onnxruntime-web/webgpu'

const MAX_LEN = 48
const BOS = 1
const EOS = 2
const ARITY = {
  '⿰': 2, '⿱': 2, '⿲': 3, '⿳': 3, '⿴': 2, '⿵': 2, '⿶': 2, '⿷': 2,
  '⿸': 2, '⿹': 2, '⿺': 2, '⿻': 2, '⿼': 2, '⿽': 2, '㇯': 2,
  '⿾': 1, '⿿': 1, '〾': 1,
}

let ready = null

async function fetchProgress(target, onProgress, start, span) {
  const response = await fetch(target)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const total = Number(response.headers.get('content-length')) || 0
  if (!response.body) {
    const bytes = new Uint8Array(await response.arrayBuffer())
    onProgress?.(start + span)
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
    if (total) onProgress?.(start + span * Math.min(1, loaded / total))
  }
  const bytes = new Uint8Array(loaded)
  let offset = 0
  for (const chunk of chunks) {
    bytes.set(chunk, offset)
    offset += chunk.length
  }
  onProgress?.(start + span)
  return bytes
}

async function initialize(modelBase, wasmUrl, onProgress) {
  const asset = name => new URL(name, modelBase).href
  const [itosRes, wasmRes] = await Promise.all([fetch(asset('itos.json')), fetch(wasmUrl)])
  if (!itosRes.ok) throw new Error(`itos.json HTTP ${itosRes.status}`)
  if (!wasmRes.ok) throw new Error(`ort wasm HTTP ${wasmRes.status}`)
  const [itos, wasmBinary] = await Promise.all([itosRes.json(), wasmRes.arrayBuffer()])

  ort.env.wasm.wasmBinary = wasmBinary
  ort.env.wasm.numThreads = 1
  ort.env.logLevel = 'error'

  const [encoderBytes, decoderBytes] = await Promise.all([
    fetchProgress(asset('encoder-int8.onnx'), onProgress, 0, 0.55),
    fetchProgress(asset('decoder-int8.onnx'), onProgress, 0.55, 0.4),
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
    itos,
    opIds: new Set(itos.map((char, index) => (ARITY[char] ? index : -1)).filter(index => index >= 0)),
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

function advance(stack, char) {
  while (stack.length && stack[stack.length - 1] === 0) stack.pop()
  if (!stack.length) return
  stack[stack.length - 1] -= 1
  if (ARITY[char]) stack.push(ARITY[char])
  while (stack.length && stack[stack.length - 1] === 0) stack.pop()
}

function decode(model, stack, logits, step) {
  const { itos, opIds } = model
  const width = itos.length
  const offset = step * width
  let maximum = -Infinity
  for (let i = 0; i < width; i += 1) {
    if (logits[offset + i] > maximum) maximum = logits[offset + i]
  }
  let sum = 0
  for (let i = 0; i < width; i += 1) sum += Math.exp(logits[offset + i] - maximum)
  const logsum = maximum + Math.log(sum)

  let best = -Infinity
  let choice = -1
  if (!stack.length) {
    choice = EOS
    best = logits[offset + EOS] - logsum
  } else {
    for (let i = 4; i < width; i += 1) {
      if (step === 0 && !opIds.has(i)) continue
      const value = logits[offset + i] - logsum
      if (value > best) {
        best = value
        choice = i
      }
    }
  }
  if (choice < 0) throw new Error('The decoder produced no allowed token.')
  return { choice, logprob: best }
}

async function run(model, input) {
  const images = new ort.Tensor('float32', input, [1, 3, 224, 224])
  const encoded = await model.encoder.run({ images })
  const tokens = new BigInt64Array(MAX_LEN)
  tokens[0] = BigInt(BOS)
  const stack = [1]
  let score = 0
  let steps = 0
  let text = ''

  for (let step = 0; step < MAX_LEN; step += 1) {
    const output = await model.decoder.run({
      memory: encoded.memory,
      tokens: new ort.Tensor('int64', tokens, [1, MAX_LEN]),
    })
    const { choice, logprob } = decode(model, stack, output.logits.data, step)
    score += logprob
    steps += 1
    if (choice === EOS) break
    tokens[step + 1] = BigInt(choice)
    text += model.itos[choice]
    advance(stack, model.itos[choice])
  }

  const confidence = Math.exp(score / Math.max(1, steps))
  const valid = Boolean(text) && stack.length === 0
  return { ids: text, confidence, valid }
}

self.onmessage = async event => {
  const { type, requestId, input, modelBase, wasmUrl } = event.data || {}
  if (type !== 'recognize') return
  try {
    const loaded = await loadModel(modelBase, wasmUrl, fraction => {
      self.postMessage({ type: 'progress', requestId, fraction })
    })
    const reading = await run(loaded, new Float32Array(input))
    self.postMessage({ type: 'result', requestId, reading })
  } catch (error) {
    self.postMessage({
      type: 'error',
      requestId,
      message: error?.message || 'The glyph could not be read.',
    })
  }
}
