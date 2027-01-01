/** Summarize a form chip's total and checked (verified) crop counts for compact display.
 *  - `none`: no crops
 *  - `unchecked`: total > 0, checked === 0 (renders muted `total` with no `0/` clutter)
 *  - `partial`: 0 < checked < total (renders green `checked` + muted `/total`)
 *  - `all`: checked === total > 0 (renders green `total` without redundant `N/N`) */
export function formCountState(item) {
  const total = Math.max(0, (item?.count ?? 0) + (item?.corpus_count ?? 0))
  const checked = Math.min(total, Math.max(0, item?.checked_count ?? 0))
  if (total === 0) return { mode: 'none', total: 0, checked: 0 }
  if (checked === 0) return { mode: 'unchecked', total, checked: 0 }
  if (checked < total) return { mode: 'partial', total, checked }
  return { mode: 'all', total, checked: total }
}
