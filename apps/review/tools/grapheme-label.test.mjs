import { describe, expect, it, mock } from 'bun:test'
import LABELS from '../../cloudflare/src/graphemeLabels.json'

mock.module('../src/lib/i18n.svelte.js', () => ({ t: (key, values) => `${key} ${values.char} ${values.codePoint}`, formatDate: () => '', localize: path => path, locale: () => 'en' }))
mock.module('../src/lib/client.js', () => ({ request: async () => ({}) }))
const { graphemeLabel, labelClusters, labelParts, labelSize, portableGraphemeLabel } = await import('../../cloudflare/src/graphemeLabel.ts')
const { bibtex, characterEntry, citationKey, hayagriva, linkedData } = await import('../../cloudflare/src/citation.ts')
const { galleryName, galleryTitle } = await import('../src/lib/citation.js')
const { graphemeAddress } = await import('../src/lib/addresses.js')
const { chronologyName } = await import('../src/lib/chronology.js')

const card = { code_point: 'U+5047', char: '假', grapheme: { code_point: 'U+4EEE', char: '仮' } }

describe('what stands for a grapheme', () => {
  it('is its 旧字体, its head, frequent attested shapes up to 3, and its 简体字, each once, else its head', () => {
    expect(['図', '竜', '語', '国', '仮', '殺', '春', 'は', 'ね', '切', '事'].map(graphemeLabel)).toEqual([
      '圖図图', '龍竜龙', '語\u{3D68C}语', '國国圀', '假仮𠁒', '殺𢁛杀', '春旾萅', 'は𛂞𛂦', 'ねネ𛄧', '切\u{3DC8A}', '事\u{F0000}\u{F0001}',
    ])
    expect(['図', '語', '国', '切', 'は', 'ヿ'].map(labelSize)).toEqual([3, 3, 3, 2, 3, 1])
    // A non-head member alone, a head with no variants/supplements, a description and a key that names nothing.
    for (const text of ['假', '语', 'ヿ', '⿰木木', '', 'toString']) expect(graphemeLabel(text)).toBe(text)
  })
  it('is one canonical IVS figure or two or three clusters, the head among them, whatever the table holds', () => {
    for (const [head, label] of Object.entries(LABELS)) {
      const units = labelClusters(label)
      const hasHead = units.some(u => u === head || u.startsWith(head))
      const canonicalFigure = units.length === 1 && units[0].startsWith(head) && units[0] !== head
      expect(canonicalFigure || ([2, 3].includes(units.length) && hasHead)).toBe(true)
    }
    expect(graphemeLabel('器')).toStartWith('器\u{E0103}')
    expect(labelSize('器')).toBe(3)
    expect(labelParts('器')).toEqual({ text: graphemeLabel('器'), simplified: '' })
    expect(linkedData(characterEntry('grapheme', { code_point: 'U+5668', char: '器' }), '')).toMatchObject({ name: '器', alternateName: labelClusters(graphemeLabel('器')) })
  })
  it('sets only a genuine trailing 简体字 apart, never a supplemented non-simplified shape', () => {
    expect(['図', '語', '国', '殺', '仮', '春', 'は', '切', '弯', '⿰木木', ''].map(labelParts)).toEqual([
      { text: '圖図', simplified: '图' },
      { text: '語\u{3D68C}', simplified: '语' },
      { text: '國国圀', simplified: '' },
      { text: '殺𢁛', simplified: '杀' },
      { text: '假仮𠁒', simplified: '' },
      { text: '春旾萅', simplified: '' },
      { text: 'は𛂞𛂦', simplified: '' },
      { text: '切\u{3DC8A}', simplified: '' },
      { text: '彎弯\u{3F5EB}', simplified: '' },
      { text: '⿰木木', simplified: '' },
      { text: '', simplified: '' },
    ])
  })
  it('names the grapheme\'s page, title and citation, and leaves a character\'s and every address', () => {
    expect([galleryName({ char: '仮', of: 'grapheme' }), galleryName({ char: '仮', of: 'character' })]).toEqual(['假仮𠁒', '仮'])
    expect(galleryTitle({ char: '仮', code_point: 'U+4EEE', of: 'grapheme' })).toBe('cite.label.grapheme 假仮𠁒 U+4EEE')
    expect(galleryTitle({ char: '仮', code_point: 'U+4EEE', of: 'character' })).toBe('仮 (U+4EEE)')
    expect(portableGraphemeLabel('事')).toBe('事')
    expect(galleryTitle({ char: '事', code_point: 'U+4E8B', of: 'grapheme' })).toBe('cite.label.grapheme 事 U+4E8B')
    expect(characterEntry('grapheme', { code_point: 'U+4E8B', char: '事' }).label).toBe('事')
    expect(characterEntry('grapheme', card)).toEqual({ kind: 'grapheme', id: 'U+4EEE', label: '假仮𠁒', key: '仮', codePoint: 'U+4EEE', path: '/grapheme/%E4%BB%AE' })
    expect(characterEntry('form', { code_point: 'U+4EEE', char: '仮' }).label).toBe('仮')
    expect(linkedData(characterEntry('grapheme', card), 'https://glyphatlas.org')).toMatchObject({ name: '仮', alternateName: ['假', '𠁒'], termCode: 'U+4EEE', url: 'https://glyphatlas.org/grapheme/%E4%BB%AE' })
    expect(linkedData(characterEntry('grapheme', { code_point: 'U+56F3', char: '図' }), '')).toMatchObject({ name: '図', alternateName: ['圖', '图'] })
    expect(linkedData(characterEntry('grapheme', { code_point: 'U+30FF', char: 'ヿ' }), '')).not.toHaveProperty('alternateName')
    expect(graphemeAddress('U+4EEE', '仮')).toBe('/grapheme/%E4%BB%AE')
  })
  it('leaves the key a bibliography cites a grapheme by', () => {
    const entry = characterEntry('grapheme', card), day = [2026, 11, 24]
    expect(citationKey(entry)).toBe('glyphatlas-仮-grapheme')
    expect(citationKey(characterEntry('grapheme', { code_point: 'U+306F', char: 'は' }))).toBe('glyphatlas-は-grapheme')
    expect(bibtex(entry, 'https://glyphatlas.org', day)).toStartWith('@misc{glyphatlas-仮-grapheme,')
    expect(hayagriva(entry, 'https://glyphatlas.org', day)).toStartWith('glyphatlas-仮-grapheme:')
  })
  it('names a time axis by what its scope is of, with that one\'s code point, and a script for a character alone', () => {
    const kana = { code_point: 'U+30CD', char: 'ネ', script: 'katakana', grapheme: { code_point: 'U+306D', char: 'ね' } }, of = (card, scope) => { const { label, code_point, script, path } = chronologyName(card, scope); return [label, code_point, script, path] }
    expect([of(card, 'grapheme'), of(card, '')]).toEqual([['假仮𠁒', 'U+4EEE', '', '/chronology/%E4%BB%AE?scope=grapheme'], ['假', 'U+5047', undefined, '/chronology/%E5%81%87']])
    expect([of(kana, 'grapheme'), of(kana, '')]).toEqual([['ねネ𛄧', 'U+306D', '', '/chronology/%E3%81%AD?scope=grapheme'], ['ネ', 'U+30CD', 'katakana', '/chronology/%E3%83%8D']])
  })
})
