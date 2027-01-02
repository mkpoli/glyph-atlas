/** A form's crops as its chip shows them: all of them, those checked and those flagged for repair. */
export function formCountState(item) {
  const total = Math.max(0, (item?.count ?? 0) + (item?.corpus_count ?? 0))
  const checked = Math.min(total, Math.max(0, item?.checked_count ?? 0))
  const flagged = Math.min(total - checked, Math.max(0, item?.flagged_count ?? 0))
  return { total, checked, flagged, done: total > 0 && checked === total }
}
