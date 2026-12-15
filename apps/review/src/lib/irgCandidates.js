/** The label of an IRG Working Set 2024 candidate: Extension K (planned) while under review, else its status. */
export const candidateLabel = (candidate, t) => candidate?.planned === 'ext_k' ? t('irg.extKPlanned') : t('irg.withdrawn')

/** The tags a search candidate shows: its Rare Character Compendium code, then its first working-set candidate. */
export function searchTags(item, t) {
  const first = item?.irg?.[0]
  return [item?.rare?.code, first ? `${candidateLabel(first, t)} ${first.code}` : null].filter(Boolean)
}
