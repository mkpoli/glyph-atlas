import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { groupByJibo, jiboOf, jiboStructureMap } from '../src/lib/kanaJibo.js'
import { groupForms } from '../src/lib/formOffers.js'

const ROOT = join(import.meta.dir, '..', '..', '..')

describe('kanaJibo', () => {
  test('matches every kana-origins.tsv row (with kyūjitai unification)', () => {
    const canon = { 曽: '曾', 祢: '禰', 与: '與', 礼: '禮', 為: '爲', 衛: '衞' }
    const lines = readFileSync(join(ROOT, 'data/vocab/kana-origins.tsv'), 'utf8')
      .split('\n').filter(line => line && !line.startsWith('#')).slice(1)
    for (const line of lines) {
      const [kana, origin] = line.split('\t')
      expect(jiboOf(kana)).toBe(canon[origin] ?? origin)
    }
  })

  test('handles hentaigana, voiced kana, small kana, and non-kana', () => {
    expect(jiboOf('お')).toBe('於')
    expect(jiboOf('オ')).toBe('於')
    expect(jiboOf('𛀔')).toBe('於')
    expect(jiboOf('𛀕')).toBe('於')
    expect(jiboOf('𛀖')).toBe('隱')
    expect(jiboOf('が')).toBe('加')
    expect(jiboOf('ガ')).toBe('加')
    expect(jiboOf('𛀘\u3099')).toBe('加')
    expect(jiboOf('ぁ')).toBe('安')
    expect(jiboOf('𛄧')).toBe('子')
    expect(jiboOf('懸')).toBeNull()
    expect(jiboOf('A')).toBeNull()
  })

  test('groupByJibo groups kana members by 字母 and returns null for Han', () => {
    const o = [{ char: 'お' }, { char: 'オ' }, { char: '𛀔' }, { char: '𛀕' }, { char: '𛀖' }]
    expect(groupByJibo(o)).toEqual([
      { id: 'jibo:於', label: '於', items: [{ char: 'お' }, { char: 'オ' }, { char: '𛀔' }, { char: '𛀕' }] },
      { id: 'jibo:隱', label: '隱', items: [{ char: '𛀖' }] },
    ])
    expect(groupByJibo([{ char: '懸' }, { char: '悬' }])).toBeNull()
  })

  test('jiboStructureMap integrates with groupForms without touching Han 構形', () => {
    const bar = [{ char: 'あ' }, { char: 'ア' }, { char: '𛀂' }, { char: '𛀃' }, { char: '𛀄' }]
    const groups = groupForms(bar, { structureOf: jiboStructureMap(bar) })
    expect(groups.map(g => [g.label, g.blocks[0].forms.map(f => f.char)])).toEqual([
      ['安', ['あ', '𛀂']],
      ['阿', ['ア', '𛀄']],
      ['愛', ['𛀃']],
    ])
  })
})
