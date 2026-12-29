import { describe, expect, it, mock } from 'bun:test'

const calls = []
const shapes = { 臭: [{ text: '⿱自犬', regions: 'GHTKPV' }, { text: '⿱自大', regions: 'J', chars: ['𦤀'] }] }
const asked = []
let answer = null
const FAIL = '鬱'
const canonicalStructures = new Map([
  ['⿰目墨', { id: 'st:115db74263149701ba1e785b15b3226c', label: '⿰目墨' }],
  ['⿰目⿱黑土', { id: 'st:115db74263149701ba1e785b15b3226c', label: '⿰目墨' }],
  ['⿰目⿱黒土', { id: 'st:115db74263149701ba1e785b15b3226c', label: '⿰目墨' }],
  ['⿹&X-00047;山', { id: 'st:edf056e3b2c5501c18751ee20e400d0a', label: '⿹&X-00047;山' }],
])
mock.module('../src/lib/layers.js', () => ({
  character: async () => null,
  ids: async char => { asked.push(char); return { shapes: shapes[char] ?? [] } },
  structures: async (chars, of, _grapheme, derived = false) => {
    if (derived) {
      const found = canonicalStructures.get(chars)
      return { items: found ? [{ ...found, chars: [chars] }] : [] }
    }
    if (answer) return { items: answer }
    calls.push({ chars, of })
    if (chars.includes(FAIL)) throw new Error('429')
    const items = [...chars].map((c, i) => ({
      id: `st:${c}`,
      label: c,
      chars: [c],
      ...(i === 0 ? { claimed: { [c]: ['u1'] } } : {}),
      folded: i === 1 ? [{ id: `part:${c}`, label: c, by: ['u2'], chars: [c] }] : [],
    }))
    return { items, filed: { [items[0].chars[0]]: [{ id: 'st:alt', label: 'alt', by: ['u3'] }] } }
  },
}))

const { arrangeFormsOfCard, cardStructures, composerTemplates, customStructure, formLinkGroups, groupsFromStanding, headTarget, layouts, NAMES, proposed, standing, structureTarget } = await import('../src/lib/structures.js')

describe('reading structures beyond NAMES', () => {
  it('chunks form names by NAMES and merges every answer into known', async () => {
    calls.length = 0
    const han = Array.from({ length: NAMES + 5 }, (_, i) => String.fromCodePoint(0x4e00 + i))
    const initial = new Map([
      ['ab', { id: 'kept', label: 'kept', by: null, others: [], part: null }],
      [han[0], { id: 'stale', label: 'stale', by: null, others: [], part: null }],
    ])

    const result = await standing(['ab', ...han, han[0]], initial, '瓜')

    expect(calls).toHaveLength(2)
    expect([...calls[0].chars]).toHaveLength(NAMES)
    expect([...calls[1].chars]).toHaveLength(5)
    expect(calls.every(call => call.of === '瓜')).toBe(true)
    expect(result.get('ab')).toEqual({ id: 'kept', label: 'kept', by: null, others: [], part: null })
    expect(result.get(han[0])).toEqual({
      id: `st:${han[0]}`,
      label: han[0],
      by: ['u1'],
      others: [{ id: 'st:alt', label: 'alt', by: ['u3'] }],
      part: null,
    })
    expect(result.get(han[NAMES + 4])?.id).toBe(`st:${han[NAMES + 4]}`)
    expect(result.get(han[1])?.part).toEqual({ id: `part:${han[1]}`, label: han[1], by: ['u2'], chars: [han[1]] })
  })

  it('keeps what was known of a chunk whose read failed, and takes the others', async () => {
    calls.length = 0
    const han = Array.from({ length: NAMES }, (_, i) => String.fromCodePoint(0x4e00 + i))
    const initial = new Map([[FAIL, { id: 'old', label: 'old', by: null, others: [], part: null }]])
    const result = await standing([...han, FAIL], initial)
    expect(calls).toHaveLength(2)
    expect(result.get(FAIL)?.id).toBe('old')
    expect(result.get(han[0])?.id).toBe(`st:${han[0]}`)
  })

  it('fails when every chunk fails', async () => {
    await expect(standing([FAIL])).rejects.toThrow('429')
  })

  it('asks for a small seal character and a kana beside a Han character', async () => {
    calls.length = 0
    const result = await standing(['臭', '\u{3EC9F}', 'あ'])
    expect(calls.map(call => call.chars)).toEqual(['臭\u{3EC9F}あ'])
    expect(result.has('\u{3EC9F}')).toBe(true)
  })

  it('asks for a form whatever its block, CJK Extension J (U+323B0–U+3347F) and beyond', async () => {
    calls.length = 0
    const result = await standing(['繃', '\u{323B0}', '𲴳', '\u{3347F}', '\u{33480}'])
    expect(calls.map(call => call.chars)).toEqual(['繃\u{323B0}𲴳\u{3347F}\u{33480}'])
    expect(result.has('𲴳')).toBe(true)
    expect(result.has('\u{323B0}')).toBe(true)
    expect(result.has('\u{3347F}')).toBe(true)
    expect(result.has('\u{33480}')).toBe(true)
  })

  it('returns known unchanged when no name is a form', async () => {
    calls.length = 0
    const initial = new Map([['a', { id: '1', label: 'a', by: null, others: [], part: null }]])
    const result = await standing(['ab', '', ' '], initial)
    expect(calls).toHaveLength(0)
    expect(result).toBe(initial)
  })
})

describe("the 構形 of a character's card", () => {
  const read = async (char, items) => { asked.length = 0; answer = items; try { return await cardStructures(char, '') } finally { answer = null } }

  it('leaves a character drawn as the bare character out of the group the two share', async () => {
    const items = [{ id: 'st:1', label: '⿱自犬', chars: ['臭', '𦤀', '\u{3EC9F}'] }, { id: 'st:2', label: '⿱自死', chars: ['臰'] }]
    const found = await read('臭', items)
    expect([found.items.map(group => group.chars.join('')), found.twins]).toEqual([['臭\u{3EC9F}', '臰'], ['𦤀']])
    expect(asked).toEqual(['臭'])
  })

  it('keeps it where a reader filed it', async () => {
    const items = [{ id: 'st:1', label: '⿱自犬', chars: ['臭'] }, { id: 'st:3', label: '⿱自大', chars: ['𦤀'], claimed: { 𦤀: ['u1'] } }]
    const found = await read('臭', items)
    expect([found.items.map(group => group.chars.join('')), found.twins]).toEqual([['臭', '𦤀'], []])
    expect(asked).toEqual([])
  })

  it('keeps it where a reader filed it under a 構形 that stands under this one', async () => {
    const items = [{ id: 'st:1', label: '⿱自犬', chars: ['臭', '𦤀'], claimed: { 𦤀: ['u1'] }, folded: [{ id: 'st:3', label: '⿱自大', by: ['u1'], chars: ['𦤀'] }] }]
    const found = await read('臭', items)
    expect([found.items[0].chars, found.twins]).toEqual([['臭', '𦤀'], ['𦤀']])
  })

  it('lists the names built as another layout after the others', () => {
    const part = { id: 'st:2', label: '⿰辵禺', by: [], chars: ['\u{3D4FB}'] }
    expect(layouts({ id: 'st:1', label: '⿺辶禺', chars: ['遇', '\u{3D4FB}'], folded: [part] })).toEqual({ own: ['遇'], folded: [part] })
    expect(layouts({ id: 'st:1', label: '⿺辶禺', chars: ['遇'], folded: [part] })).toEqual({ own: ['遇'], folded: [] })
    expect(layouts({ id: 'st:1', label: '⿺辶禺', chars: ['遇'] })).toEqual({ own: ['遇'], folded: [] })
  })

  it('names by a layout the 構形 it is one of, and no other it stands under', () => {
    const named = (label, part) => headTarget({ id: 'st:1', label, part }, { char: '\u{3D4FB}' })
    const beside = { id: 'st:2', label: '⿰辵禺', by: [] }
    expect(named('⿺辶禺', beside)).toEqual({ char: '\u{3D4FB}', head: true })
    // ⿺辶禺 folded into 偶's ⿰人禺, which 𽓻 then stands under.
    expect(named('⿰人禺', beside)).toBe(null)
    expect(named('⿺辶禺', { ...beside, by: ['u1'] })).toBe(null)
    expect(named('⿺辶禺', null)).toBe(null)
  })

  it('marks a seal character nobody filed as proposed', () => {
    expect([proposed('\u{3EC9F}', undefined), proposed('\u{3EC9F}', ['u1']), proposed('臭', undefined)]).toEqual([true, false, false])
  })
})

describe('what names a 構形 of the form bar in a save', () => {
  const block = (id, ...chars) => ({ id, label: id, forms: chars.map(char => typeof char === 'string' ? { char } : char) })
  const at = (id, label, part = null, by = null) => ({ id, label, by, others: [], part })
  const named = (blocks, known, id, of = '遇') => structureTarget({ blocks }, blocks.find(one => one.id === id), new Map(Object.entries(known)), of)

  it('is an encoded character its description puts there, before a description, a seal character and a regional shape', () => {
    const blocks = [block('a', { char: '⿺辶禺', regions: 'G' }, '\u{3D4FB}', '⿺辶⿻日禸', '遇')]
    const known = Object.fromEntries(['⿺辶禺', '\u{3D4FB}', '⿺辶⿻日禸', '遇'].map(char => [char, at('a', '⿺辶禺')]))
    expect(named(blocks, known, 'a')).toEqual({ char: '遇' })
    delete known.遇; expect(named(blocks, known, 'a')).toEqual({ char: '⿺辶⿻日禸' })
    delete known['⿺辶⿻日禸']; expect(named(blocks, known, 'a')).toEqual({ char: '\u{3D4FB}' })
    delete known['\u{3D4FB}']; expect(named(blocks, known, 'a')).toEqual({ char: '⿺辶禺', of: '遇' })
  })

  it('is a layout under it where no form is built as it, and nothing where nothing names it', () => {
    // 𨓶 alone, a layout of ⿺辶⿱𫜹灭 nobody folded: the head has a block with no form.
    const blocks = [block('head'), block('layout', '𨓶')]
    expect(named(blocks, { 𨓶: at('head', '⿺辶⿱𫜹灭', { id: 'layout', label: '⿺辵⿱𫜹灭' }) }, 'head')).toEqual({ char: '𨓶', head: true })
    expect(named(blocks, { 𨓶: at('head', '⿺辶⿱𫜹灭', { id: 'layout', label: '⿰辵⿱𫜹灭', by: [] }) }, 'layout')).toEqual({ char: '𨓶' })
    expect(named(blocks, { 𨓶: at('head', '⿱亠口', { id: 'layout', label: '⿰辵⿱𫜹灭' }) }, 'head')).toBeNull()
  })

  it("is its id where only a reader's claim names it", () => {
    expect(named([block('st:a', '説')], { 説: at('st:a', '⿰言兌', null, ['u1']) }, 'st:a')).toEqual({ structure: 'st:a' })
    expect(named([block('st:a'), block('st:b', '説')], { 説: at('st:a', '⿰言兌', { id: 'st:b', label: '⿰言兑', by: ['u1'] }) }, 'st:a')).toEqual({ structure: 'st:a' })
  })
})

describe('customStructure', () => {
  it('takes the canonical structure the site derives for every spelling of one IDS', async () => {
    const expected = { id: 'st:115db74263149701ba1e785b15b3226c', label: '⿰目墨' }
    for (const label of ['⿰目墨', '⿰目⿱黑土', '⿰目⿱黒土']) expect(await customStructure(label)).toEqual(expected)
    expect(await customStructure('⿹{47}山')).toEqual({ id: 'st:edf056e3b2c5501c18751ee20e400d0a', label: '⿹&X-00047;山' })
  })

  it('falls back to a custom id when the site derives no structure, stripping variation selectors', async () => {
    const a = await customStructure('⿰木𡗗')
    const b = await customStructure('⿰木\u{E0100}𡗗')
    expect(a.label).toBe('⿰木𡗗')
    expect(a.id).toMatch(/^st:[0-9a-f]{32}$/)
    expect(b).toEqual(a)
  })

  it('accepts ASCII IDS operator aliases such as lr and tb', async () => {
    const aliased = await customStructure('lr木𡗗')
    const direct = await customStructure('⿰木𡗗')
    expect(aliased).toEqual(direct)
  })

  it('rejects non-IDS, malformed, approximate, and subtracting sequences', async () => {
    expect(await customStructure('峰')).toEqual({ problem: 'invalid' })
    expect(await customStructure('⿰木')).toEqual({ problem: 'invalid' })
    expect(await customStructure('〾⿻一乚')).toEqual({ problem: 'unstructured' })
    expect(await customStructure('㇯鸟丶')).toEqual({ problem: 'unstructured' })
  })
})

describe('groupsFromStanding', () => {
  it('rebuilds structure groups with claimed and folded metadata in char order', () => {
    const known = new Map([
      ['器', { id: 'st:a', label: '⿳吅犬吅', by: null, others: [], part: null }],
      ['噐', { id: 'st:b', label: '⿳吅工吅', by: ['u1'], others: [], part: null }],
      ['𽓻', { id: 'st:a', label: '⿳吅犬吅', by: ['u1'], others: [], part: { id: 'st:p', label: '⿳吅大吅', by: ['u1'] } }],
    ])
    expect(groupsFromStanding(known, ['器', '噐', '𽓻', '無'])).toEqual([
      {
        id: 'st:a',
        label: '⿳吅犬吅',
        chars: ['器', '𽓻'],
        claimed: { '𽓻': ['u1'] },
        folded: [{ id: 'st:p', label: '⿳吅大吅', by: ['u1'], chars: ['𽓻'] }],
      },
      {
        id: 'st:b',
        label: '⿳吅工吅',
        chars: ['噐'],
        claimed: { '噐': ['u1'] },
      },
    ])
  })

  it('orders groups by explicit orderedIds while preserving remaining groups', () => {
    const known = new Map([
      ['器', { id: 'st:a', label: '⿳吅犬吅', by: null, others: [], part: null }],
      ['噐', { id: 'st:b', label: '⿳吅工吅', by: null, others: [], part: null }],
      ['氣', { id: 'st:c', label: '气米', by: null, others: [], part: null }],
    ])
    expect(groupsFromStanding(known, ['器', '噐', '氣'], ['st:c', 'st:a']).map(g => g.id)).toEqual(['st:c', 'st:a', 'st:b'])
  })

  it('preserves multi-layer nested parent links and intermediate folders', () => {
    const known = new Map([
      ['所', { id: 'st:a', label: '⿰戶斤', by: null, others: [], part: null }],
      ['盯', { id: 'st:a', label: '⿰戶斤', by: ['u1'], others: [], part: { id: 'st:c', label: '⿱一盯', by: ['u1'], parent: 'st:b' } }],
    ])
    known.folds = [
      { id: 'st:b', label: '⿱一昕', head: 'st:a', root: 'st:a', rootLabel: '⿰戶斤', by: ['u1'] },
      { id: 'st:c', label: '⿱一盯', head: 'st:b', root: 'st:a', rootLabel: '⿰戶斤', by: ['u1'] },
    ]
    const groups = groupsFromStanding(known, ['所', '盯'])
    expect(groups).toEqual([{
      id: 'st:a',
      label: '⿰戶斤',
      chars: ['所', '盯'],
      claimed: { '盯': ['u1'] },
      folded: [
        { id: 'st:b', label: '⿱一昕', by: ['u1'], chars: [] },
        { id: 'st:c', label: '⿱一盯', by: ['u1'], chars: ['盯'], parent: 'st:b' },
      ],
    }])
    expect(layouts(groups[0])).toEqual({
      own: ['所'],
      folded: [{
        id: 'st:b',
        label: '⿱一昕',
        by: ['u1'],
        chars: [],
        children: [{ id: 'st:c', label: '⿱一盯', by: ['u1'], chars: ['盯'], parent: 'st:b' }],
      }],
    })
  })
})

describe('formLinkGroups', () => {
  it('groups transitively linked forms while keeping unlinked forms standalone', () => {
    const list = [{ char: 'a' }, { char: 'b' }, { char: 'c' }, { char: 'd' }]
    const groups = formLinkGroups(list, [{ a: 'a', b: 'c' }, { a: 'c', b: 'd' }])
    expect(groups.map(g => g.kind === 'group' ? g.forms.map(f => f.char) : g.form.char)).toEqual([
      ['a', 'c', 'd'],
      'b',
    ])
  })
})

describe('arrangeFormsOfCard', () => {
  it('produces canonical grapheme head and deduplicated arrangeable forms including extras', () => {
    const card = {
      char: '説',
      code_point: 'U+8AAC',
      grapheme: { char: '説', code_point: 'U+8AAC', members: [{ char: '説', code_point: 'U+8AAC' }, { char: '說', code_point: 'U+8AAA' }] },
      variants: { items: [], related: [{ char: '税', code_point: 'U+7A0E' }], forms: [{ char: '⿰言兌', form: 'fm:1' }] },
    }
    const board = arrangeFormsOfCard(card, ['⿰訁⿱八𠃔', '說'])
    expect(board.grapheme).toBe('説')
    expect(board.forms.map(f => f.char)).toEqual(['説', '說', '⿰言兌', '税', '⿰訁⿱八𠃔'])
  })

  it("keeps a bar chip's regions, language and character, and leaves off what the bar sets apart", () => {
    const card = {
      char: '説',
      code_point: 'U+8AAC',
      grapheme: { char: '説', code_point: 'U+8AAC', members: [{ char: '説', code_point: 'U+8AAC' }] },
      variants: { items: [], related: [], forms: [{ char: '⿰言兌', form: 'fm:1' }, { char: '⿰訁兌', form: 'fm:2' }] },
    }
    const shape = { char: '⿰訁兑', script: '', lang: 'zh-Hans', regions: ['G'], of: '説', code_point: null }
    const board = arrangeFormsOfCard(card, [shape, '説'], { apart: ['⿰訁兌'] })
    expect(board.forms).toEqual([{ char: '説' }, { char: '⿰言兌' }, { char: '⿰訁兑', lang: 'zh-Hans', regions: ['G'], of: '説' }])
  })
})

describe('the forms a description starts from', () => {
  it('lists each once, a described or labelled form by its description and a character by itself', () => {
    const standing = new Map([['𡦞', { id: 'st:1', label: '⿰子粲' }]])
    const found = composerTemplates([{ char: '說' }, { char: '說' }, { char: '⿰訁兑' }, { char: '説', ids: '⿰言兌' }, { char: '𡦞' }], standing)
    expect(found.map(({ key, start }) => [key, start])).toEqual([['說', '說'], ['⿰訁兑', '⿰訁兑'], ['説', '⿰言兌'], ['𡦞', '𡦞']])
    const seal = '\u{3EC9F}'
    expect(composerTemplates([{ char: seal }], new Map([[seal, { label: '⿱自犬' }]]))[0]).toMatchObject({ key: seal, start: '⿱自犬' })
  })
})
