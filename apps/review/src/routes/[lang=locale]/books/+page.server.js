import { error } from '@sveltejs/kit'
import { request } from '$lib/client.js'

const CATALOGUE_LIMIT = 5000

// Strip null, undefined, and empty arrays from the server-serialized catalogue so SvelteKit does
// not embed ~1 MB of empty fields into `/books` HTML. Keep `dating: {}` intact because
// `SourceCredit` uses its presence to show the undated mark.
function compact(value) {
  if (Array.isArray(value)) return value.map(compact)
  if (!value || typeof value !== 'object') return value
  const out = {}
  for (const [k, v] of Object.entries(value)) {
    if (v == null) continue
    if (Array.isArray(v)) {
      if (v.length === 0) continue
      out[k] = v.map(compact)
    } else if (typeof v === 'object') {
      const inner = compact(v)
      if (k !== 'dating' && Object.keys(inner).length === 0) continue
      out[k] = inner
    } else {
      out[k] = v
    }
  }
  return out
}

// The book list is read on the server so `/books` renders immediately without waiting for client
// hydration. A transient failure falls back to `null` so the client can retry.
export async function load({ parent, url, fetch }) {
  if (!(await parent()).books) error(404, 'The books are served by the local review service only.')
  const query = url.searchParams.get('q')?.trim() ?? ''
  const raw = await request(`/atlas/books?limit=${CATALOGUE_LIMIT}`, undefined, { fetch }).catch(() => null)
  const catalogue = raw ? { ...raw, books: (raw.books ?? []).map(compact) } : null
  return { query, catalogue }
}
