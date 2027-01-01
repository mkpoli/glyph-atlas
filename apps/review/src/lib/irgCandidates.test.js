import { describe, expect, it } from 'bun:test'
import { candidateLabel, searchTags } from './irgCandidates.js'

const t = key => ({ 'irg.extKPlanned': 'Ext. K (planned)', 'irg.withdrawn': 'Withdrawn', 'search.recombinedWithin': 'Holding recombined parts' })[key]

describe('IRG Working Set 2024 labels', () => {
  it('labels a candidate under review Extension K (planned), and any other by its status', () => {
    expect(candidateLabel({ planned: 'ext_k' }, t)).toBe('Ext. K (planned)')
    expect(candidateLabel({ planned: null, status: 'withdrawn' }, t)).toBe('Withdrawn')
  })

  it('tags a search candidate with its recombined IDS, within label, record code(s) and its first candidate', () => {
    expect(searchTags({ rare: { code: 'R+1929' }, irg: [{ code: 'WS2024-00004', planned: 'ext_k' }, { code: 'WS2024-00009', planned: 'ext_k' }] }, t))
      .toEqual(['R+1929', 'Ext. K (planned) WS2024-00004'])
    expect(searchTags({ recombined: 'within', recombined_ids: '⿰扌般', rare: { code: 'R+1929', codes: ['R+1929', 'R+2329'] } }, t))
      .toEqual(['⿰扌般', 'Holding recombined parts', 'R+1929', 'R+2329'])
    expect(searchTags({ char: '時' }, t)).toEqual([])
  })
})
