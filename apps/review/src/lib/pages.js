import { request } from './client.js'

// The books and the page photos of a dataset. The Worker serves the books whose pages it holds; the
// local review service adds the fuller book record, the page list and drawing.
export async function booksAvailable(send = fetch) {
  try {
    const response = await send('/atlas/books?limit=1', { method: 'GET' })
    return response.ok && (response.headers.get('content-type') || '').includes('application/json')
  } catch { return false }
}
/** The books a query finds, `offset` books on from the first. A blank query finds every book. */
export const bookList = (query = '', offset = 0, limit = null) => {
  const params = new URLSearchParams({ q: query, offset: String(offset) })
  if (limit !== null) params.set('limit', String(limit))
  return request('/atlas/books?' + params)
}
export const bookRecord = id => request('/atlas/books/' + encodeURIComponent(id))
export const bookCrops = (id, { cursor = null, limit = 60 } = {}) => {
  const params = new URLSearchParams({ document: id, limit: String(limit), state: 'all' })
  if (cursor) params.set('cursor', cursor)
  return request('/atlas?' + params)
}
export const bookTriage = (id, { sort = 'label', g = '', offset = 0, limit = 120 } = {}, options = {}) => {
  const params = new URLSearchParams({ sort, offset: String(offset), limit: String(limit) })
  if (g === 'has' || g === 'none') params.set('g', g)
  return request('/atlas/books/' + encodeURIComponent(id) + '/triage?' + params, undefined, options)
}
export const bookExportUrl = (id, format = 'tsv') =>
  '/atlas/books/' + encodeURIComponent(id) + '/export?format=' + encodeURIComponent(format)
export const BOOK_EXPORT_MAX_CROPS = 50_000
export const BOOK_EXPORT_MAX_PAGES = 700
export const bookExportable = item =>
  item?.box_count > 0 && item.box_count <= BOOK_EXPORT_MAX_CROPS && (item.page_count ?? 0) <= BOOK_EXPORT_MAX_PAGES
export const pageRecord = id => request('/atlas/pages/' + encodeURIComponent(id))
export const drawBox = (pageId, body) => request('/atlas/pages/' + encodeURIComponent(pageId) + '/units', body)
export const updateManualBox = (pageId, unitId, body) =>
  request('/atlas/pages/' + encodeURIComponent(pageId) + '/units/' + encodeURIComponent(unitId), body)
export const savePageOrder = (pageId, body) =>
  request('/atlas/pages/' + encodeURIComponent(pageId) + '/order', body)
/** A character named for a drawn box goes through the character layer, as any identity correction does. */
export const nameCharacter = (unitId, body) => request('/layers/units/' + encodeURIComponent(unitId), body)
/** Keeping a proposed box records that a person saw a mark there, so a newer proposer never retires it. */
export const keepBox = unit => request('/reviews', {
  target_type: 'unit', target_id: unit.id, field: 'review', new: 'reviewed',
  base_revision: unit.revision, idempotency_key: 'keep:' + unit.id + ':' + unit.revision,
})
/** Retiring keeps the unit and its history in the journal; it only leaves the page. */
export const retireBox = unit => request('/reviews', {
  target_type: 'unit', target_id: unit.id, field: 'active', new: false,
  base_revision: unit.revision, idempotency_key: 'retire:' + unit.id + ':' + unit.revision,
})
