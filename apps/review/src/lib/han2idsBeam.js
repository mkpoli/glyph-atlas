// Grammar-constrained beam search for han2ids ONNX decoding.
// Pure logic shared by han2idsWorker.js and unit tests.

export const MAX_LEN = 48
export const BOS = 1
export const EOS = 2
export const DEFAULT_BEAM_SIZE = 4
// Wu et al. (2016) GNMT length penalty exponent. Raw sum (0.0) unfairly penalizes valid
// nested IDS sequences for having more tokens, while full average score/steps (1.0) lets a
// lower-probability branch dilute an early mistake by appending high-probability child tokens.
export const DEFAULT_LENGTH_PENALTY = 0.6

export const ARITY = {
  '⿰': 2, '⿱': 2, '⿲': 3, '⿳': 3, '⿴': 2, '⿵': 2, '⿶': 2, '⿷': 2,
  '⿸': 2, '⿹': 2, '⿺': 2, '⿻': 2, '⿼': 2, '⿽': 2, '㇯': 2,
  '⿾': 1, '⿿': 1, '〾': 1,
}

const ZITOOLS_CANONICAL_COMPONENTS = {
  '㇒': '丿', '㐅': '乂', '⺄': '㇈', '𤣩': '王', '牜': '牛', '𩙿': '飠',
  '𠆢': '人', '𠘨': '几', '⺮': '𥫗', '⺗': '㣺', '⻌': '辶', '⻍': '辶',
  '⻎': '辶', '⻖': '阝', '⻏': '阝', '⻕': '阝', '⺡': '氵', '⺨': '犭',
  '⺾': '艹', '⺍': '⺌', '⺐': '尢', '⺳': '罒', '⻂': '衤', '⻃': '覀',
  '⻊': '足', '⻗': '雨', '⻟': '飠', '⻠': '飠', '⻡': '食', '⻣': '骨',
  '⻤': '鬼',
}

export function operatorArity(token) {
  if (ARITY[token]) return ARITY[token]
  if (token && token.length > 3 && ARITY[token[0]] && token[1] === '[' && token.endsWith(']')) {
    return ARITY[token[0]]
  }
  return null
}

export function isControlToken(token) {
  return Boolean(token) && token.length > 2 && token[0] === '<' && token[token.length - 1] === '>'
}

export function normalizeZiTools(text) {
  return [...text].map(ch => ZITOOLS_CANONICAL_COMPONENTS[ch] ?? ch).join('')
}

export function buildDecoderModel(itos) {
  const prefixTokens = {}
  for (const key of ['<babel>', '<zitools>']) {
    const idx = itos.indexOf(key)
    if (idx >= 0) prefixTokens[key] = idx
  }
  return {
    itos,
    prefixTokens,
    opIds: new Set(itos.map((char, index) => (operatorArity(char) ? index : -1)).filter(index => index >= 0)),
    controlIds: new Set(itos.map((char, index) => (isControlToken(char) ? index : -1)).filter(index => index >= 0)),
  }
}

export function advanceStack(stack, char) {
  const next = stack.slice()
  while (next.length && next[next.length - 1] === 0) next.pop()
  if (!next.length) return next
  next[next.length - 1] -= 1
  const arity = operatorArity(char)
  if (arity) next.push(arity)
  while (next.length && next[next.length - 1] === 0) next.pop()
  return next
}

export function beamRankScore(score, steps, lengthPenalty = DEFAULT_LENGTH_PENALTY) {
  const denom = Math.pow((5 + Math.max(1, steps)) / 6, lengthPenalty)
  return score / denom
}

export function topAllowed(model, stack, logits, col, requireOp, k) {
  const { itos, opIds, controlIds } = model
  const width = itos.length
  const offset = col * width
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
    if (controlIds.has(i)) continue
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

export async function runBeamSearch(
  model,
  decodeStep,
  { topK = DEFAULT_BEAM_SIZE, maxLen = MAX_LEN, lengthPenalty = DEFAULT_LENGTH_PENALTY } = {},
) {
  const beamSize = Math.max(1, Math.min(6, Math.floor(topK) || DEFAULT_BEAM_SIZE))
  const initTokens = new BigInt64Array(maxLen)
  initTokens[0] = BigInt(BOS)
  const prefixId = model.prefixTokens['<zitools>'] ?? model.prefixTokens['<babel>'] ?? null
  let startCol = 1
  if (prefixId != null) {
    initTokens[1] = BigInt(prefixId)
    startCol = 2
  }

  let beams = [{ tokens: initTokens, stack: [1], text: '', score: 0, steps: 0, done: false }]
  const maxSteps = maxLen - startCol

  for (let step = 0; step < maxSteps; step += 1) {
    if (beams.every(beam => beam.done)) break
    const col = startCol - 1 + step
    const writePos = startCol + step
    const nextBeams = []

    for (const beam of beams) {
      if (beam.done) {
        nextBeams.push(beam)
        continue
      }
      const logits = await decodeStep(beam.tokens)
      const options = topAllowed(model, beam.stack, logits, col, step === 0, beamSize)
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
          nextTokens[writePos] = BigInt(choice)
          const char = model.itos[choice]
          nextBeams.push({
            tokens: nextTokens,
            stack: advanceStack(beam.stack, char),
            text: beam.text + char,
            score: beam.score + logprob,
            steps: beam.steps + 1,
            done: false,
          })
        }
      }
    }

    nextBeams.sort(
      (a, b) => beamRankScore(b.score, b.steps, lengthPenalty) - beamRankScore(a.score, a.steps, lengthPenalty),
    )
    beams = nextBeams.slice(0, beamSize)
  }

  const unique = new Map()
  for (const beam of beams) {
    const ids = normalizeZiTools(beam.text)
    if (!ids) continue
    const rankScore = beamRankScore(beam.score, beam.steps, lengthPenalty)
    const confidence = Math.exp(beam.score / Math.max(1, beam.steps))
    const valid = beam.stack.length === 0
    const existing = unique.get(ids)
    if (
      !existing
      || Number(valid) > Number(existing.valid)
      || (valid === existing.valid && rankScore > existing.rankScore)
    ) {
      unique.set(ids, { ids, confidence, valid, rankScore })
    }
  }

  return [...unique.values()]
    .sort((a, b) => Number(b.valid) - Number(a.valid) || b.rankScore - a.rankScore || b.confidence - a.confidence)
    .slice(0, beamSize)
    .map(({ ids, confidence, valid }) => ({ ids, confidence, valid }))
}
