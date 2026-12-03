import { error } from '@sveltejs/kit'
import { structureDetail } from '$lib/layers.js'

// A structure's (構形) own page: the forms sharing it and the crops filtered to that structure.
export async function load({ fetch, params, url }) {
  try {
    return { structure: await structureDetail(params.id, url.searchParams.get('grapheme') ?? '', { fetch }) }
  } catch (e) {
    error(e.status === 404 ? 404 : 503, { message: e.message, code: e.code === 'busy' ? 'busy' : undefined })
  }
}
