import { error } from '@sveltejs/kit'
import { bookTriage } from '$lib/pages.js'

const SORTS = new Set(['label', 'suspect', 'reading'])

export async function load({ parent, params, url, fetch }) {
  if (!(await parent()).books) error(404, 'The books are served by the local review service only.')
  const rawSort = url.searchParams.get('sort')
  const sort = SORTS.has(rawSort) ? rawSort : 'label'
  const rawOffset = Number(url.searchParams.get('offset') ?? '0')
  const offset = Number.isSafeInteger(rawOffset) && rawOffset >= 0 ? rawOffset : 0
  try {
    const initial = await bookTriage(params.book, { sort, offset }, { fetch })
    return { initial, sort, offset }
  } catch (e) {
    error(e.status === 404 ? 404 : 503, { message: e.message, code: e.code === 'busy' ? 'busy' : undefined })
  }
}
