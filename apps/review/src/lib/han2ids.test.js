import { describe, expect, test } from 'bun:test'
import { MODEL_SIZE, idsComponents, otsu, preprocessCropPixels } from './han2idsPreprocess.js'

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
})
