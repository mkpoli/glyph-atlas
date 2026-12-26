import { expect, it, mock } from 'bun:test'

const answer = { items: [] }
let candidates = async () => answer
mock.module('../src/lib/layers.js', () => ({ occurrences: async () => answer, candidates: (...args) => candidates(...args) }))
mock.module('../src/lib/identity.js', () => ({ writtenLabel: item => item.label }))
const { loadPoolsForChars } = await import('../src/lib/typesetLoad.js')

it('tells a character without cuts from one that failed to load, and asks again only for the latter', async () => {
  const cache = new Map()
  const asked = []
  const load = async () => {
    const got = {}
    await loadPoolsForChars([{ codePoint: 'U+6625' }, { codePoint: 'U+7720' }], {
      style: 'clerical', cache, onChar(codePoint, items) { got[codePoint] = items },
    })
    return got
  }
  candidates = async codePoint => {
    if (codePoint === 'U+6625') throw new Error('down')
    return answer
  }
  expect(await load()).toEqual({ 'U+6625': null, 'U+7720': [] })
  candidates = async codePoint => { asked.push(codePoint); return answer }
  expect(await load()).toEqual({ 'U+6625': [], 'U+7720': [] })
  expect(asked).toEqual(['U+6625'])
})

it('shows the cuts one collection gave while the other failed, and asks again next time', async () => {
  const cache = new Map()
  const load = async () => {
    let got
    await loadPoolsForChars([{ codePoint: 'U+6C38' }], { cache, onChar(_, items, complete) { got = [complete, ...items.map(item => item.id)] } })
    return got
  }
  answer.items = [{ id: 'a', image: '/a' }]
  candidates = async () => { throw new Error('down') }
  expect(await load()).toEqual([false, 'a'])
  candidates = async () => ({ items: [{ id: 'b', image: '/b' }] })
  expect(await load()).toEqual([true, 'a', 'b'])
  candidates = async () => { throw new Error('down') }
  expect(await load()).toEqual([true, 'a', 'b'])
})
