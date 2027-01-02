/** The label of an IRG Working Set 2024 candidate: Extension K (planned) while under review, else its status. */
export const candidateLabel = (candidate, t) => candidate?.planned === 'ext_k' ? t('irg.extKPlanned') : t('irg.withdrawn')

/** The tags a search candidate shows: its recombined IDS (and within-tier label if any), Rare Character Compendium code(s), then its first working-set candidate. */
export function searchTags(item, t) {
  const rare = item?.rare?.codes?.length ? item.rare.codes : item?.rare?.code ? [item.rare.code] : []
  const first = item?.irg?.[0]
  const recomb = item?.recombined_ids || null
  const within = item?.recombined === 'within' ? t('search.recombinedWithin') : null
  return [recomb, within, ...rare, first ? `${candidateLabel(first, t)} ${first.code}` : null].filter(Boolean)
}
