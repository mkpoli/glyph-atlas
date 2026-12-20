import assert from 'node:assert/strict'
import {
  DEFAULT_PER,
  buildGraphemePage,
  graphemeListHref,
  matchesLength,
  pageWindow,
  parseGraphemeListParams,
  pickNextSeed,
  sampleRandomCrops,
  sortOrderAfterChange,
} from '../src/lib/graphemeList.js'

const sampleCounts = [
  // Kana grapheme ね with 4 members, 120 crops
  ['ね', 'U+306D', 50, 10],
  ['ネ', 'U+306D', 20, 5],
  ['𛂔', 'U+306D', 25, 0],
  ['𛄧', 'U+306D', 10, 0],
  // Kanji grapheme 假 with 2 members, 300 crops
  ['仮', 'U+5047', 100, 100],
  ['假', 'U+5047', 80, 20],
  // Kanji grapheme 邊 with 3 members, 90 crops
  ['邊', 'U+908A', 40, 0],
  ['辺', 'U+908A', 30, 0],
  ['邉', 'U+908A', 20, 0],
  // Kanji grapheme 一 with 1 member, 500 crops
  ['一', 'U+4E00', 400, 100],
  // Kanji grapheme 二 with 1 member, 150 crops
  ['二', 'U+4E8C', 100, 50],
]

// Default sort: crop count descending, then member count descending
{
  const result = buildGraphemePage(sampleCounts, {})
  assert.equal(result.total, 5)
  assert.equal(result.page, 1)
  assert.equal(result.pages, 1)
  assert.equal(result.start, 1)
  assert.equal(result.end, 5)
  assert.equal(result.maxLength, 4)
  assert.deepEqual(
    result.items.map(g => [g.key, g.members.length, g.count]),
    [
      ['U+4E00', 1, 500],
      ['U+5047', 2, 300],
      ['U+4E8C', 1, 150],
      ['U+306D', 4, 120],
      ['U+908A', 3, 90],
    ],
  )
  assert.equal(result.lengthCounts.all, 5)
  assert.equal(result.lengthCounts['2-'], 3)
  assert.equal(result.lengthCounts['4'], 1)
  assert.equal(result.lengthCounts['3'], 1)
  assert.equal(result.lengthCounts['2'], 1)
  assert.equal(result.lengthCounts['1'], 2)
}

// Crop order: fewest first
{
  const result = buildGraphemePage(sampleCounts, { order: 'asc' })
  assert.deepEqual(
    result.items.map(g => [g.key, g.count]),
    [
      ['U+908A', 90],
      ['U+306D', 120],
      ['U+4E8C', 150],
      ['U+5047', 300],
      ['U+4E00', 500],
    ],
  )
}

// Form count sort: most or fewest forms first, then attested crops descending
{
  const result = buildGraphemePage(sampleCounts, { sort: 'forms' })
  assert.deepEqual(
    result.items.map(g => [g.key, g.members.length]),
    [
      ['U+306D', 4],
      ['U+908A', 3],
      ['U+5047', 2],
      ['U+4E00', 1],
      ['U+4E8C', 1],
    ],
  )

  const ascending = buildGraphemePage(sampleCounts, { sort: 'forms', order: 'asc' })
  assert.deepEqual(
    ascending.items.map(g => [g.key, g.members.length]),
    [
      ['U+4E00', 1],
      ['U+4E8C', 1],
      ['U+5047', 2],
      ['U+908A', 3],
      ['U+306D', 4],
    ],
  )
}

// Unicode order: ascending code points regardless of the order parameter
{
  for (const params of [{ sort: 'code' }, { sort: 'code', order: 'desc' }]) {
    const result = buildGraphemePage(sampleCounts, params)
    assert.deepEqual(
      result.items.map(g => g.key),
      ['U+306D', 'U+4E00', 'U+4E8C', 'U+5047', 'U+908A'],
    )
  }
}

// Script + length filtering
{
  const kanjiMulti = buildGraphemePage(sampleCounts, { group: 'kanji', length: '2-' })
  assert.deepEqual(kanjiMulti.items.map(g => g.key), ['U+5047', 'U+908A'])
  assert.equal(kanjiMulti.lengthCounts.all, 4)
  assert.equal(kanjiMulti.lengthCounts['2-'], 2)
  assert.equal(kanjiMulti.lengthCounts['4'], 0)

  const exact3 = buildGraphemePage(sampleCounts, { length: '3' })
  assert.deepEqual(exact3.items.map(g => g.key), ['U+908A'])
}

// Pagination and clamping
{
  const many = Array.from({ length: 60 }, (_, i) => [
    String.fromCodePoint(0x4E00 + i),
    `U+${(0x4E00 + i).toString(16).toUpperCase()}`,
    100 - i,
    0,
  ])
  const page2 = buildGraphemePage(many, { per: 25, page: 2 })
  assert.equal(page2.total, 60)
  assert.equal(page2.pages, 3)
  assert.equal(page2.page, 2)
  assert.equal(page2.start, 26)
  assert.equal(page2.end, 50)
  assert.equal(page2.items.length, 25)

  const clamped = buildGraphemePage(many, { per: 25, page: 99 })
  assert.equal(clamped.page, 3)
  assert.equal(clamped.start, 51)
  assert.equal(clamped.end, 60)
  assert.equal(clamped.items.length, 10)
}

// URL param parsing and serialization
{
  const defaults = parseGraphemeListParams(new URLSearchParams())
  assert.deepEqual(defaults, { group: 'all', length: 'all', sort: 'crops', order: 'desc', per: DEFAULT_PER, page: 1 })
  assert.equal(graphemeListHref('/graphemes', defaults), '/graphemes')

  const invalid = parseGraphemeListParams(new URLSearchParams('group=bogus&length=0&sort=sideways&order=sideways&per=13&page=-4'))
  assert.deepEqual(invalid, defaults)

  const parsed = parseGraphemeListParams(new URLSearchParams('group=kanji&length=2-&sort=forms&order=asc&per=25&page=3'))
  assert.deepEqual(parsed, { group: 'kanji', length: '2-', sort: 'forms', order: 'asc', per: 25, page: 3 })
  assert.equal(
    graphemeListHref('/en/graphemes', parsed),
    '/en/graphemes?group=kanji&length=2-&sort=forms&order=asc&per=25&page=3',
  )

  const fewest = parseGraphemeListParams(new URLSearchParams('order=asc'))
  assert.deepEqual(fewest, { ...defaults, order: 'asc' })
  assert.equal(graphemeListHref('/graphemes', fewest), '/graphemes?order=asc')

  const code = parseGraphemeListParams(new URLSearchParams('sort=code&order=desc'))
  assert.deepEqual(code, { ...defaults, sort: 'code', order: 'asc' })
  assert.equal(graphemeListHref('/graphemes', code), '/graphemes?sort=code')
}

// Switching sort controls keeps a counted sort's direction, and leaving Unicode restores most first
{
  assert.equal(sortOrderAfterChange('crops', 'code', 'desc'), 'asc')
  assert.equal(sortOrderAfterChange('code', 'crops', 'asc'), 'desc')
  assert.equal(sortOrderAfterChange('code', 'forms', 'asc'), 'desc')
  assert.equal(sortOrderAfterChange('crops', 'forms', 'asc'), 'asc')
  assert.equal(sortOrderAfterChange('forms', 'crops', 'bogus'), 'desc')
}

// matchesLength buckets
{
  assert.equal(matchesLength(1, '2-'), false)
  assert.equal(matchesLength(2, '2-'), true)
  assert.equal(matchesLength(4, '5-9'), false)
  assert.equal(matchesLength(5, '5-9'), true)
  assert.equal(matchesLength(9, '5-9'), true)
  assert.equal(matchesLength(10, '5-9'), false)
  assert.equal(matchesLength(10, '10-'), true)
  assert.equal(matchesLength(12, '12'), true)
  assert.equal(matchesLength(11, '12'), false)
}

// Pagination window
{
  assert.deepEqual(pageWindow(1, 1), [1])
  assert.deepEqual(pageWindow(1, 5), [1, 2, 3, 4, 5])
  assert.deepEqual(pageWindow(1, 10), [1, 2, 3, '…', 10])
  assert.deepEqual(pageWindow(4, 10), [1, 2, 3, 4, 5, 6, '…', 10])
  assert.deepEqual(pageWindow(5, 10), [1, 2, 3, 4, 5, 6, 7, '…', 10])
  assert.deepEqual(pageWindow(6, 12), [1, '…', 4, 5, 6, 7, 8, '…', 12])
  assert.deepEqual(pageWindow(10, 10), [1, '…', 8, 9, 10])
}

// Unlabelled-only graphemes are retained with 0 attested forms and excluded from length=1
{
  const withUnlabelled = [...sampleCounts, ['', 'U+6642', 3, 0]]
  const all = buildGraphemePage(withUnlabelled, {})
  const unlabelled = all.items.find(g => g.key === 'U+6642')
  assert.ok(unlabelled)
  assert.equal(unlabelled.count, 3)
  assert.deepEqual(unlabelled.members, [])
  assert.equal(all.lengthCounts.all, 6)
  assert.equal(all.lengthCounts['1'], 2)

  const exact1 = buildGraphemePage(withUnlabelled, { length: '1' })
  assert.equal(exact1.items.some(g => g.key === 'U+6642'), false)
}

// pickNextSeed retries to avoid repeating the current seed
{
  const seq = [42, 42, 99]
  let i = 0
  assert.equal(pickNextSeed(42, () => seq[i++]), 99)
  assert.equal(pickNextSeed(10, () => 10), 10)
}

// sampleRandomCrops filters unrenderable/duplicate crops and honors limit + shuffle
{
  const pool = [
    { id: 'a', image: '/a.webp', origin: 'local' },
    { id: 'a', image: '/a-dup.webp', origin: 'local' },
    { id: 'no-img', image: '', origin: 'local' },
    { id: 'corp-bad', image: '/b.webp', origin: 'corpus', proxyable: false },
    { id: 'corp-ok', image: '/c.webp', origin: 'corpus', proxyable: true },
    { id: 'd', image: '/d.webp', origin: 'local' },
  ]
  assert.deepEqual(
    sampleRandomCrops(pool, 2).map(x => x.id),
    ['a', 'corp-ok'],
  )
  assert.deepEqual(
    sampleRandomCrops(pool, 3, { shuffle: true, rng: () => 0 }).map(x => x.id),
    ['corp-ok', 'd', 'a'],
  )
}

console.log('grapheme-list.test.mjs: ok')
