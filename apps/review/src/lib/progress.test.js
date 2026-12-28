import { describe, expect, it } from 'bun:test'
import { sharedProgress } from './progress.js'

describe('the progress of downloads side by side', () => {
  it('adds the shares up and never goes back', () => {
    const seen = []
    const step = sharedProgress(fraction => seen.push(Math.round(fraction * 100)), [0.55, 0.4])
    const encoder = step(0), decoder = step(1)
    encoder(0.2); decoder(0.5); encoder(0.4); decoder(0.4); encoder(1); decoder(1)
    expect(seen).toEqual([11, 31, 42, 75, 95])
  })
  it('counts nothing past a whole step and needs no listener', () => {
    const seen = []
    sharedProgress(fraction => seen.push(fraction), [1])(0)(1.4)
    expect(seen).toEqual([1])
    expect(() => sharedProgress(undefined, [1])(0)(0.5)).not.toThrow()
  })
})
