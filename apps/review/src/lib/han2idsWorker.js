// Web Worker running the han2ids int8 ONNX encoder/decoder via ONNX Runtime Web.
// Uses grammar-constrained beam search (default top-4) and supports dual-dialect checkpoints.
import * as ort from 'onnxruntime-web/webgpu'

const MAX_LEN = 48
const BOS = 1
const EOS = 2
const DEFAULT_BEAM_SIZE = 4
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
  const babelIdx = itos.indexOf('<babel>')
  const specialIds = new Set([0, 1, 2, 3])
  for (let i = 0; i < itos.length; i += 1) {
    if (itos[i].startsWith('<') && itos[i].endsWith('>')) specialIds.add(i)
  }
  return {
    encoder,
    decoder,
    itos,
    opIds: new Set(itos.map((char, index) => (ARITY[char] ? index : -1)).filter(index => index >= 0)),
    specialIds,
    babelId: babelIdx >= 0 ? babelIdx : null,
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
  const next = stack.slice()
  while (next.length && next[next.length - 1] === 0) next.pop()
  if (!next.length) return next
  next[next.length - 1] -= 1
  if (ARITY[char]) next.push(ARITY[char])
  while (next.length && next[next.length - 1] === 0) next.pop()
  return next
}

function topAllowed(model, stack, logits, step, requireOp, k) {
  const { itos, opIds, specialIds } = model
  const width = itos.length
  const offset = step * width
  let maximum = -Infinity
  for (let i = 0; i < width; i += 1) {
    if (logits[offset + i] > maximum) maximum = logits[offset + i]
  }
  let sum = 0
  for (let i = 0; i < width; i += 1) sum += Math.exp(logits[offset + i] - maximum)
  const logsum = maximum + Math.log(sum)

  if (!stack.length) {
    return [{ choice: EOS, logprob: logits[offset + EOS] - logsum }]
  }

  const best = []
  for (let i = 4; i < width; i += 1) {
    if (specialIds.has(i)) continue
    if (requireOp && !opIds.has(i)) continue
    const lp = logits[offset + i] - logsum
    if (best.length < k || lp > best[best.length - 1].logprob) {
      let pos = best.length
      while (pos > 0 && best[pos - 1].logprob < lp) pos -= 1
      best.splice(pos, 0, { choice: i, logprob: lp })
      if (best.length > k) best.pop()
    }
  }
  if (!best.length) throw new Error('The decoder produced no allowed token.')
  return best
}

async function runBeam(model, input, topK = DEFAULT_BEAM_SIZE) {
  const beamSize = Math.max(1, Math.min(6, topK))
  const images = new ort.Tensor('float32', input, [1, 3, 224, 224])
  const encoded = await model.encoder.run({ images })

  const initTokens = new BigInt64Array(MAX_LEN)
  initTokens[0] = BigInt(BOS)
  let startStep = 0
  if (model.babelId !== null) {
    initTokens[1] = BigInt(model.babelId)
    startStep = 1
  }

  let beams = [{ tokens: initTokens, stack: [1], text: '', score: 0, steps: 0, done: false }]

  for (let step = startStep; step < MAX_LEN - 1; step += 1) {
    if (beams.every(beam => beam.done)) break
    const nextBeams = []
    for (const beam of beams) {
      if (beam.done) {
        nextBeams.push(beam)
        continue
      }
      const output = await model.decoder.run({
        memory: encoded.memory,
        tokens: new ort.Tensor('int64', beam.tokens, [1, MAX_LEN]),
      })
      const options = topAllowed(model, beam.stack, output.logits.data, step, step === startStep, beamSize)
      for (const { choice, logprob } of options) {
        if (choice === EOS) {
          nextBeams.push({
            tokens: beam.tokens,
            stack: beam.stack,
            text: beam.text,
            score: beam.score + logprob,
            steps: beam.steps + 1,
            done: true,
          })
        } else {
          const nextTokens = beam.tokens.slice()
          nextTokens[step + 1] = BigInt(choice)
          const char = model.itos[choice]
          nextBeams.push({
            tokens: nextTokens,
            stack: advance(beam.stack, char),
            text: beam.text + char,
            score: beam.score + logprob,
            steps: beam.steps + 1,
            done: false,
          })
        }
      }
    }
    nextBeams.sort((a, b) => (b.score / Math.max(1, b.steps)) - (a.score / Math.max(1, a.steps)))
    beams = nextBeams.slice(0, beamSize)
  }

  const unique = new Map()
  for (const beam of beams) {
    if (!beam.text) continue
    const confidence = Math.exp(beam.score / Math.max(1, beam.steps))
    const valid = beam.stack.length === 0
    const existing = unique.get(beam.text)
    if (!existing || confidence > existing.confidence) {
      unique.set(beam.text, { ids: beam.text, confidence, valid })
    }
  }
  return [...unique.values()]
    .sort((a, b) => Number(b.valid) - Number(a.valid) || b.confidence - a.confidence)
    .slice(0, beamSize)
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
