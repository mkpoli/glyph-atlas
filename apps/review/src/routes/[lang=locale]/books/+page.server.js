import { error } from '@sveltejs/kit'
import { request } from '$lib/client.js'

const CATALOGUE_LIMIT = 5000

// The book list is read on the server so `/books` renders immediately without waiting for client
// hydration. A transient failure falls back to `null` so the client can retry.
export async function load({ parent, url, fetch }) {
  if (!(await parent()).books) error(404, 'The books are served by the local review service only.')
  const query = url.searchParams.get('q')?.trim() ?? ''
  const catalogue = await request(`/atlas/books?limit=${CATALOGUE_LIMIT}`, undefined, { fetch }).catch(() => null)
  return { query, catalogue }
}
