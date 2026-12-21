import { describe, expect, test } from 'bun:test'
import {
  BOS,
  DEFAULT_LENGTH_PENALTY,
  EOS,
  advanceStack,
  beamRankScore,
  buildDecoderModel,
  normalizeZiTools,
  runBeamSearch,
  topAllowed,
} from './han2idsBeam.js'
import {
  MODEL_SIZE,
  idsComponents,
  lookupIdsCandidates,
  lookupReadingsCandidates,
  otsu,
  preprocessCropPixels,
} from './han2idsPreprocess.js'

function makeRgba(values) {
  const buf = new Uint8ClampedArray(values.length * 4)
  for (let i = 0; i < values.length; i += 1) {
    buf[i * 4] = values[i]
    buf[i * 4 + 1] = values[i]
    buf[i * 4 + 2] = values[i]
    buf[i * 4 + 3] = 255
  }
  return buf
}

/**
 * Build a flat logits matrix of shape [maxLen, vocabSize] where `col` has log-probabilities
 * corresponding to `probs` (an object mapping token string -> target probability in (0, 1)).
 */
function makeLogits(itos, col, probs, maxLen = 16) {
  const width = itos.length
  const logits = new Float32Array(maxLen * width)
  logits.fill(-30)
  const offset = col * width
  let used = 0
  for (const [tok, p] of Object.entries(probs)) {
    const idx = itos.indexOf(tok)
    if (idx < 0) throw new Error(`Unknown token in test fixture: ${tok}`)
    logits[offset + idx] = Math.log(p)
    used += p
  }
  // Put any leftover probability mass on PAD (index 0, never allowed) so softmax matches `probs`.
  const remainder = Math.max(1e-9, 1 - used)
  logits[offset] = Math.log(remainder)
  return logits
}

/** Decode a token buffer into the emitted IDS prefix string (after BOS and optional prefix). */
function prefixKey(itos, tokens, startCol) {
  let out = ''
  for (let i = startCol; i < tokens.length; i += 1) {
    const id = Number(tokens[i])
    if (id === 0) break
    out += itos[id]
  }
  return out
}

describe('han2ids crop helper', () => {
  test('idsComponents strips IDC operators and placeholders', () => {
    expect(idsComponents('⿱昭灬')).toBe('昭灬')
    expect(idsComponents('⿱⿰日召灬')).toBe('日召灬')
    expect(idsComponents('⿰𠤕⿱龴疋')).toBe('𠤕龴疋')
    expect(idsComponents('⿰？木')).toBe('木')
  })

  test('otsu separates ink from paper', () => {
    const hist = new Uint32Array(256)
    hist[40] = 300
    hist[210] = 700
    const th = otsu(hist, 1000)
    expect(th).toBeGreaterThanOrEqual(40)
    expect(th).toBeLessThan(210)
  })

  test('preprocessCropPixels auto-contrasts and binarizes faded scan to [-1, 1]', () => {
    // 4x4 faded scan: border 200 (paper), inner 2x2 ink 80
    const values = [
      200, 200, 200, 200,
      200, 80, 80, 200,
      200, 80, 80, 200,
      200, 200, 200, 200,
    ]
    const tensor = preprocessCropPixels(makeRgba(values), 4, 4, { binarize: true, contrast: true })
    expect(tensor.length).toBe(3 * MODEL_SIZE * MODEL_SIZE)
    const left = Math.floor((MODEL_SIZE - 4) / 2)
    const top = Math.floor((MODEL_SIZE - 4) / 2)
    expect(tensor[(top + 1) * MODEL_SIZE + left + 1]).toBeCloseTo(-1, 5)
    expect(tensor[top * MODEL_SIZE + left]).toBeCloseTo(1, 5)
  })

  test('lookupIdsCandidates tries full IDS first and supplements with stripped components', async () => {
    const queries = []
    const fakeLookup = async q => {
      queries.push(q)
      if (q === '⿰氵骨') return { items: [{ char: '⿰氵骨', code_point: 'U+2FF0 U+6C35 U+9AA8' }] }
      if (q === '氵骨') return { items: [{ char: '滑', code_point: 'U+6ED1', script: 'han' }] }
      return { items: [] }
    }
    const res = await lookupIdsCandidates('⿰氵骨', 8, fakeLookup)
    expect(queries).toEqual(['⿰氵骨', '氵骨'])
    expect(res.items.map(i => i.char)).toEqual(['⿰氵骨', '滑'])
    expect(res.candidates.map(c => c.text)).toEqual(['滑'])
  })

  test('lookupReadingsCandidates merges unique candidates across top-4 readings in rank order', async () => {
    const queries = []
    const fakeLookup = async q => {
      queries.push(q)
      if (q === '⿰木木') return { items: [{ char: '林', script: 'han' }] }
      if (q === '木木') return { items: [{ char: '林', script: 'han' }, { char: '朩', script: 'han' }] }
      if (q === '⿰禾木') return { items: [{ char: '秝', script: 'han' }] }
      if (q === '⿰木本') throw new Error('network error')
      if (q === '木本') return { items: [{ char: '楍', script: 'han' }] }
      return { items: [] }
    }
    const readings = [
      { ids: '⿰木木', confidence: 0.92, valid: true },
      { ids: '⿰禾木', confidence: 0.81, valid: true },
      { ids: '⿰木本', confidence: 0.74, valid: true },
    ]
    const res = await lookupReadingsCandidates(readings, 8, fakeLookup)
    expect(res.candidates.map(c => c.text)).toEqual(['林', '朩', '秝', '楍'])
    expect(queries).toContain('⿰木木')
    expect(queries).toContain('⿰禾木')
    expect(queries).toContain('木本')
  })
})

describe('han2ids beam search', () => {
  const VOCAB = [
    '<pad>', '<bos>', '<eos>', '<unk>',
    '<babel>', '<zitools>',
    '⿰', '⿱', '⿲', '⿰[1]',
    '木', '日', '一', '氵', '⺡', '火', '土', '水',
  ]

  test('advanceStack is immutable and tracks nested and parameterized operator arities', () => {
    const s0 = [1]
    const s1 = advanceStack(s0, '⿰')
    expect(s0).toEqual([1])
    expect(s1).toEqual([0, 2])
    const s2 = advanceStack(s1, '木')
    expect(s2).toEqual([0, 1])
    const s3 = advanceStack(s2, '⿱')
    expect(s3).toEqual([0, 0, 2])
    const s4 = advanceStack(s3, '一')
    expect(s4).toEqual([0, 0, 1])
    const s5 = advanceStack(s4, '木')
    expect(s5).toEqual([])

    expect(advanceStack([1], '⿰[1]')).toEqual([0, 2])
    expect(advanceStack([1], '⿲')).toEqual([0, 3])
  })

  test('topAllowed enforces operator-first, skips control tokens, and forces EOS on empty stack', () => {
    const model = buildDecoderModel(VOCAB)
    const logits = makeLogits(VOCAB, 0, {
      '<zitools>': 0.5,
      '木': 0.25,
      '⿰': 0.12,
      '⿱': 0.08,
      '⿰[1]': 0.03,
      '<eos>': 0.02,
    })

    // Step 0 requires an operator: skips <zitools>, 木, and <eos>, returning the 4 operators in rank order.
    const ops = topAllowed(model, [1], logits, 0, true, 4)
    expect(ops.map(o => VOCAB[o.choice])).toEqual(['⿰', '⿱', '⿰[1]', '⿲'])

    // Empty stack forces EOS regardless of other logits.
    const eosOnly = topAllowed(model, [], logits, 0, false, 4)
    expect(eosOnly).toHaveLength(1)
    expect(eosOnly[0].choice).toBe(EOS)
    expect(Math.exp(eosOnly[0].logprob)).toBeCloseTo(0.02, 4)
  })

  test('runBeamSearch produces top-4 valid candidates and stops once all beams emit EOS', async () => {
    const model = buildDecoderModel(VOCAB)
    // Prefer <zitools> prefix when both <babel> and <zitools> exist.
    const zitoolsId = VOCAB.indexOf('<zitools>')
    const startCol = 2
    let decoderCalls = 0

    const table = {
      '': { '⿰': 0.65, '⿱': 0.30 },
      '⿰': { '木': 0.55, '氵': 0.40 },
      '⿱': { '木': 0.50, '日': 0.45 },
      '⿰木': { '木': 0.70, '火': 0.25 },
      '⿰氵': { '木': 0.60, '土': 0.35 },
      '⿱木': { '木': 0.60, '日': 0.35 },
      '⿱日': { '木': 0.55, '一': 0.40 },
      '⿰木木': { '<eos>': 0.98 },
      '⿰木火': { '<eos>': 0.96 },
      '⿰氵木': { '<eos>': 0.97 },
      '⿰氵土': { '<eos>': 0.95 },
      '⿱木木': { '<eos>': 0.95 },
      '⿱木日': { '<eos>': 0.95 },
      '⿱日木': { '<eos>': 0.95 },
      '⿱日一': { '<eos>': 0.95 },
    }

    const readings = await runBeamSearch(
      model,
      tokens => {
        decoderCalls += 1
        expect(Number(tokens[0])).toBe(BOS)
        expect(Number(tokens[1])).toBe(zitoolsId)
        const key = prefixKey(VOCAB, tokens, startCol)
        const step = [...key].length
        const col = startCol - 1 + step
        return makeLogits(VOCAB, col, table[key] || { '<eos>': 0.99 })
      },
      { topK: 4, maxLen: 16 },
    )

    expect(readings).toHaveLength(4)
    expect(readings.every(r => r.valid)).toBe(true)
    // Top-1 must be ⿰木木 (0.65 * 0.55 * 0.70 * 0.98)
    expect(readings[0].ids).toBe('⿰木木')
    // All 4 beams finish on step 3 (EOS), so loop must stop before maxSteps (14):
    // step 0: 1 call, step 1: 4 calls, step 2: 4 calls, step 3 (EOS): 4 calls => 13 calls total.
    expect(decoderCalls).toBe(13)
    // Ranked descending by confidence (all 4 readings have the same length of 4 steps).
    for (let i = 1; i < readings.length; i += 1) {
      expect(readings[i - 1].confidence).toBeGreaterThanOrEqual(readings[i].confidence)
    }
  })

  test('length penalty prevents diluting an early mistake over extra predictable tokens (P2)', async () => {
    const model = buildDecoderModel(VOCAB)
    const startCol = 2
    // Branch point after "⿰木":
    //   - Short "⿰木木" chooses 木 at p=0.55 then EOS at p=0.99 (4 steps)
    //   - Longer "⿰木⿱一木" chooses ⿱ at p=0.40 then deterministic 一 (0.99), 木 (0.99), EOS (0.99) (6 steps)
    // Raw score/steps (alpha=1.0) would falsely rank the lower-probability longer branch ahead of ⿰木木,
    // while GNMT length penalty (alpha=0.6) keeps the higher-probability short reading first.
    const table = {
      '': { '⿰': 0.95 },
      '⿰': { '木': 0.90 },
      '⿰木': { '木': 0.55, '⿱': 0.40 },
      '⿰木木': { '<eos>': 0.99 },
      '⿰木⿱': { '一': 0.99 },
      '⿰木⿱一': { '木': 0.99 },
      '⿰木⿱一木': { '<eos>': 0.99 },
    }
    const decode = tokens => {
      const key = prefixKey(VOCAB, tokens, startCol)
      const col = startCol - 1 + [...key].length
      return makeLogits(VOCAB, col, table[key] || { '木': 0.5, '<eos>': 0.5 })
    }

    const readings = await runBeamSearch(model, decode, { topK: 2, maxLen: 16 })
    expect(readings.map(r => r.ids)).toEqual(['⿰木木', '⿰木⿱一木'])

    // Verify naive score/steps would indeed invert this case.
    const shortScore = Math.log(0.95) + Math.log(0.90) + Math.log(0.55) + Math.log(0.99)
    const longScore = Math.log(0.95) + Math.log(0.90) + Math.log(0.40) + 3 * Math.log(0.99)
    expect(longScore / 6).toBeGreaterThan(shortScore / 4)
    expect(beamRankScore(shortScore, 4, DEFAULT_LENGTH_PENALTY)).toBeGreaterThan(
      beamRankScore(longScore, 6, DEFAULT_LENGTH_PENALTY),
    )
  })

  test('length penalty still lets a genuinely better longer IDS beat a weaker short IDS (P2)', async () => {
    const model = buildDecoderModel(VOCAB)
    const startCol = 2
    // Branch point after "⿰木":
    //   - Longer "⿰木⿱一木" is preferred at the split (p=0.60) with solid children (0.75, 0.75, EOS 0.99)
    //   - Short "⿰木木" is weaker at the split (p=0.35, EOS 0.99), yet has a slightly higher raw log-sum
    //     solely because it has 2 fewer tokens.
    const table = {
      '': { '⿰': 0.95 },
      '⿰': { '木': 0.90 },
      '⿰木': { '⿱': 0.60, '木': 0.35 },
      '⿰木木': { '<eos>': 0.99 },
      '⿰木⿱': { '一': 0.75 },
      '⿰木⿱一': { '木': 0.75 },
      '⿰木⿱一木': { '<eos>': 0.99 },
    }
    const decode = tokens => {
      const key = prefixKey(VOCAB, tokens, startCol)
      const col = startCol - 1 + [...key].length
      return makeLogits(VOCAB, col, table[key] || { '木': 0.5, '<eos>': 0.5 })
    }

    const readings = await runBeamSearch(model, decode, { topK: 2, maxLen: 16 })
    expect(readings.map(r => r.ids)).toEqual(['⿰木⿱一木', '⿰木木'])

    // Confirm raw unnormalized sum (alpha=0) would have falsely preferred the weaker short IDS.
    const shortScore = Math.log(0.95) + Math.log(0.90) + Math.log(0.35) + Math.log(0.99)
    const longScore = Math.log(0.95) + Math.log(0.90) + Math.log(0.60) + 2 * Math.log(0.75) + Math.log(0.99)
    expect(shortScore).toBeGreaterThan(longScore)
    expect(beamRankScore(longScore, 6, DEFAULT_LENGTH_PENALTY)).toBeGreaterThan(
      beamRankScore(shortScore, 4, DEFAULT_LENGTH_PENALTY),
    )
  })

  test('prunes duplicate candidates after zi.tools normalization, keeping the higher-ranked reading', async () => {
    const model = buildDecoderModel(VOCAB)
    const startCol = 2
    // Both ⿰氵木 and ⿰⺡木 normalize to ⿰氵木 via normalizeZiTools.
    expect(normalizeZiTools('⿰⺡木')).toBe('⿰氵木')
    const table = {
      '': { '⿰': 0.95 },
      '⿰': { '氵': 0.55, '⺡': 0.30, '木': 0.10 },
      '⿰氵': { '木': 0.95 },
      '⿰⺡': { '木': 0.95 },
      '⿰木': { '木': 0.95 },
      '⿰氵木': { '<eos>': 0.99 },
      '⿰⺡木': { '<eos>': 0.99 },
      '⿰木木': { '<eos>': 0.99 },
    }

    const readings = await runBeamSearch(
      model,
      tokens => {
        const key = prefixKey(VOCAB, tokens, startCol)
        const col = startCol - 1 + [...key].length
        return makeLogits(VOCAB, col, table[key] || { '木': 0.5, '<eos>': 0.5 })
      },
      { topK: 3, maxLen: 16 },
    )

    expect(readings.map(r => r.ids)).toEqual(['⿰氵木', '⿰木木'])
    // Confidence should match the higher-probability ⿰氵木 beam, not ⿰⺡木.
    const expectedConf = Math.exp((Math.log(0.95) + Math.log(0.55) + Math.log(0.95) + Math.log(0.99)) / 4)
    expect(readings[0].confidence).toBeCloseTo(expectedConf, 5)
  })

  test('ranks valid complete readings above incomplete readings truncated by maxLen', async () => {
    const noPrefixVocab = ['<pad>', '<bos>', '<eos>', '<unk>', '⿰', '⿱', '木', '火']
    const model = buildDecoderModel(noPrefixVocab)
    // No prefix token: startCol = 1, maxLen = 5 => maxSteps = 4.
    // "⿰木木" completes in 3 tokens + EOS = 4 steps (valid: true).
    // "⿰木⿱木" still has open stack [1] at maxSteps (valid: false) even with higher per-step prob.
    const table = {
      '': { '⿰': 0.98 },
      '⿰': { '木': 0.98 },
      '⿰木': { '⿱': 0.70, '木': 0.25 },
      '⿰木木': { '<eos>': 0.98 },
      '⿰木⿱': { '木': 0.98 },
      '⿰木⿱木': { '火': 0.98 },
    }

    const readings = await runBeamSearch(
      model,
      tokens => {
        const key = prefixKey(noPrefixVocab, tokens, 1)
        const col = [...key].length
        return makeLogits(noPrefixVocab, col, table[key] || { '木': 0.5, '<eos>': 0.5 }, 5)
      },
      { topK: 2, maxLen: 5 },
    )

    expect(readings).toHaveLength(2)
    expect(readings[0]).toMatchObject({ ids: '⿰木木', valid: true })
    expect(readings[1]).toMatchObject({ ids: '⿰木⿱木', valid: false })
  })
})
