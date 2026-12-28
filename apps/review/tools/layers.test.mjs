import { afterAll, beforeEach, describe, expect, it, mock } from 'bun:test'

const shims = { $state: Object.assign(value => value, { raw: value => value }), window: globalThis, fetch: null, setTimeout: null }
const before = Object.fromEntries(Object.keys(shims).map(name => [name, globalThis[name]]))
globalThis.$state = shims.$state
globalThis.window = globalThis
mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key }))
mock.module('../src/lib/client.js', () => ({ afterWrite: () => {} }))
const { ids, suggest } = await import('../src/lib/layers.js')
const timeout = AbortSignal.timeout
afterAll(() => { Object.assign(globalThis, before); AbortSignal.timeout = timeout; mock.restore() })

const busy = () => Response.json({ detail: 'The database is updating.', code: 'busy' }, { status: 503 })
const late = () => Promise.reject(new DOMException('The operation timed out.', 'TimeoutError'))
let answers, asked
beforeEach(() => {
  asked = 0
  globalThis.fetch = async () => { asked++; return (answers.shift() ?? answers.last)() }
  // The waits between tries pass at once.
  globalThis.setTimeout = (run, ms, ...rest) => before.setTimeout(run, 0, ...rest)
})

describe('a read of the character layer', () => {
  it('is asked again while the database is busy or does not answer in time', async () => {
    answers = [busy, late, () => Response.json({ items: ['説'] })]
    expect(await ids('説')).toEqual({ items: ['説'] })
    expect(asked).toBe(3)
  })
  it('says the database is updating once it has run out of time three times', async () => {
    answers = Object.assign([], { last: late })
    await expect(ids('説')).rejects.toMatchObject({ message: 'client.busy', code: 'busy', status: 503 })
    expect(asked).toBe(3)
  })
  it('is asked once when the caller holds it to a signal of its own', async () => {
    answers = Object.assign([], { last: busy })
    await expect(suggest('説', 8, new AbortController().signal)).rejects.toMatchObject({ message: 'client.busy', code: 'busy' })
    expect(asked).toBe(1)
    answers.last = late
    await expect(suggest('説', 8, new AbortController().signal)).rejects.toMatchObject({ name: 'TimeoutError' })
  })
  it('keeps the message of another refusal', async () => {
    answers = [() => Response.json({ detail: 'No such character.' }, { status: 404 })]
    await expect(ids('説')).rejects.toMatchObject({ message: 'No such character.', status: 404 })
    expect(asked).toBe(1)
  })
})
