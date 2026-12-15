import { describe, expect, it } from 'bun:test'
import { candidateLabel, searchTags } from './irgCandidates.js'

const t = key => ({ 'irg.extKPlanned': 'Ext. K (planned)', 'irg.withdrawn': 'Withdrawn' })[key]

describe('IRG Working Set 2024 labels', () => {
  it('labels a candidate under review Extension K (planned), and any other by its status', () => {
    expect(candidateLabel({ planned: 'ext_k' }, t)).toBe('Ext. K (planned)')
    expect(candidateLabel({ planned: null, status: 'withdrawn' }, t)).toBe('Withdrawn')
  })

  it('tags a search candidate with its record code(s) and its first candidate', () => {
    expect(searchTags({ rare: { code: 'R+1929' }, irg: [{ code: 'WS2024-00004', planned: 'ext_k' }, { code: 'WS2024-00009', planned: 'ext_k' }] }, t))
      .toEqual(['R+1929', 'Ext. K (planned) WS2024-00004'])
    expect(searchTags({ rare: { code: 'R+1929', codes: ['R+1929', 'R+2329'] } }, t))
      .toEqual(['R+1929', 'R+2329'])
    expect(searchTags({ char: '時' }, t)).toEqual([])
  })
})
