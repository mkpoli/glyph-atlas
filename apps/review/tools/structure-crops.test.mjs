import { describe, expect, it } from 'bun:test'
import { cropForm, cropStructureNames, groupCropsByStructure } from '../src/lib/structureCrops.js'

const SEAL_GU = '\u{3D4FB}' // 𽓻
const FIG_GU = '遇\u{E0101}'

describe('structureCrops', () => {
  it('extracts standing form, IVD figure, IDS description, or unassigned', () => {
    expect(cropForm({ id: '1', label: '遇', written_character: '遇' })).toBe('遇')
    expect(cropForm({ id: '2', label: '遇', form: { values: [{ value: FIG_GU, status: 'asserted' }] } })).toBe(FIG_GU)
    expect(cropForm({ id: '3', label: '遇', written_character: null, identity_status: 'unassigned' })).toBe('')
  })

  it('collects every distinct form name for structure lookup, whatever its script', () => {
    const names = cropStructureNames([
      { id: '1', label: '遇', written_character: '遇' },
      { id: '2', label: '遇', form: { values: [{ value: FIG_GU, status: 'asserted' }] } },
      { id: '3', label: '遇', form: { values: [{ value: '⿺辶󠄁禺󠄁', status: 'asserted' }] } },
      { id: '4', label: 'あ', written_character: 'あ' },
      { id: '5', label: SEAL_GU, written_character: SEAL_GU },
    ])
    expect(names).toEqual(['遇', FIG_GU, '⿺辶󠄁禺󠄁', 'あ', SEAL_GU])
  })

  it('groups crops by structure and further forms, with folded layouts and unassigned last', () => {
    const structureOf = new Map([
      ['遇', { id: 'st:gu', label: '⿺辶禺', part: null }],
      [FIG_GU, { id: 'st:gu', label: '⿺辶禺', part: null }],
      ['⿺辶󠄁禺󠄁', { id: 'st:gu', label: '⿺辶禺', part: null }],
      [SEAL_GU, { id: 'st:gu', label: '⿺辶禺', part: { id: 'st:gu-seal', label: '⿰辵禺' } }],
      ['𨔆', { id: 'st:yu', label: '⿺辶於', part: null }],
    ])
    const items = [
      { id: 'c1', label: '𨔆', written_character: '𨔆' },
      { id: 'c2', label: '遇', form: { values: [{ value: FIG_GU, status: 'asserted' }] } },
      { id: 'c3', label: '遇', written_character: '遇' },
      { id: 'c4', label: '遇', written_character: '遇' },
      { id: 'c5', label: SEAL_GU, written_character: SEAL_GU },
      { id: 'c6', label: '遇', written_character: null, identity_status: 'unassigned', structure: { values: [{ structure: 'st:gu', label: '⿺辶禺', status: 'asserted' }] } },
      { id: 'c7', label: '遇', written_character: null, identity_status: 'unassigned' },
    ]
    const sections = groupCropsByStructure(items, structureOf, ['遇', '𨔆', SEAL_GU])
    expect(sections.map(s => ({
      structure: s.structure?.label ?? '',
      start: s.structureStart,
      structureCount: s.structureCount,
      layout: s.layout?.label ?? '',
      form: s.form,
      ids: s.items.map(i => i.id),
    }))).toEqual([
      { structure: '⿺辶禺', start: true, structureCount: 5, layout: '', form: '遇', ids: ['c3', 'c4'] },
      { structure: '⿺辶禺', start: false, structureCount: 5, layout: '', form: FIG_GU, ids: ['c2'] },
      { structure: '⿺辶禺', start: false, structureCount: 5, layout: '', form: '', ids: ['c6'] },
      { structure: '⿺辶禺', start: false, structureCount: 5, layout: '⿰辵禺', form: SEAL_GU, ids: ['c5'] },
      { structure: '⿺辶於', start: true, structureCount: 1, layout: '', form: '𨔆', ids: ['c1'] },
      { structure: '', start: true, structureCount: 1, layout: '', form: '', ids: ['c7'] },
    ])
  })
})
