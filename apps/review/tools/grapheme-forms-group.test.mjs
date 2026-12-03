import { describe, expect, it } from 'bun:test'
import { groupGraphemeForms, mergeGraphemeForms, structureMapFromComposed } from '../src/lib/graphemeFormsGroup.js'

const SEAL_GU = '\u{3D4FB}' // 𽓻
const SEAL_CHOU = '\u{3EC9F}' // 𾲟

describe('graphemeFormsGroup', () => {
  it('merges card forms with finer IVD figures and regional shapes without duplicates', () => {
    const card = {
      members: [{ char: '臭', code_point: 'U+81ED', count: 12 }, { char: '𦤀', code_point: 'U+26900', count: 2 }],
      written: [{ char: '臰', code_point: 'U+81F0', count: 1, relations: [{ relation: 'variant', source: 'cjkvi' }] }],
      described: [{ char: '臭\u{E0103}', form: 'f:chou-mj', count: 3 }, { char: '⿱自大', form: 'f:chou-ids', count: 1 }],
      seals: [{ char: SEAL_CHOU, code_point: 'U+3EC9F', count: 0 }],
    }
    const further = {
      chips: [
        { char: '臭', code_point: 'U+81ED' },
        { char: '臭\u{E0103}', code_point: 'U+81ED U+E0103', mj: 'MJ030291', base: '臭', of: '臭' },
        { char: '⿱自犬', code_point: null, regions: 'GHTKPV', lang: 'zh-Hans', base: '臭', of: '臭' },
        { char: '臰', code_point: 'U+81F0' },
        { char: '𩡀', code_point: 'U+29840' },
        { char: '⿱自大', code_point: null },
      ],
    }

    const merged = mergeGraphemeForms(card, further)
    expect(merged.map(item => [item.char, item.kind])).toEqual([
      ['臭', 'member'],
      ['臭\u{E0103}', 'figure'],
      ['⿱自犬', 'shape'],
      ['臰', 'written'],
      ['𩡀', 'variant'],
      ['⿱自大', 'described'],
      ['𦤀', 'member'],
      [SEAL_CHOU, 'seal'],
    ])
    // Carried form metadata (form link + count) is preserved on the matching registered figure.
    const fig = merged.find(item => item.char === '臭\u{E0103}')
    expect(fig.mj).toBe('MJ030291')
    expect(fig.form).toBe('f:chou-mj')
    expect(fig.count).toBe(3)
    // Member metadata is preserved.
    expect(merged.find(item => item.char === '臭').count).toBe(12)
    expect(merged.find(item => item.char === '𦤀').count).toBe(2)
  })

  it('falls back to card forms when further forms have not loaded yet', () => {
    const merged = mergeGraphemeForms({
      members: [{ char: '邦', code_point: 'U+90A6', count: 5 }],
      written: [],
      described: [{ char: '⿰丰阝', form: 'f:1', count: 2 }],
      seals: [],
    }, null)
    expect(merged.map(item => [item.char, item.kind])).toEqual([
      ['邦', 'member'],
      ['⿰丰阝', 'described'],
    ])
  })

  it('converts composed structures including folded layouts into a structureOf map and groups forms', () => {
    const composed = [
      {
        id: 'st:⿺辶禺',
        label: '⿺辶禺',
        chars: ['遇', SEAL_GU],
        claimed: {},
        folded: [{ id: 'st:⿰辵禺', label: '⿰辵禺', chars: [SEAL_GU], by: [] }],
      },
      {
        id: 'st:⿺辶於',
        label: '⿺辶於',
        chars: ['𨔆'],
        claimed: {},
        folded: [],
      },
    ]
    const structureOf = structureMapFromComposed(composed)
    const entries = mergeGraphemeForms({
      members: [{ char: '遇', code_point: 'U+9047' }, { char: '𨔆', code_point: 'U+28506' }, { char: '㘯', code_point: 'U+362F' }],
      seals: [{ char: SEAL_GU, code_point: 'U+3D4FB' }],
    })
    const groups = groupGraphemeForms(entries, structureOf)
    expect(groups.map(group => ({
      label: group.label,
      blocks: group.blocks.map(block => ({
        label: block.label,
        forms: block.forms.map(f => [f.char, f.kind, Boolean(f.proposed)]),
      })),
    }))).toEqual([
      {
        label: '⿺辶禺',
        blocks: [
          { label: '⿺辶禺', forms: [['遇', 'member', false]] },
          { label: '⿰辵禺', forms: [[SEAL_GU, 'seal', true]] },
        ],
      },
      {
        label: '⿺辶於',
        blocks: [{ label: '⿺辶於', forms: [['𨔆', 'member', false]] }],
      },
      {
        label: '',
        blocks: [{ label: '', forms: [['㘯', 'member', false]] }],
      },
    ])
  })
})
