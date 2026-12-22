// The runs Explore shows before anyone asks for them: the most frequent pairs or trigrams of the whole
// collection, and the ones a character is part of. Both come from the counts the browse panel reads
// (`ngramCounts`), which the Worker answers from one index and keeps at the edge per catalogue
// version; in the browser each list is read once a visit. Only the first `KEPT` of a list travel
// with a page the server renders.
import { ngramCounts } from './ngrams.js'

/** How many runs a page carries: more than it shows at first, so "More" has some to add. */
export const KEPT = 72

/** How long a Worker isolate keeps resolved ngram lists between SSR renders. */
export const SERVER_TTL_MS = 5 * 60 * 1000

const read = new Map()
const serverRead = new Map()

/** Clear isolate-level SSR ngram cache (used in tests). */
export function clearFrequentServerCache() {
  serverRead.clear()
}

/** A kind's counts, most frequent first: `[{ text, n, vertical }]`. */
export function frequent(kind, options = {}) {
  if (typeof window === 'undefined') {
    const now = Date.now()
    const cached = serverRead.get(kind)
    if (cached && cached.expires > now) return Promise.resolve(cached.items)
    // Fetch with the caller's request-scoped `fetch`, caching only the plain resolved array so
    // no request-bound I/O promise is ever shared across Worker requests.
    return ngramCounts(kind, '', options).then(found => {
      const items = found.items ?? []
      serverRead.set(kind, { items, expires: Date.now() + SERVER_TTL_MS })
      return items
    })
  }
  if (!read.has(kind)) read.set(kind, ngramCounts(kind, '', options).then(found => found.items, error => { read.delete(kind); throw error }))
  return read.get(kind)
}

/** The counted pairs and trigrams that hold `char`, most frequent first. */
export async function runsWith(char, options = {}) {
  if (!char) return []
  const [pairs, trigrams] = await Promise.all([frequent('pair', options), frequent('trigram', options)])
  return [...pairs, ...trigrams].filter(run => run.text.includes(char)).sort((a, b) => b.n - a.n).slice(0, KEPT)
}
